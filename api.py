import os
import random
import time
import logging
import hashlib
import json
import threading
from collections import defaultdict, deque
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from dashboard_service import DashboardService
from decision_engine import Decision, DecisionEngine
from ingestion import normalize
from response_engine import response_engine
from schemas import CollectPayload, DecisionOutput
from scoring_engine import compute_score
from session_manager import session_manager
from signals import signal_evaluator
from storage import storage_service


TIMESTAMP_TOLERANCE_MS = 60_000
IP_WINDOW_MS = 60_000
IP_COLLECT_SOFT_LIMIT = 10
IP_COLLECT_HARD_LIMIT = 25
IP_DEMO_SOFT_LIMIT = 10
IP_DEMO_HARD_LIMIT = 25

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("bot_detection")


class IpRateTracker:
    def __init__(self):
        self._events = defaultdict(deque)
        self._lock = threading.Lock()

    def register(self, scope: str, ip: str, now_ms: int, window_ms: int = IP_WINDOW_MS) -> int:
        key = f"{scope}:{ip}"
        cutoff = now_ms - window_ms
        with self._lock:
            bucket = self._events[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            bucket.append(now_ms)
            while len(bucket) > 500:
                bucket.popleft()
            return len(bucket)


ip_rate_tracker = IpRateTracker()

app = FastAPI()
session_manager.load()
dashboard_service = DashboardService(session_manager)
logger.info("Storage directory configured data_dir=%s", storage_service.data_dir)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(static_dir):
    app.mount("/demo", StaticFiles(directory=static_dir, html=True), name="static")


@app.middleware("http")
async def log_requests(request: Request, call_next):
    started_at = time.perf_counter()
    logger.info(
        "HTTP request started method=%s path=%s client=%s",
        request.method,
        request.url.path,
        request.client.host if request.client else "unknown",
    )
    response = await call_next(request)
    duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
    logger.info(
        "HTTP request completed method=%s path=%s status=%s duration_ms=%s",
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
    )
    return response


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    logger.warning(
        "Validation failed path=%s errors=%s",
        request.url.path,
        exc.errors(),
    )
    return JSONResponse(status_code=400, content={"detail": exc.errors()})


@app.post("/api/collect")
async def collect(payload: CollectPayload, request: Request):
    logger.info(
        "Collect received session_id=%s page=%s timestamp=%s",
        payload.session_id,
        payload.page,
        payload.timestamp,
    )
    _validate_timestamp(payload.timestamp)
    now_ms = int(time.time() * 1000)
    client_ip = _client_ip(request)
    ip_collect_window_count = ip_rate_tracker.register("collect", client_ip, now_ms)

    if ip_collect_window_count > IP_COLLECT_HARD_LIMIT:
        reasons = [
            "Per-IP request velocity exceeded the allowed collect threshold",
            "Request rate indicates automated scraping pressure on telemetry collection",
        ]
        action_payload = {
            "status": "rate_limited",
            "status_code": 429,
            "retry_after_seconds": 60,
            "limit_per_minute": IP_COLLECT_HARD_LIMIT,
            "ip_window_count": ip_collect_window_count,
        }
        logger.warning(
            "Collect hard rate limited ip=%s session_id=%s ip_window_count=%s",
            client_ip,
            payload.session_id,
            ip_collect_window_count,
        )
        response_payload = DecisionOutput(
            session_id=payload.session_id,
            score=95,
            classification="BOT",
            confidence=DecisionEngine.get_confidence(95),
            reasons=reasons,
            action="RATE_LIMIT",
            challenge_url=None,
            timestamp=now_ms,
            duplicate=False,
            action_payload=action_payload,
        ).model_dump()
        return JSONResponse(status_code=429, content=response_payload)

    feature_vector = normalize(payload)
    feature_vector["actor_key"] = _build_actor_key(payload, request)
    logger.info(
        "Collect normalized session_id=%s actor_key=%s page=%s features=%s metrics=%s",
        payload.session_id,
        feature_vector["actor_key"],
        feature_vector["page"],
        feature_vector["features"],
        feature_vector["metrics"],
    )
    session, event, is_duplicate = session_manager.prepare_event(feature_vector)
    actor_profile = session_manager.get_actor(feature_vector["actor_key"])

    cached_decision = session.decision_cache.get(feature_vector["request_key"])
    if is_duplicate and cached_decision:
        logger.info(
            "Duplicate collect detected session_id=%s request_key=%s action=%s classification=%s",
            payload.session_id,
            feature_vector["request_key"],
            cached_decision["action"],
            cached_decision["classification"],
        )
        return DecisionOutput(
            session_id=payload.session_id,
            score=cached_decision["score"],
            classification=cached_decision["classification"],
            confidence=DecisionEngine.get_confidence(cached_decision["score"]),
            reasons=cached_decision["reasons"],
            action=cached_decision["action"],
            challenge_url=cached_decision["action_payload"].get("challenge_url"),
            timestamp=cached_decision["timestamp"],
            duplicate=True,
            action_payload=cached_decision["action_payload"],
        ).model_dump()

    evaluation_results = signal_evaluator.evaluate_all(session, event.features)
    event_score = compute_score(evaluation_results)
    risk_profile = DecisionEngine.assess(session, actor_profile, event_score)
    score = risk_profile["aggregate_score"]
    classification = risk_profile["classification"]
    ip_rate_reason = ""
    if ip_collect_window_count > IP_COLLECT_SOFT_LIMIT:
        ip_rate_reason = (
            f"IP request burst detected ({ip_collect_window_count} collect calls in the last 60 seconds)"
        )
        risk_profile["ip_collect_window_count"] = ip_collect_window_count
        if classification == "HUMAN":
            classification = "SUSPICIOUS"
            score = max(score, DecisionEngine.THRESHOLD_SUSPICIOUS + 5)
            risk_profile["classification"] = classification
            risk_profile["aggregate_score"] = score
    confidence = DecisionEngine.get_confidence(score)
    action_info = response_engine.determine_action(classification, session, actor_profile, risk_profile)
    if ip_collect_window_count > IP_COLLECT_SOFT_LIMIT and action_info["action"] in {"ALLOW", "DELAY"}:
        action_info["action"] = "RATE_LIMIT"
    action_payload = await response_engine.execute(
        action_info["action"], {"session_id": payload.session_id}
    )
    reasons = list(evaluation_results["all_reasons"])
    if ip_rate_reason:
        reasons.append(ip_rate_reason)

    decision = Decision(
        session_id=payload.session_id,
        score=score,
        classification=classification,
        confidence=confidence,
        reasons=reasons,
        timestamp=int(time.time() * 1000),
        action=action_info["action"],
        action_payload=action_payload,
    )

    session = session_manager.record_decision(
        session_id=payload.session_id,
        request_key=feature_vector["request_key"],
        event_id=feature_vector["event_id"],
        score=score,
        classification=classification,
        action=action_info["action"],
        reasons=reasons,
        component_scores={
            "structural": evaluation_results["structural"]["score"],
            "behavioral": evaluation_results["behavioral"]["score"],
            "consistency": evaluation_results["consistency"]["score"],
            "event_total": evaluation_results["total"],
            "event_score": event_score,
            "aggregate_score": score,
        },
        action_payload=action_payload,
        risk_profile=risk_profile,
        temp_block_until=action_info.get("temp_block_until", 0),
    )

    storage_service.log_event(
        {
            "session_id": payload.session_id,
            "event_id": feature_vector["event_id"],
            "timestamp": payload.timestamp,
            "raw_payload": feature_vector["raw_payload"],
            "feature_vector": feature_vector,
            "scores": {
                "structural": evaluation_results["structural"]["score"],
                "behavioral": evaluation_results["behavioral"]["score"],
                "consistency": evaluation_results["consistency"]["score"],
                "total": evaluation_results["total"],
                "event_score": event_score,
                "normalized": score,
            },
            "risk_profile": risk_profile,
            "classification": classification,
            "action": action_info["action"],
        }
    )
    storage_service.log_decision(decision.__dict__)
    storage_service.save_session_summary(session, score, classification)

    logger.info(
        "Collect processed session_id=%s score=%s classification=%s action=%s reasons=%s",
        payload.session_id,
        score,
        classification,
        action_info["action"],
        reasons,
    )

    return DecisionOutput(
        session_id=payload.session_id,
        score=score,
        classification=classification,
        confidence=confidence,
        reasons=reasons,
        action=action_info["action"],
        challenge_url=action_payload.get("challenge_url"),
        timestamp=decision.timestamp,
        duplicate=False,
        action_payload=action_payload,
    ).model_dump()


@app.get("/api/dashboard/sessions")
def get_dashboard_sessions():
    return dashboard_service.get_active_sessions()


@app.get("/api/dashboard/session/{session_id}")
def get_dashboard_session(session_id: str):
    payload = dashboard_service.get_session_detail(session_id)
    if not payload:
        logger.warning("Dashboard session not found session_id=%s", session_id)
        return JSONResponse(status_code=404, content={"detail": "session not found"})
    logger.info(
        "Dashboard session loaded session_id=%s event_count=%s latest_classification=%s",
        session_id,
        payload.get("event_count"),
        payload.get("latest_classification"),
    )
    return payload


@app.get("/api/dashboard/stats")
def get_dashboard_stats():
    return dashboard_service.get_stats()


@app.get("/api/dashboard/logs")
def get_dashboard_logs(limit: int = 20):
    limit = max(1, min(limit, 100))
    return dashboard_service.get_logs(limit=limit)


@app.get("/api/dashboard/export")
def export_dashboard_data():
    logger.info("Dashboard export requested")
    return FileResponse(
        storage_service.export_decisions_path(),
        media_type="text/csv",
        filename="decisions.csv",
    )


@app.get("/api/demo/data/{dataset}")
def get_demo_dataset(dataset: str, request: Request, session_id: str = ""):
    payload = _build_demo_dataset(dataset)
    if payload is None:
        logger.warning("Demo dataset not found dataset=%s", dataset)
        return JSONResponse(status_code=404, content={"detail": "dataset not found"})

    access = _assess_demo_data_access(session_id=session_id, request=request, dataset=dataset)
    records = payload["records"]

    if access["action"] == "LIMIT_DATA":
        records = records[:2]
        for record in records:
            if "value" in record:
                record["value"] = "redacted"
            if "price" in record:
                record["price"] = "redacted"
            if "confidence" in record:
                record["confidence"] = "masked"

    if access["action"] == "STALE_DATA":
        for record in records:
            record["freshness"] = "stale"
            record["delay_window"] = "180m"

    if access["action"] == "BLOCK":
        logger.info(
            "Demo dataset blocked dataset=%s session_id=%s reasons=%s",
            dataset,
            session_id,
            access["reasons"],
        )
        return JSONResponse(
            status_code=403,
            content={
                "dataset": dataset,
                "risk": access,
                "records": [],
                "message": "Direct scraping pattern detected.",
            },
        )

    if access["action"] == "TEMP_BLOCK":
        logger.info(
            "Demo dataset temporarily blocked dataset=%s session_id=%s reasons=%s",
            dataset,
            session_id,
            access["reasons"],
        )
        return JSONResponse(
            status_code=429,
            content={
                "dataset": dataset,
                "risk": access,
                "records": [],
                "message": "Access temporarily throttled.",
            },
        )

    if access["action"] == "RATE_LIMIT":
        logger.info(
            "Demo dataset rate limited dataset=%s session_id=%s reasons=%s",
            dataset,
            session_id,
            access["reasons"],
        )
        return JSONResponse(
            status_code=429,
            content={
                "dataset": dataset,
                "risk": access,
                "records": [],
                "message": "Rate limit applied while session reputation is still being established.",
            },
        )

    if access["action"] == "STALE_DATA":
        logger.info(
            "Demo dataset downgraded to stale data dataset=%s session_id=%s reasons=%s",
            dataset,
            session_id,
            access["reasons"],
        )

    logger.info(
        "Demo dataset served dataset=%s session_id=%s action=%s record_count=%s",
        dataset,
        session_id,
        access["action"],
        len(records),
    )
    return {
        "dataset": dataset,
        "title": payload["title"],
        "description": payload["description"],
        "risk": access,
        "records": records,
    }


@app.get("/v1/health")
def health():
    return {"status": "ok"}


def _validate_timestamp(timestamp_ms: int) -> None:
    now_ms = int(time.time() * 1000)
    if abs(now_ms - timestamp_ms) > TIMESTAMP_TOLERANCE_MS:
        raise RequestValidationError(
            [
                {
                    "loc": ("body", "timestamp"),
                    "msg": "timestamp is outside the permitted replay window",
                    "type": "value_error.timestamp_window",
                }
            ]
        )


def _assess_demo_data_access(session_id: str, request: Request, dataset: str) -> dict:
    session = session_manager.get(session_id) if session_id else None
    referer = request.headers.get("referer", "")
    now_ms = int(time.time() * 1000)
    client_ip = _client_ip(request)
    ip_demo_window_count = ip_rate_tracker.register("demo_data", client_ip, now_ms)

    if ip_demo_window_count > IP_DEMO_HARD_LIMIT:
        return {
            "score": 96,
            "classification": "BOT",
            "action": "RATE_LIMIT",
            "reasons": [
                "Per-IP dataset request burst exceeded hard threshold",
                f"Observed {ip_demo_window_count} data requests in the last 60 seconds from the same IP",
            ],
            "ip_window_count": ip_demo_window_count,
        }

    if ip_demo_window_count > IP_DEMO_SOFT_LIMIT:
        return {
            "score": 69,
            "classification": "SUSPICIOUS",
            "action": "LIMIT_DATA",
            "reasons": [
                "Per-IP dataset request velocity is above safe browsing patterns",
                f"Observed {ip_demo_window_count} data requests in the last 60 seconds from the same IP",
            ],
            "ip_window_count": ip_demo_window_count,
        }

    if session is None:
        return {
            "score": 58,
            "classification": "SUSPICIOUS",
            "action": "RATE_LIMIT",
            "reasons": [
                "Direct data API access without a tracked browsing session",
                "No page navigation context exists for this request",
            ],
        }

    if session.is_temporarily_blocked(now_ms):
        return {
            "score": max(session.max_score, 92),
            "classification": "BOT",
            "action": "TEMP_BLOCK",
            "reasons": [
                "Session is in an active cooldown window after repeated high-risk requests",
                "Protected data access remains paused until the temporary block expires",
            ],
            "temp_block_until": session.temp_block_until,
        }

    last_decision = session.last_decision or {}
    last_action = last_decision.get("action", "ALLOW")
    latest_classification = last_decision.get("classification", "HUMAN")
    last_score = last_decision.get("score", session.max_score)

    if last_action == "BLOCK":
        return {
            "score": max(last_score, 95),
            "classification": "BOT",
            "action": "BLOCK",
            "reasons": [
                "This actor has already crossed the sustained bot-behavior threshold",
                "Protected dataset access is denied for the current session",
            ],
        }

    if last_action == "RATE_LIMIT":
        return {
            "score": max(last_score, 72),
            "classification": latest_classification,
            "action": "RATE_LIMIT",
            "reasons": [
                "Recent telemetry already triggered rate limiting for this session",
                "Dataset access remains throttled while the current risk posture holds",
            ],
        }

    if last_action == "LIMIT_DATA":
        return {
            "score": max(last_score, 68),
            "classification": latest_classification,
            "action": "LIMIT_DATA",
            "reasons": [
                "Recent telemetry marked this session for reduced dataset exposure",
                "Only redacted or partial records are returned while risk remains elevated",
            ],
        }

    if last_action == "STALE_DATA":
        return {
            "score": max(last_score, 80),
            "classification": latest_classification,
            "action": "STALE_DATA",
            "reasons": [
                "Actor reputation is elevated across repeated sessions",
                "Dataset access is downgraded to delayed or synthetic records",
            ],
        }

    visited_pages = list(dict.fromkeys(_normalize_page_path(page) for page in session.navigation_history))
    data_page_prefixes = {"/demo/feeds.html", "/demo/pricing.html", "/demo/vendors.html"}
    visited_data_room = any(page in data_page_prefixes for page in visited_pages)

    if len(visited_pages) >= 3 and visited_data_room and referer:
        return {
            "score": 12,
            "classification": "HUMAN",
            "action": "ALLOW",
            "reasons": [
                "User reached the dataset after normal site navigation",
                "Tracked session contains multiple page transitions",
            ],
        }

    if len(visited_pages) >= 2:
        return {
            "score": 38,
            "classification": "SUSPICIOUS",
            "action": "DELAY",
            "reasons": [
                "Data endpoint was reached with limited navigation history",
                "Session context exists but browsing path is shallow",
            ],
        }

    return {
        "score": 74,
        "classification": "BOT",
        "action": "LIMIT_DATA",
        "reasons": [
            "Dataset was requested before meaningful site exploration",
            "Navigation pattern resembles direct extraction instead of browsing",
        ],
    }


def _normalize_page_path(page: str) -> str:
    aliases = {
        "/static/index.html": "/demo/index.html",
        "/static/platform.html": "/demo/platform.html",
        "/static/security.html": "/demo/security.html",
        "/static/feeds.html": "/demo/feeds.html",
        "/static/pricing.html": "/demo/pricing.html",
        "/static/vendors.html": "/demo/vendors.html",
    }
    return aliases.get(page, page)


def _build_actor_key(payload: CollectPayload, request: Request) -> str:
    client_ip = _client_ip(request)
    fingerprint = payload.fingerprint.model_dump()
    actor_basis = {
        "ip": client_ip,
        "user_agent": fingerprint.get("user_agent", ""),
        "platform": fingerprint.get("platform", ""),
        "screen": fingerprint.get("screen", ""),
        "timezone": fingerprint.get("timezone", ""),
        "language_count": fingerprint.get("language_count", 0),
        "hardware_concurrency": fingerprint.get("hardware_concurrency", 0),
        "device_memory": fingerprint.get("device_memory", 0),
    }
    return hashlib.sha256(
        json.dumps(actor_basis, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _client_ip(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _build_demo_dataset(dataset: str) -> Optional[dict]:
    if dataset == "feeds":
        return {
            "title": "Counterparty Monitoring Feed",
            "description": "High-frequency alerts distilled for strategic accounts.",
            "records": [
                {
                    "name": name,
                    "value": f"{random.randint(72, 98)} / 100",
                    "confidence": f"{random.randint(83, 99)}%",
                    "region": random.choice(["NA", "EU", "APAC"]),
                }
                for name in ["Port Meridian", "Aster Grid", "Northwind Metals", "Quarry One"]
            ],
        }
    if dataset == "pricing":
        return {
            "title": "Strategic Pricing Signals",
            "description": "Synthetic price points used for partner-risk demonstrations.",
            "records": [
                {
                    "product": product,
                    "price": f"${random.randint(12000, 48000):,}",
                    "delta": f"{random.choice(['+', '-'])}{random.randint(2, 14)}%",
                    "window": random.choice(["7d", "14d", "30d"]),
                }
                for product in ["Copper Basket", "Rare Earth Bundle", "Freight Lane X", "Energy Strip"]
            ],
        }
    if dataset == "vendors":
        return {
            "title": "Vendor Exposure Snapshot",
            "description": "Demo operational dataset showing why direct API extraction is sensitive.",
            "records": [
                {
                    "vendor": vendor,
                    "tier": random.choice(["Tier 1", "Tier 2", "Tier 3"]),
                    "risk_band": random.choice(["Low", "Medium", "High"]),
                    "country": random.choice(["US", "DE", "SG", "JP"]),
                }
                for vendor in ["Blue Mesa", "Lattice Port", "Sable Components", "Orchid Relay"]
            ],
        }
    return None
