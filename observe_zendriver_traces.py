import argparse
import json
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Observe zendriver trace JSONL output in snapshot or live-watch mode."
    )
    parser.add_argument(
        "--trace-dir",
        default="zendriver_bot_run_results_traces",
        help="Directory containing per-profile JSONL trace files.",
    )
    parser.add_argument(
        "--glob",
        default="*.jsonl",
        help="Trace file glob inside trace-dir (default: *.jsonl).",
    )
    parser.add_argument(
        "--tail",
        type=int,
        default=20,
        help="Number of most recent events to show in snapshot mode.",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Watch trace files and print new events as they are appended.",
    )
    parser.add_argument(
        "--from-start",
        action="store_true",
        help="When used with --watch, emit existing events first instead of only new events.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="Watch polling interval in seconds (default: 1.0).",
    )
    parser.add_argument(
        "--show-reasons",
        action="store_true",
        help="Print decision reasons for each event in event output.",
    )
    parser.add_argument(
        "--run-id",
        default="",
        help="Optional run_id filter to isolate a specific zendriver run.",
    )
    return parser.parse_args()


def utc_time(ms: Optional[int]) -> str:
    if not ms:
        return "--"
    try:
        return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%H:%M:%S")
    except Exception:
        return "--"


def parse_event(raw: dict, source_file: str) -> Optional[dict]:
    if not isinstance(raw, dict):
        return None

    decision = raw.get("decision") or {}
    payload = raw.get("payload") or {}
    signals = payload.get("signals") or {}
    risk_profile = raw.get("risk_profile") or {}
    dashboard_data = ((raw.get("dashboard_response") or {}).get("data")) or {}

    timestamp = (
        decision.get("timestamp")
        or payload.get("timestamp")
        or ((dashboard_data.get("last_decision") or {}).get("timestamp"))
        or 0
    )

    return {
        "run_id": raw.get("run_id", ""),
        "source_file": source_file,
        "profile_id": raw.get("profile_id", "unknown"),
        "iteration": raw.get("iteration", 0),
        "session_id": raw.get("session_id", ""),
        "timestamp": int(timestamp) if str(timestamp).isdigit() else 0,
        "score": decision.get("score"),
        "classification": decision.get("classification", "UNKNOWN"),
        "action": decision.get("action", "UNKNOWN"),
        "duplicate": bool(decision.get("duplicate", False)),
        "reasons": decision.get("reasons") or [],
        "event_score": risk_profile.get("event_score"),
        "aggregate_score": risk_profile.get("aggregate_score", decision.get("score")),
        "rolling_average": risk_profile.get("rolling_average"),
        "suspicious_events": risk_profile.get("suspicious_events"),
        "bot_events": risk_profile.get("bot_events"),
        "protected_entries": risk_profile.get("protected_page_entries"),
        "forgiveness_credit": risk_profile.get("forgiveness_credit"),
        "direct_entry_penalty": risk_profile.get("direct_entry_penalty"),
        "human_tab_burst": risk_profile.get("human_tab_burst"),
        "interaction_delay_ms": signals.get("interaction_delay_ms"),
        "request_gap_ms": signals.get("request_gap_ms"),
        "same_referrer_burst_count": signals.get("same_referrer_burst_count"),
        "center_click_streak": signals.get("center_click_streak"),
        "tracked_clicks": signals.get("tracked_clicks"),
        "nav_referrer": signals.get("nav_referrer"),
    }


