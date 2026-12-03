"""Prioritization: agents score every item 1-5 with reasons; a weighted Borda count ranks the items (the decider's
ranking weighs `decider_weight`, default Settings.format_decider_weight); a greedy pass by score/cost funds items
within the budget. The decider approves the outcome."""
from __future__ import annotations

from typing import Any

from ...agents.format_schemas import FormatTask
from . import outcomes
from .engine import Engine, add_entry, advocates


def aggregate(items: list[dict], scores: dict[str, dict[str, int]], *, decider_id: str | None = None,
              decider_weight: float = 2.0, budget: float | None = None) -> dict[str, Any]:
    """`scores`: user id -> item id -> score (1-5). Each agent's ranking (by score, ties in item order) gives
    n-1..0 Borda points, multiplied by the agent's weight. Then fund greedily by points per dollar."""
    ids = [i["id"] for i in items]
    order = {iid: n for n, iid in enumerate(ids)}
    n = len(ids)
    points = {iid: 0.0 for iid in ids}
    for uid, by_item in scores.items():
        weight = decider_weight if uid == decider_id else 1.0
        ranking = sorted(ids, key=lambda i: (-by_item.get(i, 0), order[i]))
        for rank, iid in enumerate(ranking):
            points[iid] += weight * (n - 1 - rank)
    means = {iid: (sum(s.get(iid, 0) for s in scores.values()) / len(scores) if scores else 0.0) for iid in ids}
    ranked_ids = sorted(ids, key=lambda i: (-points[i], -means[i], order[i]))
    by_id = {i["id"]: i for i in items}
    funded: list[str] = []
    spent = 0.0
    if budget is None:
        funded = list(ranked_ids)
        spent = sum(float(by_id[i].get("cost") or 0) for i in ids)
    else:
        def value(iid: str) -> float:
            cost = float(by_id[iid].get("cost") or 0)
            return float("inf") if cost == 0 else points[iid] / cost
        for iid in sorted(ranked_ids, key=lambda i: (-value(i), ranked_ids.index(i))):
            cost = float(by_id[iid].get("cost") or 0)
            if points[iid] <= 0 and cost > 0:
                continue  # nobody ranked it above anything: do not spend on it
            if spent + cost <= budget + 1e-9:
                funded.append(iid)
                spent += cost
        funded.sort(key=ranked_ids.index)
    ranked = [{"rank": r, "item_id": iid, "label": by_id[iid]["label"], "cost": by_id[iid].get("cost"),
               "points": round(points[iid], 2), "mean_score": round(means[iid], 2), "funded": iid in funded}
              for r, iid in enumerate(ranked_ids, 1)]
    return {"ranked": ranked, "funded": funded, "budget": budget, "total_cost": round(spent, 2),
            "remaining": round(budget - spent, 2) if budget is not None else None,
            "decider_weight": decider_weight}


async def run(eng: Engine) -> None:
    mid = eng.extensyv_id
    ctx = eng.ctx()
    st = eng.station("scores")
    users = advocates(ctx)
    outs = await eng.each(ctx, users, lambda u: st.run(FormatTask(user_id=u, round=0), ctx))
    labels = {i["id"]: i["label"] for i in ctx.config.get("items", [])}
    for u in users:
        out = outs.get(u)
        if out is None:
            continue
        add_entry(mid, u, "scores", "; ".join(f"{labels.get(s.item_id, s.item_id)}: {s.score}" for s in out.scores),
                  out.model_dump(), round=0)
        await eng.pause()
    weight = float(ctx.config.get("decider_weight") or eng.rt.settings.format_decider_weight)
    result = aggregate(ctx.config.get("items", []), {u: {s.item_id: s.score for s in o.scores} for u, o in outs.items()},
                       decider_id=ctx.decider_id, decider_weight=weight, budget=ctx.config.get("budget"))
    reasons: dict[str, list[dict]] = {}
    for u, o in outs.items():
        for s in o.scores:
            reasons.setdefault(s.item_id, []).append({"user_id": u, "name": ctx.name(u), "score": s.score,
                                                       "reason": s.reason})
    for row in result["ranked"]:
        row["reasons"] = reasons.get(row["item_id"], [])
    top = result["ranked"][0]["label"] if result["ranked"] else "nothing"
    summary = (f"{top} ranks first. {len(result['funded'])} of {len(result['ranked'])} items funded"
               + (f" within the {result['budget']:,.0f} budget." if result["budget"] is not None else "."))
    add_entry(mid, "system", "ranking", summary, result, actor_kind="system", round=1)
    outcomes.save(mid, "ranking", {"summary": summary, "decider_id": ctx.decider_id, **result},
                  approver_id=ctx.decider_id)
