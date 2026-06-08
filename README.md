# Bot Detection Backend

Minimal FastAPI backend for browser automation detection with:

- rule-based scoring
- in-memory session state
- JSON-file persistence
- duplicate request detection
- adaptive mitigation via delay, challenge, data limiting, and blocking
- false-positive hardening via score decay, tab-burst forgiveness, and direct-entry streak escalation

## Structure

```text
.
├── api.py
├── decision_engine.py
├── ingestion.py
├── nav_graph.py
├── README.md
├── requirements.txt
├── response_engine.py
├── run.py
├── schemas.py
├── scoring_engine.py
├── session_manager.py
├── signals.py
├── static/
├── tests/
└── storage.py
```

## Run

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

Health check:

```bash
curl http://localhost:8000/v1/health
```

Example request:

```bash
curl -X POST http://localhost:8000/api/collect \
  -H 'Content-Type: application/json' \
  -d '{
    "session_id": "550e8400-e29b-41d4-a716-446655440000",
    "timestamp": 1713542400000,
    "page": "/checkout",
     "signals": {
       "cdp_getter": true,
       "webrtc_disabled": true,
       "webgl_disabled": true,
       "permissions_all_denied": false,
       "nav_referrer": "",
       "nav_type": "navigate",
       "interaction_delay_ms": 0,
       "request_gap_ms": 0,
       "timing_low_variance": 0,
       "same_referrer_burst_count": 0,
       "center_click_streak": 0,
       "tracked_clicks": 0
     },
     "fingerprint": {
       "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
       "platform": "MacIntel",
      "screen": "1440x900",
      "color_depth": 24,
      "timezone": "UTC",
       "language_count": 2,
       "hardware_concurrency": 8,
       "device_memory": 8,
       "webgl_renderer": "ANGLE",
       "canvas_hash": "abc123"
     }
   }'
```

Dashboard endpoints:

```bash
curl http://localhost:8000/api/dashboard/sessions
curl http://localhost:8000/api/dashboard/stats
```

Selenium WebDriver profiles:

```bash
python run_selenium_webdriver_bots.py --base-url http://localhost:8000 --no-sandbox
```

Zendriver trace observer (snapshot + live watch):

```bash
# one-time snapshot of latest traces
python observe_zendriver_traces.py --trace-dir zendriver_bot_run_results_traces --tail 15 --show-reasons

# live monitoring while runner is writing traces
python observe_zendriver_traces.py --trace-dir zendriver_bot_run_results_traces --watch --interval 1
```

Zendriver isolated traces (recommended for spam experiments):

```bash
python run_zendriver_bots.py --base-url http://localhost:8000 --no-sandbox --output zendriver_isolated_results.json --trace-dir zendriver_isolated_traces
```

Generate large Zendriver profile banks (e.g., 1000 variants):

```bash
python generate_zendriver_profiles.py --count 1000 --output generated_zendriver_profiles.json
python run_zendriver_bots.py --base-url http://localhost:8000 --profiles-file generated_zendriver_profiles.json --no-sandbox --profile-limit 1000 --output zendriver_generated_results.json --trace-dir zendriver_generated_traces --max-requests-per-window 8 --ip-window-seconds 60 --retry-429 1 --retry-429-backoff-seconds 65
```

Notes:
- trace directory is cleared before each run by default (prevents mixed runs)
- use `--keep-existing-traces` only when you intentionally want to append
- backend state defaults to the system temp directory unless `BOT_DETECTION_DATA_DIR` is set

Selenium site probe (headed UI + humanized scroll + anti-detection flags):

```bash
python run_selenium_site_probe.py \
  --target-url "https://pixelscan.dev/bot" \
  --headed \
  --no-sandbox \
  --humanize-min-seconds 10 \
  --humanize-max-seconds 20 \
  --no-chrome-detection-flag \
  --output selenium_pixelscan_results.json \
  --trace-dir selenium_pixelscan_traces
```

Zendriver site probe using the same generated profile file:

```bash
python run_zendriver_site_probe.py \
  --target-url "https://pixelscan.dev/bot" \
  --profiles-file generated_zendriver_profiles.json \
  --profile-limit 50 \
  --no-sandbox \
  --output zendriver_pixelscan_generated_results.json \
  --trace-dir zendriver_pixelscan_generated_traces
```
