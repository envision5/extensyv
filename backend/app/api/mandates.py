from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlmodel import Session

from ..db import get_session
from ..models import User
from ..runtime import Runtime
from ..schemas.api import MandateIn
from ..services import ledger, meenoes as svc
from .deps import current_user, runtime

router = APIRouter(prefix="/api/meenoes/{meenoe_id}/mandates", tags=["mandates"])


@router.get("/me")
def get_mine(meenoe_id: str, user: User = Depends(current_user), s: Session = Depends(get_session)):
    return svc.mandate_out(svc.get_mandate(s, meenoe_id, user.id), full=True)


@router.put("/me")
def set_mine(meenoe_id: str, body: MandateIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    m = svc.set_mandate(s, meenoe_id, user.id, preferences=body.preferences, rules=body.rules,
                        escalation_thresholds=body.escalation_thresholds)
    ledger.record(meenoe_id, "mandate_configured", user.id, {"configured": True})  # content stays private
    return svc.mandate_out(m, full=True)


@router.post("/me/lock")
async def lock_mine(meenoe_id: str, user: User = Depends(current_user), rt: Runtime = Depends(runtime)):
    m = await svc.lock_mandate(rt, meenoe_id, user.id)
    return svc.mandate_out(m, full=True)