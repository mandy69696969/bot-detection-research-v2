import argparse
import asyncio
import dataclasses
import json
import logging
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import zendriver


LOGGER = logging.getLogger("zendriver_bot_runner")


@dataclass
class BotProfile:
    profile_id: str
    description: str
    headless: bool = False
    user_agent: Optional[str] = None
    disable_webrtc: bool = False
    disable_webgl: bool = False
    page: str = "/demo/platform.html"
    nav_referrer: str = "http://localhost:8000/demo/index.html"
    nav_type: str = "navigate"
    interaction_delay_ms: int = 1200
    request_gap_ms: int = 400
    permissions_all_denied: bool = False
    cdp_getter: bool = False
    same_referrer_burst_count: int = 0
    center_click_streak: int = 0
    tracked_clicks: int = 0
    click_position_low_variance: int = 0
    is_first_page: bool = False
    fingerprint_overrides: Dict[str, Any] = field(default_factory=dict)
    repeats: int = 1
    request_pause_ms: int = 900
    session_strategy: str = "single"
    pre_navigation_urls: List[str] = field(default_factory=list)


PROFILES: List[BotProfile] = [
    BotProfile(
        profile_id="ZD-01",
        description="Clean headed automation baseline",
    ),
    BotProfile(
        profile_id="ZD-02",
        description="Default headless automation",
        headless=True,
        interaction_delay_ms=0,
        nav_referrer="",
        request_gap_ms=0,
    ),
    BotProfile(
        profile_id="ZD-03",
        description="Headless protected-page direct entry",
        headless=True,
        page="/demo/vendors.html",
        nav_referrer="",
        interaction_delay_ms=0,
    ),
    BotProfile(
        profile_id="ZD-04",
        description="Headed automation with instant interaction",
        interaction_delay_ms=0,
    ),
    BotProfile(
        profile_id="ZD-05",
        description="Headless repeated fixed-timing cadence",
        headless=True,
        interaction_delay_ms=20,
        request_gap_ms=25,
        repeats=6,
        request_pause_ms=25,
    ),
    BotProfile(
        profile_id="ZD-06",
        description="WebRTC disabled only",
        disable_webrtc=True,
    ),
    BotProfile(
        profile_id="ZD-07",
        description="WebRTC and WebGL disabled",
        headless=True,
        disable_webrtc=True,
        disable_webgl=True,
    ),
    BotProfile(
        profile_id="ZD-08",
        description="All permissions denied",
        permissions_all_denied=True,
    ),
    BotProfile(
        profile_id="ZD-09",
        description="Windows UA with Mac platform mismatch",
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
        fingerprint_overrides={"platform": "MacIntel"},
    ),
    BotProfile(
        profile_id="ZD-10",
        description="Mobile UA with desktop platform mismatch",
        headless=True,
        user_agent="Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/131.0.0.0 Mobile Safari/537.36",
        fingerprint_overrides={"platform": "Win32"},
    ),
    BotProfile(
        profile_id="ZD-11",
        description="Direct protected data scraper",
        headless=True,
        page="/demo/feeds.html",
        nav_referrer="",
        interaction_delay_ms=0,
        repeats=4,
        request_pause_ms=50,
    ),
    BotProfile(
        profile_id="ZD-12",
        description="Burst scraper same session",
        headless=True,
        page="/demo/vendors.html",
        nav_referrer="",
        interaction_delay_ms=0,
        request_gap_ms=5,
        repeats=8,
        request_pause_ms=10,
    ),
    BotProfile(
        profile_id="ZD-13",
        description="Session rotation scraper",
        headless=True,
        page="/demo/vendors.html",
        nav_referrer="",
        interaction_delay_ms=0,
        repeats=4,
        request_pause_ms=20,
    ),
    BotProfile(
        profile_id="ZD-14",
        description="Human-looking navigation then protected access",
        page="/demo/vendors.html",
        nav_referrer="http://localhost:8000/demo/security.html",
        interaction_delay_ms=1800,
        request_gap_ms=800,
        repeats=3,
        request_pause_ms=1200,
    ),
    BotProfile(
        profile_id="ZD-15",
        description="Stacked high-risk bot",
        headless=True,
        disable_webrtc=True,
        disable_webgl=True,
        page="/demo/vendors.html",
        nav_referrer="",
        interaction_delay_ms=0,
        request_gap_ms=0,
        permissions_all_denied=True,
        cdp_getter=True,
        repeats=6,
        request_pause_ms=10,
    ),
    BotProfile(
        profile_id="ZD-16",
        description="Multi-page human-style flow before protected access",
        page="/demo/vendors.html",
        nav_referrer="http://localhost:8000/demo/security.html",
        interaction_delay_ms=2200,
        request_gap_ms=1400,
        repeats=2,
        request_pause_ms=1800,
        pre_navigation_urls=[
            "{base_url}/demo/platform.html",
            "{base_url}/demo/security.html",
        ],
    ),
    BotProfile(
        profile_id="ZD-17",
        description="Tab-hoarder burst from same parent page",
        page="/demo/vendors.html",
        nav_referrer="http://localhost:8000/demo/security.html",
        interaction_delay_ms=900,
        request_gap_ms=120,
        same_referrer_burst_count=5,
        repeats=4,
        request_pause_ms=120,
        pre_navigation_urls=[
            "{base_url}/demo/security.html",
        ],
    ),
    BotProfile(
        profile_id="ZD-18",
        description="Cross-page skip crawler with fast cadence",
        headless=True,
        page="/demo/feeds.html",
        nav_referrer="",
        interaction_delay_ms=0,
        request_gap_ms=15,
        repeats=5,
        request_pause_ms=30,
        pre_navigation_urls=[
            "{base_url}/demo/feeds.html",
            "{base_url}/demo/vendors.html",
            "{base_url}/demo/pricing.html",
        ],
    ),
    BotProfile(
        profile_id="ZD-19",
        description="Session-rotating crawler across data pages",
        headless=True,
        page="/demo/pricing.html",
        nav_referrer="http://localhost:8000/demo/platform.html",
        interaction_delay_ms=120,
        request_gap_ms=150,
        repeats=5,
        request_pause_ms=80,
        session_strategy="rotate_each_iteration",
        pre_navigation_urls=[
            "{base_url}/demo/platform.html",
        ],
    ),
    BotProfile(
        profile_id="ZD-20",
        description="Bookmark-style first load then normal browse",
        page="/demo/platform.html",
        nav_referrer="",
        nav_type="navigate",
        is_first_page=True,
        interaction_delay_ms=1600,
        request_gap_ms=900,
        repeats=2,
        request_pause_ms=1400,
    ),
    BotProfile(
        profile_id="ZD-21",
        description="Off-center low-variance click automation pattern",
        headless=True,
        page="/demo/vendors.html",
        nav_referrer="http://localhost:8000/demo/security.html",
        interaction_delay_ms=0,
        request_gap_ms=35,
        tracked_clicks=9,
        center_click_streak=2,
        click_position_low_variance=1,
        repeats=4,
        request_pause_ms=60,
        pre_navigation_urls=[
            "{base_url}/demo/security.html",
        ],
    ),
    BotProfile(
        profile_id="ZD-22",
        description="Reload spammer on protected page",
        headless=True,
        page="/demo/vendors.html",
        nav_referrer="http://localhost:8000/demo/vendors.html",
        nav_type="reload",
        interaction_delay_ms=20,
        request_gap_ms=18,
        repeats=6,
        request_pause_ms=20,
    ),
    BotProfile(
        profile_id="ZD-23",
        description="Back-forward churn with missing referrer",
        page="/demo/security.html",
        nav_referrer="",
        nav_type="back_forward",
        interaction_delay_ms=300,
        request_gap_ms=80,
        repeats=5,
        request_pause_ms=110,
    ),
    BotProfile(
        profile_id="ZD-24",
        description="Slow stealth scraper with long dwell and endpoint reuse",
        headless=True,
        disable_webrtc=True,
        page="/demo/vendors.html",
        nav_referrer="http://localhost:8000/demo/security.html",
        interaction_delay_ms=2600,
        request_gap_ms=6000,
        repeats=6,
        request_pause_ms=2500,
        pre_navigation_urls=[
            "{base_url}/demo/platform.html",
            "{base_url}/demo/security.html",
        ],
    ),
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run local Zendriver bot profiles")
    parser.add_argument("--base-url", default="http://localhost:8000", help="FastAPI base URL")
    parser.add_argument(
        "--profiles",
        nargs="*",
        default=[],
        help="Profile ids to run, e.g. ZD-01 ZD-07. Default runs all.",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Force headed mode for all profiles",
    )
    parser.add_argument(
        "--output",
        default="zendriver_bot_run_results.json",
        help="Path for JSON report output",
    )
    parser.add_argument(
        "--browser-path",
        default="",
        help="Explicit browser executable path for Zendriver",
    )
    parser.add_argument(
        "--no-sandbox",
        action="store_true",
        help="Launch browser with sandbox disabled if your environment requires it",
    )
    parser.add_argument(
        "--trace-dir",
        default="",
        help="Directory for per-profile raw JSONL traces. Defaults to <output>_traces.",
    )
    parser.add_argument(
        "--profiles-file",
        default="",
        help="Path to JSON file containing generated bot profiles.",
    )
    parser.add_argument(
        "--profile-limit",
        type=int,
        default=0,
        help="Optional cap on number of selected profiles (0 = no limit).",
    )
    parser.add_argument(
        "--keep-existing-traces",
        action="store_true",
        help="Keep existing trace files in trace-dir instead of clearing them before run.",
    )
    parser.add_argument(
        "--max-requests-per-window",
        type=int,
        default=8,
        help="Throttle collect calls per IP window to avoid local API rate limits (0 disables).",
    )
    parser.add_argument(
        "--ip-window-seconds",
        type=float,
        default=60.0,
        help="Window size in seconds for request throttling (default: 60).",
    )
    parser.add_argument(
        "--retry-429",
        type=int,
        default=1,
        help="Number of retries after a 429 response (default: 1).",
    )
    parser.add_argument(
        "--retry-429-backoff-seconds",
        type=float,
        default=65.0,
        help="Backoff before retrying after 429 (default: 65s).",
    )
    return parser.parse_args()


def resolve_browser_path(explicit_path: str) -> Optional[str]:
    candidates = []
    if explicit_path:
        candidates.append(explicit_path)
    candidates.extend(
        [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        ]
    )
    for candidate in candidates:
        if candidate and os.path.exists(candidate):
            return candidate
    return None


async def capture_fingerprint(tab: zendriver.Tab) -> Dict[str, Any]:
    return await tab.evaluate(
        """({
            user_agent: navigator.userAgent || "",
            platform: navigator.platform || "",
            screen: `${screen.width}x${screen.height}`,
            color_depth: screen.colorDepth || 0,
            timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "",
            language_count: navigator.languages ? navigator.languages.length : 0,
            hardware_concurrency: navigator.hardwareConcurrency || 0,
            device_memory: navigator.deviceMemory || 0,
            webgl_renderer: "",
            canvas_hash: (() => {
                try {
                    const canvas = document.createElement("canvas");
                    const ctx = canvas.getContext("2d");
                    if (!ctx) return "";
                    ctx.textBaseline = "top";
                    ctx.font = "14px Arial";
                    ctx.fillStyle = "#f60";
                    ctx.fillRect(0, 0, 120, 40);
                    ctx.fillStyle = "#069";
                    ctx.fillText("bot-fingerprint", 2, 2);
                    const value = canvas.toDataURL();
                    let hash = 0;
                    for (let index = 0; index < value.length; index += 1) {
                        hash = ((hash << 5) - hash + value.charCodeAt(index)) | 0;
                    }
                    return Math.abs(hash).toString(16);
                } catch (_) {
                    return "";
                }
            })()
        })"""
    )


async def post_collect(
    tab: zendriver.Tab, base_url: str, payload: Dict[str, Any]
) -> Dict[str, Any]:
    script = """
        (async (baseUrl, payload) => {
            const response = await fetch(baseUrl + "/api/collect", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify(payload),
            });
            let data = {};
            try {
                data = await response.json();
            } catch (error) {
                data = {detail: String(error)};
            }
            return {status: response.status, ok: response.ok, data};
        })(arguments[0], arguments[1])
    """
    return await tab.evaluate(
        script.replace("arguments[0]", json.dumps(base_url)).replace("arguments[1]", json.dumps(payload)),
        await_promise=True,
    )


async def fetch_dashboard(tab: zendriver.Tab, base_url: str, session_id: str) -> Dict[str, Any]:
    script = """
        (async (url) => {
            const response = await fetch(url);
            let data = {};
            try {
                data = await response.json();
            } catch (error) {
                data = {detail: String(error)};
            }
            return {status: response.status, ok: response.ok, data};
        })(arguments[0])
    """
    url = f"{base_url}/api/dashboard/session/{session_id}"
    return await tab.evaluate(
        script.replace("arguments[0]", json.dumps(url)),
        await_promise=True,
    )


def make_payload(
    profile: BotProfile,
    session_id: str,
    fingerprint: Dict[str, Any],
) -> Dict[str, Any]:
    merged_fingerprint = dict(fingerprint)
    merged_fingerprint.update(profile.fingerprint_overrides)
    return {
        "session_id": session_id,
        "timestamp": int(time.time() * 1000),
        "page": profile.page,
            "signals": {
                "cdp_getter": profile.cdp_getter,
                "webrtc_disabled": profile.disable_webrtc,
                "webgl_disabled": profile.disable_webgl,
                "permissions_all_denied": profile.permissions_all_denied,
                "nav_referrer": profile.nav_referrer,
                "nav_type": profile.nav_type,
                "is_first_page": False,
                "interaction_delay_ms": profile.interaction_delay_ms,
                "request_gap_ms": profile.request_gap_ms,
                "timing_low_variance": 0,
                "same_referrer_burst_count": profile.same_referrer_burst_count,
                "center_click_streak": profile.center_click_streak,
                "tracked_clicks": profile.tracked_clicks,
                "click_position_low_variance": profile.click_position_low_variance,
                "is_first_page": profile.is_first_page,
            },
            "fingerprint": merged_fingerprint,
        }


def resolve_trace_dir(output_path: Path, trace_dir_arg: str) -> Path:
    if trace_dir_arg:
        return Path(trace_dir_arg)
    return output_path.with_name(f"{output_path.stem}_traces")


def write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True) + "\n")


