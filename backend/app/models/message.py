from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field


class DeliberationMessage(SQLModel, table=True):
    """Evidence of the deliberation. The decision itself lives in the ledger."""

    id: str = Field(default_factory=new_id, primary_key=True)
    seq: int | None = Field(default=None, index=True)  # allocated on insert (see db.py)
    extensyv_id: str = Field(index=True)
    decision_id: str = Field(index=True)
    actor_id: str  # "agent:<user id>", a human user id, or "system"
    actor_kind: str  # agent | human | system
    iteration: int = 1
    round: int = 0
    kind: str  # position | proposal | evidence | objection | revision | directive | convergence | system
    content: str
    meta: dict = json_field(dict)  # structured station output (the spec calls this `metadata`)
    visible: bool = True  # round-0 positions are sealed until round 1 reveals them
    bus_message_id: str | None = None
    created_at: datetime = created_field()