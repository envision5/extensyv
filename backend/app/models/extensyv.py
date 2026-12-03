from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field, required_dt


class Extensyv(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    title: str
    objective: str = ""
    agenda: list[str] = json_field(list)
    constraints: list[dict] = json_field(list)  # owner-set, machine-checkable (see orchestrator/constraints.py)
    org_id: str = Field(foreign_key="organizations.id", index=True)
    owner_id: str = Field(foreign_key="users.id", index=True)
    start_time: datetime = required_dt()
    duration_minutes: int = 30
    status: str = "setup"  # setup | locked | running | closed
    channel_id: str | None = None  # bus channel
    # meeting format (services/formats): decision | governance | incident run the decision protocol; brainstorm,
    # status, prioritization, alignment, retro and conversation_prep run their own rounds
    format: str = Field(default="decision", index=True)
    effort: str = "standard"  # fast | standard | thorough (derived from the stakes unless the owner sets it)
    effort_auto: bool = True  # derived (re-derived at start, when decisions may have been added), not owner-set
    format_config: dict = json_field(dict)  # format inputs: problem, items + budget, briefing, period, topic, ...
    shadow: bool = False  # runs next to a real meeting or a past decision: compared with the real outcome, never acted on (set once, at creation)
    created_at: datetime = created_field()
