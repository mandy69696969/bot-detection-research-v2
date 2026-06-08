import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

from storage import load_actors, load_sessions, persist_actors, persist_sessions


SESSION_TTL_MS = 30 * 60 * 1000


@dataclass
class SessionEvent:
    event_id: str
    timestamp: int
    page: str
    features: Dict[str, int]
    interaction_delay_ms: int = 0
    request_gap_ms: int = 0
    raw_payload: dict = field(default_factory=dict)
    classification: Optional[str] = None
    score: Optional[int] = None
    action: Optional[str] = None


@dataclass
class Session:
    session_id: str
    created_at: int
    last_activity: int
    events: List[SessionEvent] = field(default_factory=list)
    navigation_history: List[str] = field(default_factory=list)
    cumulative_scores: Dict[str, float] = field(default_factory=dict)
    request_gaps: List[int] = field(default_factory=list)
    interaction_delays: List[int] = field(default_factory=list)
    last_decision: Optional[dict] = None
    decision_cache: Dict[str, dict] = field(default_factory=dict)
    distinct_pages: List[str] = field(default_factory=list)
    detection_signals_triggered: List[str] = field(default_factory=list)
    actions_taken: List[str] = field(default_factory=list)
    max_score: int = 0
    temp_block_until: int = 0
    risk_profile: Dict[str, float] = field(default_factory=dict)
    actor_key: str = ""

    def add_event(self, event: SessionEvent) -> None:
        self.events.append(event)
        self.last_activity = event.timestamp
        self.navigation_history.append(event.page)
        if event.page not in self.distinct_pages:
            self.distinct_pages.append(event.page)
        self.interaction_delays.append(event.interaction_delay_ms)
        self.request_gaps.append(event.request_gap_ms)
        self.interaction_delays = self.interaction_delays[-50:]
        self.request_gaps = self.request_gaps[-50:]
        self.events = self.events[-50:]
        self.navigation_history = self.navigation_history[-50:]

    def get_feature_history(self, feature_name: str) -> List[int]:
        return [event.features.get(feature_name, 0) for event in self.events]

    def is_expired(self, current_time: int, ttl_ms: int = SESSION_TTL_MS) -> bool:
        return (current_time - self.last_activity) > ttl_ms

    def bot_classification_count(self) -> int:
        return sum(1 for event in self.events if event.classification == "BOT")

    def suspicious_classification_count(self) -> int:
        return sum(
            1 for event in self.events if event.classification in {"SUSPICIOUS", "BOT"}
        )

    def recent_events(self, window: int = 10) -> List[SessionEvent]:
        return self.events[-window:]

    def recent_scored_events(self, window: int = 10) -> List[SessionEvent]:
        return [event for event in self.events if event.score is not None][-window:]

    def is_temporarily_blocked(self, current_time: int) -> bool:
        return current_time < self.temp_block_until

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "created_at": self.created_at,
            "last_activity": self.last_activity,
            "events": [asdict(event) for event in self.events],
            "navigation_history": self.navigation_history,
            "cumulative_scores": self.cumulative_scores,
            "request_gaps": self.request_gaps,
            "interaction_delays": self.interaction_delays,
            "last_decision": self.last_decision,
            "decision_cache": self.decision_cache,
            "distinct_pages": self.distinct_pages,
            "detection_signals_triggered": self.detection_signals_triggered,
            "actions_taken": self.actions_taken,
            "max_score": self.max_score,
            "temp_block_until": self.temp_block_until,
            "risk_profile": self.risk_profile,
            "actor_key": self.actor_key,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Session":
        if "events" in data:
            events = [SessionEvent(**event) for event in data.get("events", [])]
            created_at = int(data.get("created_at", data.get("last_activity", 0)))
            last_activity = int(data.get("last_activity", created_at))
            navigation_history = data.get("navigation_history", [])
            cumulative_scores = data.get("cumulative_scores", {})
            request_gaps = data.get("request_gaps", [])
            interaction_delays = data.get("interaction_delays", [])
            distinct_pages = data.get("distinct_pages", [])
            detection_signals_triggered = data.get("detection_signals_triggered", [])
            actions_taken = data.get("actions_taken", [])
            max_score = data.get("max_score", 0)
            temp_block_until = int(data.get("temp_block_until", 0))
            risk_profile = data.get("risk_profile", {})
            actor_key = data.get("actor_key", "")
            last_decision = data.get("last_decision")
            decision_cache = data.get("decision_cache", {})
        else:
            events = cls._migrate_legacy_events(data)
            created_at = int(data.get("created_at", data.get("updated_at", 0)))
            last_activity = int(
                data.get("last_activity", data.get("updated_at", created_at))
            )
            navigation_history = data.get("navigation_flow", [])
            cumulative_scores = {"total": data.get("cumulative_score", 0)}
            request_gaps = [event.request_gap_ms for event in events if event.request_gap_ms]
            interaction_delays = [
                event.interaction_delay_ms for event in events if event.interaction_delay_ms
            ]
            distinct_pages = list(dict.fromkeys(navigation_history))
            detection_signals_triggered = []
            actions_taken = []
            max_score = int(data.get("cumulative_score", 0))
            temp_block_until = 0
            risk_profile = {}
            actor_key = ""
            last_decision = cls._migrate_legacy_decision(data.get("last_decision"))
            decision_cache = {
                key: cls._migrate_legacy_decision(value)
                for key, value in data.get("decision_cache", {}).items()
            }

        return cls(
            session_id=data["session_id"],
            created_at=created_at,
            last_activity=last_activity,
            events=events,
            navigation_history=navigation_history,
            cumulative_scores=cumulative_scores,
            request_gaps=request_gaps,
            interaction_delays=interaction_delays,
            last_decision=last_decision,
            decision_cache=decision_cache,
            distinct_pages=distinct_pages,
            detection_signals_triggered=detection_signals_triggered,
            actions_taken=actions_taken,
            max_score=max_score,
            temp_block_until=temp_block_until,
            risk_profile=risk_profile,
            actor_key=actor_key,
        )

    @staticmethod
    def _migrate_legacy_events(data: dict) -> List[SessionEvent]:
        events = []
        for raw_event in data.get("event_history", []):
            events.append(
                SessionEvent(
                    event_id=raw_event.get("event_id", str(raw_event.get("timestamp", 0))),
                    timestamp=int(raw_event.get("timestamp", 0)),
                    page=raw_event.get("page", "/"),
                    features={
                        "cdp_getter": int(raw_event.get("cdp", 0)),
                        "webrtc_webgl_dual_disabled": int(raw_event.get("webrtc_webgl", 0)),
                        "permissions_all_denied": int(raw_event.get("permissions", 0)),
                        "nav_anomaly": 1
                        if raw_event.get("nav_referrer", "") == ""
                        and raw_event.get("nav_type") in {"direct", "navigate", "reload"}
                        else 0,
                        "timing_low_variance": 0,
                        "interaction_suspicious": 1
                        if raw_event.get("interaction_delay_ms", 0) < 50
                        or raw_event.get("interaction_delay_ms", 0) > 30000
                        else 0,
                        "request_gap_anomaly": 1
                        if raw_event.get("request_gap_ms", 0) > 3000
                        else 0,
                        "consistency_mismatch": 0,
                    },
                    interaction_delay_ms=int(raw_event.get("interaction_delay_ms", 0)),
                    request_gap_ms=int(raw_event.get("request_gap_ms", 0)),
                    raw_payload=raw_event,
                    classification=Session._legacy_classification(
                        data.get("last_decision", {}).get("label")
                    ),
                    score=data.get("last_decision", {}).get("score"),
                    action=data.get("last_decision", {}).get("action"),
                )
            )
        return events

    @staticmethod
    def _migrate_legacy_decision(decision: Optional[dict]) -> Optional[dict]:
        if not decision:
            return None
        classification = Session._legacy_classification(decision.get("label"))
        return {
            "event_id": decision.get("event_id"),
            "request_key": decision.get("request_key", decision.get("event_id")),
            "score": decision.get("score", 0),
            "classification": classification,
            "action": decision.get("action", "ALLOW"),
            "reasons": decision.get("reasons", []),
            "action_payload": decision.get("action_payload", {}),
            "timestamp": int(time.time() * 1000),
        }

    @staticmethod
    def _legacy_classification(label: Optional[str]) -> Optional[str]:
        if label == "ALLOW":
            return "HUMAN"
        if label == "SUSPICIOUS":
            return "SUSPICIOUS"
        if label == "BOT":
            return "BOT"
        return label


