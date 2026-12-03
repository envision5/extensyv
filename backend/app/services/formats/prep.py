"""Conversation prep for 1:1s, feedback and conflicts. Extensyv does not replace these conversations: each agent
prepares its person's talking points PRIVATELY, a neutral step builds a shared agenda from neutral topic names only
(no mandate content), and a 15-30 minute live conversation is requested (`live_meeting_requested`). Afterwards the
owner records notes and action items (POST /notes)."""
from __future__ import annotations

from ...agents.format_schemas import AgendaInput, FormatTask
from ...orchestrator import live
from . import outcomes
from .engine import Engine, add_entry, advocates


async def run(eng: Engine) -> None:
    mid = eng.extensyv_id
    ctx = eng.ctx()
    st = eng.station("prep")
    users = advocates(ctx)
    outs = await eng.each(ctx, users, lambda u: st.run(FormatTask(user_id=u, round=0), ctx))
    for u in users:
        out = outs.get(u)
        if out is None:
            continue
        add_entry(mid, u, "talking_points", "\n".join(out.talking_points),
                  {"talking_points": out.talking_points, "desired_outcome": out.desired_outcome},
                  round=0, visibility="private")
    topics = [t for o in outs.values() for t in o.shared_topics]
    kind = ctx.config.get("kind", "1:1")
    topic = ctx.config.get("topic") or ctx.objective or ctx.title
    ctx = eng.ctx()
    agenda = await eng.station("agenda").run(
        AgendaInput(kind=kind, topic=topic, topics=topics, participants=[ctx.name(u) for u in ctx.mandates]), ctx)
    attendees = list(ctx.mandates)
    add_entry(mid, "system", "agenda", "; ".join(i.topic for i in agenda.agenda), agenda.model_dump(),
              actor_kind="system", round=1)
    reason = f"A {kind} conversation needs the people, not their agents."
    eng.system(f"Extensyv prepared each person privately and suggests a {agenda.suggested_minutes}-minute live "
               "conversation with the shared agenda. Record notes and action items here afterwards.",
               {"live_conversation": True}, round=1)
    outcomes.save(mid, "agenda", {"kind": kind, "topic": topic, "agenda": [i.model_dump() for i in agenda.agenda],
                                  "suggested_minutes": agenda.suggested_minutes, "ground_rules": agenda.ground_rules,
                                  "attendee_ids": attendees, "notes": []})
    live.request(mid, None, reason, agenda.suggested_minutes, attendees, [i.topic for i in agenda.agenda])
