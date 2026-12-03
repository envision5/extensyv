"""Format outcomes: save (ledgered, `outcome_ready` live event, e-mail + webhook to the owner), approve, close."""
from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from ...db import session_scope
from ...events import hub
from ...models import Decision, FormatOutcome, Extensyv, User
from ...orchestrator.authority import AuthorityError
from ...util import iso, utcnow
from .. import hooks, ledger, notify
from ..errors import Conflict, NotFound

FINAL = {"decided", "failed"}


def outcome_out(o: FormatOutcome) -> dict[str, Any]:
    return {"id": o.id, "extensyv_id": o.extensyv_id, "kind": o.kind, "payload": o.payload, "status": o.status,
            "approver_id": o.approver_id, "approved_by": o.approved_by, "approved_at": iso(o.approved_at),
            "created_at": iso(o.created_at), "updated_at": iso(o.updated_at)}


def get(s: Session, extensyv_id: str) -> FormatOutcome | None:
    return s.exec(select(FormatOutcome).where(FormatOutcome.extensyv_id == extensyv_id)).first()


def require(s: Session, extensyv_id: str) -> FormatOutcome:
    o = get(s, extensyv_id)
    if o is None:
        raise NotFound("This Extensyv has no outcome yet")
    return o


def payload_of(extensyv_id: str) -> dict:
    with session_scope() as s:
        o = get(s, extensyv_id)
        return dict(o.payload) if o else {}


def save(extensyv_id: str, kind: str, payload: dict, *, approver_id: str | None = None, announce: bool = False,
         actor_id: str = "system") -> FormatOutcome:
    """Create or replace the draft outcome. The first save (or `announce`) tells the owner it is ready
    (`outcome_ready`); later saves are `outcome_updated`."""
    with session_scope() as s:
        extensyv = s.get(Extensyv, extensyv_id)
        o = get(s, extensyv_id)
        first = o is None
        if o is None:
            o = FormatOutcome(org_id=extensyv.org_id, extensyv_id=extensyv_id, kind=kind)
        elif o.status == "approved":
            raise Conflict("The outcome is already approved")
        keep = {k: v for k, v in (o.payload or {}).items() if k in ("promotions", "notes")}
        o.payload = {**payload, **keep}
        o.approver_id = approver_id or o.approver_id or extensyv.owner_id
        o.updated_at = utcnow()
        s.add(o)
        s.commit()
        s.refresh(o)
        org_id, owner_id, title = extensyv.org_id, extensyv.owner_id, extensyv.title
        owner = s.get(User, owner_id)
        email = owner.email if owner and owner.status == "active" else None
    event = "outcome_ready" if first or announce else "outcome_updated"
    ledger.record(extensyv_id, event, actor_id, {"outcome_id": o.id, "kind": kind, "outcome": o.payload})
    hub.publish({"type": event, "outcome_id": o.id, "kind": kind}, extensyv_id)
    if event == "outcome_ready":
        hooks.emit("outcome_ready", extensyv_id=extensyv_id, outcome_id=o.id, kind=kind)
        path = f"/extensyvs/{extensyv_id}"
        notify.enqueue(email, f"Ready for you: {title}",
                       f"The agents finished \"{title}\". The {kind} is waiting for your review:\n"
                       f"{notify._link(path)}\n", org_id)
        from .. import webhooks
        webhooks.emit(org_id, "outcome_ready", f"Outcome ready: {title}", f"The {kind} is ready for review.", path,
                      {"extensyv_id": extensyv_id, "kind": kind})
    return o


def update_payload(extensyv_id: str, actor_id: str, changes: dict, event: str) -> FormatOutcome:
    """Merge `changes` into the payload (promotions, notes) without re-announcing. Ledgered as `event`."""
    with session_scope() as s:
        o = require(s, extensyv_id)
        o.payload = {**o.payload, **changes}
        o.updated_at = utcnow()
        s.add(o)
        s.commit()
        s.refresh(o)
    ledger.record(extensyv_id, event, actor_id, {"outcome_id": o.id, **changes})
    hub.publish({"type": "outcome_updated", "outcome_id": o.id, "kind": o.kind}, extensyv_id)
    return o


def approve(extensyv_id: str, actor_id: str, note: str = "") -> FormatOutcome:
    from ... import crypto
    with session_scope() as s:
        o = require(s, extensyv_id)
        extensyv = s.get(Extensyv, extensyv_id)
        approver = o.approver_id or extensyv.owner_id
        if actor_id != approver:
            who = s.get(User, approver)
            raise AuthorityError(actor_id, "approve_outcome",
                                 f"only {who.name if who else approver} can approve this outcome")
        if o.status == "approved":
            raise Conflict("The outcome is already approved")
        o.status, o.approved_by, o.approved_at, o.updated_at = "approved", actor_id, utcnow(), utcnow()
        s.add(o)
        s.commit()
        s.refresh(o)
    ledger.record(extensyv_id, "outcome_approved", actor_id,
                  {"outcome_id": o.id, "kind": o.kind, "note": crypto.seal(actor_id, note) if note else None})
    hub.publish({"type": "outcome_updated", "outcome_id": o.id, "kind": o.kind, "status": "approved"}, extensyv_id)
    hooks.emit("outcome_approved", extensyv_id=extensyv_id, outcome_id=o.id, kind=o.kind)
    close_if_done(extensyv_id)
    return o


def close_if_done(extensyv_id: str) -> bool:
    """A format Extensyv closes when its outcome is approved and no promoted decision in it is still open."""
    with session_scope() as s:
        m = s.get(Extensyv, extensyv_id)
        o = get(s, extensyv_id)
        if not m or m.status != "running" or not o or o.status != "approved":
            return False
        if s.exec(select(Decision.id).where(Decision.extensyv_id == extensyv_id, Decision.status.not_in(FINAL))).first():
            return False
        m.status = "closed"
        s.add(m)
        s.commit()
    ledger.record(extensyv_id, "extensyv_closed", "system", {"outcome": "approved"})
    hub.publish({"type": "extensyv_updated"}, extensyv_id)
    hooks.emit("extensyv_closed", extensyv_id=extensyv_id)
    return True
