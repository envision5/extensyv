"""Privacy operations: erasure helpers, data export, retention purges."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from sqlalchemy import delete
from sqlmodel import Session, select

from .. import crypto
from ..db import session_scope
from ..models import (
    Card,
    ChainHead,
    Commitment,
    Decision,
    DeliberationMessage,
    Job,
    LedgerEvent,
    Mandate,
    Meenoe,
    Membership,
    Organization,
    Signoff,
    User,
)
from ..util import iso, to_utc, utcnow
from . import audit, ledger

log = logging.getLogger("meenoe.privacy")
ERASED_TEXT = "[removed at the author's request]"


def scrub_user_text(s: Session, user_id: str) -> None:
    """Remove free text a person wrote from mutable tables (messages they posted, notes on cards)."""
    for m in s.exec(select(DeliberationMessage).where(DeliberationMessage.actor_id == user_id,
                                                       DeliberationMessage.actor_kind == "human")).all():
        m.content = ERASED_TEXT
        s.add(m)
    for c in s.exec(select(Card).where(Card.user_id == user_id, Card.user_note.is_not(None))).all():
        c.user_note = ERASED_TEXT
        s.add(c)
    for so in s.exec(select(Signoff).where(Signoff.user_id == user_id)).all():
        so.note = ""
        s.add(so)


def export_user(s: Session, user_id: str) -> dict[str, Any]:
    """Data-subject access export: everything stored about this person."""
    u = s.get(User, user_id)
    memberships = s.exec(select(Membership).where(Membership.user_id == user_id)).all()
    mandates = s.exec(select(Mandate).where(Mandate.user_id == user_id)).all()
    messages = s.exec(select(DeliberationMessage).where(DeliberationMessage.actor_id == user_id)).all()
    cards = s.exec(select(Card).where(Card.user_id == user_id)).all()
    return {
        "exported_at": iso(utcnow()),
        "user": {"id": u.id, "name": u.name, "email": u.email, "title": u.title, "status": u.status,
                 "created_at": iso(u.created_at), "last_login_at": iso(u.last_login_at)},
        "memberships": [{"org_id": m.org_id, "role": m.role, "functional_roles": m.functional_roles,
                         "status": m.status} for m in memberships],
        "mandates": [{"meenoe_id": m.meenoe_id, "preferences": m.preferences, "rules": m.rules,
                      "escalation_thresholds": m.escalation_thresholds, "locked": m.locked} for m in mandates],
        "messages": [{"decision_id": m.decision_id, "content": m.content, "created_at": iso(m.created_at)}
                     for m in messages],
        "cards": [{"decision_id": c.decision_id, "response": c.response, "note": c.user_note,
                   "shown_at": iso(c.shown_at)} for c in cards],
    }


def export_ledger(s: Session, meenoe_id: str) -> dict[str, Any]:
    """The complete chain with its verification result, for legal hold or offline audit."""
    m = s.get(Meenoe, meenoe_id)
    events = ledger.list_events(s, meenoe_id)
    return {
        "exported_at": iso(utcnow()),
        "meenoe": {"id": m.id, "title": m.title, "org_id": m.org_id, "status": m.status},
        "verification": ledger.verify(s, meenoe_id),
        "hash_algorithm": "sha256(prev_hash + canonical_json(fields)); verify against `payload`, which may hold sealed text",
        "events": [{"id": e.id, "seq": e.seq, "org_id": e.org_id, "meenoe_id": e.meenoe_id,
                    "decision_id": e.decision_id, "event_type": e.event_type, "actor_id": e.actor_id,
                    "payload": e.payload, "readable_payload": crypto.reveal(e.payload),
                    "created_at": iso(e.created_at), "prev_hash": e.prev_hash,
                    "hash": e.hash} for e in events],
    }


def purge_meenoe(meenoe_id: str, reason: str, actor_id: str = "system") -> dict[str, Any]:
    """Delete a Meenoe and everything under it. The audit log keeps the final ledger head as proof of what
    existed. This is the only code path that removes ledger rows (bulk delete bypasses the ORM guard).

    The audit event is written before the rows are deleted. Verification compares the audit log with the Meenoes that
    exist, so a purge that deleted first would look like a removal to anyone verifying in between. If the delete fails,
    `meenoe_purge_failed` is recorded so the log never claims a purge that did not happen."""
    with session_scope() as s:
        m = s.get(Meenoe, meenoe_id)
        if not m:
            return {}
        result = ledger.verify(s, meenoe_id)
        summary = {"meenoe_id": meenoe_id, "title": m.title, "ledger_events": result["events"],
                   "ledger_head": result.get("head"), "ledger_ok": result["ok"], "reason": reason}
        org_id = m.org_id
    audit.record(org_id, "meenoe_purged", actor_id, target_id=meenoe_id, payload=summary)
    try:
        with session_scope() as s:
            decision_ids = list(s.exec(select(Decision.id).where(Decision.meenoe_id == meenoe_id)).all())
            if decision_ids:
                s.execute(delete(Job).where(Job.decision_id.in_(decision_ids)))
            for table in (DeliberationMessage, Card, Commitment, Signoff, Decision, Mandate, LedgerEvent):
                s.execute(delete(table).where(table.meenoe_id == meenoe_id))
            s.execute(delete(ChainHead).where(ChainHead.chain_key == f"ledger:{meenoe_id}"))
            s.execute(delete(Meenoe).where(Meenoe.id == meenoe_id))
            s.commit()
    except Exception as e:
        audit.record(org_id, "meenoe_purge_failed", actor_id, target_id=meenoe_id, payload={"error": str(e)[:300]})
        raise
    return summary

def run_retention() -> int:
    """Purge closed Meenoes older than each organization's retention_days."""
    purged = 0
    with session_scope() as s:
        orgs = [(o.id, o.settings.get("retention_days")) for o in s.exec(select(Organization)).all()]
    for org_id, days in orgs:
        if not days:
            continue
        cutoff = utcnow() - timedelta(days=int(days))
        with session_scope() as s:
            ids = [m.id for m in s.exec(select(Meenoe).where(Meenoe.org_id == org_id, Meenoe.status == "closed"))
                   .all() if to_utc(m.created_at) < cutoff]
        for mid in ids:
            purge_meenoe(mid, f"retention ({days} days)")
            purged += 1
    if purged:
        log.info("retention purged %d meenoes", purged)
    return purged
