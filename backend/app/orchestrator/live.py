"""'Needs a live conversation': some disagreements are between people, and more agent rounds will not settle them.
In the decision protocol the orchestrator recommends a short live conversation when, from the second iteration on,
the agents have not converged and the strongest objections repeat the previous iteration's, or when an agent flags
interpersonal conflict (`needs_live_conversation` on a proposal or objection). The recommendation is posted to the
room, ledgered, published live and emitted as the `live_meeting_requested` hook (integrations book the slot)."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from ..agents.base import DeliberationContext
from ..agents.schemas import ConvergenceOutput
from ..events import hub
from ..services import hooks, ledger

if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime


def suggested_minutes(attendees: int) -> int:
    return max(15, min(30, 15 + 5 * max(0, attendees - 2)))


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def assess(ctx: DeliberationContext, conv: ConvergenceOutput) -> dict[str, Any] | None:
    """The recommendation for this iteration, or None."""
    if conv.converged:
        return None
    flagged: list[tuple[str, str]] = []
    for uid, p in ctx.latest_positions().items():
        if p.needs_live_conversation:
            flagged.append((uid, p.live_conversation_reason or "interpersonal conflict"))
    current = [m for m in ctx.messages if m.iteration == ctx.iteration and m.kind == "objection"
               and m.actor_kind == "agent"]
    for m in current:
        if m.meta.get("needs_live_conversation"):
            flagged.append((m.actor_id.removeprefix("agent:"), m.meta.get("live_conversation_reason") or
                            "interpersonal conflict"))
    previous = {_norm(m.content) for m in ctx.messages if m.iteration == ctx.iteration - 1
                and m.kind == "objection" and m.actor_kind == "agent"}
    repeated = [m for m in current if _norm(m.content) in previous] if ctx.iteration >= 2 else []
    if not flagged and not repeated:
        return None
    attendees: list[str] = [ctx.decider_id]
    for uid in [u for u, _ in flagged] + [m.actor_id.removeprefix("agent:") for m in repeated]:
        if uid not in attendees:
            attendees.append(uid)
    for f in conv.factions:
        for uid in f.user_ids:
            if uid not in attendees and len(conv.factions) > 1:
                attendees.append(uid)
    if repeated:
        reason = (f"After {ctx.iteration} iterations the agents still disagree and the strongest objections repeat; "
                  "a short live conversation will settle this faster than another round.")
    else:
        reason = flagged[0][1]
    agenda = [f"Decide: {ctx.decision_title}"]
    agenda += [f"Unresolved objection from {ctx.name(m.actor_id.removeprefix('agent:'))}'s side: {m.content}"
               for m in repeated[:3]]
    agenda += [f"{ctx.name(u)}'s agent: {r}" for u, r in flagged[:2]]
    agenda.append("Agree the outcome and who records it in Extensyv")
    return {"reason": reason, "attendee_ids": attendees, "suggested_minutes": suggested_minutes(len(attendees)),
            "agenda": agenda, "repeated": bool(repeated), "flagged_by": [u for u, _ in flagged]}


def request(extensyv_id: str, decision_id: str | None, reason: str, minutes: int, attendee_ids: list[str],
            agenda: list[str], actor_id: str = "system") -> None:
    """Ledger, publish and emit `live_meeting_requested` (the integrations workstream books a calendar slot)."""
    data = {"reason": reason, "suggested_minutes": minutes, "attendee_ids": attendee_ids, "agenda": agenda}
    ledger.record(extensyv_id, "live_meeting_requested", actor_id, data, decision_id)
    hub.publish({"type": "live_conversation_recommended", "decision_id": decision_id, **data}, extensyv_id)
    hooks.emit("live_meeting_requested", extensyv_id=extensyv_id, decision_id=decision_id, reason=reason,
               suggested_minutes=minutes, attendee_ids=attendee_ids, agenda=agenda)


async def maybe_recommend(rt: "Runtime", ctx: DeliberationContext, conv: ConvergenceOutput) -> dict | None:
    """Once per decision: post the recommendation to the room and request the live meeting."""
    if any(m.meta.get("live_conversation") for m in ctx.messages if m.actor_kind == "system"):
        return None
    rec = assess(ctx, conv)
    if rec is None:
        return None
    from ..services import messages
    names = ", ".join(ctx.name(u) for u in rec["attendee_ids"])
    await messages.post_system(rt, ctx.decision_id,
                               f"Recommendation: a {rec['suggested_minutes']}-minute live conversation with {names}. "
                               f"{rec['reason']}", {"live_conversation": rec})
    request(ctx.extensyv_id, ctx.decision_id, rec["reason"], rec["suggested_minutes"], rec["attendee_ids"],
            rec["agenda"])
    return rec

MAX_REASON = 500


async def request_by_person(rt: "Runtime", extensyv_id: str, decision_id: str | None, user_id: str, reason: str) -> dict[str, Any]:
    """A participant asks for a live conversation. It is recorded like the agents' request, with the person as the actor, so
    the two can be told apart. The reason is the person's own words: sealed in the ledger with their key, and not repeated in
    the room. The hook carries it to the people invited and to the calendar, as the agents' reason does.
    An informed participant may ask too: wanting to talk is not a deliberation role."""
    from sqlmodel import select
    from .. import crypto
    from ..db import session_scope
    from ..models import Decision, LedgerEvent, Mandate, Extensyv, User
    from ..services import messages
    from ..services.errors import Conflict, Invalid, NotFound
    reason = (reason or "").strip()
    if not reason:
        raise Invalid("Say why a live conversation is needed. The people invited will see it.")
    if len(reason) > MAX_REASON:
        raise Invalid(f"Keep the reason under {MAX_REASON} characters.")
    with session_scope() as s:
        extensyv = s.get(Extensyv, extensyv_id)
        mandates = list(s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id)).all()) if extensyv else []
        if extensyv is None or user_id not in {m.user_id for m in mandates}:
            raise NotFound("Extensyv not found")
        if extensyv.status == "closed":
            raise Conflict("This Extensyv is closed. Start a new one, or arrange the conversation yourselves.")
        decision = s.get(Decision, decision_id) if decision_id else None
        if decision_id and (decision is None or decision.extensyv_id != extensyv_id):
            raise NotFound("Decision not found")
        again = s.exec(select(LedgerEvent.id).where(
            LedgerEvent.extensyv_id == extensyv_id, LedgerEvent.event_type == "live_meeting_requested",
            LedgerEvent.actor_id == user_id,
            (LedgerEvent.decision_id == decision_id) if decision_id else LedgerEvent.decision_id.is_(None))).first()
        if again:
            raise Conflict("You have already asked for a live conversation about this. The people invited have the request.")
        attendees = [user_id] + [m.user_id for m in mandates if m.authority_level != "informed" and m.user_id != user_id]
        who = s.get(User, user_id)
        name = who.name if who else user_id
        title = decision.title if decision else extensyv.title
    minutes = suggested_minutes(len(attendees))
    agenda = [f"Requested by {name}", f"Decide: {title}", "Agree the outcome and who records it in Extensyv"]
    ledger.record(extensyv_id, "live_meeting_requested", user_id,
                  {"reason": crypto.seal(user_id, reason), "suggested_minutes": minutes, "attendee_ids": attendees,
                   "agenda": agenda}, decision_id)
    hub.publish({"type": "live_conversation_recommended", "decision_id": decision_id, "suggested_minutes": minutes,
                 "attendee_ids": attendees, "agenda": agenda, "requested_by": user_id}, extensyv_id)
    hooks.emit("live_meeting_requested", extensyv_id=extensyv_id, decision_id=decision_id, reason=reason,
               suggested_minutes=minutes, attendee_ids=attendees, agenda=agenda)
    if decision_id:
        await messages.post_system(rt, decision_id, f"{name} asked for a {minutes}-minute live conversation. "
                                   "The people invited have been told why.", {"live_conversation_by": user_id})
    return {"suggested_minutes": minutes, "attendee_ids": attendees}
