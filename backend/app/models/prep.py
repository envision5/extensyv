"""Prep sessions: a person's guided preparation before they set their mandate (workstream: prep).
Everything a person says, reads or is shown during prep is sealed with their own key (crypto.seal), so erasing them shreds
it and nobody else can read it. Only the mode, the status and counts sit in the clear: the owner and the other invitees
may see that prep happened, never what was said."""
from __future__ import annotations
from datetime import datetime
from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel
from ..util import new_id
from .base import created_field, optional_dt
PREP_MODES = ("form", "chat", "voice")
PREP_STATUSES = ("started", "answering", "drafted", "confirmed")
def _sealed():
    return Field(default=None, sa_column=Column(JSON, nullable=True))
class PrepSession(SQLModel, table=True):
    __tablename__ = "prep_sessions"
    __table_args__ = (UniqueConstraint("extensyv_id", "user_id", name="uq_prep_extensyv_user"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    user_id: str = Field(index=True)
    mode: str = "form"  # form | chat | voice (the last one used)
    modes_used: str = "form"  # comma separated, in the order used
    status: str = Field(default="started", index=True)  # started | answering | drafted | confirmed
    question_count: int = 0
    answer_count: int = 0
    source_count: int = 0
    plan_source: str = "standard"  # standard | assistant (who wrote the questions)
    plan_sealed: dict | str | None = _sealed()
    answers_sealed: dict | str | None = _sealed()
    transcript_sealed: dict | str | None = _sealed()
    briefing_sealed: dict | str | None = _sealed()
    draft_sealed: dict | str | None = _sealed()
    marks_sealed: dict | str | None = _sealed()
    excluded: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))  # source ids the person removed
    created_at: datetime = created_field()
    updated_at: datetime = created_field()
    confirmed_at: datetime | None = optional_dt()
__all__ = ["PREP_MODES", "PREP_STATUSES", "PrepSession"]
