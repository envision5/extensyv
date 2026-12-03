"""Security audit log: who signed in, who changed which member or setting. Hash-chained per organization."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from sqlmodel import Session, func, select

from ..db import session_scope
from ..models import AuditEvent, Extensyv
from ..util import iso, to_utc, utcnow
from . import chain

PLATFORM = "platform"  # events that happen before an organization is known (e.g. a failed login)
log = logging.getLogger("extensyv.audit")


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
        chain.advance_head(s, f"audit:{org}", org, ev.hash,
                           lambda: s.exec(select(func.count()).select_from(AuditEvent)
                                          .where(AuditEvent.org_id == org)).one())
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
    """Same checks as the decision ledger: edits, mid-chain deletes and removal of the newest events."""
    walked: dict[str, Any] = {}

    def walk() -> tuple[int, str]:
        prev = chain.GENESIS
        events = list(s.exec(select(AuditEvent).where(AuditEvent.org_id == org_id).order_by(AuditEvent.seq)).all())
        walked["events"] = len(events)
        for ev in events:
            if ev.prev_hash != prev or ev.hash != chain.digest(prev, _fields(ev)):
                walked["broken_at"] = ev.id
                return len(events), prev
            prev = ev.hash
        walked.pop("broken_at", None)
        return len(events), prev

    anchor = chain.check_anchor(s, f"audit:{org_id}", walk)
    broken = walked.get("broken_at")
    registry = check_registry(s, org_id)
    reason = "edited" if broken else anchor["reason"] or registry["reason"]
    return {"ok": reason is None, "events": walked.get("events", 0), "broken_at": broken,
            "head": None if broken else anchor["head"], "length": anchor["length"],
            "anchored": anchor["anchored"], "reason": reason,
            "missing_extensyvs": registry["missing"], "unregistered_extensyvs": registry["unregistered"]}


REGISTERED = ("extensyv_created", "extensyv_registered")


def check_registry(s: Session, org_id: str) -> dict[str, Any]:
    """Cross-check the audit chain against the Extensyvs that exist. Every Extensyv is registered here when it is created
    (and purges are recorded here), so a ledger chain cannot be removed, or the audit chain wiped, without one side
    contradicting the other. An Extensyv younger than the grace period may not be registered yet."""
    registered = set(s.exec(select(AuditEvent.target_id).where(AuditEvent.org_id == org_id,
                                                               AuditEvent.event_type.in_(REGISTERED))).all())
    # the latest of purged / purge_failed decides: a purge whose delete failed excuses nothing
    state: dict[str | None, str] = {}
    for target, kind in s.exec(select(AuditEvent.target_id, AuditEvent.event_type).where(
            AuditEvent.org_id == org_id, AuditEvent.event_type.in_(("extensyv_purged", "extensyv_purge_failed")))
            .order_by(AuditEvent.seq)).all():
        state[target] = kind
    purged = {t for t, kind in state.items() if kind == "extensyv_purged"}
    existing = {m.id: m.created_at for m in s.exec(select(Extensyv).where(Extensyv.org_id == org_id)).all()}
    cutoff = utcnow() - timedelta(seconds=chain.REGISTRY_GRACE_SECONDS)
    missing = sorted(i for i in registered - purged - set(existing) if i)
    unregistered = sorted(i for i, made in existing.items() if i not in registered and to_utc(made) < cutoff)
    reason = "extensyv_removed" if missing else "unregistered" if unregistered else None
    return {"reason": reason, "missing": missing, "unregistered": unregistered}


def register_missing_extensyvs() -> int:
    """Register, once and explicitly, the Extensyvs created before the registry existed. Returns how many."""
    with session_scope() as s:
        registered = set(s.exec(select(AuditEvent.target_id).where(AuditEvent.event_type.in_(REGISTERED))).all())
        todo = [(m.id, m.org_id, m.owner_id) for m in s.exec(select(Extensyv)).all() if m.id not in registered]
    for extensyv_id, org_id, owner_id in todo:
        record(org_id, "extensyv_registered", owner_id, target_id=extensyv_id)
    return len(todo)

def event_out(ev: AuditEvent, names: dict[str, str]) -> dict[str, Any]:
    return {"id": ev.id, "seq": ev.seq, "org_id": ev.org_id, "event_type": ev.event_type, "actor_id": ev.actor_id,
            "actor_name": names.get(ev.actor_id, ev.actor_id), "target_id": ev.target_id,
            "target_name": names.get(ev.target_id or "", ev.target_id), "payload": ev.payload, "ip": ev.ip,
            "created_at": iso(ev.created_at), "hash": ev.hash}
