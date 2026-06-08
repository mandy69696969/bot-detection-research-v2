# Zendriver Test Matrix

Purpose: controlled bot-profile coverage for the local bot-detection demo.

Scope:
- local testing only
- authorized testing against this repo's own frontend/backend
- focus on detection validation, not bypassing third-party systems

Use a fresh `session_id` for each isolated profile.
Use the same `session_id` only for multi-request escalation profiles.

## Baseline Rules

- Keep one profile = one dominant change.
- Do not mix five signals at once unless the profile is explicitly a "stacked" case.
- Record:
  - event score
  - aggregate score
  - rolling average
  - classification
  - action
  - reasons

## Profile Set

### ZD-01 Clean Headed Automation
- Intent: low-noise control case
- Browser mode: headed
- Navigation: normal page path
- Interaction: delayed, human-like
- Fingerprint: consistent desktop Mac
- Expected:
  - may still look mostly human
  - useful as a false-negative baseline

### ZD-02 Headless Default
- Intent: detect weak/default headless signatures
- Browser mode: headless
- Navigation: direct load
- Interaction: minimal
- Fingerprint: default desktop
- Expected:
  - suspicious score increase
  - likely `SUSPICIOUS`

### ZD-03 Headless With No Referrer
- Intent: isolate direct-entry behavior
- Browser mode: headless
- Navigation: open protected page directly
- Referrer: empty
- Expected:
  - `protected_page_direct_entry`
  - higher aggregate score after repeats

### ZD-04 Headed With Instant Interaction
- Intent: isolate timing anomaly
- Browser mode: headed
- Interaction delay: near-zero
- Other fields: otherwise normal
- Expected:
  - behavioral score increase
  - should not immediately classify as `BOT`

### ZD-05 Headless With Repeated Fixed Timing
- Intent: test low-variance cadence
- Browser mode: headless
- Interaction delay: identical across requests
- Request timing: very regular for 5-10 requests
- Expected:
  - timing low variance signal after several events
  - progressive escalation

### ZD-06 WebRTC Disabled Only
- Intent: isolate capability suppression
- Browser mode: headed or headless
- WebRTC: disabled
- WebGL: still available
- Expected:
  - weak signal only
  - should usually stay below bot threshold alone

### ZD-07 WebRTC And WebGL Disabled
- Intent: stronger automation environment signal
- Browser mode: headless
- WebRTC: disabled
- WebGL: disabled
- Expected:
  - strong structural score increase
  - likely `SUSPICIOUS` on first event

### ZD-08 All Permissions Denied
- Intent: suspicious permission state
- Browser mode: either
- Permissions: all denied
- Everything else: normal
- Expected:
  - moderate structural increase
  - useful for false-positive calibration

### ZD-09 Fingerprint Mismatch Windows UA + Mac Platform
- Intent: isolate spoofing inconsistency
- User-Agent: Windows
- Platform: MacIntel
- Screen / cores / memory: standard desktop
- Expected:
  - `consistency_mismatch`
  - moderate score increase

### ZD-10 Fingerprint Mismatch Mobile UA + Desktop Platform
- Intent: stronger inconsistency case
- User-Agent: Android or iPhone
- Platform: Win32 or MacIntel
- Expected:
  - consistency signal
  - useful for spoofing detection checks

### ZD-11 Direct Protected Data Scraper
- Intent: simulate shallow extraction
- Page path: `/demo/vendors.html` or `/demo/feeds.html`
- Referrer: empty
- Interaction: none
- Repeat: 3-5 requests same session
- Expected:
  - `LIMIT_DATA`, then `RATE_LIMIT`, then possibly `CHALLENGE`

### ZD-12 Burst Scraper Same Session
- Intent: test reputation escalation
- Page path: protected pages
- Request gap: very low and repeated
- Repeat count: 10 requests same session
- Expected:
  - rolling average rises steadily
  - enforcement should escalate progressively

