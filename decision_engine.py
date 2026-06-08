from dataclasses import dataclass
from typing import List, Optional

from session_manager import ActorProfile, Session


@dataclass
class Decision:
    session_id: str
    score: int
    classification: str
    confidence: str
    reasons: List[str]
    timestamp: int
    action: str
    action_payload: Optional[dict] = None


class DecisionEngine:
    THRESHOLD_SUSPICIOUS = 60
    THRESHOLD_BOT = 80
    ROLLING_WINDOW = 10
    MIN_EVENTS_FOR_BOT = 5
    MIN_SESSIONS_FOR_ACTOR_FLAG = 3
    DIRECT_ENTRY_BOT_THRESHOLD = 4
    FORGIVENESS_SCORE_STEP = 5

    @classmethod
    def classify(cls, score: int) -> str:
        if score < cls.THRESHOLD_SUSPICIOUS:
            return "HUMAN"
        if score < cls.THRESHOLD_BOT:
            return "SUSPICIOUS"
        return "BOT"

    @classmethod
    def assess(
        cls,
        session: Session,
        actor_profile: Optional[ActorProfile],
        current_score: int,
    ) -> dict:
        latest_event = session.events[-1] if session.events else None
        latest_features = latest_event.features if latest_event else {}
        scored_events = session.recent_scored_events(cls.ROLLING_WINDOW - 1)
        prior_scores = [event.score for event in scored_events if event.score is not None]
        prior_classifications = [event.classification for event in scored_events if event.classification]

        hard_signal_count = cls._count_hard_signals(latest_features)
        strong_signal_count = cls._count_strong_signals(latest_features)
        soft_signal_count = cls._count_soft_signals(latest_features)
        direct_entry_penalty = cls._direct_entry_penalty(cls._count_consecutive_direct_entries(session))
        human_evidence = cls._compute_human_evidence(session)

        event_risk = cls._compute_event_risk(
            current_score=current_score,
            features=latest_features,
            hard_signal_count=hard_signal_count,
            strong_signal_count=strong_signal_count,
            soft_signal_count=soft_signal_count,
            human_evidence=human_evidence,
        )
        current_event_classification = cls.classify(event_risk)

        rolling_scores = prior_scores + [event_risk]
        rolling_average = round(sum(rolling_scores) / len(rolling_scores)) if rolling_scores else 0
        rolling_max = max(rolling_scores) if rolling_scores else event_risk

        suspicious_events = sum(
            1 for label in prior_classifications if label in {"SUSPICIOUS", "BOT"}
        )
        bot_events = sum(1 for label in prior_classifications if label == "BOT")
        if current_event_classification in {"SUSPICIOUS", "BOT"}:
            suspicious_events += 1
        if current_event_classification == "BOT":
            bot_events += 1

        recent_events = session.recent_events(cls.ROLLING_WINDOW)
        protected_page_entries = sum(
            1 for event in recent_events if event.features.get("protected_page_direct_entry", 0) == 1
        )
        repeated_high_risk = sum(1 for score in rolling_scores if score >= cls.THRESHOLD_BOT)
        actor_scores = actor_profile.recent_scores[-10:] if actor_profile else []
        actor_average = round(sum(actor_scores) / len(actor_scores)) if actor_scores else 0
        suspicious_sessions = len(actor_profile.suspicious_session_ids) if actor_profile else 0
        bot_sessions = len(actor_profile.bot_session_ids) if actor_profile else 0
        actor_session_count = len(actor_profile.session_ids) if actor_profile else 0
        canvas_hash_reuse = 0
        if actor_profile:
            canvas_hash_reuse = sum(
                1 for count in actor_profile.canvas_hash_counts.values() if count >= 2
            )
        repeated_endpoint_hits = 0
        if actor_profile and latest_event:
            repeated_endpoint_hits = actor_profile.endpoint_counts.get(latest_event.page, 0)
        consecutive_direct_entries = cls._count_consecutive_direct_entries(session)
        latest_human_tab_burst = latest_features.get("human_tab_burst", 0) == 1 if latest_event else 0
        forgiveness_credit = cls._compute_forgiveness_credit(session)
        clean_streak = cls._count_clean_streak(session)
        recovery_credit = forgiveness_credit + min(15, human_evidence * 4) + min(15, clean_streak * 5)

        session_risk = cls._compute_session_risk(
            event_risk=event_risk,
            rolling_scores=rolling_scores,
            suspicious_events=suspicious_events,
            protected_page_entries=protected_page_entries,
            repeated_endpoint_hits=repeated_endpoint_hits,
            direct_entry_penalty=direct_entry_penalty,
            recovery_credit=recovery_credit,
        )
        actor_reputation = cls._compute_actor_reputation(
            actor_average=actor_average,
            suspicious_sessions=suspicious_sessions,
            bot_sessions=bot_sessions,
            repeated_endpoint_hits=repeated_endpoint_hits,
            canvas_hash_reuse=canvas_hash_reuse,
        )

        aggregate_score = max(
            0,
            min(
                100,
                round(
                    (event_risk * 0.55)
                    + (session_risk * 0.30)
                    + (actor_reputation * 0.15)
                ),
            ),
        )

        classification = cls.classify(aggregate_score)
        hard_bot_evidence = latest_features.get("cdp_getter", 0) == 1
        repeated_strong_evidence = (
            strong_signal_count >= 2
            and (
                session_risk >= 70
                or suspicious_events >= 2
                or protected_page_entries >= 2
                or bot_sessions >= 1
            )
        )

        if hard_bot_evidence or consecutive_direct_entries >= cls.DIRECT_ENTRY_BOT_THRESHOLD:
            classification = "BOT"
        elif classification == "BOT" and not repeated_strong_evidence:
            classification = "SUSPICIOUS"
            aggregate_score = min(aggregate_score, cls.THRESHOLD_BOT - 1)

        if classification == "HUMAN" and (
            event_risk >= cls.THRESHOLD_SUSPICIOUS
            or session_risk >= cls.THRESHOLD_SUSPICIOUS
            or actor_reputation >= 20
            or strong_signal_count >= 1
            or suspicious_events >= 2
        ):
            classification = "SUSPICIOUS"

        if classification == "BOT":
            aggregate_score = max(aggregate_score, cls.THRESHOLD_BOT)
        elif classification == "SUSPICIOUS":
            aggregate_score = max(aggregate_score, cls.THRESHOLD_SUSPICIOUS)

        effective_rolling_average = max(0, rolling_average - recovery_credit)
        effective_current_score = max(0, event_risk - recovery_credit)

        return {
            "classification": classification,
            "aggregate_score": aggregate_score,
            "event_score": current_score,
            "event_risk": event_risk,
            "session_risk": session_risk,
            "actor_reputation": actor_reputation,
            "rolling_average": rolling_average,
            "rolling_max": rolling_max,
            "window_size": len(rolling_scores),
            "suspicious_events": suspicious_events,
            "bot_events": bot_events,
            "protected_page_entries": protected_page_entries,
            "repeated_high_risk": repeated_high_risk,
            "current_event_classification": current_event_classification,
            "actor_average": actor_average,
            "actor_session_count": actor_session_count,
            "suspicious_sessions": suspicious_sessions,
            "bot_sessions": bot_sessions,
            "repeated_endpoint_hits": repeated_endpoint_hits,
            "canvas_hash_reuse": canvas_hash_reuse,
            "consecutive_direct_entries": consecutive_direct_entries,
            "human_tab_burst": latest_human_tab_burst,
            "forgiveness_credit": forgiveness_credit,
            "recovery_credit": recovery_credit,
            "human_evidence": human_evidence,
            "clean_streak": clean_streak,
            "effective_rolling_average": effective_rolling_average,
            "effective_current_score": effective_current_score,
            "direct_entry_penalty": direct_entry_penalty,
            "hard_signal_count": hard_signal_count,
            "strong_signal_count": strong_signal_count,
            "soft_signal_count": soft_signal_count,
        }

    @classmethod
    def get_confidence(cls, score: int) -> str:
        if score >= 90:
            return "HIGH"
        if score >= cls.THRESHOLD_BOT:
            return "MEDIUM"
        if score >= cls.THRESHOLD_SUSPICIOUS:
            return "LOW"
        return "NONE"

    @classmethod
    def _compute_event_risk(
        cls,
        current_score: int,
        features: dict,
        hard_signal_count: int,
        strong_signal_count: int,
        soft_signal_count: int,
        human_evidence: int,
    ) -> int:
        hard_score = 0
        if features.get("cdp_getter", 0) == 1:
            hard_score += 45
        if features.get("consistency_mismatch", 0) == 1 and features.get("display_mismatch", 0) == 1:
            hard_score += 18

        strong_score = 0
        if features.get("webrtc_webgl_dual_disabled", 0) == 1:
            strong_score += 24
        if features.get("protected_page_direct_entry", 0) == 1:
            strong_score += 24
        if features.get("headless_screen", 0) == 1:
            strong_score += 18
        if features.get("permissions_all_denied", 0) == 1:
            strong_score += 12
        if features.get("center_click_automation", 0) == 1:
            strong_score += 15

        soft_score = 0
        if features.get("display_mismatch", 0) == 1:
            soft_score += 8
        if features.get("webrtc_disabled_only", 0) == 1:
            soft_score += 6
        if features.get("nav_anomaly", 0) == 1:
            soft_score += 6
        if features.get("request_gap_anomaly", 0) == 1:
            soft_score += 6
        if features.get("interaction_suspicious", 0) == 2:
            soft_score += 12
        elif features.get("interaction_suspicious", 0) == 1:
            soft_score += 7
        if features.get("timing_low_variance", 0) == 1:
            soft_score += 5

        baseline = min(20, round(current_score * 0.20))
        risk = (
            baseline
            + min(45, hard_score)
            + min(30, strong_score)
            + min(20, soft_score)
            - min(20, human_evidence * 5)
        )

        if hard_signal_count >= 1:
            risk = max(risk, 82)
        elif strong_signal_count >= 2:
            risk = max(risk, 62)
        elif soft_signal_count >= 2:
            risk = max(risk, 40)

        return max(0, min(100, round(risk)))

    @classmethod
    def _compute_session_risk(
        cls,
        event_risk: int,
        rolling_scores: List[int],
        suspicious_events: int,
        protected_page_entries: int,
        repeated_endpoint_hits: int,
        direct_entry_penalty: int,
        recovery_credit: int,
    ) -> int:
        latest_three = rolling_scores[-3:] if rolling_scores else [event_risk]
        last_three_average = round(sum(latest_three) / len(latest_three)) if latest_three else event_risk
        last_ten_average = round(sum(rolling_scores) / len(rolling_scores)) if rolling_scores else event_risk
        repetition_penalty = min(
            30,
            max(0, suspicious_events - 1) * 4
            + protected_page_entries * 3
            + min(8, max(0, repeated_endpoint_hits - 1))
            + min(10, direct_entry_penalty // 8),
        )

        risk = round(
            (event_risk * 0.40)
            + (last_three_average * 0.25)
            + (last_ten_average * 0.20)
            + (repetition_penalty * 0.15)
            - recovery_credit
        )
        return max(0, min(100, risk))

    @classmethod
    def _compute_actor_reputation(
        cls,
        actor_average: int,
        suspicious_sessions: int,
        bot_sessions: int,
        repeated_endpoint_hits: int,
        canvas_hash_reuse: int,
    ) -> int:
        risk = round(
            (actor_average * 0.20)
            + (suspicious_sessions * 4)
            + (bot_sessions * 6)
            + min(5, max(0, repeated_endpoint_hits - 1))
            + (canvas_hash_reuse * 6)
        )
        return max(0, min(35, risk))

    @classmethod
    def _count_consecutive_direct_entries(cls, session: Session) -> int:
        streak = 0
        for event in reversed(session.events):
            if event.features.get("protected_page_direct_entry", 0) == 1:
                streak += 1
            else:
                break
        return streak

    @classmethod
    def _compute_forgiveness_credit(cls, session: Session) -> int:
        credit_steps = 0
        for event in session.recent_events(cls.ROLLING_WINDOW):
            gap = event.request_gap_ms or 0
            suspicious_interaction = event.features.get("interaction_suspicious", 0)
            nav_anomaly = event.features.get("nav_anomaly", 0)
            if 5000 <= gap <= 120000 and suspicious_interaction == 0 and nav_anomaly == 0:
                credit_steps += 1
        return credit_steps * cls.FORGIVENESS_SCORE_STEP

    @classmethod
    def _compute_human_evidence(cls, session: Session) -> int:
        evidence = 0
        recent_events = session.recent_events(cls.ROLLING_WINDOW)
        if len(session.distinct_pages if hasattr(session, "distinct_pages") else []) >= 3:
            evidence += 1
        for event in recent_events[-3:]:
            gap = event.request_gap_ms or 0
            suspicious_interaction = event.features.get("interaction_suspicious", 0)
            nav_anomaly = event.features.get("nav_anomaly", 0)
            if 500 <= gap <= 120000 and suspicious_interaction == 0 and nav_anomaly == 0:
                evidence += 1
            if event.features.get("human_tab_burst", 0) == 1:
                evidence += 1
        return evidence

    @classmethod
    def _count_clean_streak(cls, session: Session) -> int:
        streak = 0
        for event in reversed(session.recent_events(cls.ROLLING_WINDOW)):
            suspicious = (
                event.features.get("cdp_getter", 0) == 1
                or event.features.get("protected_page_direct_entry", 0) == 1
                or event.features.get("interaction_suspicious", 0) > 0
                or event.features.get("nav_anomaly", 0) == 1
            )
            if suspicious:
                break
            streak += 1
        return streak

    @classmethod
    def _count_hard_signals(cls, features: dict) -> int:
        return sum(
            1
            for value in (
                features.get("cdp_getter", 0) == 1,
                features.get("consistency_mismatch", 0) == 1
                and features.get("display_mismatch", 0) == 1,
            )
            if value
        )

    @classmethod
    def _count_strong_signals(cls, features: dict) -> int:
        return sum(
            1
            for value in (
                features.get("webrtc_webgl_dual_disabled", 0) == 1,
                features.get("protected_page_direct_entry", 0) == 1,
                features.get("headless_screen", 0) == 1,
                features.get("permissions_all_denied", 0) == 1,
                features.get("center_click_automation", 0) == 1,
            )
            if value
        )

    @classmethod
    def _count_soft_signals(cls, features: dict) -> int:
        return sum(
            1
            for value in (
                features.get("display_mismatch", 0) == 1,
                features.get("webrtc_disabled_only", 0) == 1,
                features.get("nav_anomaly", 0) == 1,
                features.get("request_gap_anomaly", 0) == 1,
                features.get("interaction_suspicious", 0) > 0,
                features.get("timing_low_variance", 0) == 1,
            )
            if value
        )

    @classmethod
    def _direct_entry_penalty(cls, consecutive_direct_entries: int) -> int:
        if consecutive_direct_entries >= 4:
            return 80
        if consecutive_direct_entries == 3:
            return 30
        if consecutive_direct_entries == 2:
            return 10
        return 0


classify = DecisionEngine.classify
