"""Format outcomes: save (ledgered, `outcome_ready` live event, e-mail + webhook to the owner), approve, close."""
from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from ...db import session_scope
from ...events import hub
from ...models import Decision, FormatOutcome, Meenoe, User
from ...orchestrator.authority import AuthorityError
from ...util import iso, utcnow
from .. import hooks, ledger, notify
from ..errors import Conflict, NotFound

FINAL = {"decided", "failed"}


def outcome_out(o: FormatOutcome) -> dict[str, Any]:
    return {"id": o.id, "meenoe_id": o.meenoe_id, "kind": o.kind, "payload": o.payload, "status": o.status,
            "approver_id": o.approver_id, "approved_by": o.approved_by, "approved_at": iso(o.approved_at),
            "created_at": iso(o.created_at), "updated_at": iso(o.updated_at)}


def get(s: Session, meenoe_id: str) -> FormatOutcome | None:
    return s.exec(select(FormatOutcome).where(FormatOutcome.meenoe_id == meenoe_id)).first()


def require(s: Session, meenoe_id: str) -> FormatOutcome:
    o = get(s, meenoe_id)
    if o is None:
        raise NotFound("This Meenoe has no outcome yet")
    return o


def payload_of(meenoe_id: str) -> dict:
    with session_scope() as s:
        o = get(s, meenoe_id)
        return dict(o.payload) if o else {}


def save(meenoe_id: str, kind: str, payload: dict, *, approver_id: str | None = None, announce: bool = False,
         actor_id: str = "system") -> FormatOutcome:
    """Create or replace the draft outcome. The first save (or `announce`) tells the owner it is ready
    (`outcome_ready`); later saves are `outcome_updated`."""
    with session_scope() as s:
        meenoe = s.get(Meenoe, meenoe_id)
        o = get(s, meenoe_id)
        first = o is None
        if o is None:
            o = FormatOutcome(org_id=meenoe.org_id, meenoe_id=meenoe_id, kind=kind)
        elif o.status == "approved":
            raise Conflict("The outcome is already approved")
        keep = {k: v for k, v in (o.payload or {}).items() if k in ("promotions", "notes")}
        o.payload = {**payload, **keep}
        o.approver_id = approver_id or o.approver_id or meenoe.owner_id
        o.updated_at = utcnow()
        s.add(o)
        s.commit()
        s.refresh(o)
        org_id, owner_id, title = meenoe.org_id, meenoe.owner_id, meenoe.title
        owner = s.get(User, owner_id)
        email = owner.email if owner and owner.status == "active" else None
    event = "outcome_ready" if first or announce else "outcome_updated"
    ledger.record(meenoe_id, event, actor_id, {"outcome_id": o.id, "kind": kind, "outcome": o.payload})
    hub.publish({"type": event, "outcome_id": o.id, "kind": kind}, meenoe_id)
    if event == "outcome_ready":
        hooks.emit("outcome_ready", meenoe_id=meenoe_id, outcome_id=o.id, kind=kind)
        path = f"/meenoes/{meenoe_id}"
        notify.enqueue(email, f"Ready for you: {title}",
                       f"The agents finished \"{title}\". The {kind} is waiting for your review:\n"
                       f"{notify._link(path)}\n", org_id)
        from .. import webhooks
        webhooks.emit(org_id, "outcome_ready", f"Outcome ready: {title}", f"The {kind} is ready for review.", path,
                      {"meenoe_id": meenoe_id, "kind": kind})
    return o


def update_payload(meenoe_id: str, actor_id: str, changes: dict, event: str) -> FormatOutcome:
    """Merge `changes` into the payload (promotions, notes) without re-announcing. Ledgered as `event`."""
    with session_scope() as s:
        o = require(s, meenoe_id)
        o.payload = {**o.payload, **changes}
        o.updated_at = utcnow()
        s.add(o)
        s.commit()
        s.refresh(o)
    ledger.record(meenoe_id, event, actor_id, {"outcome_id": o.id, **changes})
    hub.publish({"type": "outcome_updated", "outcome_id": o.id, "kind": o.kind}, meenoe_id)
    return o


def approve(meenoe_id: str, actor_id: str, note: str = "") -> FormatOutcome:
    from ... import crypto
    with session_scope() as s:
        o = require(s, meenoe_id)
        meenoe = s.get(Meenoe, meenoe_id)
        approver = o.approver_id or meenoe.owner_id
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
    ledger.record(meenoe_id, "outcome_approved", actor_id,
                  {"outcome_id": o.id, "kind": o.kind, "note": crypto.seal(actor_id, note) if note else None})
    hub.publish({"type": "outcome_updated", "outcome_id": o.id, "kind": o.kind, "status": "approved"}, meenoe_id)
    hooks.emit("outcome_approved", meenoe_id=meenoe_id, outcome_id=o.id, kind=o.kind)
    close_if_done(meenoe_id)
    return o


def close_if_done(meenoe_id: str) -> bool:
    """A format Meenoe closes when its outcome is approved and no promoted decision in it is still open."""
    with session_scope() as s:
        m = s.get(Meenoe, meenoe_id)
        o = get(s, meenoe_id)
        if not m or m.status != "running" or not o or o.status != "approved":
            return False
        if s.exec(select(Decision.id).where(Decision.meenoe_id == meenoe_id, Decision.status.not_in(FINAL))).first():
            return False
        m.status = "closed"
        s.add(m)
        s.commit()
    ledger.record(meenoe_id, "meenoe_closed", "system", {"outcome": "approved"})
    hub.publish({"type": "meenoe_updated"}, meenoe_id)
    hooks.emit("meenoe_closed", meenoe_id=meenoe_id)
    return True
