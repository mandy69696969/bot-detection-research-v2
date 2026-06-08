import argparse
import asyncio
import json
import logging
import random
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import zendriver

from run_zendriver_bots import BotProfile, PROFILES, load_profiles_from_file, resolve_browser_path


LOGGER = logging.getLogger("zendriver_site_probe")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run zendriver bot profiles against a target URL and record isolated traces."
    )
    parser.add_argument("--target-url", required=True, help="Target URL to probe.")
    parser.add_argument(
        "--profiles",
        nargs="*",
        default=[],
        help="Profile ids to run, e.g. ZD-02 ZD-12. Default runs all.",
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
        "--repeat-multiplier",
        type=int,
        default=1,
        help="Multiply each profile repeat count by this value (default: 1).",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Force headed mode for all profiles (fallback still tries headless if startup fails).",
    )
    parser.add_argument(
        "--output",
        default="zendriver_site_probe_results.json",
        help="Path for JSON report output.",
    )
    parser.add_argument(
        "--browser-path",
        default="",
        help="Explicit browser executable path for Zendriver.",
    )
    parser.add_argument(
        "--no-sandbox",
        action="store_true",
        help="Launch browser with sandbox disabled if your environment requires it.",
    )
    parser.add_argument(
        "--trace-dir",
        default="",
        help="Directory for per-profile raw JSONL traces. Defaults to <output>_traces.",
    )
    parser.add_argument(
        "--keep-existing-traces",
        action="store_true",
        help="Keep existing trace files in trace-dir instead of clearing them before run.",
    )
    parser.add_argument(
        "--humanize-min-seconds",
        type=float,
        default=10.0,
        help="Minimum dwell time on target page before probe capture (default: 10).",
    )
    parser.add_argument(
        "--humanize-max-seconds",
        type=float,
        default=20.0,
        help="Maximum dwell time on target page before probe capture (default: 20).",
    )
    return parser.parse_args()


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
            webgl_renderer: (() => {
                try {
                    const canvas = document.createElement("canvas");
                    const gl = canvas.getContext("webgl");
                    if (!gl) return "";
                    const debugInfo = gl.getExtension("WEBGL_debug_renderer_info");
                    if (!debugInfo) return "";
                    return gl.getParameter(debugInfo.UNMASKED_RENDERER_WEBGL) || "";
                } catch (_) {
                    return "";
                }
            })(),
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


async def capture_probe(tab: zendriver.Tab) -> Dict[str, Any]:
    script = """
        (async () => {
            const permissionsToCheck = ["geolocation", "notifications", "camera", "microphone"];
            const permissions = {};
            if (navigator.permissions && navigator.permissions.query) {
                for (const name of permissionsToCheck) {
                    try {
                        const result = await navigator.permissions.query({name});
                        permissions[name] = result.state;
                    } catch (_) {
                        permissions[name] = "unavailable";
                    }
                }
            }
            const nav = performance.getEntriesByType("navigation")[0] || {};
            const resources = performance.getEntriesByType("resource").slice(-30).map((entry) => ({
                name: entry.name || "",
                initiator_type: entry.initiatorType || "",
                duration_ms: Math.round(entry.duration || 0),
                transfer_size: entry.transferSize || 0
            }));
            const text = (document.body && document.body.innerText ? document.body.innerText : "").slice(0, 3000);
            const textLower = text.toLowerCase();
            return {
                url: location.href,
                title: document.title || "",
                webdriver: !!navigator.webdriver,
                user_agent: navigator.userAgent || "",
                platform: navigator.platform || "",
                languages_count: navigator.languages ? navigator.languages.length : 0,
                plugins_count: navigator.plugins ? navigator.plugins.length : 0,
                timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "",
                screen: `${screen.width}x${screen.height}`,
                has_chrome_object: !!window.chrome,
                permissions,
                nav_type: nav.type || "",
                dom_content_loaded_ms: Math.round(nav.domContentLoadedEventEnd || 0),
                load_event_ms: Math.round(nav.loadEventEnd || 0),
                resources_count: performance.getEntriesByType("resource").length,
                resources,
                text_keywords: {
                    bot: textLower.includes("bot"),
                    automation: textLower.includes("automation"),
                    webdriver: textLower.includes("webdriver"),
                    headless: textLower.includes("headless"),
                    fingerprint: textLower.includes("fingerprint"),
                },
            };
        })()
    """
    return await tab.evaluate(script, await_promise=True)


