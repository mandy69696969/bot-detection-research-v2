import argparse
import json
import random
import time
from pathlib import Path
from typing import Any, Dict, List, Sequence


UA_DESKTOP = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_4) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
]

UA_MOBILE = [
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/131.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1",
]

PAGES = [
    "/demo/platform.html",
    "/demo/security.html",
    "/demo/capabilities.html",
    "/demo/vendors.html",
    "/demo/feeds.html",
]

ENTRY_PATTERNS = [
    ("normal_in_app", "http://localhost:8000/demo/index.html", "navigate"),
    ("direct_entry", "", "navigate"),
    ("reload_pattern", "http://localhost:8000/demo/index.html", "reload"),
    ("back_forward", "http://localhost:8000/demo/index.html", "back_forward"),
]

SESSION_STRATEGIES = [
    "single",
    "rotate_each_iteration",
    "rotate_every_2",
    "rotate_every_3",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate many Zendriver bot profiles.")
    parser.add_argument(
        "--count",
        type=int,
        default=1000,
        help="Number of profiles to generate (default: 1000).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=20260420,
        help="Random seed for reproducibility.",
    )
    parser.add_argument(
        "--output",
        default="generated_zendriver_profiles.json",
        help="Output JSON profile file.",
    )
    return parser.parse_args()


def distribute_counts(total: int, items: Sequence[Any]) -> List[int]:
    base = total // len(items)
    remainder = total % len(items)
    out = [base] * len(items)
    for idx in range(remainder):
        out[idx] += 1
    return out


def pick_from_bucket(bucket: List[Any], rng: random.Random) -> Any:
    index = rng.randrange(len(bucket))
    return bucket.pop(index)


def build_profile(
    idx: int,
    risk_band: str,
    entry: tuple[str, str, str],
    session_strategy: str,
    rng: random.Random,
) -> Dict[str, Any]:
    entry_name, nav_referrer, nav_type = entry
    page = rng.choice(PAGES)
    user_agent = rng.choice(UA_DESKTOP if rng.random() > 0.3 else UA_MOBILE)

    headless = risk_band in {"high", "medium"} and rng.random() > 0.2
    disable_webrtc = risk_band in {"high", "medium"} and rng.random() > 0.45
    disable_webgl = risk_band == "high" and rng.random() > 0.55
    permissions_all_denied = risk_band == "high" and rng.random() > 0.4
    cdp_getter = risk_band in {"high", "medium"} and rng.random() > 0.6

    if risk_band == "low":
        repeats = rng.choice([1, 1, 2, 2, 3])
        request_pause_ms = rng.randint(800, 2400)
        request_gap_ms = rng.randint(250, 2200)
        interaction_delay_ms = rng.randint(500, 2600)
        same_referrer_burst_count = rng.choice([0, 0, 1])
        center_click_streak = rng.choice([0, 0, 1])
        tracked_clicks = max(center_click_streak + 2, rng.randint(2, 8))
    elif risk_band == "medium":
        repeats = rng.choice([2, 3, 4, 5])
        request_pause_ms = rng.randint(120, 1200)
        request_gap_ms = rng.randint(25, 600)
        interaction_delay_ms = rng.randint(50, 900)
        same_referrer_burst_count = rng.randint(1, 4)
        center_click_streak = rng.randint(0, 3)
        tracked_clicks = max(center_click_streak + 1, rng.randint(3, 10))
    else:
        repeats = rng.choice([4, 5, 6, 8, 10])
        request_pause_ms = rng.randint(10, 260)
        request_gap_ms = rng.randint(0, 40)
        interaction_delay_ms = rng.randint(0, 120)
        same_referrer_burst_count = rng.randint(3, 8)
        center_click_streak = rng.randint(2, 7)
        tracked_clicks = max(center_click_streak, rng.randint(4, 12))
    click_position_low_variance = 1 if (tracked_clicks >= 5 and rng.random() > 0.78) else 0

    fingerprint_overrides: Dict[str, Any] = {}
    if rng.random() > 0.78:
        fingerprint_overrides["platform"] = rng.choice(["Win32", "MacIntel", "Linux x86_64"])
    if rng.random() > 0.88:
        fingerprint_overrides["timezone"] = rng.choice(
            ["UTC", "America/New_York", "Asia/Kolkata", "Europe/Berlin"]
        )

    pre_navigation_urls: List[str] = []
    if rng.random() > 0.65:
        hops = rng.choice(
            [
                ["{base_url}/demo/security.html"],
                ["{base_url}/demo/capabilities.html"],
                ["{base_url}/demo/index.html", "{base_url}/demo/security.html"],
                ["{base_url}/demo/platform.html", "{base_url}/demo/vendors.html"],
            ]
        )
        pre_navigation_urls = list(hops)

    return {
        "engine": "zendriver",
        "profile_id": f"ZD-GEN-{idx:04d}",
        "description": f"Generated {risk_band} risk profile with {entry_name} and {session_strategy}",
        "headless": headless,
        "user_agent": user_agent,
        "disable_webrtc": disable_webrtc,
        "disable_webgl": disable_webgl,
        "page": page,
        "nav_referrer": nav_referrer,
        "nav_type": nav_type,
        "interaction_delay_ms": interaction_delay_ms,
        "request_gap_ms": request_gap_ms,
        "permissions_all_denied": permissions_all_denied,
        "cdp_getter": cdp_getter,
        "same_referrer_burst_count": same_referrer_burst_count,
        "center_click_streak": center_click_streak,
        "tracked_clicks": tracked_clicks,
        "click_position_low_variance": click_position_low_variance,
        "is_first_page": entry_name == "direct_entry" and rng.random() > 0.55,
        "fingerprint_overrides": fingerprint_overrides,
        "repeats": repeats,
        "request_pause_ms": request_pause_ms,
        "session_strategy": session_strategy,
        "pre_navigation_urls": pre_navigation_urls,
    }


def main() -> None:
    args = parse_args()
    rng = random.Random(args.seed)

    total = max(1, args.count)
    counts = distribute_counts(total, ["low", "medium", "high"])
    risk_band_pool = (
        ["low"] * counts[0]
        + ["medium"] * counts[1]
        + ["high"] * counts[2]
    )

    entry_counts = distribute_counts(total, ENTRY_PATTERNS)
    entry_pool: List[tuple[str, str, str]] = []
    for entry, count in zip(ENTRY_PATTERNS, entry_counts):
        entry_pool.extend([entry] * count)

    session_counts = distribute_counts(total, SESSION_STRATEGIES)
    session_pool: List[str] = []
    for strategy, count in zip(SESSION_STRATEGIES, session_counts):
        session_pool.extend([strategy] * count)

    profiles: List[Dict[str, Any]] = []
    for idx in range(1, total + 1):
        risk_band = pick_from_bucket(risk_band_pool, rng)
        entry = pick_from_bucket(entry_pool, rng)
        session_strategy = pick_from_bucket(session_pool, rng)
        profiles.append(build_profile(idx, risk_band, entry, session_strategy, rng))

    output_path = Path(args.output)
    report = {
        "generated_at": int(time.time() * 1000),
        "seed": args.seed,
        "count": len(profiles),
        "profiles": profiles,
    }
    output_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Generated {len(profiles)} Zendriver profiles at: {output_path.resolve()}")


if __name__ == "__main__":
    main()