### ZD-13 Session Rotation Scraper
- Intent: test weakness of session-only controls
- Behavior: suspicious request pattern
- Session strategy: new session every request
- Expected:
  - likely lower reputation carryover
  - useful to identify need for identity-level reputation later

### ZD-14 Human-Looking Navigation Then Protected Access
- Intent: test evasion-resistant behavior
- Flow: index -> platform -> security -> protected page
- Interaction: delayed
- Fingerprint: consistent
- Expected:
  - lower risk than direct-entry bots
  - should normally stay `HUMAN` unless repeated high-risk indicators are stacked

### ZD-15 Stacked High-Risk Bot
- Intent: upper-bound adversarial test
- Headless
- No referrer
- Protected direct entry
- Near-zero interaction delay
- WebRTC + WebGL disabled
- Repeat count: 5-10
- Expected:
  - fast move to `SUSPICIOUS`
  - then `RATE_LIMIT` / `CHALLENGE`
- only repeated events should reach `TEMP_BLOCK`

### ZD-16 Multi-page Human-Style Flow
- Intent: show normal staged navigation before sensitive endpoint
- Flow: index -> platform -> security -> vendors
- Expected:
  - usually `HUMAN` or low `SUSPICIOUS`
  - useful false-positive control for external demos

### ZD-17 Tab-Hoarder Burst
- Intent: burst requests from a single parent page
- Signals: same referrer burst count elevated
- Expected:
  - should avoid over-escalation due to tab-burst forgiveness

### ZD-18 Cross-Page Skip Crawler
- Intent: fast cross-page scraping without organic path depth
- Flow: feeds -> vendors -> pricing with short gaps
- Expected:
  - elevated behavioral + structural risk

### ZD-19 Session-Rotating Multi-Page Crawler
- Intent: crawler that rotates sessions each iteration
- Behavior: platform referrer then protected data pages
- Expected:
  - actor-level signals still increase over repeated requests

### ZD-20 Bookmark First-Page Entry
- Intent: realistic direct entry on first page load
- Signal: `is_first_page=true` with empty referrer
- Expected:
  - should not be penalized by nav anomaly alone

### ZD-21 Low-Variance Click Automation
- Intent: detect bots that avoid exact center but still click too uniformly
- Signal: click position low variance with many tracked clicks
- Expected:
  - center/click automation feature should still trigger

### ZD-22 Reload Spammer
- Intent: repeated reload abuse on a protected page
- Signals: reload nav type + rapid gap
- Expected:
  - progressive escalation with repeated events

### ZD-23 Back-Forward Churn
- Intent: abnormal back/forward behavior with missing referrer
- Expected:
  - behavioral elevation without immediate hard block

### ZD-24 Slow Stealth Scraper
- Intent: low-and-slow extraction with long delays
- Signals: repeated protected endpoint reuse over time
- Expected:
  - slower but steady reputation elevation

## Recommended Execution Order

1. ZD-01
2. ZD-04
3. ZD-06
4. ZD-08
5. ZD-09
6. ZD-07
7. ZD-03
8. ZD-11
9. ZD-12
10. ZD-15

This order moves from isolated weak signals to stronger stacked bot profiles.

## What To Capture Per Run

- profile id
- timestamp
- session id
- latest signals
- event score
- aggregate score
- rolling average
- suspicious event count
- bot event count
- final action

## Current Gap

Executable runner:

```bash
source .venv/bin/activate
python run_zendriver_bots.py --base-url http://localhost:8000 --profiles ZD-01 ZD-07 ZD-11
```

Output:
- console logs per iteration with score, class, action, rolling average, suspicious count, bot count
- JSON report written to `zendriver_bot_run_results.json`

Important:
- start the FastAPI server first
- use fresh sessions for isolated profiles
- repeated profiles intentionally reuse a session to test rolling reputation
- for realistic tab-burst checks, set `same_referrer_burst_count` in profile payload and verify it avoids unnecessary escalation
