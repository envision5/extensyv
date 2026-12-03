"""Measurement (workstream: measure). Every table carries `org_id` (row-level security in PostgreSQL)."""
from __future__ import annotations
from datetime import datetime
from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel
from ..util import new_id
from .base import created_field
class ShadowComparison(SQLModel, table=True):
    """What the real meeting decided, for one decision of a shadow Extensyv. Written once and never changed. It holds only an option
    id (or none of them), so there is nothing to seal. The card is compared with it later, from the card the decider was shown."""
    __tablename__ = "shadow_comparisons"
    __table_args__ = (UniqueConstraint("decision_id", name="uq_shadow_decision"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    decision_id: str = Field(index=True)
    real_option_id: str | None = None  # None: the real meeting chose none of the options
    recorded_by: str
    recorded_before_card: bool = False  # the outcome was written down before the card existed, so the card could not sway it
    created_at: datetime = created_field()
__all__ = ["ShadowComparison"]
