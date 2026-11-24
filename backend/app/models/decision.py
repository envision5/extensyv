from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field, required_dt


class Decision(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    meenoe_id: str = Field(index=True)
    title: str
    description: str = ""
    decision_type: str = "approval"  # vote | approval | prioritization | resource | other
    options: list[dict] = json_field(list)  # [{"id","label","detail", "amount"?, "term_months"?, ...}]
    decider_id: str  # the human who must decide; the only one who can close it
    deadline: datetime = required_dt()
    status: str = "open"  # open | converging | escalated | decided | failed
    phase: str = "idle"  # idle | running | awaiting_human | takeover
    iteration: int = 0
    takeover_by: str | None = None
    chosen_option_id: str | None = None
    thread_ref: str | None = None  # bus thread root id
    created_at: datetime = created_field()