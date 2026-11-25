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
    agenda.append("Agree the outcome and who records it in Meenoe")
    return {"reason": reason, "attendee_ids": attendees, "suggested_minutes": suggested_minutes(len(attendees)),
            "agenda": agenda, "repeated": bool(repeated), "flagged_by": [u for u, _ in flagged]}


def request(meenoe_id: str, decision_id: str | None, reason: str, minutes: int, attendee_ids: list[str],
            agenda: list[str], actor_id: str = "system") -> None:
    """Ledger, publish and emit `live_meeting_requested` (the integrations workstream books a calendar slot)."""
    data = {"reason": reason, "suggested_minutes": minutes, "attendee_ids": attendee_ids, "agenda": agenda}
    ledger.record(meenoe_id, "live_meeting_requested", actor_id, data, decision_id)
    hub.publish({"type": "live_conversation_recommended", "decision_id": decision_id, **data}, meenoe_id)
    hooks.emit("live_meeting_requested", meenoe_id=meenoe_id, decision_id=decision_id, reason=reason,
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
    request(ctx.meenoe_id, ctx.decision_id, rec["reason"], rec["suggested_minutes"], rec["attendee_ids"],
            rec["agenda"])
    return rec
