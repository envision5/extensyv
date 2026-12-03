"""Privacy operations: erasure helpers, data export, retention purges."""
from __future__ import annotations

import json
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
    Extensyv,
    Membership,
    Organization,
    Signoff,
    User,
)
from ..util import iso, to_utc, utcnow
from . import audit, ledger

log = logging.getLogger("extensyv.privacy")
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
    from ..models import CardInquiry, PrepSession, ReservedEntry  # a person's own list, prep and questions go with them
    s.execute(delete(PrepSession).where(PrepSession.user_id == user_id))
    s.execute(delete(CardInquiry).where(CardInquiry.user_id == user_id))
    s.execute(delete(ReservedEntry).where(ReservedEntry.tier == "personal", ReservedEntry.user_id == user_id))
    _scrub_followups(s, user_id)


def _scrub_followups(s: Session, user_id: str) -> None:
    """Ballots, quiz answers and grader feedback a person wrote. Results already counted stay as they are. A signature is a
    record the other signers rely on: it stays, and only the free-text reason of a decline is removed (the seal does not
    cover it)."""
    from sqlalchemy import update
    from ..models import CourseAttempt, PollVote, Signature
    s.execute(delete(PollVote).where(PollVote.user_id == user_id))
    for a in s.exec(select(CourseAttempt).where(CourseAttempt.user_id == user_id)).all():
        a.answers = {k: (ERASED_TEXT if isinstance(v, str) and v else v) for k, v in (a.answers or {}).items()}
        s.add(a)
    for a in s.exec(select(CourseAttempt)).all():
        if any(g.get("by") == user_id and g.get("feedback") for g in (a.manual or {}).values()):
            a.manual = {k: ({**g, "feedback": ERASED_TEXT} if g.get("by") == user_id and g.get("feedback") else g)
                        for k, g in a.manual.items()}
            s.add(a)
    s.execute(update(Signature).where(Signature.user_id == user_id, Signature.reason != "").values(reason=ERASED_TEXT))
def _followups_export(s: Session, user_id: str) -> dict[str, Any]:
    from ..models import CourseAttempt, CourseEnrollment, PollVote, Signature
    from . import polls
    votes = []
    for v in s.exec(select(PollVote).where(PollVote.user_id == user_id)).all():
        b = polls._ballot_of(v)  # noqa: SLF001 - the person's own ballot, opened for them
        votes.append({"poll_id": v.poll_id, "options": b, "receipt": v.receipt, "revision": v.revision,
                      "cast_at": iso(v.cast_at)})
    return {
        "poll_votes": votes,
        "course_enrollments": [{"course_id": e.course_id, "status": e.status, "modules_done": e.modules_done,
                                "attempts": e.attempts_used, "best_percent": e.best_percent}
                               for e in s.exec(select(CourseEnrollment).where(CourseEnrollment.user_id == user_id)).all()],
        "course_attempts": [{"course_id": a.course_id, "number": a.number, "answers": a.answers, "percent": a.percent,
                             "passed": a.passed, "submitted_at": iso(a.submitted_at)}
                            for a in s.exec(select(CourseAttempt).where(CourseAttempt.user_id == user_id)).all()],
        "signatures": [{"request_id": x.request_id, "action": x.action, "typed_name": x.typed_name,
                        "body_hash": x.body_hash, "signed_at": iso(x.signed_at)}
                       for x in s.exec(select(Signature).where(Signature.user_id == user_id)).all()],
    }
def export_user(s: Session, user_id: str) -> dict[str, Any]:
    """Data-subject access export: everything stored about this person."""
    u = s.get(User, user_id)
    memberships = s.exec(select(Membership).where(Membership.user_id == user_id)).all()
    mandates = s.exec(select(Mandate).where(Mandate.user_id == user_id)).all()
    messages = s.exec(select(DeliberationMessage).where(DeliberationMessage.actor_id == user_id)).all()
    cards = s.exec(select(Card).where(Card.user_id == user_id)).all()
    from ..prep import service as prep
    prep_sessions = prep.export_for(s, user_id)
    from ..reserved import service as reserved
    reserved_entries = [e for org_id in {m.org_id for m in memberships} for e in reserved.export_for(s, org_id, user_id)]
    return {
        "exported_at": iso(utcnow()),
        "user": {"id": u.id, "name": u.name, "email": u.email, "title": u.title, "status": u.status,
                 "created_at": iso(u.created_at), "last_login_at": iso(u.last_login_at)},
        "memberships": [{"org_id": m.org_id, "role": m.role, "functional_roles": m.functional_roles,
                         "status": m.status} for m in memberships],
        "mandates": [{"extensyv_id": m.extensyv_id, "preferences": m.preferences, "rules": m.rules,
                      "escalation_thresholds": m.escalation_thresholds, "locked": m.locked} for m in mandates],
        "messages": [{"decision_id": m.decision_id, "content": m.content, "created_at": iso(m.created_at)}
                     for m in messages],
        "cards": [{"decision_id": c.decision_id, "response": c.response, "note": c.user_note,
                   "shown_at": iso(c.shown_at)} for c in cards],
        "reserved_entries": reserved_entries,
        "prep_sessions": prep_sessions,
        "card_inquiries": _inquiries_export(s, user_id),
        "followups": _followups_export(s, user_id),
    }


