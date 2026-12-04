"""The ping engine. A ping is one request for a person's attention. `create` records it, `advance` (run by the scheduler)
climbs the person's ladder while nobody has acknowledged it, tells the owner when the ladder runs out, and settles pings
whose subject has been answered.
Who is pinged is decided by `needed`: only a person who must act (the decider or a voter on a card, a person an agent
could not answer for, a person a step waits on, a person asked to approve a reserved action). Everything an agent can
settle inside its mandate stays in the room."""
from __future__ import annotations
import hashlib
import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from .. import tenancy
from ..db import session_scope
from ..events import hub
from ..models import Card, CheckIn, Flow, FlowStep, Mandate, Extensyv, Membership, Ping, PingDelivery, User
from ..services import app_settings, ledger
from ..util import iso, to_utc, utcnow
from . import channels as ch
from . import delivery, ladder
from . import prefs as prefs_svc
if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime
log = logging.getLogger("extensyv.pings")
BASE_URGENCY = {"flow_proposal": ladder.LOW, "live_session": ladder.LOW,
                "outcome_ready": ladder.LOW}  # a record is a notice, not a request: digest only, never escalates
OPEN = ("pending", "acknowledged")
BATCH = 300
def needed(s: Session, org_id: str, user_id: str, kind: str) -> bool:
    """Whether this person should be pinged at all: an active, non-guest-expired member of the organization. (Whether the
    subject needs a person at all is decided where it is raised: cards go to their decider or voter, check-ins only when
    an agent has no mandate coverage, flow steps to the person they wait on, reserved approvals to the holder of the list.)"""
    u = s.get(User, user_id)
    if u is None or u.status != "active" or user_id.startswith("agent:"):
        return False
    m = s.exec(select(Membership).where(Membership.org_id == org_id, Membership.user_id == user_id,
                                        Membership.status == "active")).first()
    return m is not None
def create(user_id: str, kind: str, ref_type: str, ref_id: str, *, org_id: str, title: str, extensyv_id: str | None = None,
           path: str = "/inbox", respond_by: datetime | None = None, meta: dict[str, Any] | None = None,
           now: datetime | None = None) -> Ping | None:
    """Record a ping. One per person, kind and subject: asking twice returns the first."""
    now = to_utc(now or utcnow())
    with session_scope() as s, tenancy.as_tenant(org_id):
        if not needed(s, org_id, user_id, kind):
            return None
        existing = s.exec(select(Ping).where(Ping.user_id == user_id, Ping.kind == kind, Ping.ref_type == ref_type,
                                             Ping.ref_id == ref_id)).first()
        if existing is not None:
            return existing
        p = Ping(org_id=org_id, user_id=user_id, kind=kind, ref_type=ref_type, ref_id=ref_id, extensyv_id=extensyv_id,
                 title=title[:200], path=path, respond_by=to_utc(respond_by) if respond_by else None, created_at=now,
                 urgency=ladder.urgency_for(respond_by, now, now, base=BASE_URGENCY.get(kind, ladder.NORMAL)),
                 next_rung_at=now, meta=meta or {},
                 content_hash=hashlib.sha256(f"{kind}|{ref_type}|{ref_id}|{title}".encode()).hexdigest())
        s.add(p)
        try:
            s.commit()
        except IntegrityError:
            s.rollback()
            return s.exec(select(Ping).where(Ping.user_id == user_id, Ping.kind == kind, Ping.ref_type == ref_type,
                                             Ping.ref_id == ref_id)).first()
        s.refresh(p)
    hub.publish({"type": "ping_created", "ping_id": p.id, "kind": kind}, extensyv_id, {user_id})
    return p
