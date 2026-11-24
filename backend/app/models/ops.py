"""Operational tables: the job queue, leases, the global sequence, the e-mail outbox and LLM usage."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field, optional_dt


class Job(SQLModel, table=True):
    """Work for a worker process. `kind="iteration"` runs one deliberation iteration of `decision_id`."""
    __tablename__ = "jobs"

    id: str = Field(default_factory=new_id, primary_key=True)
    kind: str = Field(index=True)
    decision_id: str | None = Field(default=None, index=True)
    status: str = Field(default="queued", index=True)  # queued | running | done | failed
    lease_owner: str | None = None
    lease_expires_at: datetime | None = optional_dt()
    attempts: int = 0
    last_error: str | None = None
    created_at: datetime = created_field()
    finished_at: datetime | None = optional_dt()


class Lease(SQLModel, table=True):
    """A named, renewable lock across processes (e.g. "scheduler")."""
    __tablename__ = "leases"

    name: str = Field(primary_key=True)
    owner: str
    expires_at: datetime = created_field()


class Counter(SQLModel, table=True):
    """Global monotonic sequence on databases without native sequences (SQLite)."""
    __tablename__ = "counters"

    name: str = Field(primary_key=True)
    value: int = 0


class EmailOutbox(SQLModel, table=True):
    __tablename__ = "email_outbox"

    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str | None = Field(default=None, index=True)
    to_email: str
    subject: str
    body: str
    status: str = Field(default="queued", index=True)  # queued | sending | sent | failed
    attempts: int = 0
    last_error: str | None = None
    created_at: datetime = created_field()
    sent_at: datetime | None = optional_dt()


class LlmUsage(SQLModel, table=True):
    __tablename__ = "llm_usage"
    __table_args__ = (UniqueConstraint("org_id", "month", name="uq_llm_usage_org_month"),)

    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    month: str  # YYYY-MM
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    by_station: dict = json_field(dict)