def _inquiries_export(s: Session, user_id: str) -> list[dict[str, Any]]:
    """The questions a person asked about their cards, and the answers, unsealed for them alone."""
    from ..models import CardInquiry
    out = []
    for r in s.exec(select(CardInquiry).where(CardInquiry.user_id == user_id)).all():
        raw = crypto.open_sealed(r.transcript_sealed) if r.transcript_sealed else None
        try:
            turns = json.loads(raw) if isinstance(raw, str) else []
        except ValueError:
            turns = []
        out.append({"extensyv_id": r.extensyv_id, "card_id": r.card_id, "decision_id": r.decision_id,
                    "asked_at": iso(r.created_at), "turns": turns})
    return out


def export_ledger(s: Session, extensyv_id: str) -> dict[str, Any]:
    """The complete chain with its verification result, for legal hold or offline audit."""
    m = s.get(Extensyv, extensyv_id)
    events = ledger.list_events(s, extensyv_id)
    return {
        "exported_at": iso(utcnow()),
        "extensyv": {"id": m.id, "title": m.title, "org_id": m.org_id, "status": m.status},
        "verification": ledger.verify(s, extensyv_id),
        "hash_algorithm": "sha256(prev_hash + canonical_json(fields)); verify against `payload`, which may hold sealed text",
        "events": [{"id": e.id, "seq": e.seq, "org_id": e.org_id, "extensyv_id": e.extensyv_id,
                    "decision_id": e.decision_id, "event_type": e.event_type, "actor_id": e.actor_id,
                    "payload": e.payload, "readable_payload": crypto.reveal(e.payload),
                    "created_at": iso(e.created_at), "prev_hash": e.prev_hash,
                    "hash": e.hash} for e in events],
    }


def purge_extensyv(extensyv_id: str, reason: str, actor_id: str = "system") -> dict[str, Any]:
    """Delete an Extensyv and everything under it. The audit log keeps the final ledger head as proof of what
    existed. This is the only code path that removes ledger rows (bulk delete bypasses the ORM guard).

    The audit event is written before the rows are deleted. Verification compares the audit log with the Extensyvs that
    exist, so a purge that deleted first would look like a removal to anyone verifying in between. If the delete fails,
    `extensyv_purge_failed` is recorded so the log never claims a purge that did not happen."""
    with session_scope() as s:
        m = s.get(Extensyv, extensyv_id)
        if not m:
            return {}
        result = ledger.verify(s, extensyv_id)
        summary = {"extensyv_id": extensyv_id, "title": m.title, "ledger_events": result["events"],
                   "ledger_head": result.get("head"), "ledger_ok": result["ok"], "reason": reason}
        org_id = m.org_id
    audit.record(org_id, "extensyv_purged", actor_id, target_id=extensyv_id, payload=summary)
    try:
        with session_scope() as s:
            decision_ids = list(s.exec(select(Decision.id).where(Decision.extensyv_id == extensyv_id)).all())
            if decision_ids:
                s.execute(delete(Job).where(Job.decision_id.in_(decision_ids)))
            from ..models import Flow, FlowStep, PrepSession, Ping, PingDelivery, ShadowComparison
            ping_ids = list(s.exec(select(Ping.id).where(Ping.extensyv_id == extensyv_id)).all())
            if ping_ids:
                s.execute(delete(PingDelivery).where(PingDelivery.ping_id.in_(ping_ids)))
            from ..models import (
                CardInquiry, Course, CourseAttempt, CourseEnrollment, Poll, PollVote, Signature, SignatureRequest,
            )
            for table in (FlowStep, Flow, PrepSession, CardInquiry, Ping, ShadowComparison, PollVote, Poll,
                          CourseAttempt, CourseEnrollment, Course, Signature, SignatureRequest):  # what the later workstreams keep per Extensyv
                s.execute(delete(table).where(table.extensyv_id == extensyv_id))
            for table in (DeliberationMessage, Card, Commitment, Signoff, Decision, Mandate, LedgerEvent):
                s.execute(delete(table).where(table.extensyv_id == extensyv_id))
            s.execute(delete(ChainHead).where(ChainHead.chain_key == f"ledger:{extensyv_id}"))
            s.execute(delete(Extensyv).where(Extensyv.id == extensyv_id))
            s.commit()
    except Exception as e:
        audit.record(org_id, "extensyv_purge_failed", actor_id, target_id=extensyv_id, payload={"error": str(e)[:300]})
        raise
    return summary

def run_retention() -> int:
    """Purge closed Extensyvs older than each organization's retention_days."""
    purged = 0
    with session_scope() as s:
        orgs = [(o.id, o.settings.get("retention_days")) for o in s.exec(select(Organization)).all()]
    for org_id, days in orgs:
        if not days:
            continue
        cutoff = utcnow() - timedelta(days=int(days))
        with session_scope() as s:
            ids = [m.id for m in s.exec(select(Extensyv).where(Extensyv.org_id == org_id, Extensyv.status == "closed"))
                   .all() if to_utc(m.created_at) < cutoff]
        for mid in ids:
            purge_extensyv(mid, f"retention ({days} days)")
            purged += 1
    if purged:
        log.info("retention purged %d extensyvs", purged)
    return purged
