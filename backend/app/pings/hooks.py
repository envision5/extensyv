"""Where pings come from: the domain events that mean a person has to act. Each handler only records a ping and returns;
the scheduler (`engine.advance`) does the sending. `needed` and the call sites decide who is asked, so an agent that can
settle something inside its mandate never produces a ping."""
from __future__ import annotations
from datetime import datetime, timedelta
from typing import Any
from sqlmodel import select
from ..db import session_scope
from ..models import Card, CheckIn, Decision, Flow, FlowStep, Mandate, Extensyv, User
from ..services import hooks
from ..util import to_utc, utcnow
from . import engine
def _parse(raw: str | None) -> datetime | None:
    try:
        return to_utc(datetime.fromisoformat(raw.replace("Z", "+00:00"))) if raw else None
    except ValueError:
        return None
def on_card_created(card_id: str, **_: Any) -> None:
    with session_scope() as s:
        card = s.get(Card, card_id)
        if card is None:
            return
        d, m = s.get(Decision, card.decision_id), s.get(Extensyv, card.extensyv_id)
        vote = bool(card.payload.get("vote"))
        respond_by = (_parse(card.payload.get("closes_at")) if vote else None) or d.deadline
        args = dict(org_id=m.org_id, extensyv_id=m.id, path=f"/inbox?item=card-{card.id}", respond_by=respond_by,
                    title=f"{'Vote' if vote else 'Decision'} needed: {d.title}")
        user_id = card.user_id
    engine.create(user_id, "vote" if vote else "decision_card", "card", card_id, **args)
def on_checkin_created(checkin_id: str, **_: Any) -> None:
    with session_scope() as s:
        c = s.get(CheckIn, checkin_id)
        if c is None:
            return
        args = dict(org_id=c.org_id, extensyv_id=c.extensyv_id, path=f"/inbox?item=checkin-{c.id}", respond_by=c.wait_until,
                    title=f"Your agent has a question: {c.question[:120]}")
        user_id = c.user_id
    engine.create(user_id, "checkin", "checkin", checkin_id, **args)
def _step_ctx(step_id: str) -> tuple[FlowStep, Flow, Extensyv] | None:
    with session_scope() as s:
        st = s.get(FlowStep, step_id)
        if st is None:
            return None
        flow = s.get(Flow, st.flow_id)
        return st, flow, s.get(Extensyv, flow.extensyv_id)
def on_flow_step_awaiting(step_id: str, user_id: str | None = None, **_: Any) -> None:
    ctx = _step_ctx(step_id)
    if ctx is None:
        return
    st, flow, m = ctx
    engine.create(user_id or st.owner_id or m.owner_id, "flow_step", "flow_step", step_id, org_id=flow.org_id, extensyv_id=m.id,
                  path=f"/extensyvs/{m.id}/flow", respond_by=st.due_at, title=f"Waiting on you: {st.title}")
def on_flow_step_held(step_id: str, **_: Any) -> None:
    ctx = _step_ctx(step_id)
    if ctx is None:
        return
    st, flow, m = ctx
    for uid in (st.hold or {}).get("approvers", []) or [st.owner_id or m.owner_id]:
        engine.create(uid, "reserved_approval", "flow_step", step_id, org_id=flow.org_id, extensyv_id=m.id,
                      path=f"/extensyvs/{m.id}/flow", respond_by=st.due_at, title=f"Approve, or do it yourself: {st.title}")
def on_flow_proposed(flow_id: str, **_: Any) -> None:
    with session_scope() as s:
        flow = s.get(Flow, flow_id)
        m = s.get(Extensyv, flow.extensyv_id) if flow else None
        d = s.get(Decision, flow.decision_id) if flow and flow.decision_id else None
        if flow is None or m is None:
            return
        who = {m.owner_id} | ({d.decider_id} if d else set())
        org_id, extensyv_id, title = flow.org_id, m.id, flow.title or m.title
    for uid in sorted(who):
        engine.create(uid, "flow_proposal", "flow", flow_id, org_id=org_id, extensyv_id=extensyv_id,
                      path=f"/extensyvs/{extensyv_id}/flow", title=f"A follow-through plan is ready: {title}")
def on_flow_blocked(flow_id: str, **_: Any) -> None:
    with session_scope() as s:
        flow = s.get(Flow, flow_id)
        m = s.get(Extensyv, flow.extensyv_id) if flow else None
        if flow is None or m is None:
            return
        org_id, owner, title = flow.org_id, m.owner_id, flow.title or m.title
        extensyv_id = m.id
    engine.create(owner, "flow_step", "flow_block", flow_id, org_id=org_id, extensyv_id=extensyv_id,
                  path=f"/extensyvs/{extensyv_id}/flow", title=f"A step failed and the plan is blocked: {title}")
