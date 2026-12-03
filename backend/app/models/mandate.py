from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field, optional_dt


class Mandate(SQLModel, table=True):
    """A participant's agent configuration. One row per (extensyv, user); the owner has one too."""

    id: str = Field(default_factory=new_id, primary_key=True)
    extensyv_id: str = Field(index=True)
    user_id: str = Field(foreign_key="users.id", index=True)
    preferences: dict = json_field(dict)  # {"priorities": [...], "red_lines": [...], "notes": "..."}
    rules: list[str] = json_field(list)
    authority_level: str = "consulted"  # decider | consulted | informed
    escalation_thresholds: dict = json_field(dict)  # e.g. {"stakes_above": 100000}
    configured: bool = False
    locked: bool = False
    locked_at: datetime | None = optional_dt()
    agent_state: str = "active"  # active | frozen  (a hard state, enforced by the runtime)
    agent_model_id: str | None = None  # the model the person chose for their agent (AiModel id); None: the organization's default
    created_at: datetime = created_field()