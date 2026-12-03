"""Measurement: Insights by meeting type, and shadow comparisons."""
from __future__ import annotations
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlmodel import Session
from ..db import get_session
from ..measure import insights, shadow
from .deps import Auth, auth_context, require_auditor, require_participant, require_reader
router = APIRouter(tags=["measure"])
@router.get("/api/insights/types")
def by_type(auth: Auth = Depends(require_auditor), s: Session = Depends(get_session)):
    """Per meeting type: agreement with the recommendation, ping response by channel, flow completion, time returned.
    A type with too few closed decisions reports counts only ("not yet measured")."""
    return insights.by_type(s, auth.org.id)
class RealOutcomeIn(BaseModel):
    real_option_id: str | None = Field(default=None, max_length=100)  # None: the real meeting chose none of the options
@router.get("/api/extensyvs/{extensyv_id}/shadow")
def comparisons(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return shadow.for_extensyv(s, require_reader(s, extensyv_id, auth))
@router.post("/api/extensyvs/{extensyv_id}/shadow/{decision_id}", status_code=201)
def record(extensyv_id: str, decision_id: str, body: RealOutcomeIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """The owner (or the decider) says what the real meeting decided. Once; it cannot be changed."""
    extensyv, _ = require_participant(s, extensyv_id, auth)
    return shadow.record(s, extensyv, auth.user.id, decision_id, body.real_option_id)