# ----------------------------------------------------------------------------------------------- settling
def _target_state(s: Session, p: Ping, now: datetime) -> str | None:
    """"answered" | "acknowledged" | "expired" | None (still open), read from the thing the ping is about."""
    if p.ref_type == "card":
        c = s.get(Card, p.ref_id)
        if c is None or c.status != "pending":
            return "answered"
        if c.viewed_at:
            return "acknowledged"
    elif p.ref_type == "checkin":
        c = s.get(CheckIn, p.ref_id)
        if c is None or c.status == "answered":
            return "answered"
        if c.status in ("expired", "defaulted"):
            return "expired" if c.status == "expired" else None
    elif p.ref_type == "flow_step":
        st = s.get(FlowStep, p.ref_id)
        if st is None or st.status not in ("awaiting_human", "held"):
            return "answered"
    elif p.ref_type == "flow":
        f = s.get(Flow, p.ref_id)
        if f is None or f.status != "proposed":
            return "answered"
    elif p.ref_type == "flow_block":
        f = s.get(Flow, p.ref_id)
        if f is None or f.status != "blocked":
            return "answered"
    elif p.ref_type == "ping":  # the owner's notice settles when the subject of the ping it is about is settled
        src = s.get(Ping, p.ref_id)
        if src is None or _target_state(s, src, now) == "answered":
            return "answered"
    elif p.ref_type == "extensyv" and p.kind == "mandate_needed":
        m = s.exec(select(Mandate).where(Mandate.extensyv_id == p.ref_id, Mandate.user_id == p.user_id)).first()
        extensyv = s.get(Extensyv, p.ref_id)
        if m is None or m.locked or extensyv is None or extensyv.status not in ("setup", "locked"):
            return "answered"
    if p.respond_by and to_utc(p.respond_by) < now and p.kind in ("mandate_needed",):
        return "expired"
    return None
def _reconcile(now: datetime) -> int:
    n = 0
    with session_scope() as s:
        for p in s.exec(select(Ping).where(Ping.status.in_(OPEN)).limit(BATCH)).all():
            with tenancy.as_tenant(p.org_id):
                state = _target_state(s, p, now)
            if state == "answered":
                p.status, p.answered_at = "answered", now
            elif state == "expired":
                p.status = "expired"
            elif state == "acknowledged" and p.status == "pending":
                p.status, p.acknowledged_at = "acknowledged", now
            else:
                continue
            s.add(p)
            n += 1
        s.commit()
    return n
def _reconcile_deliveries(now: datetime) -> int:
    """A Slack or Teams message is only queued when the ping is sent: read how the integration job ended."""
    from ..models import IntegrationJob
    n = 0
    with session_scope() as s:
        for d in s.exec(select(PingDelivery).where(PingDelivery.status == "sent",
                                                   PingDelivery.channel_kind.in_(["slack", "teams"])).limit(BATCH)).all():
            job = s.get(IntegrationJob, d.provider_ref) if d.provider_ref else None
            if job is None or job.status in ("queued", "running"):
                continue
            if job.status == "done":
                d.status, d.delivered_at = "delivered", now
            else:
                d.status, d.error = "failed", (job.last_error or job.status)[:300]
            s.add(d)
            n += 1
        s.commit()
    return n
# ----------------------------------------------------------------------------------------------- acknowledging
def ack(user_id: str, ping_id: str | None = None, ref_type: str | None = None, ref_id: str | None = None) -> int:
    """The person has seen it. The ladder stops climbing. Returns how many pings were acknowledged."""
    now = utcnow()
    with session_scope() as s:
        q = select(Ping).where(Ping.user_id == user_id, Ping.status == "pending")
        q = q.where(Ping.id == ping_id) if ping_id else q.where(Ping.ref_type == ref_type, Ping.ref_id == ref_id)
        rows = s.exec(q).all()
        for p in rows:
            p.status, p.acknowledged_at = "acknowledged", now
            s.add(p)
            for d in s.exec(select(PingDelivery).where(PingDelivery.ping_id == p.id,
                                                       PingDelivery.status.in_(["sent", "delivered"]))).all():
                d.status, d.seen_at = "seen", now
                s.add(d)
        s.commit()
        return len(rows)
# ----------------------------------------------------------------------------------------------- the ladder
def _sent_channels(s: Session, p: Ping) -> set[str]:
    return {d.channel_kind for d in s.exec(select(PingDelivery).where(PingDelivery.ping_id == p.id,
                                                                      PingDelivery.rung >= 0)).all()}
