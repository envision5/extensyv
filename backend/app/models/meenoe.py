from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field, required_dt


class Meenoe(SQLModel, table=True):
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
    created_at: datetime = created_field()