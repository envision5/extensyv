"""Retrospective: each agent lists what went well, what went badly and what to change (from its person's mandate and
posted notes); a neutral step clusters each column into themes; the top "change" themes become proposed action
items."""
from __future__ import annotations

from ...agents.format_schemas import FormatTask, ThemeInput
from . import outcomes
from .engine import Engine, add_entry, advocates

COLUMNS = ("went_well", "went_badly", "change")


async def run(eng: Engine) -> None:
    mid = eng.extensyv_id
    ctx = eng.ctx()
    st = eng.station("retro")
    users = advocates(ctx)
    outs = await eng.each(ctx, users, lambda u: st.run(FormatTask(user_id=u, round=0), ctx))
    for u in users:
        out = outs.get(u)
        if out is None:
            continue
        text = " | ".join(f"{c.replace('_', ' ')}: {'; '.join(getattr(out, c))}" for c in COLUMNS if getattr(out, c))
        add_entry(mid, u, "retro", text, out.model_dump(), round=0)
        await eng.pause()
    ctx = eng.ctx()
    themes = {}
    for col in COLUMNS:
        items = [{"user_id": u, "text": t} for u, o in outs.items() for t in getattr(o, col)]
        res = await eng.station("themes").run(ThemeInput(column=col, items=items), ctx) if items else None
        themes[col] = [t.model_dump() for t in res.themes] if res else []
    add_entry(mid, "system", "themes", f"{sum(len(v) for v in themes.values())} themes.", themes,
              actor_kind="system", round=1)
    proposals = []
    for t in themes["change"][:3]:
        owner = t["supporters"][0] if len(t["supporters"]) == 1 else None
        proposals.append({"title": t["label"], "detail": "Proposed by the retro: " + "; ".join(t["items"])[:500],
                          "owner_id": owner, "due_in_days": 14, "format": "retro"})
    created = eng.propose_actions(proposals)
    outcomes.save(mid, "retro", {"period": ctx.config.get("period", ""), "themes": themes,
                                 "action_item_ids": list(dict.fromkeys(
                                     outcomes.payload_of(mid).get("action_item_ids", []) + created)),
                                 "names": {u: ctx.name(u) for u in outs}})