async def _escalate(rt: "Runtime | None", p_id: str, now: datetime, *, reason: str) -> None:
    with session_scope() as s:
        # the transition is a conditional update, so two workers never escalate the same ping twice
        got = s.execute(update(Ping).where(Ping.id == p_id, Ping.status.in_(list(OPEN)))
                        .values(status="escalated_to_owner", escalated_at=now)).rowcount
        s.commit()
        if not got:
            return
        p = s.get(Ping, p_id)
        org_id, extensyv_id, user_id, title, kind, ref_type, ref_id, path = (
            p.org_id, p.extensyv_id, p.user_id, p.title, p.kind, p.ref_type, p.ref_id, p.path)
        with tenancy.as_tenant(org_id):
            m = s.get(Extensyv, extensyv_id) if extensyv_id else None
            owner = m.owner_id if m else None
            who = s.get(User, user_id)
            decision_id = None
            if ref_type == "card":
                c = s.get(Card, ref_id)
                decision_id = c.decision_id if c else None
        who_name = who.name if who else "Someone"
    told = False
    if owner and owner != user_id:
        told = create(owner, "escalation", "ping", p_id, org_id=org_id, extensyv_id=extensyv_id, path=path,
                      title=f"{who_name} has not answered: {title}", now=now) is not None
    if extensyv_id:
        ledger.record(extensyv_id, "ping_escalated", "system",
                      {"ping_id": p_id, "kind": kind, "ref_type": ref_type, "ref_id": ref_id, "user_id": user_id,
                       "reason": reason, "owner_told": told}, decision_id)
        hub.publish({"type": "ping_escalated", "ping_id": p_id, "decision_id": decision_id}, extensyv_id)
    if rt is not None and decision_id:  # the room is told too
        from ..services import messages
        try:
            await messages.post_system(rt, decision_id, f"{who_name} has not answered after being reached on every channel "
                                       f"they chose. {'The owner has been told.' if told else ''}".strip(),
                                       {"ping_escalated": p_id})
        except Exception:  # noqa: BLE001
            log.exception("could not tell the room about ping %s", p_id)
async def _step(rt: "Runtime | None", p_id: str, now: datetime) -> str:
    """Move one ping along. Returns what happened, for the stats."""
    with session_scope() as s:
        p = s.get(Ping, p_id)
        if p is None or p.status != "pending":
            return "skip"
        with tenancy.as_tenant(p.org_id):
            prefs = prefs_svc.get_or_default(s, p.org_id, p.user_id)
            available = ch.available_kinds(s, p.org_id, p.user_id)
        urgency = ladder.urgency_for(p.respond_by, p.created_at, now, base=BASE_URGENCY.get(p.kind, ladder.NORMAL))
        before, db_rung = p.urgency, p.rung
        if ladder.URGENCY_RANK(urgency) > ladder.URGENCY_RANK(before):
            p.rung, p.next_rung_at = 0, now  # a more urgent ladder starts from its own top
        p.urgency = urgency
        if p.respond_by and to_utc(p.respond_by) <= now:
            p.status = "expired"
            s.add(p)
            s.commit()
            return "expired"
        if prefs_svc.paused(prefs, p.extensyv_id, now):
            near = p.respond_by and (to_utc(p.respond_by) - now) <= max((to_utc(p.respond_by) - to_utc(p.created_at)) * ladder.LAST_FRACTION,
                                                                          timedelta(minutes=1))
            s.add(p)
            s.commit()
            return "escalate_paused" if near else "paused"
        if urgency == ladder.LOW:
            digested = (p.meta or {}).get("digested")
            p.digest = not digested
            s.add(p)
            s.commit()
            return "digest"
        p.digest = False
        if p.next_rung_at and to_utc(p.next_rung_at) > now:
            s.add(p)
            s.commit()
            return "wait"
        if urgency != ladder.HIGH and ladder.in_quiet(now, prefs.timezone, prefs.quiet_start, prefs.quiet_end):
            p.next_rung_at = ladder.quiet_ends_at(now, prefs.timezone, prefs.quiet_start, prefs.quiet_end)
            s.add(p)
            s.commit()
            return "quiet"
        rungs = ladder.usable_rungs(ladder.effective(prefs.per_kind, p.kind, urgency), available)
        sent = _sent_channels(s, p)
        # skip rungs whose channels all went out already (a ladder restarted at a higher urgency)
        while p.rung < len(rungs) and not [c for c in rungs[p.rung]["channels"] if c not in sent]:
            p.rung += 1
        if p.rung >= len(rungs):
            s.add(p)
            s.commit()
            return "escalate_ladder"
        rung = rungs[p.rung]
        channels = [c for c in rung["channels"] if c not in sent]
        index, wait = p.rung, rung["wait"]
        next_at = now + ladder.capped_wait(wait, now, p.respond_by, app_settings.for_org(p.org_id, "ping_escalation_minutes_max"))
        s.rollback()  # discard the in-memory edits above; the claim below is the one write that counts
        claimed = s.execute(update(Ping).where(Ping.id == p_id, Ping.status == "pending", Ping.rung == db_rung)
                            .values(rung=index + 1, next_rung_at=next_at, urgency=urgency, digest=False)).rowcount
        s.commit()
        if not claimed:  # another worker took this rung
            return "wait"
    results = [await delivery.send(p_id, c, index) for c in channels]
    if all(r.status == "failed" for r in results):  # nothing got through: do not wait, try the next rung now
        with session_scope() as s:
            p = s.get(Ping, p_id)
            p.next_rung_at = now
            s.add(p)
            s.commit()
    return "sent"
