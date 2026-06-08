from storage import storage_service


class DashboardService:
    def __init__(self, session_manager):
        self.session_manager = session_manager

    def get_active_sessions(self) -> list:
        sessions = []
        for session in self.session_manager.list_active():
            latest = session.events[-1] if session.events else None
            score = latest.score if latest and latest.score is not None else 0
            classification = latest.classification if latest and latest.classification else "HUMAN"
            actor = self.session_manager.get_actor(session.actor_key) if session.actor_key else None
            sessions.append(
                {
                    "session_id": session.session_id,
                    "score": score,
                    "classification": classification,
                    "last_activity": session.last_activity,
                    "event_count": len(session.events),
                    "pages_visited": len(session.distinct_pages),
                    "actions_taken": session.actions_taken,
                    "risk_profile": session.risk_profile,
                    "temp_block_until": session.temp_block_until,
                    "actor_key": session.actor_key,
                    "actor_summary": {
                        "session_count": len(actor.session_ids) if actor else 0,
                        "suspicious_sessions": len(actor.suspicious_session_ids) if actor else 0,
                        "bot_sessions": len(actor.bot_session_ids) if actor else 0,
                    },
                }
            )
        return sorted(sessions, key=lambda item: item["score"], reverse=True)

    def get_session_detail(self, session_id: str) -> dict:
        session = self.session_manager.get(session_id)
        if session is None:
            return {}
        actor = self.session_manager.get_actor(session.actor_key) if session.actor_key else None
        latest = session.events[-1] if session.events else None
        latest_payload = latest.raw_payload if latest else {}
        recent_events = []
        for event in session.events[-8:]:
            recent_events.append(
                {
                    "event_id": event.event_id,
                    "timestamp": event.timestamp,
                    "page": event.page,
                    "score": event.score,
                    "classification": event.classification,
                    "action": event.action,
                    "interaction_delay_ms": event.interaction_delay_ms,
                    "request_gap_ms": event.request_gap_ms,
                    "features": event.features,
                }
            )
        return {
            "session_id": session.session_id,
            "created_at": session.created_at,
            "last_activity": session.last_activity,
            "event_count": len(session.events),
            "latest_score": latest.score if latest and latest.score is not None else 0,
            "latest_classification": latest.classification if latest and latest.classification else "HUMAN",
            "latest_action": latest.action if latest and latest.action else "ALLOW",
            "latest_page": latest.page if latest else "",
            "navigation_history": session.navigation_history,
            "distinct_pages": session.distinct_pages,
            "detection_signals_triggered": session.detection_signals_triggered,
            "actions_taken": session.actions_taken,
            "max_score": session.max_score,
            "risk_profile": session.risk_profile,
            "temp_block_until": session.temp_block_until,
            "actor_key": session.actor_key,
            "actor_profile": {
                "session_count": len(actor.session_ids) if actor else 0,
                "suspicious_sessions": len(actor.suspicious_session_ids) if actor else 0,
                "bot_sessions": len(actor.bot_session_ids) if actor else 0,
                "recent_scores": actor.recent_scores[-8:] if actor else [],
                "endpoint_counts": actor.endpoint_counts if actor else {},
            },
            "last_decision": session.last_decision,
            "device": {
                "user_agent": latest_payload.get("fingerprint", {}).get("user_agent", ""),
                "platform": latest_payload.get("fingerprint", {}).get("platform", ""),
                "screen": latest_payload.get("fingerprint", {}).get("screen", ""),
                "timezone": latest_payload.get("fingerprint", {}).get("timezone", ""),
                "language_count": latest_payload.get("fingerprint", {}).get("language_count", 0),
                "hardware_concurrency": latest_payload.get("fingerprint", {}).get("hardware_concurrency", 0),
                "device_memory": latest_payload.get("fingerprint", {}).get("device_memory", 0),
                "webgl_renderer": latest_payload.get("fingerprint", {}).get("webgl_renderer", ""),
            },
            "latest_signals": latest_payload.get("signals", {}),
            "recent_events": recent_events,
        }

    def get_stats(self) -> dict:
        rows = storage_service.read_decisions()
        total = len(rows)
        bots = sum(1 for row in rows if row["classification"] == "BOT")
        humans = sum(1 for row in rows if row["classification"] == "HUMAN")
        suspicious = sum(1 for row in rows if row["classification"] == "SUSPICIOUS")
        signal_counts = {}
        for row in rows:
            for reason in row["reasons"].split(";"):
                if reason:
                    signal_counts[reason] = signal_counts.get(reason, 0) + 1
        top_signal = max(signal_counts, key=signal_counts.get) if signal_counts else "N/A"
        return {
            "total_sessions": total,
            "bots": bots,
            "humans": humans,
            "suspicious": suspicious,
            "bot_percentage": (bots / total * 100) if total else 0,
            "top_signal": top_signal,
            "signal_counts": signal_counts,
        }

    def get_logs(self, limit: int = 20) -> dict:
        decisions = storage_service.read_recent_decisions(limit)
        events = storage_service.read_recent_events(limit)
        logs = []
        for row in decisions:
            logs.append(
                {
                    "kind": "decision",
                    "timestamp": int(row.get("timestamp", 0) or 0),
                    "session_id": row.get("session_id", ""),
                    "score": int(row.get("score", 0) or 0),
                    "classification": row.get("classification", "HUMAN"),
                    "action": row.get("action", "ALLOW"),
                    "summary": row.get("reasons", ""),
                }
            )
        for entry in events:
            feature_vector = entry.get("feature_vector", {})
            scores = entry.get("scores", {})
            logs.append(
                {
                    "kind": "event",
                    "timestamp": int(entry.get("timestamp", 0) or 0),
                    "session_id": entry.get("session_id", ""),
                    "score": int(scores.get("normalized", 0) or 0),
                    "classification": entry.get("classification", "HUMAN"),
                    "action": entry.get("action", "ALLOW"),
                    "summary": feature_vector.get("page", ""),
                }
            )

        logs = sorted(logs, key=lambda item: item["timestamp"], reverse=True)[:limit]
        return {
            "limit": limit,
            "count": len(logs),
            "logs": logs,
        }
