from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


NavType = Literal["navigate", "reload", "back_forward", "prerender"]


class Signals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cdp_getter: bool = False
    webrtc_disabled: bool = False
    webgl_disabled: bool = False
    permissions_all_denied: bool = False
    nav_referrer: str = Field(default="", max_length=2048)
    nav_type: NavType = "navigate"
    is_first_page: bool = False
    interaction_delay_ms: int = Field(default=0, ge=0)
    request_gap_ms: int = Field(default=0, ge=0)
    timing_low_variance: int = Field(default=0, ge=0, le=1)
    same_referrer_burst_count: int = Field(default=0, ge=0)
    center_click_streak: int = Field(default=0, ge=0)
    tracked_clicks: int = Field(default=0, ge=0)
    click_position_low_variance: int = Field(default=0, ge=0, le=1)


class Fingerprint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_agent: str = Field(default="", max_length=512)
    platform: str = Field(default="", max_length=128)
    screen: str = Field(default="", pattern=r"^\d+x\d+$")
    color_depth: int = Field(default=0, ge=0)
    timezone: str = Field(default="", max_length=128)
    language_count: int = Field(default=0, ge=0)
    hardware_concurrency: int = Field(default=0, ge=0)
    device_memory: int = Field(default=0, ge=0)
    webgl_renderer: str = Field(default="", max_length=512)
    canvas_hash: str = Field(default="", max_length=512)


class CollectPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1)
    timestamp: int = Field(ge=0)
    page: str = Field(min_length=1)
    signals: Signals
    fingerprint: Fingerprint

    @field_validator("session_id")
    @classmethod
    def validate_uuid(cls, value: str) -> str:
        UUID(value)
        return value

    @field_validator("page")
    @classmethod
    def validate_page(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value


class DecisionOutput(BaseModel):
    session_id: str
    score: int
    classification: str
    confidence: str
    reasons: List[str]
    action: str
    challenge_url: Optional[str] = None
    timestamp: int
    duplicate: bool = False
    action_payload: Optional[dict] = None
