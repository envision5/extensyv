"""Security audit log: who signed in, who changed which member or setting. Hash-chained per organization."""
from __future__ import annotations

import logging
from typing import Any

from sqlmodel import Session, select

from ..db import session_scope
from ..models import AuditEvent
from ..util import iso, utcnow
from . import chain

PLATFORM = "platform"  # events that happen before an organization is known (e.g. a failed login)
log = logging.getLogger("meenoe.audit")


def _fields(ev: AuditEvent) -> dict[str, Any]:
    return {"seq": ev.seq, "org_id": ev.org_id, "actor_id": ev.actor_id, "event_type": ev.event_type,
            "target_id": ev.target_id, "payload": ev.payload, "ip": ev.ip, "created_at": iso(ev.created_at)}


def record(org_id: str | None, event_type: str, actor_id: str, *, target_id: str | None = None,
           payload: dict[str, Any] | None = None, ip: str | None = None) -> AuditEvent:
    org = org_id or PLATFORM
    clean = chain.clean_payload(payload)
    with chain.local_lock, session_scope() as s:
        chain.lock_chain(s, f"audit:{org}")
        last = s.exec(select(AuditEvent).where(AuditEvent.org_id == org)
                      .order_by(AuditEvent.seq.desc()).limit(1)).first()
        prev = last.hash if last else chain.GENESIS
        ev = AuditEvent(seq=chain.next_seq(s), org_id=org, actor_id=actor_id, event_type=event_type,
                        target_id=target_id, payload=clean, ip=ip, created_at=utcnow(), prev_hash=prev)
        ev.hash = chain.digest(prev, _fields(ev))
        s.add(ev)
        s.commit()
    log.info("audit %s actor=%s org=%s target=%s", event_type, actor_id, org, target_id)
    return ev


def list_events(s: Session, org_id: str, event_type: str | None = None, limit: int = 500) -> list[AuditEvent]:
    q = select(AuditEvent).where(AuditEvent.org_id == org_id)
    if event_type:
        q = q.where(AuditEvent.event_type == event_type)
    return list(s.exec(q.order_by(AuditEvent.seq.desc()).limit(limit)).all())


def verify(s: Session, org_id: str) -> dict[str, Any]:
    prev = chain.GENESIS
    events = list(s.exec(select(AuditEvent).where(AuditEvent.org_id == org_id).order_by(AuditEvent.seq)).all())
    for ev in events:
        if ev.prev_hash != prev or ev.hash != chain.digest(prev, _fields(ev)):
            return {"ok": False, "events": len(events), "broken_at": ev.id}
        prev = ev.hash
    return {"ok": True, "events": len(events), "broken_at": None}


def event_out(ev: AuditEvent, names: dict[str, str]) -> dict[str, Any]:
    return {"id": ev.id, "seq": ev.seq, "org_id": ev.org_id, "event_type": ev.event_type, "actor_id": ev.actor_id,
            "actor_name": names.get(ev.actor_id, ev.actor_id), "target_id": ev.target_id,
            "target_name": names.get(ev.target_id or "", ev.target_id), "payload": ev.payload, "ip": ev.ip,
            "created_at": iso(ev.created_at), "hash": ev.hash}