def load_events(trace_dir: Path, pattern: str, run_id: str = "") -> List[dict]:
    events: List[dict] = []
    for trace_file in sorted(trace_dir.glob(pattern)):
        if not trace_file.is_file():
            continue
        with trace_file.open("r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    payload = json.loads(stripped)
                except json.JSONDecodeError:
                    continue
                event = parse_event(payload, trace_file.name)
                if event and (not run_id or event.get("run_id") == run_id):
                    events.append(event)
    events.sort(key=lambda item: (item["timestamp"], item["profile_id"], item["iteration"]))
    return events


def print_summary(events: List[dict]) -> None:
    if not events:
        print("No events found.")
        return

    classes = Counter(event["classification"] for event in events)
    actions = Counter(event["action"] for event in events)
    profiles = sorted({event["profile_id"] for event in events})
    run_ids = sorted({event.get("run_id", "") for event in events if event.get("run_id", "")})
    latest_by_profile: Dict[str, dict] = {}
    for event in events:
        latest_by_profile[event["profile_id"]] = event

    print("=== Zendriver Trace Snapshot ===")
    print(f"events={len(events)} profiles={len(profiles)} ({', '.join(profiles)})")
    if run_ids:
        print(f"run_ids={run_ids}")
    print(f"classifications={dict(classes)}")
    print(f"actions={dict(actions)}")
    print("latest_per_profile:")
    for profile_id in sorted(latest_by_profile):
        event = latest_by_profile[profile_id]
        print(
            "  "
            + f"{profile_id} t={utc_time(event['timestamp'])} score={event['score']} "
            + f"class={event['classification']} action={event['action']} "
            + f"roll={event['rolling_average']} sus={event['suspicious_events']} bot={event['bot_events']}"
        )


def print_events(events: Iterable[dict], show_reasons: bool) -> None:
    for event in events:
        run_tag = f"[{event['run_id']}] " if event.get("run_id") else ""
        print(
            run_tag
            + (
            f"{utc_time(event['timestamp'])} "
            f"{event['profile_id']}#{event['iteration']} "
            f"score={event['score']} class={event['classification']} action={event['action']} "
            f"event={event['event_score']} agg={event['aggregate_score']} "
            f"roll={event['rolling_average']} sus={event['suspicious_events']} bot={event['bot_events']} "
            f"dir={event['protected_entries']} forgive={event['forgiveness_credit']} "
            f"tab={event['human_tab_burst']} gap={event['request_gap_ms']}ms"
            )
        )
        if show_reasons and event["reasons"]:
            print("  reasons: " + " | ".join(str(reason) for reason in event["reasons"]))


def read_new_lines(path: Path, start_offset: int) -> tuple[List[str], int]:
    with path.open("r", encoding="utf-8") as handle:
        handle.seek(start_offset)
        new_lines = handle.readlines()
        new_offset = handle.tell()
    return new_lines, new_offset


def watch(
    trace_dir: Path,
    pattern: str,
    interval: float,
    from_start: bool,
    show_reasons: bool,
    run_id: str,
) -> None:
    offsets: Dict[Path, int] = {}
    print("Watching trace files. Press Ctrl+C to stop.")

    while True:
        files = sorted(path for path in trace_dir.glob(pattern) if path.is_file())
        for trace_file in files:
            if trace_file not in offsets:
                offsets[trace_file] = 0 if from_start else trace_file.stat().st_size
            elif trace_file.stat().st_size < offsets[trace_file]:
                offsets[trace_file] = 0

            lines, next_offset = read_new_lines(trace_file, offsets[trace_file])
            offsets[trace_file] = next_offset

            batch: List[dict] = []
            for line in lines:
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    payload = json.loads(stripped)
                except json.JSONDecodeError:
                    continue
                event = parse_event(payload, trace_file.name)
                if event and (not run_id or event.get("run_id") == run_id):
                    batch.append(event)
            if batch:
                print_events(batch, show_reasons=show_reasons)

        time.sleep(interval)


def main() -> None:
    args = parse_args()
    trace_dir = Path(args.trace_dir)
    if not trace_dir.exists():
        raise SystemExit(f"Trace directory not found: {trace_dir}")

    events = load_events(trace_dir, args.glob, run_id=args.run_id.strip())
    print_summary(events)
    if args.tail > 0:
        print(f"\n=== Last {min(args.tail, len(events))} events ===")
        print_events(events[-args.tail :], show_reasons=args.show_reasons)

    if args.watch:
        print("")
        watch(
            trace_dir=trace_dir,
            pattern=args.glob,
            interval=max(0.1, args.interval),
            from_start=args.from_start,
            show_reasons=args.show_reasons,
            run_id=args.run_id.strip(),
        )


if __name__ == "__main__":
    main()