def clean_trace_dir(trace_dir: Path) -> None:
    for trace_file in trace_dir.glob("*.jsonl"):
        if trace_file.is_file():
            trace_file.unlink()


def load_profiles_from_file(path: str) -> List[BotProfile]:
    with Path(path).open("r", encoding="utf-8") as handle:
        payload = json.load(handle)

    if isinstance(payload, dict):
        entries = payload.get("profiles", [])
    else:
        entries = payload

    if not isinstance(entries, list):
        raise ValueError("profiles file must contain a list or an object with 'profiles'")

    allowed_keys = {field.name for field in dataclasses.fields(BotProfile)}
    loaded: List[BotProfile] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        if entry.get("engine") not in {None, "", "zendriver"}:
            continue
        normalized = dict(entry)
        normalized.pop("engine", None)
        if "profile_id" not in normalized:
            normalized["profile_id"] = f"ZD-FILE-{index:04d}"
        if "description" not in normalized:
            normalized["description"] = "Loaded from profiles-file"
        kwargs = {key: value for key, value in normalized.items() if key in allowed_keys}
        loaded.append(BotProfile(**kwargs))
    return loaded


def resolve_pre_navigation_url(base_url: str, raw_url: str) -> str:
    if raw_url.startswith("{base_url}"):
        return raw_url.replace("{base_url}", base_url.rstrip("/"), 1)
    return raw_url


