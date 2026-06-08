import asyncio
import tempfile
import unittest

from decision_engine import DecisionEngine
from ingestion import IngestionService
from nav_graph import analyze_navigation
from response_engine import ResponseEngine
from scoring_engine import ScoringEngine
from signals import BehavioralEvaluator, StructuralEvaluator
from storage import StorageService


class StubEvent:
    def __init__(
        self,
        timestamp,
        features,
        page="/demo/vendors.html",
        interaction_delay_ms=0,
        request_gap_ms=0,
        score=None,
        classification=None,
    ):
        self.timestamp = timestamp
        self.features = features
        self.page = page
        self.interaction_delay_ms = interaction_delay_ms
        self.request_gap_ms = request_gap_ms
        self.score = score
        self.classification = classification


class StubSession:
    def __init__(
        self,
        events,
        interaction_delays=None,
        request_gaps=None,
        navigation_history=None,
        temp_block_until=0,
    ):
        self.events = events
        self.interaction_delays = interaction_delays or []
        self.request_gaps = request_gaps or []
        self.navigation_history = navigation_history or []
        self.temp_block_until = temp_block_until

    def recent_scored_events(self, window=10):
        return [event for event in self.events if event.score is not None][-window:]

    def recent_events(self, window=10):
        return self.events[-window:]

    def is_temporarily_blocked(self, current_time):
        return current_time < self.temp_block_until

    def bot_classification_count(self):
        return sum(1 for event in self.events if event.classification == "BOT")


class StubActor:
    def __init__(
        self,
        session_ids=None,
        recent_scores=None,
        suspicious_session_ids=None,
        bot_session_ids=None,
        endpoint_counts=None,
        canvas_hash_counts=None,
    ):
        self.session_ids = session_ids or []
        self.recent_scores = recent_scores or []
        self.suspicious_session_ids = suspicious_session_ids or []
        self.bot_session_ids = bot_session_ids or []
        self.endpoint_counts = endpoint_counts or {}
        self.canvas_hash_counts = canvas_hash_counts or {}


