"""Flows: the follow-through after an Extensyv (workstream: flows). A Flow is a graph of steps, each waiting for the ones
it depends on. Every table carries `org_id` (row-level security in PostgreSQL)."""
from __future__ import annotations
from datetime import datetime
from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel
from ..util import new_id
from .base import created_field, json_field, optional_dt
FLOW_STATUSES = ("proposing", "proposed", "active", "blocked", "done", "cancelled", "rejected")
STEP_STATUSES = ("pending", "ready", "running", "waiting", "awaiting_human", "held", "done", "failed", "skipped",
                 "cancelled")
class FlowTemplate(SQLModel, table=True):
    """An organization's own flow template. Built-in templates live in code (app/flows/templates.py)."""
    __tablename__ = "flow_templates"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    key: str = Field(index=True)
    name: str
    trigger: dict = json_field(dict)  # {"format": [...], "decision_type": [...], "outcome_kind": [...]}
    steps: list[dict] = json_field(list)
    accept_policy: str = "owner"  # owner | auto_safe (auto-accept when no step touches a reserved class)
    active: bool = True
    created_by: str
    created_at: datetime = created_field()
class Flow(SQLModel, table=True):
    __tablename__ = "flows"
    __table_args__ = (UniqueConstraint("anchor_ref", name="uq_flow_anchor_ref"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    decision_id: str | None = Field(default=None, index=True)
    template_key: str = ""
    title: str = ""
    status: str = Field(default="proposing", index=True)
    anchor_ref: str  # "decision:<id>" or "outcome:<extensyv id>": one flow per authorizing event
    anchor_event_type: str = ""
    anchor_event_hash: str = ""  # hash of the ledger event that authorized this flow
    proposed_by: str = "system"
    accepted_by: str | None = None
    accepted_at: datetime | None = optional_dt()
    created_at: datetime = created_field()
    updated_at: datetime = created_field()
    completed_at: datetime | None = optional_dt()
    meta: dict = json_field(dict)
class FlowStep(SQLModel, table=True):
    __tablename__ = "flow_steps"
    __table_args__ = (UniqueConstraint("flow_id", "key", name="uq_flow_step_key"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    flow_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    key: str
    kind: str = Field(index=True)
    title: str = ""
    params: dict = json_field(dict)
    locked: bool = False  # the proposer and the owner may not remove it (for example legal review)
    depends_on: list[str] = json_field(list)  # step keys
    owner_id: str | None = Field(default=None, index=True)  # who is responsible: a person
    due_at: datetime | None = optional_dt()
    status: str = Field(default="pending", index=True)
    hold: dict = json_field(dict)  # the gate's answer, who may release it, and the approval once given
    attempts: int = 0
    run_after: datetime = created_field()
    last_error: str | None = None
    output: dict = json_field(dict)
    wake: dict = json_field(dict)  # what a waiting step waits for: {"at": iso} | {"job_id": ...} | {"step": key}
    started_at: datetime | None = optional_dt()
    finished_at: datetime | None = optional_dt()
    created_at: datetime = created_field()
    updated_at: datetime = created_field()
__all__ = ["FLOW_STATUSES", "STEP_STATUSES", "Flow", "FlowStep", "FlowTemplate"]