async def throttle_before_collect(
    throttle_state: Dict[str, float],
    max_requests_per_window: int,
    ip_window_seconds: float,
) -> None:
    if max_requests_per_window <= 0:
        return
    now = time.time()
    window_start = throttle_state.get("window_start", now)
    used = int(throttle_state.get("used", 0))
    elapsed = now - window_start
    if elapsed >= ip_window_seconds:
        throttle_state["window_start"] = now
        throttle_state["used"] = 0
        used = 0
    if used >= max_requests_per_window:
        sleep_for = max(0.0, ip_window_seconds - elapsed) + 0.2
        LOGGER.info(
            "throttle sleep %.2fs (used=%s max=%s window=%ss)",
            sleep_for,
            used,
            max_requests_per_window,
            ip_window_seconds,
        )
        await asyncio.sleep(sleep_for)
        throttle_state["window_start"] = time.time()
        throttle_state["used"] = 0
        used = 0
    throttle_state["used"] = used + 1


async def run_profile(
    base_url: str,
    profile: BotProfile,
    force_headed: bool,
    browser_path: Optional[str],
    no_sandbox: bool,
    run_id: str,
    throttle_state: Dict[str, float],
    max_requests_per_window: int,
    ip_window_seconds: float,
    retry_429: int,
    retry_429_backoff_seconds: float,
    trace_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    user_data_dir = tempfile.mkdtemp(prefix=f"zendriver-{profile.profile_id.lower()}-")
    browser = None
    session_id = str(uuid.uuid4())
    collect_results: List[Dict[str, Any]] = []
    dashboard_snapshots: List[Dict[str, Any]] = []
    raw_trace_rows: List[Dict[str, Any]] = []
    launched_headless = False

    try:
        requested_headless = False if force_headed else profile.headless
        startup_error: Optional[Exception] = None
        for headless_mode in [requested_headless]:
            try:
                started_browser = await zendriver.start(
                    user_data_dir=user_data_dir,
                    headless=headless_mode,
                    user_agent=profile.user_agent,
                    browser_executable_path=browser_path,
                    sandbox=not no_sandbox,
                    disable_webrtc=profile.disable_webrtc,
                    disable_webgl=profile.disable_webgl,
                    browser_args=["--window-size=1440,900"],
                )
                if started_browser is None:
                    raise RuntimeError("zendriver.start returned no browser instance")
                browser = started_browser
                launched_headless = headless_mode
                startup_error = None
                break
            except Exception as exc:
                startup_error = exc
                LOGGER.exception(
                    "profile=%s browser startup failed headless=%s sandbox=%s browser_path=%s",
                    profile.profile_id,
                    headless_mode,
                    not no_sandbox,
                    browser_path or "auto-detect",
                )
        if startup_error:
            raise startup_error
        if browser is None:
            raise RuntimeError("Browser startup failed without a browser instance")

        bootstrap_url = f"{base_url}/demo/index.html"
        tab = await browser.get(bootstrap_url)
        if profile.pre_navigation_urls:
            for raw_url in profile.pre_navigation_urls:
                target_url = resolve_pre_navigation_url(base_url, raw_url)
                LOGGER.info(
                    "profile=%s pre_navigation url=%s",
                    profile.profile_id,
                    target_url,
                )
                tab = await browser.get(target_url)
                await asyncio.sleep(0.35)
            tab = await browser.get(bootstrap_url)
        fingerprint = await capture_fingerprint(tab)

        LOGGER.info(
            "profile=%s started headless=%s session_id=%s description=%s bootstrap_url=%s",
            profile.profile_id,
            launched_headless,
            session_id,
            profile.description,
            bootstrap_url,
        )

        rotating_session_id = session_id
        for iteration in range(profile.repeats):
            iteration_session_id = rotating_session_id
            if profile.session_strategy == "rotate_each_iteration":
                iteration_session_id = str(uuid.uuid4())
            elif profile.session_strategy.startswith("rotate_every_"):
                try:
                    interval = int(profile.session_strategy.split("_")[-1])
                    if interval > 0 and iteration % interval == 0:
                        rotating_session_id = str(uuid.uuid4())
                        iteration_session_id = rotating_session_id
                except ValueError:
                    pass
            elif profile.profile_id == "ZD-13":
                iteration_session_id = str(uuid.uuid4())

            payload = make_payload(profile, iteration_session_id, fingerprint)
            try:
                attempts = 0
                while True:
                    await throttle_before_collect(
                        throttle_state=throttle_state,
                        max_requests_per_window=max_requests_per_window,
                        ip_window_seconds=ip_window_seconds,
                    )
                    collect_response = await post_collect(tab, base_url, payload)
                    if collect_response.get("status") != 429 or attempts >= max(0, retry_429):
                        break
                    attempts += 1
                    LOGGER.warning(
                        "profile=%s iteration=%s session_id=%s got 429 retry=%s/%s backoff=%.1fs",
                        profile.profile_id,
                        iteration + 1,
                        iteration_session_id,
                        attempts,
                        retry_429,
                        retry_429_backoff_seconds,
                    )
                    await asyncio.sleep(max(0.0, retry_429_backoff_seconds))
            except Exception:
                LOGGER.exception(
                    "profile=%s iteration=%s session_id=%s collect_failed payload=%s",
                    profile.profile_id,
                    iteration + 1,
                    iteration_session_id,
                    json.dumps(payload, sort_keys=True),
                )
                raise
            dashboard_response = await fetch_dashboard(tab, base_url, iteration_session_id)

            collect_results.append(
                {
                    "iteration": iteration + 1,
                    "session_id": iteration_session_id,
                    "payload": payload,
                    "response": collect_response,
                }
            )
            dashboard_snapshots.append(dashboard_response)
            raw_trace_rows.append(
                {
                    "run_id": run_id,
                    "profile_id": profile.profile_id,
                    "description": profile.description,
                    "iteration": iteration + 1,
                    "session_id": iteration_session_id,
                    "payload": payload,
                    "collect_response": collect_response,
                    "dashboard_response": dashboard_response,
                    "decision": collect_response.get("data", {}),
                    "risk_profile": dashboard_response.get("data", {}).get("risk_profile", {}),
                }
            )

            decision = collect_response.get("data", {})
            risk_profile = dashboard_response.get("data", {}).get("risk_profile", {})
            LOGGER.info(
                "profile=%s iteration=%s session_id=%s status=%s score=%s class=%s action=%s rolling_avg=%s suspicious=%s bot_events=%s",
                profile.profile_id,
                iteration + 1,
                iteration_session_id,
                collect_response.get("status"),
                decision.get("score"),
                decision.get("classification"),
                decision.get("action"),
                risk_profile.get("rolling_average"),
                risk_profile.get("suspicious_events"),
                risk_profile.get("bot_events"),
            )

            await asyncio.sleep(profile.request_pause_ms / 1000)

        final_dashboard = dashboard_snapshots[-1].get("data", {}) if dashboard_snapshots else {}
        final_decision = collect_results[-1]["response"].get("data", {}) if collect_results else {}
        return {
            "run_id": run_id,
            "profile_id": profile.profile_id,
            "description": profile.description,
            "headless": launched_headless,
            "repeats": profile.repeats,
            "final_session_id": collect_results[-1]["session_id"] if collect_results else session_id,
            "final_score": final_decision.get("score"),
            "final_classification": final_decision.get("classification"),
            "final_action": final_decision.get("action"),
            "bot_probability_proxy": round((final_decision.get("score", 0) or 0) / 100, 2),
            "risk_profile": final_dashboard.get("risk_profile", {}),
            "collect_results": collect_results,
            "dashboard_snapshots": dashboard_snapshots,
        }
    finally:
        if trace_dir is not None:
            trace_file = trace_dir / f"{profile.profile_id}.jsonl"
            write_jsonl(trace_file, raw_trace_rows)
        if browser is not None:
            await browser.stop()
        shutil.rmtree(user_data_dir, ignore_errors=True)


def summarize(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    flagged_bot = sum(1 for item in results if item.get("final_classification") == "BOT")
    flagged_suspicious = sum(
        1 for item in results if item.get("final_classification") == "SUSPICIOUS"
    )
    failed_profiles = sum(1 for item in results if item.get("error"))
    high_probability = sum(1 for item in results if (item.get("final_score") or 0) >= 60)
    return {
        "profiles_run": len(results),
        "flagged_bot": flagged_bot,
        "flagged_suspicious": flagged_suspicious,
        "failed_profiles": failed_profiles,
        "score_60_plus": high_probability,
        "average_final_score": round(
            sum((item.get("final_score") or 0) for item in results) / len(results), 2
        )
        if results
        else 0,
    }


async def main() -> None:
    args = parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    browser_path = resolve_browser_path(args.browser_path)
    LOGGER.info(
        "resolved_browser_path=%s sandbox=%s",
        browser_path or "auto-detect",
        not args.no_sandbox,
    )

    selected = PROFILES
    if args.profiles_file:
        selected = load_profiles_from_file(args.profiles_file)
        LOGGER.info("loaded_profiles_from_file=%s count=%s", args.profiles_file, len(selected))
    if args.profiles:
        requested = set(args.profiles)
        selected = [profile for profile in selected if profile.profile_id in requested]
        missing = requested - {profile.profile_id for profile in selected}
        if missing:
            raise SystemExit(f"Unknown profile ids: {sorted(missing)}")
    if args.profile_limit and args.profile_limit > 0:
        selected = selected[: args.profile_limit]

    results = []
    output_path = Path(args.output)
    trace_dir = resolve_trace_dir(output_path, args.trace_dir)
    trace_dir.mkdir(parents=True, exist_ok=True)
    if not args.keep_existing_traces:
        clean_trace_dir(trace_dir)
    run_id = f"run-{int(time.time() * 1000)}"
    throttle_state: Dict[str, float] = {"window_start": time.time(), "used": 0}

    for profile in selected:
        try:
            result = await run_profile(
                args.base_url,
                profile,
                args.headed,
                browser_path,
                args.no_sandbox,
                run_id,
                throttle_state,
                args.max_requests_per_window,
                args.ip_window_seconds,
                args.retry_429,
                args.retry_429_backoff_seconds,
                trace_dir,
            )
        except Exception as exc:
            LOGGER.exception("profile=%s failed and will be recorded as error", profile.profile_id)
            result = {
                "run_id": run_id,
                "profile_id": profile.profile_id,
                "description": profile.description,
                "headless": False if args.headed else profile.headless,
                "repeats": profile.repeats,
                "final_session_id": None,
                "final_score": None,
                "final_classification": "ERROR",
                "final_action": "STARTUP_FAILED",
                "bot_probability_proxy": 0,
                "risk_profile": {},
                "collect_results": [],
                "dashboard_snapshots": [],
                "error": str(exc),
            }
        results.append(result)

    report = {
        "run_id": run_id,
        "base_url": args.base_url,
        "generated_at": int(time.time() * 1000),
        "summary": summarize(results),
        "results": results,
    }

    output_path.write_text(json.dumps(report, indent=2))

    LOGGER.info("summary=%s", json.dumps(report["summary"], sort_keys=True))
    LOGGER.info("report_written=%s", output_path.resolve())
    LOGGER.info("raw_traces_written=%s", trace_dir.resolve())


if __name__ == "__main__":
    asyncio.run(main())
