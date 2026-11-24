"""Request bodies. Responses are plain dicts built by the services (see services/meenoes.py)."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class UserCreate(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,39}$")
    name: str = Field(min_length=1, max_length=80)
    title: str = ""
    roles: list[str] = Field(default_factory=list)


class InviteIn(BaseModel):
    user_id: str
    authority_level: Literal["decider", "consulted", "informed"] = "consulted"


class DecisionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    decision_type: Literal["vote", "approval", "prioritization", "resource", "other"] = "approval"
    options: list[dict[str, Any]] = Field(min_length=1)
    decider_id: str | None = None
    deadline: datetime | None = None


class MeenoeCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    objective: str = ""
    agenda: list[str] = Field(default_factory=list)
    constraints: list[dict[str, Any]] = Field(default_factory=list)
    start_time: datetime
    duration_minutes: int = Field(default=30, ge=1, le=60 * 24 * 14)
    invitees: list[InviteIn] = Field(default_factory=list)
    decisions: list[DecisionCreate] = Field(default_factory=list)


class MandateIn(BaseModel):
    preferences: dict[str, Any] = Field(default_factory=dict)
    rules: list[str] = Field(default_factory=list)
    escalation_thresholds: dict[str, Any] = Field(default_factory=dict)


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    kind: Literal["directive", "proposal", "evidence", "objection", "revision"] = "directive"


class CardResponseIn(BaseModel):
    response: Literal["approve", "object", "takeover"]
    option_id: str | None = None
    note: str | None = Field(default=None, max_length=2000)


class SignoffIn(BaseModel):
    role: str = Field(min_length=1)
    note: str = ""


class DecideIn(BaseModel):
    option_id: str
    note: str | None = Field(default=None, max_length=2000)