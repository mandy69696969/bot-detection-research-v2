import asyncio
import hashlib
import secrets
import time
from typing import Optional

from session_manager import ActorProfile, Session


class ResponseEngine:
    ACTIONS = {
        "HUMAN": "ALLOW",
        "SUSPICIOUS": "DELAY",
        "BOT": "CHALLENGE",
    }

    @classmethod
    def determine_action(
        cls,
        classification: str,
        session: Session,
        actor_profile: Optional[ActorProfile],
        risk_profile: dict,
    ) -> dict:
        now_ms = int(time.time() * 1000)
        base_action = cls.ACTIONS.get(classification, "ALLOW")
        bot_events = risk_profile.get("bot_events", 0)
        suspicious_events = risk_profile.get("suspicious_events", 0)
        protected_page_entries = risk_profile.get("protected_page_entries", 0)
        rolling_average = risk_profile.get("rolling_average", 0)
        suspicious_sessions = risk_profile.get("suspicious_sessions", 0)
        bot_sessions = risk_profile.get("bot_sessions", 0)
        actor_average = risk_profile.get("actor_average", 0)
        repeated_high_risk = risk_profile.get("repeated_high_risk", 0)
        human_tab_burst = risk_profile.get("human_tab_burst", 0)
        consecutive_direct_entries = risk_profile.get("consecutive_direct_entries", 0)
        session_risk = risk_profile.get("session_risk", 0)
        actor_reputation = risk_profile.get("actor_reputation", 0)
        hard_signal_count = risk_profile.get("hard_signal_count", 0)
        strong_signal_count = risk_profile.get("strong_signal_count", 0)

        action = base_action
        bot_count = session.bot_classification_count()
        temp_block_until = 0

        if session.is_temporarily_blocked(now_ms):
            return {
                "action": "TEMP_BLOCK",
                "bot_count": bot_count,
                "temp_block_until": session.temp_block_until,
            }

        if classification == "SUSPICIOUS":
            if human_tab_burst and suspicious_events <= 2 and protected_page_entries <= 1:
                action = "ALLOW"
            elif (
                protected_page_entries >= 2
                or consecutive_direct_entries >= 2
                or session_risk >= 75
                or (strong_signal_count >= 2 and suspicious_events >= 3)
            ):
                action = "LIMIT_DATA"
            else:
                action = "DELAY"
        elif classification == "BOT":
            if (
                (hard_signal_count >= 1 and bot_sessions >= 4 and actor_average >= 90)
                or (
                    hard_signal_count >= 1
                    and bot_count >= 3
                    and repeated_high_risk >= 4
                    and bot_events >= 3
                )
            ):
                action = "BLOCK"
            elif hard_signal_count >= 1 and (bot_count >= 2 or bot_events >= 3 or repeated_high_risk >= 3):
                action = "TEMP_BLOCK"
                temp_block_until = now_ms + (15 * 60 * 1000)
            elif suspicious_sessions >= 4 or actor_average >= 80 or actor_reputation >= 25:
                action = "STALE_DATA"
            elif protected_page_entries >= 2 or rolling_average >= 75 or session_risk >= 80:
                action = "RATE_LIMIT"
            else:
                action = "CHALLENGE"

        return {
            "action": action,
            "bot_count": bot_count,
            "temp_block_until": temp_block_until,
        }

    @classmethod
    async def execute(cls, action: str, context: dict) -> dict:
        if action == "ALLOW":
            return {"status": "normal"}

        if action == "DELAY":
            await asyncio.sleep(2)
            return {
                "status": "delayed",
                "delay_seconds": 2,
                "message": "Processing request...",
            }

        if action == "CHALLENGE":
            return {
                "status": "challenge",
                "challenge_type": "captcha",
                "challenge_url": "/captcha?sid={0}".format(context["session_id"]),
            }

        if action == "POW_CHALLENGE":
            nonce = secrets.token_hex(12)
            seed = f"{context['session_id']}:{nonce}"
            challenge_id = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
            return {
                "status": "challenge",
                "status_code": 401,
                "challenge_type": "proof_of_work",
                "challenge_id": challenge_id,
                "pow": {
                    "algorithm": "sha256",
                    "iterations": 50000,
                    "nonce": nonce,
                },
                "message": "Complete a lightweight cryptographic proof before retrying the request.",
            }

        if action == "RATE_LIMIT":
            return {
                "status": "rate_limited",
                "status_code": 429,
                "retry_after_seconds": 30,
                "limit_per_minute": 12,
                "message": "Request rate reduced while risk is elevated",
            }

        if action == "LIMIT_DATA":
            return {
                "status": "limited",
                "data_modifiers": {
                    "prices": "anonymized",
                    "stock": "reduced_precision",
                },
            }

        if action == "STALE_DATA":
            return {
                "status": "stale_data",
                "data_modifiers": {
                    "freshness": "stale",
                    "delay_window_minutes": 180,
                },
                "message": "Serving delayed or synthetic data while actor reputation is elevated",
            }

        if action == "TEMP_BLOCK":
            return {
                "status": "temporarily_blocked",
                "status_code": 429,
                "retry_after_seconds": 900,
                "message": "Session temporarily blocked while repeated high-risk activity cools down",
            }

        if action == "BLOCK":
            return {
                "status": "blocked",
                "status_code": 403,
                "message": "Access blocked due to sustained high-confidence bot behavior",
            }

        return {"status": "normal"}


response_engine = ResponseEngine()
