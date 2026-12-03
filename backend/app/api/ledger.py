from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlmodel import Session, select

from .. import crypto
from ..db import get_session
from ..models import LedgerEvent, Mandate, Membership, User
from ..services import ledger as svc
from ..util import iso
from .deps import Auth, auth_context, require_reader

router = APIRouter(prefix="/api", tags=["ledger"])


def event_out(e: LedgerEvent, names: dict[str, str]) -> dict:
    return {"id": e.id, "seq": e.seq, "extensyv_id": e.extensyv_id, "decision_id": e.decision_id,
            "event_type": e.event_type, "actor_id": e.actor_id,
            "actor_name": names.get(e.actor_id.removeprefix("agent:"), e.actor_id),
            "payload": crypto.reveal(e.payload), "created_at": iso(e.created_at), "hash": e.hash, "prev_hash": e.prev_hash}


def _names(s: Session, org_id: str) -> dict[str, str]:
    rows = s.exec(select(User).where(Membership.org_id == org_id, Membership.user_id == User.id)).all()
    return {u.id: u.name for u in rows}


@router.get("/extensyvs/{extensyv_id}/ledger")
def extensyv_ledger(extensyv_id: str, decision_id: str | None = Query(None), auth: Auth = Depends(auth_context),
                  s: Session = Depends(get_session)):
    require_reader(s, extensyv_id, auth)
    names = _names(s, auth.org.id)
    return [event_out(e, names) for e in svc.list_events(s, extensyv_id, decision_id)]


@router.get("/extensyvs/{extensyv_id}/ledger/verify")
def verify(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_reader(s, extensyv_id, auth)
    return svc.verify(s, extensyv_id)


@router.get("/ledger")
def all_events(event_type: str | None = Query(None), limit: int = Query(300, ge=1, le=2000),
               auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """Everything in every Extensyv the caller takes part in, newest first."""
    user = auth.user
    if auth.can_audit:  # admins and auditors see the whole organization's ledger
        q = select(LedgerEvent).where(LedgerEvent.org_id == auth.org.id)
    else:
        ids = s.exec(select(Mandate.extensyv_id).where(Mandate.user_id == user.id)).all()
        if not ids:
            return []
        q = select(LedgerEvent).where(LedgerEvent.extensyv_id.in_(ids), LedgerEvent.org_id == auth.org.id)
    if event_type:
        q = q.where(LedgerEvent.event_type == event_type)
    names = _names(s, auth.org.id)
    return [event_out(e, names) for e in s.exec(q.order_by(LedgerEvent.seq.desc()).limit(limit)).all()]

@router.get("/extensyvs/{extensyv_id}/ledger/export")
def export(extensyv_id: str, request: Request, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """The full chain with its verification, for legal hold or an offline audit. The export itself is audited."""
    from fastapi.responses import JSONResponse

    from ..services import audit, privacy
    require_reader(s, extensyv_id, auth)
    audit.record(auth.org.id, "ledger_exported", auth.user.id, target_id=extensyv_id,
                 ip=request.client.host if request.client else None)
    return JSONResponse(privacy.export_ledger(s, extensyv_id),
                        headers={"Content-Disposition": f'attachment; filename="ledger-{extensyv_id}.json"'})
