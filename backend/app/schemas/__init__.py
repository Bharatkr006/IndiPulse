from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: Dict[str, Any]


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        if "@" not in v or "." not in v.split("@", 1)[-1]:
            raise ValueError("Invalid email address")
        return v.strip().lower()


class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    full_name: str = Field(min_length=2, max_length=150)
    password: str = Field(min_length=6, max_length=128)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        if "@" not in v or "." not in v.split("@", 1)[-1]:
            raise ValueError("Invalid email address")
        return v.strip().lower()


class WatchlistCreate(BaseModel):
    ipo_id: int
    notes: Optional[str] = None
    target_alert_sub_x: Optional[float] = None


class AlertPreferenceUpdate(BaseModel):
    notify_high_score: bool = True
    high_score_threshold: float = Field(default=80.0, ge=0, le=100)
    notify_subscription_open: bool = True
    notify_subscription_spike: bool = True
    subscription_spike_x: float = Field(default=10.0, ge=0)
    notify_major_risk: bool = True
    notify_new_prospectus: bool = True
    notify_listing_result: bool = True


class ScoringWeightsUpdate(BaseModel):
    financial: float = Field(default=25.0, ge=0, le=100)
    business: float = Field(default=20.0, ge=0, le=100)
    valuation: float = Field(default=15.0, ge=0, le=100)
    structure: float = Field(default=10.0, ge=0, le=100)
    governance: float = Field(default=15.0, ge=0, le=100)
    market_subscription: float = Field(default=15.0, ge=0, le=100)
