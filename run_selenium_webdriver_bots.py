import argparse
import json
import logging
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from selenium import webdriver
from selenium.webdriver.chrome.options import Options


LOGGER = logging.getLogger("selenium_webdriver_bot_runner")


@dataclass
class WebDriverProfile:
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
    fingerprint_overrides: Dict[str, Any] = field(default_factory=dict)
    repeats: int = 1
    request_pause_ms: int = 900


PROFILES: List[WebDriverProfile] = [
    WebDriverProfile(profile_id="SWD-01", description="Headed human baseline"),
    WebDriverProfile(
        profile_id="SWD-02",
        description="Headless default webdriver",
        headless=True,
        interaction_delay_ms=0,
        nav_referrer="",
        request_gap_ms=0,
    ),
    WebDriverProfile(
        profile_id="SWD-03",
        description="Headless protected-page direct entry",
        headless=True,
        page="/demo/vendors.html",
        nav_referrer="",
        interaction_delay_ms=0,
    ),
    WebDriverProfile(
        profile_id="SWD-04",
        description="Repeated fixed-timing webdriver cadence",
        headless=True,
        interaction_delay_ms=20,
        request_gap_ms=25,
        repeats=6,
        request_pause_ms=25,
    ),
    WebDriverProfile(
        profile_id="SWD-05",
        description="Fingerprint mismatch Windows UA with Mac platform",
        headless=True,
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
        fingerprint_overrides={"platform": "MacIntel"},
    ),
    WebDriverProfile(
        profile_id="SWD-06",
        description="Stacked high-risk webdriver",
        headless=True,
        disable_webrtc=True,
        disable_webgl=True,
        page="/demo/vendors.html",
        nav_referrer="",
        interaction_delay_ms=0,
        request_gap_ms=0,
        permissions_all_denied=True,
        cdp_getter=True,
        repeats=4,
        request_pause_ms=20,
    ),
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run local Selenium WebDriver bot profiles")
    parser.add_argument("--base-url", default="http://localhost:8000", help="FastAPI base URL")
    parser.add_argument(
        "--profiles",
        nargs="*",
        default=[],
        help="Profile ids to run, e.g. SWD-01 SWD-06. Default runs all.",
    )
    parser.add_argument("--headed", action="store_true", help="Force headed mode for all profiles")
    parser.add_argument(
        "--browser-path",
        default="",
        help="Explicit browser executable path for Chrome/Chromium",
    )
    parser.add_argument(
        "--no-sandbox",
        action="store_true",
        help="Launch browser with sandbox disabled if your environment requires it",
    )
    parser.add_argument(
        "--output",
        default="selenium_webdriver_bot_run_results.json",
        help="Path for JSON report output",
    )
    parser.add_argument(
        "--trace-dir",
        default="",
        help="Directory for per-profile raw JSONL traces. Defaults to <output>_traces.",
    )
    return parser.parse_args()


def make_payload(profile: WebDriverProfile, session_id: str, fingerprint: Dict[str, Any]) -> Dict[str, Any]:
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
            "click_position_low_variance": 0,
            "is_first_page": False,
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


def build_driver(
    profile: WebDriverProfile,
    force_headed: bool,
    user_data_dir: str,
    browser_path: str = "",
    no_sandbox: bool = False,
) -> webdriver.Chrome:
    options = Options()
    if force_headed:
        pass
    else:
        options.add_argument("--headless=new")
    options.add_argument("--user-data-dir=" + user_data_dir)
    options.add_argument("--window-size=1440,900")
    options.add_argument("--no-first-run")
    options.add_argument("--no-default-browser-check")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--disable-blink-features=AutomationControlled")
    if no_sandbox:
        options.add_argument("--no-sandbox")
    if browser_path:
        options.binary_location = browser_path
    if profile.user_agent:
        options.add_argument(f"--user-agent={profile.user_agent}")
    if profile.disable_webrtc:
        options.add_argument("--disable-webrtc")
    if profile.disable_webgl:
        options.add_argument("--disable-webgl")
        options.add_argument("--disable-3d-apis")
    prefs = {}
    if profile.permissions_all_denied:
        prefs["profile.default_content_setting_values.geolocation"] = 2
        prefs["profile.default_content_setting_values.notifications"] = 2
        prefs["profile.default_content_setting_values.media_stream_mic"] = 2
        prefs["profile.default_content_setting_values.media_stream_camera"] = 2
    if prefs:
        options.add_experimental_option("prefs", prefs)
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)
    return webdriver.Chrome(options=options)


def collect_fingerprint(driver: webdriver.Chrome) -> Dict[str, Any]:
    return driver.execute_script(
        """
        return {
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
        };
        """
    )