async def humanized_browse(tab: zendriver.Tab, min_seconds: float, max_seconds: float) -> Dict[str, Any]:
    duration = random.uniform(max(0.1, min_seconds), max(min_seconds, max_seconds))
    scroll_step = random.randint(80, 180)
    loops = max(8, int(duration / 0.6))
    pause_per_loop = duration / loops
    for _ in range(loops):
        await tab.evaluate(
            f"""
                (() => {{
                    const maxY = Math.max(
                        0,
                        (document.documentElement ? document.documentElement.scrollHeight : 0) - window.innerHeight
                    );
                    const nextY = Math.min(maxY, window.scrollY + {scroll_step});
                    window.scrollTo({{ top: nextY, behavior: "smooth" }});
                    return {{ y: nextY, maxY }};
                }})()
            """
        )
        await asyncio.sleep(pause_per_loop)
    return {"dwell_seconds": round(duration, 2), "scroll_step_px": scroll_step, "loops": loops}


def score_probe(fingerprint: Dict[str, Any], probe: Dict[str, Any]) -> Tuple[int, List[str]]:
    score = 0
    flags: List[str] = []
    ua = (probe.get("user_agent") or "").lower()
    screen = (fingerprint.get("screen") or probe.get("screen") or "").lower()
    webgl_renderer = (fingerprint.get("webgl_renderer") or "").strip()
    permissions = probe.get("permissions") or {}
    denied_all_permissions = (
        bool(permissions)
        and all(value == "denied" for value in permissions.values())
    )

    if probe.get("webdriver"):
        score += 45
        flags.append("navigator.webdriver=true")
    if "headless" in ua:
        score += 20
        flags.append("headless user-agent token")
    if screen == "800x600":
        score += 15
        flags.append("default headless-like screen (800x600)")
    if not webgl_renderer:
        score += 8
        flags.append("missing webgl renderer")
    if int(probe.get("plugins_count") or 0) == 0:
        score += 8
        flags.append("no browser plugins exposed")
    if int(probe.get("languages_count") or 0) <= 1:
        score += 4
        flags.append("single or missing language entry")
    if denied_all_permissions:
        score += 10
        flags.append("permissions states all denied")

    return min(100, score), flags


