from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlmodel import Session

from ..db import get_session
from ..runtime import Runtime
from ..schemas.api import MandateIn
from ..services import ledger, meenoes as svc
from .deps import Auth, auth_context, require_participant, runtime

router = APIRouter(prefix="/api/meenoes/{meenoe_id}/mandates", tags=["mandates"])


@router.get("/me")
def get_mine(meenoe_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    user = auth.user
    require_participant(s, meenoe_id, auth)
    return svc.mandate_out(svc.get_mandate(s, meenoe_id, user.id), full=True)


@router.get("/me/previous")
def previous(meenoe_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """This person's last configured mandate, to offer as a starting point. Read-only: nothing is applied."""
    require_participant(s, meenoe_id, auth)
    return svc.previous_mandate(s, meenoe_id, auth.user.id) or {"available": False}


@router.put("/me")
def set_mine(meenoe_id: str, body: MandateIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    user = auth.user
    require_participant(s, meenoe_id, auth)
    m = svc.set_mandate(s, meenoe_id, user.id, preferences=body.preferences, rules=body.rules,
                        escalation_thresholds=body.escalation_thresholds,
                        **({"agent_model_id": body.agent_model_id} if "agent_model_id" in body.model_fields_set else {}))
    ledger.record(meenoe_id, "mandate_configured", user.id, {"configured": True})  # content stays private
    return svc.mandate_out(m, full=True)


@router.post("/me/lock")
async def lock_mine(meenoe_id: str, auth: Auth = Depends(auth_context), rt: Runtime = Depends(runtime),
                    s: Session = Depends(get_session)):
    user = auth.user
    require_participant(s, meenoe_id, auth)
    m = await svc.lock_mandate(rt, meenoe_id, user.id)
    return svc.mandate_out(m, full=True)