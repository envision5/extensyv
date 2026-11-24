from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session, select

from ..db import get_session
from ..models import LedgerEvent, Mandate, User
from ..services import ledger as svc
from ..services import meenoes as meenoe_svc
from ..util import iso
from .deps import current_user

router = APIRouter(prefix="/api", tags=["ledger"])


def event_out(e: LedgerEvent, names: dict[str, str]) -> dict:
    return {"id": e.id, "seq": e.seq, "meenoe_id": e.meenoe_id, "decision_id": e.decision_id,
            "event_type": e.event_type, "actor_id": e.actor_id,
            "actor_name": names.get(e.actor_id.removeprefix("agent:"), e.actor_id),
            "payload": e.payload, "created_at": iso(e.created_at), "hash": e.hash, "prev_hash": e.prev_hash}


def _names(s: Session) -> dict[str, str]:
    return {u.id: u.name for u in s.exec(select(User)).all()}


@router.get("/meenoes/{meenoe_id}/ledger")
def meenoe_ledger(meenoe_id: str, decision_id: str | None = Query(None), user: User = Depends(current_user),
                  s: Session = Depends(get_session)):
    meenoe_svc.get_mandate(s, meenoe_id, user.id)
    names = _names(s)
    return [event_out(e, names) for e in svc.list_events(s, meenoe_id, decision_id)]


@router.get("/meenoes/{meenoe_id}/ledger/verify")
def verify(meenoe_id: str, user: User = Depends(current_user), s: Session = Depends(get_session)):
    meenoe_svc.get_mandate(s, meenoe_id, user.id)
    return svc.verify(s, meenoe_id)


@router.get("/ledger")
def all_events(event_type: str | None = Query(None), limit: int = Query(300, ge=1, le=2000),
               user: User = Depends(current_user), s: Session = Depends(get_session)):
    """Everything in every Meenoe the caller takes part in, newest first."""
    ids = s.exec(select(Mandate.meenoe_id).where(Mandate.user_id == user.id)).all()
    if not ids:
        return []
    q = select(LedgerEvent).where(LedgerEvent.meenoe_id.in_(ids))
    if event_type:
        q = q.where(LedgerEvent.event_type == event_type)
    names = _names(s)
    return [event_out(e, names) for e in s.exec(q.order_by(LedgerEvent.seq.desc()).limit(limit)).all()]