async def run_profile(
    target_url: str,
    profile: BotProfile,
    force_headed: bool,
    browser_path: Optional[str],
    no_sandbox: bool,
    run_id: str,
    repeat_multiplier: int,
    humanize_min_seconds: float,
    humanize_max_seconds: float,
    trace_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    user_data_dir = tempfile.mkdtemp(prefix=f"zendriver-probe-{profile.profile_id.lower()}-")
    browser = None
    samples: List[Dict[str, Any]] = []
    trace_rows: List[Dict[str, Any]] = []
    launched_headless = False
    repeats = max(1, profile.repeats * max(1, repeat_multiplier))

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
                    "profile=%s startup failed headless=%s sandbox=%s browser_path=%s",
                    profile.profile_id,
                    headless_mode,
                    not no_sandbox,
                    browser_path or "auto-detect",
                )
        if startup_error:
            raise startup_error
        if browser is None:
            raise RuntimeError("Browser startup failed without a browser instance")

        LOGGER.info(
            "probe started profile=%s headless=%s repeats=%s target_url=%s",
            profile.profile_id,
            launched_headless,
            repeats,
            target_url,
        )

        for iteration in range(repeats):
            session_id = str(uuid.uuid4())
            tab = await browser.get(target_url)
            humanized = await humanized_browse(tab, humanize_min_seconds, humanize_max_seconds)
            await asyncio.sleep(max(0, profile.request_pause_ms) / 1000)
            fingerprint = await capture_fingerprint(tab)
            probe = await capture_probe(tab)
            score, flags = score_probe(fingerprint, probe)
            timestamp = int(time.time() * 1000)

            sample = {
                "iteration": iteration + 1,
                "session_id": session_id,
                "timestamp": timestamp,
                "score": score,
                "flags": flags,
                "humanized": humanized,
                "fingerprint": fingerprint,
                "probe": probe,
            }
            samples.append(sample)
            trace_rows.append(
                {
                    "run_id": run_id,
                    "profile_id": profile.profile_id,
                    "description": profile.description,
                    "headless": launched_headless,
                    "iteration": iteration + 1,
                    "session_id": session_id,
                    "timestamp": timestamp,
                    "score": score,
                    "flags": flags,
                    "humanized": humanized,
                    "fingerprint": fingerprint,
                    "probe": probe,
                    "config": {
                        "disable_webrtc": profile.disable_webrtc,
                        "disable_webgl": profile.disable_webgl,
                        "permissions_all_denied": profile.permissions_all_denied,
                        "interaction_delay_ms": profile.interaction_delay_ms,
                        "request_gap_ms": profile.request_gap_ms,
                    },
                }
            )
            LOGGER.info(
                "probe profile=%s iteration=%s score=%s flags=%s",
                profile.profile_id,
                iteration + 1,
                score,
                flags,
            )

        final_sample = samples[-1] if samples else {}
        return {
            "run_id": run_id,
            "profile_id": profile.profile_id,
            "description": profile.description,
            "headless": launched_headless,
            "repeats": repeats,
            "final_score": final_sample.get("score"),
            "final_flags": final_sample.get("flags", []),
            "final_probe": final_sample.get("probe", {}),
            "samples": samples,
            "error": "",
        }
    except Exception as exc:
        LOGGER.exception("probe failed profile=%s", profile.profile_id)
        return {
            "run_id": run_id,
            "profile_id": profile.profile_id,
            "description": profile.description,
            "headless": launched_headless,
            "repeats": repeats,
            "final_score": None,
            "final_flags": [],
            "final_probe": {},
            "samples": samples,
            "error": str(exc),
        }
    finally:
        if trace_dir is not None:
            write_jsonl(trace_dir / f"{profile.profile_id}.jsonl", trace_rows)
        if browser is not None:
            await browser.stop()
        shutil.rmtree(user_data_dir, ignore_errors=True)


def summarize(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    failed_profiles = sum(1 for item in results if item.get("error"))
    scored = [item.get("final_score") for item in results if isinstance(item.get("final_score"), int)]
    flagged_high = sum(1 for score in scored if score >= 60)
    return {
        "profiles_run": len(results),
        "failed_profiles": failed_profiles,
        "score_60_plus": flagged_high,
        "average_final_score": round(sum(scored) / len(scored), 2) if scored else 0,
    }


async def main() -> None:
    args = parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")

    browser_path = resolve_browser_path(args.browser_path)
    LOGGER.info(
        "resolved_browser_path=%s sandbox=%s target=%s",
        browser_path or "auto-detect",
        not args.no_sandbox,
        args.target_url,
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

    output_path = Path(args.output)
    trace_dir = resolve_trace_dir(output_path, args.trace_dir)
    trace_dir.mkdir(parents=True, exist_ok=True)
    if not args.keep_existing_traces:
        clean_trace_dir(trace_dir)
    run_id = f"probe-{int(time.time() * 1000)}"

    results = []
    for profile in selected:
        result = await run_profile(
            target_url=args.target_url,
            profile=profile,
            force_headed=args.headed,
            browser_path=browser_path,
            no_sandbox=args.no_sandbox,
            run_id=run_id,
            repeat_multiplier=args.repeat_multiplier,
            humanize_min_seconds=args.humanize_min_seconds,
            humanize_max_seconds=args.humanize_max_seconds,
            trace_dir=trace_dir,
        )
        results.append(result)

    report = {
        "run_id": run_id,
        "target_url": args.target_url,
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
