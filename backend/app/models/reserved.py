"""Reserved actions: what software never does without a person (workstream: reserved).
Every table carries `org_id` (row-level security in PostgreSQL). Entries are soft-deleted (`removed_at`) so the audit
log can show what was in force at any past moment. A personal rule written in words is sealed with the author's key
(crypto.seal), so erasing the person shreds it.
"""
from __future__ import annotations
from datetime import datetime
from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel
from ..util import new_id
from .base import created_field, optional_dt
RESERVED_TIERS = ("org", "personal")  # the `floor` tier lives in code (app/reserved/registry.py)
RESERVED_EFFECTS = ("require", "relax")  # "relax" switches off a shipped class for the whole organization
class ReservedEntry(SQLModel, table=True):
    """One line of someone's "never without me" list.
    org tier (`user_id` None, written by an admin): `require` adds a rule in words; `relax` switches off one shipped
    class (never a floor class). personal tier: a class or a rule in words the person added for themselves.
    Exactly one of `class_id` and a rule is set."""
    __tablename__ = "reserved_entries"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    tier: str = Field(index=True)  # org | personal
    user_id: str | None = Field(default=None, index=True)  # personal tier only
    effect: str = "require"  # require | relax
    class_id: str | None = None  # a class from the registry
    rule_text: str | None = None  # org tier: a rule in words
    rule_sealed: dict | str | None = Field(default=None, sa_column=Column(JSON, nullable=True))  # personal rule
    created_by: str
    created_at: datetime = created_field()
    removed_at: datetime | None = optional_dt()
    removed_by: str | None = None
__all__ = ["RESERVED_EFFECTS", "RESERVED_TIERS", "ReservedEntry"]