class BackendTests(unittest.TestCase):
    def test_nav_anomaly_ignores_first_page_direct_navigate(self):
        value = IngestionService._detect_nav_anomaly(
            {
                "nav_type": "navigate",
                "nav_referrer": "",
                "is_first_page": True,
            }
        )
        self.assertEqual(value, 0)

    def test_nav_anomaly_flags_non_first_page_direct_navigate(self):
        value = IngestionService._detect_nav_anomaly(
            {
                "nav_type": "navigate",
                "nav_referrer": "",
                "is_first_page": False,
            }
        )
        self.assertEqual(value, 1)

    def test_navigation_penalty_is_softened(self):
        stats = analyze_navigation(
            ["/demo/index.html", "/demo/platform.html", "/demo/platform.html", "/demo/security.html"]
        )
        self.assertLess(stats["weighted_penalty"], 1.5)

    def test_structural_scoring(self):
        score, reasons = StructuralEvaluator.evaluate(
            {
                "cdp_getter": 1,
                "webrtc_webgl_dual_disabled": 1,
                "permissions_all_denied": 1,
                "protected_page_direct_entry": 1,
            }
        )
        self.assertEqual(score, 135)
        self.assertEqual(len(reasons), 4)

    def test_structural_scoring_headless_and_webrtc_only(self):
        score, reasons = StructuralEvaluator.evaluate(
            {
                "headless_screen": 1,
                "webrtc_disabled_only": 1,
            }
        )
        self.assertEqual(score, 42)
        self.assertEqual(len(reasons), 2)

    def test_structural_scoring_display_mismatch(self):
        score, reasons = StructuralEvaluator.evaluate(
            {
                "display_mismatch": 1,
            }
        )
        self.assertEqual(score, 18)
        self.assertEqual(len(reasons), 1)

    def test_behavioral_scoring(self):
        session = StubSession(
            events=[
                StubEvent(1000, {"nav_anomaly": 1}),
                StubEvent(2000, {"nav_anomaly": 1}),
                StubEvent(3000, {"nav_anomaly": 0}),
                StubEvent(4000, {"nav_anomaly": 0}),
                StubEvent(
                    5000,
                    {
                        "nav_anomaly": 0,
                        "timing_low_variance": 1,
                        "protected_page_direct_entry": 1,
                    },
                ),
            ],
            interaction_delays=[40],
            request_gaps=[3500],
            navigation_history=["/", "/products", "/product/a", "/cart", "/checkout"],
        )
        score, reasons = BehavioralEvaluator.evaluate(session)
        self.assertEqual(score, 8)
        self.assertEqual(len(reasons), 1)

    def test_behavioral_scoring_zero_delay(self):
        session = StubSession(
            events=[
                StubEvent(1000, {"nav_anomaly": 0, "interaction_suspicious": 0}),
                StubEvent(2000, {"nav_anomaly": 0, "interaction_suspicious": 2}),
            ],
            interaction_delays=[0],
            navigation_history=["/demo/index.html", "/demo/platform.html"],
        )
        score, reasons = BehavioralEvaluator.evaluate(session)
        self.assertGreaterEqual(score, 25)
        self.assertIn("Zero interaction delay detected", reasons)

    def test_score_normalization(self):
        self.assertEqual(ScoringEngine.compute({"total": 210}), 99)
        self.assertEqual(ScoringEngine.compute({"total": 105}), 97)

    def test_decision_thresholds(self):
        self.assertEqual(DecisionEngine.classify(20), "HUMAN")
        self.assertEqual(DecisionEngine.classify(50), "HUMAN")
        self.assertEqual(DecisionEngine.classify(55), "HUMAN")
        self.assertEqual(DecisionEngine.classify(79), "SUSPICIOUS")
        self.assertEqual(DecisionEngine.classify(80), "BOT")
        self.assertEqual(DecisionEngine.classify(59), "HUMAN")
        self.assertEqual(DecisionEngine.classify(60), "SUSPICIOUS")

    def test_reputation_does_not_flag_bot_on_single_high_risk_event(self):
        session = StubSession(
            events=[
                StubEvent(
                    1000,
                    {"protected_page_direct_entry": 1},
                )
            ]
        )
        assessment = DecisionEngine.assess(session, None, 82)
        self.assertEqual(assessment["classification"], "SUSPICIOUS")
        self.assertGreaterEqual(assessment["aggregate_score"], 50)

    def test_reputation_flags_suspicious_after_repeated_sessions(self):
        session = StubSession(
            events=[
                StubEvent(1000, {"protected_page_direct_entry": 1}, score=72, classification="SUSPICIOUS"),
                StubEvent(2000, {"protected_page_direct_entry": 1}, score=75, classification="SUSPICIOUS"),
                StubEvent(3000, {"protected_page_direct_entry": 1}, score=78, classification="SUSPICIOUS"),
                StubEvent(4000, {"protected_page_direct_entry": 0}, score=68, classification="SUSPICIOUS"),
                StubEvent(5000, {"protected_page_direct_entry": 1}, score=None, classification=None),
            ]
        )
        actor = StubActor(
            session_ids=["s1", "s2", "s3"],
            recent_scores=[61, 58, 64],
            suspicious_session_ids=["s1", "s2", "s3"],
            endpoint_counts={"/demo/vendors.html": 4},
        )
        assessment = DecisionEngine.assess(session, actor, 74)
        self.assertEqual(assessment["classification"], "SUSPICIOUS")
        self.assertGreaterEqual(assessment["suspicious_sessions"], 3)

    def test_response_engine_prefers_stale_or_limited_data_over_blocking(self):
        session = StubSession(events=[])
        action_info = ResponseEngine.determine_action(
            "BOT",
            session,
            StubActor(session_ids=["s1", "s2", "s3", "s4"], recent_scores=[82, 79, 85]),
            {
                "bot_events": 1,
                "suspicious_events": 4,
                "protected_page_entries": 2,
                "rolling_average": 62,
                "suspicious_sessions": 4,
                "actor_average": 82,
            },
        )
        self.assertEqual(action_info["action"], "STALE_DATA")

    def test_response_engine_temp_blocks_after_repeated_bot_events(self):
        session = StubSession(
            events=[
                StubEvent(1000, {"protected_page_direct_entry": 1}, score=82, classification="BOT"),
                StubEvent(2000, {"protected_page_direct_entry": 1}, score=86, classification="BOT"),
            ]
        )
        action_info = ResponseEngine.determine_action(
            "BOT",
            session,
            StubActor(),
            {
                "bot_events": 3,
                "suspicious_events": 3,
                "protected_page_entries": 3,
                "rolling_average": 84,
                "repeated_high_risk": 3,
                "bot_sessions": 1,
                "actor_average": 70,
                "hard_signal_count": 1,
            },
        )
        self.assertEqual(action_info["action"], "TEMP_BLOCK")
        self.assertGreater(action_info["temp_block_until"], 0)

    def test_response_engine_blocks_sustained_high_confidence_actor(self):
        session = StubSession(
            events=[
                StubEvent(1000, {"protected_page_direct_entry": 1}, score=90, classification="BOT"),
                StubEvent(2000, {"protected_page_direct_entry": 1}, score=94, classification="BOT"),
                StubEvent(3000, {"protected_page_direct_entry": 1}, score=96, classification="BOT"),
            ]
        )
        action_info = ResponseEngine.determine_action(
            "BOT",
            session,
            StubActor(
                session_ids=["s1", "s2", "s3", "s4"],
                bot_session_ids=["s1", "s2", "s3"],
                recent_scores=[91, 93, 95],
            ),
            {
                "bot_events": 4,
                "suspicious_events": 4,
                "protected_page_entries": 3,
                "rolling_average": 91,
                "repeated_high_risk": 4,
                "bot_sessions": 3,
                "actor_average": 93,
                "hard_signal_count": 1,
            },
        )
        self.assertEqual(action_info["action"], "BLOCK")

    def test_cdp_short_circuits_to_bot(self):
        session = StubSession(
            events=[
                StubEvent(1000, {"cdp_getter": 1}, score=50, classification=None),
            ]
        )
        actor = StubActor()
        assessment = DecisionEngine.assess(session, actor, 50)
        self.assertEqual(assessment["classification"], "BOT")

    def test_structural_center_click_signal(self):
        score, reasons = StructuralEvaluator.evaluate({"center_click_automation": 1})
        self.assertEqual(score, 22)
        self.assertIn("Click stream shows repeated highly uniform targeting", reasons)

    def test_interaction_suspicion_treats_sub_10ms_as_critical(self):
        self.assertEqual(IngestionService._detect_interaction_suspicion({"interaction_delay_ms": 0}), 2)
        self.assertEqual(IngestionService._detect_interaction_suspicion({"interaction_delay_ms": 10}), 2)
        self.assertEqual(IngestionService._detect_interaction_suspicion({"interaction_delay_ms": 11}), 1)

    def test_request_gap_anomaly_uses_tighter_threshold_and_variance(self):
        self.assertEqual(
            IngestionService._detect_request_gap({"request_gap_ms": 19, "timing_low_variance": 0}),
            1,
        )
        self.assertEqual(
            IngestionService._detect_request_gap({"request_gap_ms": 40, "timing_low_variance": 1}),
            1,
        )
        self.assertEqual(
            IngestionService._detect_request_gap({"request_gap_ms": 40, "timing_low_variance": 0}),
            0,
        )

    def test_center_click_automation_allows_low_variance_pattern(self):
        self.assertEqual(
            IngestionService._detect_center_click_automation(
                {"tracked_clicks": 5, "center_click_streak": 2, "click_position_low_variance": 1}
            ),
            1,
        )

    def test_consistency_mismatch_detects_mobile_desktop_screen_and_gpu_os(self):
        self.assertEqual(
            IngestionService._detect_consistency_mismatch(
                {
                    "user_agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/131 Mobile Safari/537.36",
                    "platform": "Linux armv8l",
                    "screen": "1920x1080",
                    "webgl_renderer": "ANGLE (Apple, Metal Renderer, Metal 3)",
                    "canvas_hash": "abc",
                }
            ),
            1,
        )

    def test_decision_engine_applies_forgiveness_decay(self):
        session = StubSession(
            events=[
                StubEvent(
                    1000,
                    {"nav_anomaly": 0, "interaction_suspicious": 0},
                    request_gap_ms=7000,
                    score=10,
                    classification="HUMAN",
                ),
                StubEvent(
                    8000,
                    {"nav_anomaly": 0, "interaction_suspicious": 0},
                    request_gap_ms=8000,
                    score=None,
                    classification=None,
                ),
            ],
            request_gaps=[7000, 8000],
        )
        assessment = DecisionEngine.assess(session, None, 34)
        self.assertEqual(assessment["classification"], "HUMAN")
        self.assertGreaterEqual(assessment["forgiveness_credit"], 10)
        self.assertLess(assessment["effective_current_score"], 30)

    def test_direct_entry_streak_escalates_to_bot(self):
        session = StubSession(
            events=[
                StubEvent(1000, {"protected_page_direct_entry": 1}, score=20, classification="HUMAN"),
                StubEvent(
                    2000, {"protected_page_direct_entry": 1}, score=25, classification="SUSPICIOUS"
                ),
                StubEvent(
                    3000, {"protected_page_direct_entry": 1}, score=26, classification="SUSPICIOUS"
                ),
                StubEvent(
                    4000, {"protected_page_direct_entry": 1}, score=None, classification=None
                ),
            ]
        )
        assessment = DecisionEngine.assess(session, None, 28)
        self.assertEqual(assessment["classification"], "BOT")
        self.assertEqual(assessment["consecutive_direct_entries"], 4)
        self.assertEqual(assessment["direct_entry_penalty"], 80)

    def test_response_engine_uses_silent_pow_for_suspicious(self):
        session = StubSession(events=[])
        action_info = ResponseEngine.determine_action(
            "SUSPICIOUS",
            session,
            StubActor(),
            {
                "suspicious_sessions": 3,
                "suspicious_events": 3,
                "protected_page_entries": 2,
                "human_tab_burst": 0,
                "session_risk": 78,
                "strong_signal_count": 2,
            },
        )
        self.assertEqual(action_info["action"], "LIMIT_DATA")
        payload = asyncio.run(ResponseEngine.execute(action_info["action"], {"session_id": "session-abc"}))
        self.assertEqual(payload["status"], "limited")

    def test_high_single_event_without_hard_or_repeated_strong_evidence_stays_suspicious(self):
        session = StubSession(
            events=[
                StubEvent(1000, {"protected_page_direct_entry": 1}),
            ]
        )
        assessment = DecisionEngine.assess(session, None, 95)
        self.assertEqual(assessment["classification"], "SUSPICIOUS")
        self.assertLess(assessment["event_risk"], 80)

    def test_hard_signal_can_still_force_bot(self):
        session = StubSession(
            events=[
                StubEvent(
                    1000,
                    {
                        "cdp_getter": 1,
                        "display_mismatch": 1,
                        "consistency_mismatch": 1,
                    },
                    score=None,
                    classification=None,
                ),
            ]
        )
        assessment = DecisionEngine.assess(session, None, 42)
        self.assertEqual(assessment["classification"], "BOT")
        self.assertGreaterEqual(assessment["event_risk"], 80)

    def test_storage_reads_recent_logs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            storage = StorageService(data_dir=temp_dir)
            storage.log_event({"session_id": "s1", "timestamp": 1})
            storage.log_event({"session_id": "s2", "timestamp": 2})
            storage.log_decision(
                {
                    "timestamp": 1,
                    "session_id": "s1",
                    "score": 60,
                    "classification": "SUSPICIOUS",
                    "action": "DELAY",
                    "reasons": ["one", "two"],
                }
            )
            storage.log_decision(
                {
                    "timestamp": 2,
                    "session_id": "s2",
                    "score": 90,
                    "classification": "BOT",
                    "action": "BLOCK",
                    "reasons": ["three"],
                }
            )

            self.assertEqual(len(storage.read_recent_events(limit=1)), 1)
            self.assertEqual(len(storage.read_recent_decisions(limit=1)), 1)
            self.assertEqual(storage.read_recent_decisions(limit=1)[0]["session_id"], "s2")


if __name__ == "__main__":
    unittest.main()
