import csv
import json
import os
import tempfile
from threading import Lock
from typing import Optional


class StorageService:
    def __init__(self, data_dir: Optional[str] = None):
        if data_dir is None:
            default_dir = os.path.join(tempfile.gettempdir(), "bot-detection-research-v2-data")
            data_dir = os.environ.get("BOT_DETECTION_DATA_DIR", default_dir)
        self.data_dir = data_dir
        self.raw_log_path = os.path.join(data_dir, "raw_events.jsonl")
        self.sessions_path = os.path.join(data_dir, "sessions.json")
        self.actors_path = os.path.join(data_dir, "actors.json")
        self.decisions_path = os.path.join(data_dir, "decisions.csv")
        self._lock = Lock()

        os.makedirs(data_dir, exist_ok=True)
        self._init_csv()

    def _init_csv(self) -> None:
        if os.path.exists(self.decisions_path):
            return
        with open(self.decisions_path, "w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["timestamp", "session_id", "score", "classification", "action", "reasons"])

    def log_event(self, event_data: dict) -> bool:
        try:
            with self._lock:
                with open(self.raw_log_path, "a") as handle:
                    handle.write(json.dumps(event_data) + "\n")
            return True
        except OSError:
            return False

    def log_decision(self, decision: dict) -> bool:
        try:
            with self._lock:
                with open(self.decisions_path, "a", newline="") as handle:
                    writer = csv.writer(handle)
                    writer.writerow(
                        [
                            decision["timestamp"],
                            decision["session_id"],
                            decision["score"],
                            decision["classification"],
                            decision["action"],
                            ";".join(decision["reasons"]),
                        ]
                    )
            return True
        except OSError:
            return False

    def save_session_summary(self, session, final_score: int, classification: str) -> bool:
        summary = {
            "session_id": session.session_id,
            "created_at": session.created_at,
            "last_activity": session.last_activity,
            "event_count": len(session.events),
            "final_score": final_score,
            "final_classification": classification,
            "max_score": session.max_score,
            "risk_profile": session.risk_profile,
            "temp_block_until": session.temp_block_until,
            "distinct_pages": session.distinct_pages,
            "detection_signals_triggered": session.detection_signals_triggered,
            "actions_taken": session.actions_taken,
        }

        try:
            with self._lock:
                sessions = {}
                if os.path.exists(self.sessions_path):
                    try:
                        with open(self.sessions_path, "r") as handle:
                            sessions = json.load(handle)
                    except json.JSONDecodeError:
                        sessions = {}

                sessions[session.session_id] = session.to_dict()
                sessions[session.session_id]["summary"] = summary

                with open(self.sessions_path, "w") as handle:
                    json.dump(sessions, handle, indent=2)
            return True
        except OSError:
            return False

    def load_sessions(self) -> dict:
        if not os.path.exists(self.sessions_path):
            return {}
        try:
            with open(self.sessions_path, "r") as handle:
                data = json.load(handle)
                for session in data.values():
                    session.pop("summary", None)
                return data
        except (OSError, json.JSONDecodeError):
            return {}

    def load_actors(self) -> dict:
        if not os.path.exists(self.actors_path):
            return {}
        try:
            with open(self.actors_path, "r") as handle:
                return json.load(handle)
        except (OSError, json.JSONDecodeError):
            return {}

    def export_decisions_path(self) -> str:
        return self.decisions_path

    def read_decisions(self) -> list:
        if not os.path.exists(self.decisions_path):
            return []
        with open(self.decisions_path, "r") as handle:
            return list(csv.DictReader(handle))

    def read_recent_decisions(self, limit: int = 25) -> list:
        rows = self.read_decisions()
        if limit <= 0:
            return rows
        return rows[-limit:]

    def read_recent_events(self, limit: int = 25) -> list:
        if not os.path.exists(self.raw_log_path):
            return []
        try:
            with open(self.raw_log_path, "r") as handle:
                rows = [json.loads(line) for line in handle if line.strip()]
        except (OSError, json.JSONDecodeError):
            return []
        if limit <= 0:
            return rows
        return rows[-limit:]


storage_service = StorageService()


def load_sessions() -> dict:
    return storage_service.load_sessions()


def persist_sessions(sessions: dict) -> None:
    try:
        with open(storage_service.sessions_path, "w") as handle:
            json.dump(sessions, handle, indent=2)
    except OSError:
        return


def load_actors() -> dict:
    return storage_service.load_actors()


def persist_actors(actors: dict) -> None:
    try:
        with open(storage_service.actors_path, "w") as handle:
            json.dump(actors, handle, indent=2)
    except OSError:
        return
