"""Recurring Meenoes and Meenoe templates (workstream: setup). Every table carries `org_id` (row-level security in PostgreSQL)."""
from __future__ import annotations
from datetime import datetime
from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel
from ..util import new_id
from .base import created_field, json_field, optional_dt, required_dt
class MeenoeSeries(SQLModel, table=True):
    """A Meenoe that comes back on a schedule. Each occurrence is a new Meenoe with the same people and agenda. Mandates are
    never copied: everyone sets and locks their own again, every time."""
    __tablename__ = "meenoe_series"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    owner_id: str = Field(index=True)
    title: str
    template: dict = json_field(dict)  # what each occurrence is created from
    rule: dict = json_field(dict)  # app/assistant/recurrence.py
    next_start: datetime = required_dt()
    lead_hours: int = 24  # the occurrence is created this long before it starts, so people have time to prepare
    active: bool = True
    source: dict = json_field(dict)  # {"meenoe_id": ..., "calendar": {...}}
    last_meenoe_id: str | None = None
    last_error: str | None = None
    created_at: datetime = created_field()
    updated_at: datetime = created_field()
class SeriesRun(SQLModel, table=True):
    """One created occurrence. The unique key makes two workers create it once."""
    __tablename__ = "meenoe_series_runs"
    __table_args__ = (UniqueConstraint("series_id", "starts_at", name="uq_series_run"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    series_id: str = Field(index=True)
    starts_at: datetime = required_dt()
    meenoe_id: str | None = None
    created_at: datetime = created_field()
class MeenoeTemplate(SQLModel, table=True):
    """A saved draft: the owner's own, or shared with the organization."""
    __tablename__ = "meenoe_templates"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    owner_id: str = Field(index=True)
    name: str
    shared: bool = False
    draft: dict = json_field(dict)
    created_at: datetime = created_field()
    removed_at: datetime | None = optional_dt()
__all__ = ["MeenoeSeries", "MeenoeTemplate", "SeriesRun"]
