from typing import Dict, Tuple

from nav_graph import analyze_navigation
from session_manager import Session


def safe_evaluate(evaluator_func, default_return=(0, []), **kwargs):
    try:
        return evaluator_func(**kwargs)
    except Exception:
        return default_return


class StructuralEvaluator:
    @staticmethod
    def evaluate(features: Dict[str, int], session: Session = None) -> Tuple[int, list]:
        score = 0
        reasons = []

        if features.get("cdp_getter", 0) == 1:
            score += 50
            reasons.append("CDP Runtime.enable side-effect detected")

        if features.get("webrtc_webgl_dual_disabled", 0) == 1:
            score += 30
            reasons.append("WebRTC and WebGL both disabled")

        if features.get("headless_screen", 0) == 1:
            score += 30
            reasons.append("Default headless screen resolution detected")

        if features.get("display_mismatch", 0) == 1:
            score += 18
            reasons.append("Display dimensions are inconsistent with the inferred device family")

        if features.get("webrtc_disabled_only", 0) == 1:
            score += 12
            reasons.append("WebRTC disabled while WebGL remains available")

        if features.get("permissions_all_denied", 0) == 1:
            score += 20
            reasons.append("All navigator.permissions states denied")

        if features.get("protected_page_direct_entry", 0) == 1:
            score += 35
            reasons.append("Protected data page opened directly without prior navigation")

        if features.get("center_click_automation", 0) == 1:
            score += 22
            reasons.append("Click stream shows repeated highly uniform targeting")

        return score, reasons


class BehavioralEvaluator:
    @staticmethod
    def evaluate(session: Session) -> Tuple[int, list]:
        if len(session.events) < 2:
            return 0, []

        score = 0
        reasons = []

        nav_anomalies = sum(1 for event in session.events if event.features.get("nav_anomaly", 0) == 1)
        if nav_anomalies >= 4:
            score += 5
            reasons.append("Navigation anomalies detected")

        recent_events = session.recent_events(10)
        latest_human_tab_burst = (
            session.events[-1].features.get("human_tab_burst", 0) == 1 if session.events else False
        )
        request_gap_anomalies = sum(
            1 for event in recent_events if event.features.get("request_gap_anomaly", 0) == 1
        )
        if request_gap_anomalies >= 2 and not latest_human_tab_burst:
            score += 12
            reasons.append("Burst-level network cadence detected")

        nav_stats = analyze_navigation(session.navigation_history)
        if nav_stats["bot_confidence"] >= 0.75 and nav_stats["transitions"] >= 4:
            score += 8
            reasons.append("Navigation graph looks skip-heavy or repetitive")
        elif nav_stats["weighted_penalty"] >= 3.5 and nav_stats["transitions"] >= 4:
            score += 5
            reasons.append("Navigation graph shows repeated or skipped transitions")

        if session.events and session.events[-1].features.get("interaction_suspicious", 0) == 2:
            score += 25
            reasons.append("Zero interaction delay detected")
        elif session.events and session.events[-1].features.get("interaction_suspicious", 0) == 1:
            score += 10
            reasons.append("Suspicious interaction timing")

        if session.events and session.events[-1].features.get("timing_low_variance", 0) == 1:
            score += 8
            reasons.append("Abnormally consistent request timing")

        # Keep protected-page direct entry as a structural signal only so the
        # same binary feature is not counted twice.

        return score, reasons


class ConsistencyEvaluator:
    @staticmethod
    def evaluate(features: Dict[str, int]) -> Tuple[int, list]:
        score = 0
        reasons = []

        if features.get("consistency_mismatch", 0) == 1:
            score += 10
            reasons.append("Browser fingerprint inconsistency")

        return score, reasons


class SignalEvaluationOrchestrator:
    def __init__(self):
        self.structural = StructuralEvaluator()
        self.behavioral = BehavioralEvaluator()
        self.consistency = ConsistencyEvaluator()

    def evaluate_all(self, session: Session, current_features: Dict[str, int]) -> dict:
        struct_score, struct_reasons = safe_evaluate(
            self.structural.evaluate, features=current_features, session=session
        )
        behavioral_score, behavioral_reasons = safe_evaluate(
            self.behavioral.evaluate, session=session
        )
        consistency_score, consistency_reasons = safe_evaluate(
            self.consistency.evaluate, features=current_features
        )

        total = struct_score + behavioral_score + consistency_score
        return {
            "structural": {"score": struct_score, "reasons": struct_reasons},
            "behavioral": {"score": behavioral_score, "reasons": behavioral_reasons},
            "consistency": {"score": consistency_score, "reasons": consistency_reasons},
            "total": total,
            "all_reasons": struct_reasons + behavioral_reasons + consistency_reasons,
        }


signal_evaluator = SignalEvaluationOrchestrator()