def on_flow_step_overdue(step_id: str, **_: Any) -> None:
    ctx = _step_ctx(step_id)
    if ctx is None:
        return
    st, flow, m = ctx
    with session_scope() as s:
        who = s.get(User, st.owner_id) if st.owner_id else None
    if st.owner_id and st.owner_id != m.owner_id:
        engine.create(m.owner_id, "escalation", "flow_step", step_id, org_id=flow.org_id, extensyv_id=m.id,
                      path=f"/extensyvs/{m.id}/flow", title=f"{who.name if who else 'Someone'} is late on: {st.title}")
def on_extensyv_created(extensyv_id: str, **_: Any) -> None:
    from ..services import extensyvs as extensyv_svc
    with session_scope() as s:
        m = s.get(Extensyv, extensyv_id)
        if m is None:
            return
        people = [x.user_id for x in s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id)).all() if x.user_id != m.owner_id]
        org_id, title, start = m.org_id, m.title, m.start_time
        # Who can start from their last mandate instead of writing one from scratch. The ping says which it is:
        # "set" and "confirm" are very different asks, and the whole point of carrying a mandate is that the second
        # one costs a click. Asking someone to "set" it when a draft is waiting is what makes it feel like a chore.
        reuse = {uid for uid in people if extensyv_svc.has_previous_mandate(s, extensyv_id, uid)}
    for uid in people:
        engine.create(uid, "mandate_needed", "extensyv", extensyv_id, org_id=org_id, extensyv_id=extensyv_id,
                      path=f"/extensyvs/{extensyv_id}/mandate", respond_by=start,
                      title=(f"Confirm your mandate: {title} (your last one is ready to reuse)" if uid in reuse
                             else f"Set your mandate: {title}"))
def on_live_meeting_requested(extensyv_id: str, attendee_ids: list[str] | None = None, reason: str = "", **_: Any) -> None:
    with session_scope() as s:
        m = s.get(Extensyv, extensyv_id)
        if m is None:
            return
        org_id, title = m.org_id, m.title
    for uid in attendee_ids or []:
        engine.create(uid, "live_session", "extensyv", extensyv_id, org_id=org_id, extensyv_id=extensyv_id,
                      path=f"/extensyvs/{extensyv_id}", respond_by=utcnow() + timedelta(days=7),
                      title=f"A short live conversation is recommended: {title}")
def on_extensyv_closed(extensyv_id: str, **_: Any) -> None:
    """A closed space has to tell its people what it produced. Otherwise the decision exists and nobody knows.

    Everyone who took part gets one digest-level notice naming what was settled and linking to the record. It is a
    notice, not a request: low urgency, no deadline, so it never climbs the ladder at anybody.
    """
    with session_scope() as s:
        m = s.get(Extensyv, extensyv_id)
        if m is None:
            return
        people = {x.user_id for x in s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id)).all()}
        people.add(m.owner_id)
        decided = [d for d in s.exec(select(Decision).where(Decision.extensyv_id == extensyv_id)).all()
                   if d.status == "decided"]
        title, org_id = m.title, m.org_id
        # One line per settled decision: the question, then what it settled on.
        lines = []
        for d in decided:
            label = next((o.get("label", "") for o in (d.options or []) if o.get("id") == d.chosen_option_id), "")
            lines.append(f"{d.title} — {label}" if label else d.title)
        pending = [d.title for d in s.exec(select(Decision).where(Decision.extensyv_id == extensyv_id)).all()
                   if d.status in ("escalated", "open", "converging")]
    if not lines:
        summary = f"Nothing was settled in \u201c{title}\u201d. The record says what each agent argued."
    elif len(lines) == 1:
        summary = lines[0]
    else:
        summary = f"{len(lines)} decisions settled in \u201c{title}\u201d: " + "; ".join(lines[:3])
    for uid in sorted(people):
        engine.create(uid, "outcome_ready", "extensyv", extensyv_id, org_id=org_id, extensyv_id=extensyv_id,
                      path=f"/extensyvs/{extensyv_id}/outcome", title=summary,
                      meta={"decisions": lines, "unsettled": pending})


def subscribe() -> None:
    hooks.subscribe("card_created", on_card_created)
    hooks.subscribe("checkin_created", on_checkin_created)
    hooks.subscribe("flow_step_awaiting", on_flow_step_awaiting)
    hooks.subscribe("flow_step_held", on_flow_step_held)
    hooks.subscribe("flow_proposed", on_flow_proposed)
    hooks.subscribe("flow_blocked", on_flow_blocked)
    hooks.subscribe("flow_step_overdue", on_flow_step_overdue)
    hooks.subscribe("extensyv_created", on_extensyv_created)
    hooks.subscribe("extensyv_closed", on_extensyv_closed)
    hooks.subscribe("live_meeting_requested", on_live_meeting_requested)
