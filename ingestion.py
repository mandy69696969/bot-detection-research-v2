import hashlib
import json
import uuid

from schemas import CollectPayload


class IngestionService:
    @staticmethod
    def normalize(payload: CollectPayload) -> dict:
        signals = payload.signals
        fingerprint = payload.fingerprint.model_dump()
        raw_payload = payload.model_dump()
        normalized_page = IngestionService._normalize_page(payload.page)

        return {
            "session_id": payload.session_id,
            "event_id": str(uuid.uuid4()),
            "request_key": IngestionService._build_request_key(raw_payload),
            "timestamp": payload.timestamp,
            "page": normalized_page,
            "raw_payload": raw_payload,
            "signals": payload.signals.model_dump(),
            "fingerprint": fingerprint,
            "features": {
                "cdp_getter": 1 if signals.cdp_getter else 0,
                "headless_screen": IngestionService._detect_headless_screen(fingerprint),
                "display_mismatch": IngestionService._detect_display_mismatch(fingerprint),
                "webrtc_webgl_dual_disabled": 1
                if signals.webrtc_disabled and signals.webgl_disabled
                else 0,
                "webrtc_disabled_only": 1
                if signals.webrtc_disabled and not signals.webgl_disabled
                else 0,
                "permissions_all_denied": 1 if signals.permissions_all_denied else 0,
                "nav_anomaly": IngestionService._detect_nav_anomaly(signals.model_dump()),
                "timing_low_variance": 1 if signals.timing_low_variance else 0,
                "interaction_suspicious": IngestionService._detect_interaction_suspicion(
                    signals.model_dump()
                ),
                "request_gap_anomaly": IngestionService._detect_request_gap(signals.model_dump()),
                "protected_page_direct_entry": IngestionService._detect_protected_page_direct_entry(
                    page=normalized_page,
                    signals=signals.model_dump(),
                ),
                "consistency_mismatch": IngestionService._detect_consistency_mismatch(
                    fingerprint
                ),
                "human_tab_burst": IngestionService._detect_human_tab_burst(signals.model_dump()),
                "center_click_automation": IngestionService._detect_center_click_automation(
                    signals.model_dump()
                ),
            },
            "metrics": {
                "interaction_delay_ms": signals.interaction_delay_ms,
                "request_gap_ms": signals.request_gap_ms,
            },
        }

    @staticmethod
    def _detect_nav_anomaly(signals: dict) -> int:
        nav_type = signals.get("nav_type")
        referrer = signals.get("nav_referrer", "").strip()
        is_first_page = bool(signals.get("is_first_page", False))
        if nav_type == "navigate" and referrer == "" and not is_first_page:
            return 1
        if nav_type == "back_forward" and referrer == "":
            return 1
        return 0

    @staticmethod
    def _detect_interaction_suspicion(signals: dict) -> int:
        delay = signals.get("interaction_delay_ms")
        if delay is None:
            return 0
        if delay <= 10:
            return 2
        if delay < 50 or delay > 30000:
            return 1
        return 0

    @staticmethod
    def _detect_request_gap(signals: dict) -> int:
        gap = signals.get("request_gap_ms")
        if gap is None:
            return 0
        timing_low_variance = int(signals.get("timing_low_variance", 0) or 0)
        if gap < 20:
            return 1
        if gap < 50 and timing_low_variance == 1:
            return 1
        return 0

    @staticmethod
    def _detect_human_tab_burst(signals: dict) -> int:
        burst = int(signals.get("same_referrer_burst_count", 0) or 0)
        gap = int(signals.get("request_gap_ms", 0) or 0)
        referrer = (signals.get("nav_referrer") or "").strip()
        if burst >= 3 and referrer and gap <= 250:
            return 1
        return 0

    @staticmethod
    def _detect_center_click_automation(signals: dict) -> int:
        tracked = int(signals.get("tracked_clicks", 0) or 0)
        center_streak = int(signals.get("center_click_streak", 0) or 0)
        click_position_low_variance = int(signals.get("click_position_low_variance", 0) or 0)
        if tracked >= 5 and center_streak >= 5:
            return 1
        if tracked >= 5 and click_position_low_variance == 1:
            return 1
        return 0

    @staticmethod
    def _detect_consistency_mismatch(fingerprint: dict) -> int:
        ua = fingerprint.get("user_agent", "").lower()
        platform = fingerprint.get("platform", "").lower()
        webgl_renderer = fingerprint.get("webgl_renderer", "").lower()
        canvas_hash = fingerprint.get("canvas_hash", "").strip()
        screen = fingerprint.get("screen", "")
        width, height = IngestionService._parse_screen(screen)

        if ("iphone" in ua or "android" in ua) and "win" in platform:
            return 1
        if ("mac os x" in ua or "macintosh" in ua) and "win" in platform:
            return 1
        if "windows" in ua and "mac" in platform:
            return 1
        if ("chrome" in ua or "chromium" in ua) and not canvas_hash and not webgl_renderer:
            return 1
        if "chrome" in ua and not webgl_renderer and "android" not in ua:
            return 1
        if any(token in ua for token in ("iphone", "android", "mobile")) and (
            width >= 1000 or height >= 800
        ):
            return 1
        if IngestionService._gpu_os_mismatch(ua, platform, webgl_renderer):
            return 1
        return 0

    @staticmethod
    def _gpu_os_mismatch(ua: str, platform: str, webgl_renderer: str) -> bool:
        if not webgl_renderer:
            return False
        renderer = webgl_renderer.lower()
        is_windows = "win" in platform or "windows" in ua
        is_mac = "mac" in platform or "macintosh" in ua or "mac os x" in ua
        is_mobile = any(token in ua for token in ("android", "iphone", "mobile"))

        if is_windows and "metal" in renderer:
            return True
        if is_mac and any(token in renderer for token in ("direct3d", "d3d11", "d3d12")):
            return True
        if is_mobile and any(token in renderer for token in ("direct3d", "d3d11", "d3d12", "metal")):
            return True
        return False

    @staticmethod
    def _detect_headless_screen(fingerprint: dict) -> int:
        return 1 if fingerprint.get("screen", "") == "800x600" else 0

    @staticmethod
    def _detect_display_mismatch(fingerprint: dict) -> int:
        screen = fingerprint.get("screen", "")
        width, height = IngestionService._parse_screen(screen)
        if not width or not height:
            return 0

        family = IngestionService._infer_device_family(fingerprint)
        if family == "mobile":
            return 1 if width >= 1000 or height >= 800 else 0
        if family == "desktop":
            return 1 if width < 1000 or height < 700 else 0
        return 1 if width < 900 or height < 650 else 0

    @staticmethod
    def _infer_device_family(fingerprint: dict) -> str:
        ua = fingerprint.get("user_agent", "").lower()
        platform = fingerprint.get("platform", "").lower()

        if any(token in ua for token in ("iphone", "android", "mobile")):
            return "mobile"
        if "win" in platform or "windows" in ua:
            return "desktop"
        if "mac" in platform or "macintosh" in ua or "mac os x" in ua:
            return "desktop"
        if "linux" in platform or "linux" in ua:
            return "desktop"
        return "unknown"

    @staticmethod
    def _parse_screen(screen: str) -> tuple[int, int]:
        try:
            width_str, height_str = (screen or "").split("x", 1)
            return int(width_str), int(height_str)
        except (ValueError, AttributeError):
            return 0, 0

    @staticmethod
    def _normalize_page(page: str) -> str:
        page = (page or "/").strip()
        if not page.startswith("/"):
            page = "/" + page

        aliases = {
            "/static/index.html": "/demo/index.html",
            "/static/platform.html": "/demo/platform.html",
            "/static/security.html": "/demo/security.html",
            "/static/feeds.html": "/demo/feeds.html",
            "/static/pricing.html": "/demo/pricing.html",
            "/static/vendors.html": "/demo/vendors.html",
        }
        return aliases.get(page, page)

    @staticmethod
    def _detect_protected_page_direct_entry(page: str, signals: dict) -> int:
        protected_pages = {"/demo/feeds.html", "/demo/pricing.html", "/demo/vendors.html"}
        referrer = (signals.get("nav_referrer") or "").strip()
        nav_type = signals.get("nav_type", "navigate")
        if page in protected_pages and referrer == "" and nav_type in {"navigate", "prerender"}:
            return 1
        return 0

    @staticmethod
    def _build_request_key(raw_payload: dict) -> str:
        digest = hashlib.sha256(
            json.dumps(raw_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        return digest


normalize = IngestionService.normalize
