"""Append-only decision ledger with a per-Meenoe hash chain."""
from __future__ import annotations

import hashlib
import json
import threading
from typing import Any

from sqlmodel import Session, select

from ..db import session_scope
from ..events import hub
from ..models import LedgerEvent
from ..util import iso, utcnow

GENESIS = "0" * 64
_lock = threading.Lock()


def _canonical(ev: LedgerEvent) -> str:
    return json.dumps(
        {
            "seq": ev.seq,
            "meenoe_id": ev.meenoe_id,
            "decision_id": ev.decision_id,
            "event_type": ev.event_type,
            "actor_id": ev.actor_id,
            "payload": ev.payload,
            "created_at": iso(ev.created_at),
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def _digest(prev: str, ev: LedgerEvent) -> str:
    return hashlib.sha256((prev + _canonical(ev)).encode()).hexdigest()


def record(
    meenoe_id: str,
    event_type: str,
    actor_id: str,
    payload: dict[str, Any] | None = None,
    decision_id: str | None = None,
) -> LedgerEvent:
    """Append one event. Call this after the state change it describes has been committed."""
    clean = json.loads(json.dumps(payload or {}, default=str))  # what is hashed is what is stored
    with _lock, session_scope() as s:
        last = s.exec(
            select(LedgerEvent).where(LedgerEvent.meenoe_id == meenoe_id).order_by(LedgerEvent.seq.desc()).limit(1)
        ).first()
        prev = last.hash if last else GENESIS
        ev = LedgerEvent(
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
            return {"ok": False, "events": len(events), "broken_at": ev.id}
        prev = ev.hash
    return {"ok": True, "events": len(events), "broken_at": None}