@dataclass
class ActorProfile:
    actor_key: str
    last_activity: int
    session_ids: List[str] = field(default_factory=list)
    recent_scores: List[int] = field(default_factory=list)
    recent_classifications: List[str] = field(default_factory=list)
    suspicious_session_ids: List[str] = field(default_factory=list)
    bot_session_ids: List[str] = field(default_factory=list)
    actions_taken: List[str] = field(default_factory=list)
    endpoint_counts: Dict[str, int] = field(default_factory=dict)
    canvas_hash_counts: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ActorProfile":
        return cls(
            actor_key=data["actor_key"],
            last_activity=int(data.get("last_activity", 0)),
            session_ids=data.get("session_ids", []),
            recent_scores=data.get("recent_scores", []),
            recent_classifications=data.get("recent_classifications", []),
            suspicious_session_ids=data.get("suspicious_session_ids", []),
            bot_session_ids=data.get("bot_session_ids", []),
            actions_taken=data.get("actions_taken", []),
            endpoint_counts=data.get("endpoint_counts", {}),
            canvas_hash_counts=data.get("canvas_hash_counts", {}),
        )


class SessionManager:
    def __init__(self, ttl_ms: int = SESSION_TTL_MS):
        self._sessions: Dict[str, Session] = {}
        self._actors: Dict[str, ActorProfile] = {}
        self._ttl_ms = ttl_ms
        self._lock = threading.Lock()

    def load(self) -> None:
        with self._lock:
            if self._sessions:
                return
            for session_id, payload in load_sessions().items():
                self._sessions[session_id] = Session.from_dict(payload)
            for actor_key, payload in load_actors().items():
                self._actors[actor_key] = ActorProfile.from_dict(payload)

    def get_or_create(self, session_id: str, timestamp: int, actor_key: str = "") -> Session:
        session = self._sessions.get(session_id)
        if session and not session.is_expired(timestamp, self._ttl_ms):
            if actor_key and not session.actor_key:
                session.actor_key = actor_key
            return session
        if session and session.is_expired(timestamp, self._ttl_ms):
            del self._sessions[session_id]
        session = Session(
            session_id=session_id,
            created_at=timestamp,
            last_activity=timestamp,
            actor_key=actor_key,
        )
        self._sessions[session_id] = session
        return session

    def get_or_create_actor(self, actor_key: str, timestamp: int) -> ActorProfile:
        actor = self._actors.get(actor_key)
        if actor:
            actor.last_activity = timestamp
            return actor
        actor = ActorProfile(actor_key=actor_key, last_activity=timestamp)
        self._actors[actor_key] = actor
        return actor

    def prepare_event(self, feature_vector: dict) -> tuple[Session, SessionEvent, bool]:
        self.load()
        with self._lock:
            self.cleanup_expired(feature_vector["timestamp"])
            actor_key = feature_vector.get("actor_key", "")
            session = self.get_or_create(
                feature_vector["session_id"],
                feature_vector["timestamp"],
                actor_key=actor_key,
            )
            if actor_key:
                actor = self.get_or_create_actor(actor_key, feature_vector["timestamp"])
                if session.session_id not in actor.session_ids:
                    actor.session_ids.append(session.session_id)
                    actor.session_ids = actor.session_ids[-25:]
            cached = session.decision_cache.get(feature_vector["request_key"])
            if cached:
                duplicate_event = SessionEvent(
                    event_id=feature_vector["event_id"],
                    timestamp=feature_vector["timestamp"],
                    page=feature_vector["page"],
                    features=feature_vector["features"],
                    interaction_delay_ms=feature_vector["metrics"]["interaction_delay_ms"],
                    request_gap_ms=feature_vector["metrics"]["request_gap_ms"],
                    raw_payload=feature_vector["raw_payload"],
                )
                return session, duplicate_event, True

            event = SessionEvent(
                event_id=feature_vector["event_id"],
                timestamp=feature_vector["timestamp"],
                page=feature_vector["page"],
                features=dict(feature_vector["features"]),
                interaction_delay_ms=feature_vector["metrics"]["interaction_delay_ms"],
                request_gap_ms=feature_vector["metrics"]["request_gap_ms"],
                raw_payload=feature_vector["raw_payload"],
            )
            session.add_event(event)
            self.persist()
            return session, event, False

    def record_decision(
        self,
        session_id: str,
        request_key: str,
        event_id: str,
        score: int,
        classification: str,
        action: str,
        reasons: List[str],
        component_scores: dict,
        action_payload: Optional[dict] = None,
        risk_profile: Optional[dict] = None,
        temp_block_until: int = 0,
    ) -> Session:
        with self._lock:
            session = self._sessions[session_id]
            event = self._get_event(session, event_id)
            event.classification = classification
            event.score = score
            event.action = action
            session.max_score = max(session.max_score, score)
            session.cumulative_scores = component_scores
            session.risk_profile = risk_profile or {}
            session.temp_block_until = max(session.temp_block_until, temp_block_until)
            session.last_decision = {
                "event_id": event_id,
                "request_key": request_key,
                "score": score,
                "classification": classification,
                "action": action,
                "reasons": reasons,
                "action_payload": action_payload or {},
                "risk_profile": session.risk_profile,
                "temp_block_until": session.temp_block_until,
                "timestamp": int(time.time() * 1000),
            }
            session.decision_cache[request_key] = session.last_decision
            session.actions_taken.append(action)
            session.actions_taken = session.actions_taken[-50:]
            for reason in reasons:
                if reason not in session.detection_signals_triggered:
                    session.detection_signals_triggered.append(reason)
            if session.actor_key:
                actor = self.get_or_create_actor(session.actor_key, int(time.time() * 1000))
                actor.recent_scores.append(score)
                actor.recent_scores = actor.recent_scores[-25:]
                actor.recent_classifications.append(classification)
                actor.recent_classifications = actor.recent_classifications[-25:]
                actor.actions_taken.append(action)
                actor.actions_taken = actor.actions_taken[-25:]
                actor.endpoint_counts[event.page] = actor.endpoint_counts.get(event.page, 0) + 1
                canvas_hash = event.raw_payload.get("fingerprint", {}).get("canvas_hash", "")
                if canvas_hash:
                    actor.canvas_hash_counts[canvas_hash] = actor.canvas_hash_counts.get(canvas_hash, 0) + 1
                if classification == "SUSPICIOUS":
                    if session.session_id not in actor.suspicious_session_ids:
                        actor.suspicious_session_ids.append(session.session_id)
                        actor.suspicious_session_ids = actor.suspicious_session_ids[-25:]
                elif classification == "BOT":
                    if session.session_id not in actor.bot_session_ids:
                        actor.bot_session_ids.append(session.session_id)
                        actor.bot_session_ids = actor.bot_session_ids[-25:]
            self.persist()
            return session

    def get(self, session_id: str) -> Optional[Session]:
        self.load()
        with self._lock:
            return self._sessions.get(session_id)

    def list_active(self) -> List[Session]:
        self.load()
        with self._lock:
            return list(self._sessions.values())

    def get_actor(self, actor_key: str) -> Optional[ActorProfile]:
        self.load()
        with self._lock:
            return self._actors.get(actor_key)

    def cleanup_expired(self, current_time: int) -> None:
        expired = [
            session_id
            for session_id, session in self._sessions.items()
            if session.is_expired(current_time, self._ttl_ms)
        ]
        for session_id in expired:
            del self._sessions[session_id]

    def persist(self) -> None:
        persist_sessions(
            {session_id: session.to_dict() for session_id, session in self._sessions.items()}
        )
        persist_actors({actor_key: actor.to_dict() for actor_key, actor in self._actors.items()})

    @staticmethod
    def _get_event(session: Session, event_id: str) -> SessionEvent:
        for event in reversed(session.events):
            if event.event_id == event_id:
                return event
        raise KeyError("event not found")


session_manager = SessionManager()
