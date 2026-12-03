"""Meeting formats, governance and votes (workstream: formats)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field, optional_dt

ENTRY_VISIBILITY = ("public", "private", "sealed")
OUTCOME_STATUSES = ("draft", "approved")


class FormatEntry(SQLModel, table=True):
    """One contribution in a non-decision format: an agent's sealed ideas, a person's posted update, a question,
    an answer, an acknowledgment, private talking points, follow-up notes, a neutral synthesis step.
    `visibility`: public (all participants), private (only `user_id`, e.g. talking points), sealed (hidden until
    the format reveals it, e.g. brainstorm round 0)."""
    __tablename__ = "format_entries"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    user_id: str  # the principal, or "system" for neutral steps
    actor_kind: str = "agent"  # agent | human | system
    round: int = 0
    kind: str = Field(index=True)  # ideas | critique | cluster | update | status | digest | scores | review | ...
    content: str = ""
    payload: dict = json_field(dict)
    visibility: str = "public"  # public | private | sealed
    created_at: datetime = created_field()


class FormatOutcome(SQLModel, table=True):
    """The artifact a format produces (shortlist, digest, ranking, alignment, retro, agenda). One per Extensyv."""
    __tablename__ = "format_outcomes"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True, unique=True)
    kind: str
    payload: dict = json_field(dict)
    status: str = "draft"  # draft | approved
    approver_id: str | None = None  # who may approve: the decider for prioritization, else the owner
    approved_by: str | None = None
    approved_at: datetime | None = optional_dt()
    created_at: datetime = created_field()
    updated_at: datetime = created_field()


class ActionItemReminder(SQLModel, table=True):
    """At most one due/overdue reminder per action item per day (the unique key makes it safe across workers)."""
    __tablename__ = "action_item_reminders"
    __table_args__ = (UniqueConstraint("action_item_id", "day", name="uq_action_reminder_day"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    action_item_id: str = Field(index=True)
    day: str  # YYYY-MM-DD (UTC)
    kind: str = "due_soon"  # due_soon | overdue
    created_at: datetime = created_field()


__all__: list[str] = ["ENTRY_VISIBILITY", "OUTCOME_STATUSES", "ActionItemReminder", "FormatEntry", "FormatOutcome"]
