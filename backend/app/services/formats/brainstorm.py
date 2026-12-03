"""Brainstorm / problem solving: R0 sealed ideas, R1 reveal, R2 build-on and critique, R3 neutral clustering into a
shortlist of 3-6 options with supporters and risks. The owner can promote the shortlist to a decision."""
from __future__ import annotations

from ...agents.format_schemas import ClusterInput, FormatTask
from . import outcomes
from .engine import Engine, add_entry, advocates


async def run(eng: Engine) -> None:
    mid = eng.extensyv_id
    # ---- R0: sealed ideas
    ctx = eng.ctx()
    users = advocates(ctx)
    st = eng.station("ideas")
    ideas = await eng.each(ctx, users, lambda u: st.run(FormatTask(user_id=u, round=0), ctx))
    n = 0
    for u in users:
        out = ideas.get(u)
        if out is None:
            continue
        rows = []
        for idea in out.ideas:
            n += 1
            rows.append({"id": f"i-{n}", **idea.model_dump()})
        add_entry(mid, u, "ideas", "; ".join(i["label"] for i in rows), {"ideas": rows}, round=0, visibility="sealed")
    # ---- R1: reveal together
    revealed = eng.reveal("ideas", 0)
    eng.system(f"{revealed} agents' ideas are revealed together ({n} ideas).", {"round": 1}, round=1)
    await eng.pause()
    # ---- R2: build on and critique
    ctx = eng.ctx()
    st = eng.station("critique")
    crits = await eng.each(ctx, advocates(ctx), lambda u: st.run(FormatTask(user_id=u, round=2), ctx))
    for u, out in crits.items():
        if out.items:
            text = "; ".join(f"{c.kind} {c.idea_id}: {c.text}" for c in out.items)
            add_entry(mid, u, "critique", text, out.model_dump(), round=2)
        await eng.pause()
    # ---- R3: neutral clustering and shortlist
    ctx = eng.ctx()
    all_ideas = [{**i, "user_id": e["user_id"]} for e in ctx.of_kind("ideas") for i in e["payload"]["ideas"]]
    all_crits = [{**c, "user_id": e["user_id"]} for e in ctx.of_kind("critique") for c in e["payload"]["items"]]
    if not all_ideas:
        eng.system("No ideas were produced, so there is no shortlist.", round=3)
        return
    cl = await eng.station("cluster").run(ClusterInput(ideas=all_ideas, critiques=all_crits,
                                                       min_options=min(3, len(all_ideas))), ctx)
    add_entry(mid, "system", "cluster", cl.summary, cl.model_dump(), actor_kind="system", round=3)
    flags = [{"user_id": u, "reason": o.live_conversation_reason} for u, o in crits.items()
             if o.needs_live_conversation]
    outcomes.save(mid, "shortlist", {
        "problem": ctx.config.get("problem", ""), "summary": cl.summary,
        "options": [o.model_dump() for o in cl.options],
        "supporter_names": {u: ctx.name(u) for o in cl.options for u in o.supporters},
        "idea_count": len(all_ideas), "live_conversation_flags": flags,
    })