async def advance(rt: "Runtime | None", now: datetime | None = None) -> dict[str, int]:
    """One scheduler pass."""
    now = to_utc(now or utcnow())
    stats: dict[str, int] = {"sent": 0, "escalated": 0, "expired": 0, "digests": 0}
    _reconcile(now)
    _reconcile_deliveries(now)
    with session_scope() as s:
        ids = [p.id for p in s.exec(select(Ping).where(Ping.status == "pending").order_by(Ping.created_at).limit(BATCH)).all()]
    for pid in ids:
        try:
            what = await _step(rt, pid, now)
            if what == "sent":
                stats["sent"] += 1
            elif what == "expired":
                stats["expired"] += 1
            elif what in ("escalate_ladder", "escalate_paused"):
                await _escalate(rt, pid, now, reason="the ladder ran out" if what == "escalate_ladder"
                                else "the person paused notifications and the time is almost up")
                stats["escalated"] += 1
        except Exception:  # noqa: BLE001 - one ping's trouble must not stop the others
            log.exception("could not advance ping %s", pid)
    stats["digests"] = await _digests(now)
    return stats
async def _digests(now: datetime) -> int:
    """Once a day, at the time the person chose, one message that lists their low-urgency pings."""
    sent = 0
    with session_scope() as s:
        by_user: dict[tuple[str, str], list[Ping]] = {}
        for p in s.exec(select(Ping).where(Ping.status == "pending", Ping.digest == True)).all():  # noqa: E712
            by_user.setdefault((p.org_id, p.user_id), []).append(p)
    for (org_id, user_id), pings in by_user.items():
        with session_scope() as s, tenancy.as_tenant(org_id):
            prefs = prefs_svc.get_or_default(s, org_id, user_id)
            available = ch.available_kinds(s, org_id, user_id)
            at = ladder.parse_hhmm(prefs.digest_at)
            today, local_time = ladder.local_date_and_time(now, prefs.timezone)
            if at and local_time < at:
                continue
            start_of_day = datetime.fromisoformat(today).replace(tzinfo=ladder.zone(prefs.timezone)).astimezone(to_utc(now).tzinfo)
            if s.exec(select(PingDelivery.id).where(PingDelivery.user_id == user_id, PingDelivery.rung == -1,
                                                    PingDelivery.sent_at >= start_of_day)).first():
                continue  # already sent today
            tz = prefs.timezone
        await delivery.send_digest(user_id, org_id, pings, "email" if "email" in available else "in_app", tz)
        with session_scope() as s:
            for p in pings:
                row = s.get(Ping, p.id)
                row.digest, row.meta = False, {**(row.meta or {}), "digested": iso(now)}
                s.add(row)
            s.commit()
        sent += 1
    return sent
def ping_out(p: Ping, deliveries: list[PingDelivery] | None = None) -> dict[str, Any]:
    return {"id": p.id, "kind": p.kind, "title": p.title, "path": p.path, "urgency": p.urgency, "status": p.status,
            "respond_by": iso(p.respond_by), "created_at": iso(p.created_at), "ref_type": p.ref_type, "ref_id": p.ref_id,
            "extensyv_id": p.extensyv_id, "rung": p.rung, "digest": p.digest, "acknowledged_at": iso(p.acknowledged_at),
            "escalated_at": iso(p.escalated_at),
            "deliveries": [delivery.delivery_out(d) for d in deliveries or []]}
