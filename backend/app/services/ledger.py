"""Append-only decision ledger with a per-Meenoe hash chain."""
from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from ..db import session_scope
from ..events import hub
from ..models import LedgerEvent, Meenoe
from ..util import iso, utcnow
from . import chain

GENESIS = chain.GENESIS


def _fields(ev: LedgerEvent) -> dict[str, Any]:
    return {
        "seq": ev.seq,
        "org_id": ev.org_id,
        "meenoe_id": ev.meenoe_id,
        "decision_id": ev.decision_id,
        "event_type": ev.event_type,
        "actor_id": ev.actor_id,
        "payload": ev.payload,
        "created_at": iso(ev.created_at),
    }


def _digest(prev: str, ev: LedgerEvent) -> str:
    return chain.digest(prev, _fields(ev))


def record(
    meenoe_id: str,
    event_type: str,
    actor_id: str,
    payload: dict[str, Any] | None = None,
    decision_id: str | None = None,
) -> LedgerEvent:
    """Append one event. Call this after the state change it describes has been committed."""
    clean = chain.clean_payload(payload)
    with chain.local_lock, session_scope() as s:
        chain.lock_chain(s, f"ledger:{meenoe_id}")
        org_id = s.exec(select(Meenoe.org_id).where(Meenoe.id == meenoe_id)).first() or ""
        last = s.exec(
            select(LedgerEvent).where(LedgerEvent.meenoe_id == meenoe_id).order_by(LedgerEvent.seq.desc()).limit(1)
        ).first()
        prev = last.hash if last else GENESIS
        ev = LedgerEvent(
            seq=chain.next_seq(s),
            org_id=org_id,
            meenoe_id=meenoe_id,
            decision_id=decision_id,
            event_type=event_type,
            actor_id=actor_id,
            payload=clean,
            created_at=utcnow(),
            prev_hash=prev,
        )
        ev.hash = _digest(prev, ev)
        s.add(ev)
        s.commit()
    hub.publish({"type": "ledger_event", "meenoe_id": meenoe_id, "decision_id": decision_id,
                 "event_type": event_type}, meenoe_id)
    return ev


def list_events(s: Session, meenoe_id: str, decision_id: str | None = None) -> list[LedgerEvent]:
    q = select(LedgerEvent).where(LedgerEvent.meenoe_id == meenoe_id)
    if decision_id:
        q = q.where(LedgerEvent.decision_id == decision_id)
    return list(s.exec(q.order_by(LedgerEvent.seq)).all())


def verify(s: Session, meenoe_id: str) -> dict[str, Any]:
    """Recompute the chain. `ok` is False and `broken_at` names the first bad event if anything was altered."""
    prev = GENESIS
    events = list_events(s, meenoe_id)
    for ev in events:
        if ev.prev_hash != prev or ev.hash != _digest(prev, ev):
            return {"ok": False, "events": len(events), "broken_at": ev.id, "head": None}
        prev = ev.hash
    return {"ok": True, "events": len(events), "broken_at": None, "head": prev}
