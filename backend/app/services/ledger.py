"""Append-only decision ledger with a per-Extensyv hash chain."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlmodel import Session, func, select

from ..db import session_scope
from ..events import hub
from ..models import LedgerEvent, Extensyv
from ..util import iso, to_utc, utcnow
from . import chain

GENESIS = chain.GENESIS


def _fields(ev: LedgerEvent) -> dict[str, Any]:
    return {
        "seq": ev.seq,
        "org_id": ev.org_id,
        "extensyv_id": ev.extensyv_id,
        "decision_id": ev.decision_id,
        "event_type": ev.event_type,
        "actor_id": ev.actor_id,
        "payload": ev.payload,
        "created_at": iso(ev.created_at),
    }


def _digest(prev: str, ev: LedgerEvent) -> str:
    return chain.digest(prev, _fields(ev))


def record(
    extensyv_id: str,
    event_type: str,
    actor_id: str,
    payload: dict[str, Any] | None = None,
    decision_id: str | None = None,
) -> LedgerEvent:
    """Append one event. Call this after the state change it describes has been committed."""
    clean = chain.clean_payload(payload)
    with chain.local_lock, session_scope() as s:
        chain.lock_chain(s, f"ledger:{extensyv_id}")
        org_id = s.exec(select(Extensyv.org_id).where(Extensyv.id == extensyv_id)).first() or ""
        last = s.exec(
            select(LedgerEvent).where(LedgerEvent.extensyv_id == extensyv_id).order_by(LedgerEvent.seq.desc()).limit(1)
        ).first()
        prev = last.hash if last else GENESIS
        ev = LedgerEvent(
            seq=chain.next_seq(s),
            org_id=org_id,
            extensyv_id=extensyv_id,
            decision_id=decision_id,
            event_type=event_type,
            actor_id=actor_id,
            payload=clean,
            created_at=utcnow(),
            prev_hash=prev,
        )
        ev.hash = _digest(prev, ev)
        chain.advance_head(s, f"ledger:{extensyv_id}", org_id, ev.hash,
                           lambda: s.exec(select(func.count()).select_from(LedgerEvent)
                                          .where(LedgerEvent.extensyv_id == extensyv_id)).one())
        s.add(ev)
        s.commit()
    hub.publish({"type": "ledger_event", "extensyv_id": extensyv_id, "decision_id": decision_id,
                 "event_type": event_type}, extensyv_id)
    return ev


def list_events(s: Session, extensyv_id: str, decision_id: str | None = None) -> list[LedgerEvent]:
    q = select(LedgerEvent).where(LedgerEvent.extensyv_id == extensyv_id)
    if decision_id:
        q = q.where(LedgerEvent.decision_id == decision_id)
    return list(s.exec(q.order_by(LedgerEvent.seq)).all())


def verify(s: Session, extensyv_id: str) -> dict[str, Any]:
    """Recompute the chain and compare it with its recorded head.

    `ok` is False when an event was edited or removed from the middle (`broken_at` names the first bad event and
    `reason` is "edited"), or when the newest events were removed or the recorded head does not match (`reason` is
    "truncated", "head_mismatch" or "anchor_invalid"). `anchored: false` means the chain predates head recording;
    it is not an error. `length` and `head` can be pinned outside the database."""
    walked: dict[str, Any] = {}

    def walk() -> tuple[int, str]:
        prev = GENESIS
        events = list_events(s, extensyv_id)
        walked["events"] = len(events)
        for ev in events:
            if ev.prev_hash != prev or ev.hash != _digest(prev, ev):
                walked["broken_at"] = ev.id
                return len(events), prev
            prev = ev.hash
        walked.pop("broken_at", None)
        return len(events), prev

    anchor = chain.check_anchor(s, f"ledger:{extensyv_id}", walk)
    broken = walked.get("broken_at")
    reason = "edited" if broken else anchor["reason"]
    if reason is None and anchor["length"] == 0:
        # An Extensyv always has at least its `extensyv_created` event. Zero events and no head for an Extensyv that exists
        # means the whole chain, head included, was removed.
        m = s.get(Extensyv, extensyv_id)
        if m is not None and to_utc(m.created_at) < utcnow() - timedelta(seconds=chain.REGISTRY_GRACE_SECONDS):
            reason = "missing"
    return {"ok": reason is None, "events": walked.get("events", 0), "broken_at": broken,
            "head": None if broken else anchor["head"], "length": anchor["length"],
            "anchored": anchor["anchored"], "reason": reason}