def post_collect(driver: webdriver.Chrome, base_url: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    return driver.execute_async_script(
        """
        const callback = arguments[arguments.length - 1];
        const baseUrl = arguments[0];
        const body = arguments[1];
        fetch(baseUrl + "/api/collect", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(body),
        }).then(async (response) => {
            let data = {};
            try {
                data = await response.json();
            } catch (error) {
                data = {detail: String(error)};
            }
            callback({status: response.status, ok: response.ok, data});
        }).catch((error) => callback({status: 0, ok: false, data: {detail: String(error)}}));
        """,
        base_url,
        payload,
    )


def fetch_dashboard(driver: webdriver.Chrome, base_url: str, session_id: str) -> Dict[str, Any]:
    url = f"{base_url}/api/dashboard/session/{session_id}"
    return driver.execute_async_script(
        """
        const callback = arguments[arguments.length - 1];
        const url = arguments[0];
        fetch(url).then(async (response) => {
            let data = {};
            try {
                data = await response.json();
            } catch (error) {
                data = {detail: String(error)};
            }
            callback({status: response.status, ok: response.ok, data});
        }).catch((error) => callback({status: 0, ok: false, data: {detail: String(error)}}));
        """,
        url,
    )


def run_profile(
    base_url: str,
    profile: WebDriverProfile,
    force_headed: bool,
    browser_path: str,
    no_sandbox: bool,
    trace_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    user_data_dir = tempfile.mkdtemp(prefix=f"webdriver-{profile.profile_id.lower()}-")
    driver = None
    session_id = str(uuid.uuid4())
    collect_results: List[Dict[str, Any]] = []
    dashboard_snapshots: List[Dict[str, Any]] = []
    raw_trace_rows: List[Dict[str, Any]] = []

    try:
        driver = build_driver(profile, force_headed, user_data_dir, browser_path, no_sandbox)
        driver.execute_cdp_cmd(
            "Page.addScriptToEvaluateOnNewDocument",
            {
                "source": """
                    Object.defineProperty(navigator, 'webdriver', {
                        get: () => undefined
                    });
                """
            },
        )
        driver.get(f"{base_url}/demo/index.html")
        fingerprint = collect_fingerprint(driver)

        LOGGER.info(
            "profile=%s started headless=%s session_id=%s description=%s",
            profile.profile_id,
            not force_headed and profile.headless,
            session_id,
            profile.description,
        )

        for iteration in range(profile.repeats):
            iteration_session_id = session_id
            if profile.profile_id == "SWD-06":
                iteration_session_id = str(uuid.uuid4())

            payload = make_payload(profile, iteration_session_id, fingerprint)
            collect_response = post_collect(driver, base_url, payload)
            dashboard_response = fetch_dashboard(driver, base_url, iteration_session_id)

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

            time.sleep(profile.request_pause_ms / 1000)

        final_dashboard = dashboard_snapshots[-1].get("data", {}) if dashboard_snapshots else {}
        final_decision = collect_results[-1]["response"].get("data", {}) if collect_results else {}
        return {
            "profile_id": profile.profile_id,
            "description": profile.description,
            "headless": not force_headed and profile.headless,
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
            write_jsonl(trace_dir / f"{profile.profile_id}.jsonl", raw_trace_rows)
        if driver is not None:
            driver.quit()
        shutil.rmtree(user_data_dir, ignore_errors=True)


def summarize(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    flagged_bot = sum(1 for item in results if item.get("final_classification") == "BOT")
    flagged_suspicious = sum(
        1 for item in results if item.get("final_classification") == "SUSPICIOUS"
    )
    high_probability = sum(1 for item in results if (item.get("final_score") or 0) >= 60)
    return {
        "profiles_run": len(results),
        "flagged_bot": flagged_bot,
        "flagged_suspicious": flagged_suspicious,
        "score_60_plus": high_probability,
        "average_final_score": round(
            sum((item.get("final_score") or 0) for item in results) / len(results), 2
        )
        if results
        else 0,
    }


def main() -> None:
    args = parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    selected = PROFILES
    if args.profiles:
        requested = set(args.profiles)
        selected = [profile for profile in PROFILES if profile.profile_id in requested]
        missing = requested - {profile.profile_id for profile in selected}
        if missing:
            raise SystemExit(f"Unknown profile ids: {sorted(missing)}")

    output_path = Path(args.output)
    trace_dir = resolve_trace_dir(output_path, args.trace_dir)
    trace_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for profile in selected:
        result = run_profile(
            args.base_url,
            profile,
            args.headed,
            args.browser_path,
            args.no_sandbox,
            trace_dir,
        )
        results.append(result)

    report = {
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
    main()
