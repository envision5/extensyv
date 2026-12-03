"""Status / standup: each agent compiles its person's update (posted text, open action items, recent activity,
check-ins), blockers and asks; a neutral digest lists highlights, blockers with owners, decisions needed (each can
be promoted to a decision) and proposed action items. Posting an update after the digest re-runs it."""
from __future__ import annotations

from ...agents.format_schemas import DigestInput, FormatTask
from . import outcomes
from .engine import Engine, add_entry, advocates


async def run(eng: Engine) -> None:
    mid = eng.extensyv_id
    ctx = eng.ctx()
    users = advocates(ctx)
    st = eng.station("status")
    outs = await eng.each(ctx, users, lambda u: st.run(FormatTask(user_id=u, round=0), ctx))
    updates = []
    for u in users:
        out = outs.get(u)
        if out is None:
            continue
        add_entry(mid, u, "status", out.summary, out.model_dump(), round=0)
        updates.append({"user_id": u, "name": ctx.name(u), "posted": bool(ctx.inputs.get(u, {}).get("updates")),
                        **out.model_dump()})
        await eng.pause()
    ctx = eng.ctx()
    digest = await eng.station("digest").run(DigestInput(updates=updates), ctx)
    add_entry(mid, "system", "digest", digest.summary, digest.model_dump(), actor_kind="system", round=1)
    created = eng.propose_actions([{**a.model_dump(), "format": "status"} for a in digest.action_items])
    outcomes.save(mid, "digest", {
        **digest.model_dump(), "period": ctx.config.get("period", ""),
        "updates": [{"user_id": u["user_id"], "name": u["name"], "posted": u["posted"], "summary": u["summary"],
                     "asks": u["asks"]} for u in updates],
        "action_item_ids": list(dict.fromkeys(outcomes.payload_of(mid).get("action_item_ids", []) + created)),
    })
