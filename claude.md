`# Bot Detection Backend Architecture and Logic Flow

This document describes the backend as a logic and flow system, not as a UI system.
It is meant to help someone draw an architecture diagram that shows how a request moves through the backend, how risk is calculated, how state is stored, and how the response is chosen.

## 1. System Goal

The backend detects suspicious browser automation and abusive API access while trying to avoid false positives on normal browsing.

The core idea is:
- collect telemetry from the client
- extract risk signals from that telemetry
- score the current event
- combine that event with recent session history and actor history
- choose a mitigation action
- persist the event, decision, and session state for future requests

The system does not rely on one signal alone.
It uses multiple layers:
- event-level evidence
- session-level repetition
- actor-level reputation
- per-IP burst limiting for abuse control

## 2. Main Runtime Pieces

### `api.py`
This is the request entry point.
It exposes:
- `POST /api/collect`
- `GET /api/dashboard/sessions`
- `GET /api/dashboard/session/{session_id}`
- `GET /api/dashboard/stats`
- `GET /api/demo/data/{dataset}`
- `GET /v1/health`

It also owns:
- request logging
- timestamp validation
- IP burst tracking
- orchestration between ingestion, scoring, decisioning, and storage

### `ingestion.py`
This converts the raw telemetry payload into a normalized feature vector.
It also derives binary feature flags from raw browser signals and fingerprint fields.

### `signals.py`
This computes signal scores in three buckets:
- structural
- behavioral
- consistency

### `decision_engine.py`
This converts the event score plus session/actor history into:
- final score
- classification
- confidence
- explanation fields

### `response_engine.py`
This maps the final classification and risk profile to a concrete mitigation action.

### `session_manager.py`
This stores the in-memory session and actor objects and persists them to disk.

### `storage.py`
This writes raw events, decisions, sessions, and actor profiles to files.

### `dashboard_service.py`
This reads stored state and presents it to the dashboard endpoints.

### `nav_graph.py`
This scores navigation history as a pattern detector.

## 3. High-Level Request Flow

The main lifecycle for a telemetry request is:

1. The client sends a payload to `/api/collect`.
2. `api.py` validates the timestamp window.
3. `api.py` checks IP request burst limits.
4. The payload is normalized by `ingestion.py`.
5. The session and actor objects are loaded or created by `session_manager.py`.
6. Duplicate request detection is checked using `decision_cache`.
7. The signal evaluators score the event.
8. `decision_engine.py` combines event risk, session risk, and actor reputation.
9. `response_engine.py` chooses the mitigation action.
10. The event, decision, and session summary are written to storage.
11. The final decision is returned to the client.

This means the response is not based only on the current page visit.
It is based on the current request plus accumulated memory.

## 4. Telemetry Input Shape

The client sends a `CollectPayload` containing:
- `session_id`
- `timestamp`
- `page`
- `signals`
- `fingerprint`

### Important signal fields
- `cdp_getter`
- `webrtc_disabled`
- `webgl_disabled`
- `permissions_all_denied`
- `nav_referrer`
- `nav_type`
- `is_first_page`
- `interaction_delay_ms`
- `request_gap_ms`
- `timing_low_variance`
- `same_referrer_burst_count`
- `center_click_streak`
- `tracked_clicks`
- `click_position_low_variance`

### Important fingerprint fields
- `user_agent`
- `platform`
- `screen`
- `color_depth`
- `timezone`
- `language_count`
- `hardware_concurrency`
- `device_memory`
- `webgl_renderer`
- `canvas_hash`

## 5. Ingestion Layer Logic

`ingestion.py` does the first real transformation.

It creates:
- `event_id`
- `request_key`
- normalized `page`
- raw payload copy
- binary or integer feature flags
- metrics

### Page normalization
Pages are normalized so static site paths map into the demo namespace:
- `/static/index.html` -> `/demo/index.html`
- `/static/platform.html` -> `/demo/platform.html`
- and similar mappings for security, feeds, pricing, vendors

This keeps the rest of the logic consistent even if the client uses different page paths.

### Derived feature flags
Examples:
- `cdp_getter` becomes `1` or `0`
- `headless_screen` detects the default `800x600` screen
- `display_mismatch` checks whether screen size matches inferred device family
- `webrtc_webgl_dual_disabled` is set when both are disabled
- `request_gap_anomaly` detects too-fast request cadence
- `protected_page_direct_entry` detects direct access to protected demo pages
- `consistency_mismatch` detects impossible UA/platform/GPU combinations
- `human_tab_burst` detects a burst of same-referrer navigation that still looks human
- `center_click_automation` detects repeated center-biased clicking patterns

### Why this matters
The backend does not score raw browser data directly.
It first converts raw browser data into compact features that are easier to interpret and combine.

## 6. Signal Scoring Layer

`signals.py` computes three separate sub-scores.

### Structural score
Structural signals look like static fingerprint or browser-environment anomalies.

Examples:
- CDP side-effect detection
- WebRTC and WebGL disabled together
- default headless screen
- display mismatch
- all permissions denied
- direct protected-page entry
- center-click automation

Structural signals are strong because they often correlate with automation or test rigs.

### Behavioral score
Behavioral signals look at how the session is moving through the site.

Examples:
- repeated navigation anomalies
- burst-level request cadence
- skip-heavy or repetitive navigation graph
- suspicious interaction timing
- low timing variance

This layer is where navigation history matters, but it should be treated as softer evidence than hard fingerprint signals.

### Consistency score
Consistency signals detect conflicts between fingerprint pieces.

Example:
- browser fingerprint inconsistency

### Output
These three scores are summed into one event total.
That total is then normalized by `scoring_engine.py` into a 0-100 style event score.

## 7. Event Score Normalization

`scoring_engine.py` takes the raw total and applies a logistic-style compression.

Why this is useful:
- small totals stay low
- moderate totals rise smoothly
- very large totals saturate near 100

That means the score behaves like a risk confidence value rather than an unbounded sum.

## 8. Decision Layer

`decision_engine.py` is where the final risk interpretation happens.

It does not just use the current event score.
It uses four layers of context:
- the current event
- recent session events
- actor reputation
- human recovery evidence

### 8.1 Event risk
This is the risk from the current request only.

It is built from:
- hard signals
- strong signals
- soft signals
- a small baseline from the current event score
- subtraction for human evidence

The design intent is:
- hard signals should have the most influence
- strong signals should matter but should usually need repetition before a hard `BOT`
- soft signals should not dominate on their own

### 8.2 Session risk
This is the short-term memory score.

It uses:
- current event risk
- recent rolling averages
- repetition penalties
- protected-page entries
- repeated endpoint hits
- direct-entry penalties
- recovery credit

This is the layer that answers:
- has the current session been consistently suspicious?
- is this a one-off event or part of a repeated pattern?

### 8.3 Actor reputation
This is the cross-session memory score.

It uses:
- actor average scores
- suspicious session count
- bot session count
- repeated endpoint hits
- canvas hash reuse

This is the layer that answers:
- has this browser/IP/fingerprint pattern been suspicious before?

The actor contribution is capped so it cannot overpower everything else by itself.

### 8.4 Final aggregation
The final score is a weighted blend:
- event risk
- session risk
- actor reputation

The main point is that the model is now layered:
- current evidence matters most
- history matters second
- reputation matters third

### 8.5 Human recovery
The decision layer also computes recovery credit from:
- normal request gaps
- lack of suspicious interaction
- lack of nav anomalies
- clean streaks
- human-like browsing evidence

This is important because a false positive should be able to recover over time.

## 9. Classification Rules

The default label thresholds are:
- `HUMAN` below `55`
- `SUSPICIOUS` from `55` to `79`
- `BOT` from `80` upward

But the system also has hard override rules:
- `cdp_getter` can force `BOT`
- a long direct-entry streak can force `BOT`
- very strong repeated evidence can keep `BOT` even if the blended score is borderline

So the score is the base rule, but not the only rule.

## 10. Response Policy

`response_engine.py` maps classification to action.

### For `HUMAN`
- `ALLOW`

### For `SUSPICIOUS`
- usually `DELAY`
- sometimes `ALLOW` if the pattern looks like a benign tab burst
- `LIMIT_DATA` if the session risk or strong signal repetition is high enough

### For `BOT`
- `CHALLENGE` for low-confidence bot cases
- `RATE_LIMIT` if risk is high but not yet severe enough for blocking
- `STALE_DATA` if actor reputation is elevated across sessions
- `TEMP_BLOCK` if repeated bot behavior should cool down
- `BLOCK` if the behavior is sustained and supported by hard evidence

### Important design rule
Labels and actions are not the same thing.

A request can be `BOT` but still receive a temporary challenge or rate limit instead of a full block.

## 11. IP Burst Handling

`api.py` has a separate IP-based tracker.

This is used for:
- per-IP request burst detection
- hard rate limiting on `/api/collect`
- soft escalation before the hard limit

This is distinct from session reputation.

In practice:
- session/actor scoring answers "how risky is this browser behavior?"
- IP burst limiting answers "is this IP spamming the backend too fast?"

## 12. Demo Data Access Logic

`/api/demo/data/{dataset}` has its own decision path.

It uses:
- current session state
- session action history
- IP burst count
- navigation depth
- referrer presence

The rough progression is:
- no session -> `RATE_LIMIT`
- temporary block active -> `TEMP_BLOCK`
- already blocked -> `BLOCK`
- recently limited -> keep limiting
- recently stale -> keep stale data
- enough normal navigation -> `ALLOW`
- shallow browsing -> `DELAY`
- direct extraction pattern -> `LIMIT_DATA`

This path is intentionally stricter for data endpoints than for the normal dashboard view.

## 13. Persistence Model

`storage.py` writes four main artifacts:
- `raw_events.jsonl`
- `decisions.csv`
- `sessions.json`
- `actors.json`

### `raw_events.jsonl`
Contains every collected event and the computed features.

### `decisions.csv`
Contains one row per decision/action.

### `sessions.json`
Contains full session state including:
- events
- navigation history
- decision cache
- risk profile
- actions taken
- temp block expiry

### `actors.json`
Contains actor reputation including:
- session ids
- recent scores
- suspicious session ids
- bot session ids
- endpoint counts
- canvas hash counts

This persistence is what lets the backend remember behavior across requests.

## 14. Dashboard Flow

`dashboard_service.py` reads persisted state and returns it to the dashboard endpoints.

It does not do scoring.
It only formats already-known state into a response shape.

The dashboard shows:
- current session score
- latest classification
- latest action
- recent events
- navigation history
- device fingerprint
- latest signals
- actor profile summary

So the dashboard is a view of backend state, not the decision engine itself.

## 15. What An Architecture Diagram Should Show

The diagram should probably include these blocks:

1. Client/browser
2. `/api/collect`
3. Ingestion and feature extraction
4. Signal scoring
5. Decision engine
6. Response engine
7. Session manager
8. Storage layer
9. Dashboard endpoints
10. Demo data access path

And the arrows should show:
- client -> collect endpoint
- collect -> normalize features
- normalize -> signal scoring
- scoring -> decision engine
- decision engine -> response engine
- decision engine -> session manager
- session manager -> storage
- storage -> dashboard
- dashboard -> browser UI

## 16. Practical Interpretation

If the browser behaves like a normal user:
- the event score stays modest
- session risk decays
- actor reputation stays low
- the system allows access or only lightly delays it

If the browser repeatedly hits protected pages, reloads fast, or shows fingerprint inconsistencies:
- event risk rises
- session risk compounds
- actor reputation starts contributing
- the response escalates from delay to limiting, challenge, temporary block, or block

## 17. Short Summary

The system is a layered bot-detection backend:
- ingest telemetry
- derive features
- score the current event
- combine with session history
- combine with actor reputation
- choose a mitigation action
- persist everything
- expose the state through dashboard endpoints

The important architectural idea is that the backend is not a single classifier.
It is a stateful risk pipeline with gradual escalation and recovery.
`