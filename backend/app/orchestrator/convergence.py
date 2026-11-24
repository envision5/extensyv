"""Convergence detector (v0.1 rule, intentionally simple and replaceable).

converged  <=>  mean pairwise cosine similarity of the agents' option rankings > threshold
                AND every agent has the same top choice
                AND no agent has flagged a red line on that leading option.

Rankings become Borda vectors (best option scores n, worst scores 1, unranked 0) before the cosine.
"""
from __future__ import annotations

import math
from itertools import combinations

from ..agents.schemas import ConvergenceInput, ConvergenceOutput, Faction


def borda_vector(ranking: list[str], option_ids: list[str]) -> list[float]:
    n = len(option_ids)
    pos = {oid: i for i, oid in enumerate(r for r in ranking if r in option_ids)}
    return [float(n - pos[oid]) if oid in pos else 0.0 for oid in option_ids]


def cosine(a: list[float], b: list[float]) -> float:
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return 0.0 if not na or not nb else sum(x * y for x, y in zip(a, b)) / (na * nb)


def evaluate(inp: ConvergenceInput, threshold: float = 0.85) -> ConvergenceOutput:
    ids = inp.option_ids
    if not inp.positions or not ids:
        return ConvergenceOutput(converged=False, score=0.0, reason="No positions to compare.")
    vectors = {p.user_id: borda_vector(p.ranking, ids) for p in inp.positions}
    pairs = list(combinations(vectors.values(), 2))
    score = round(sum(cosine(a, b) for a, b in pairs) / len(pairs), 3) if pairs else 1.0

    top = {p.user_id: next((o for o in p.ranking if o in ids), ids[0]) for p in inp.positions}
    totals = [sum(v[i] for v in vectors.values()) for i in range(len(ids))]
    leader = ids[max(range(len(ids)), key=lambda i: (totals[i], -i))]
    blockers = [p.user_id for p in inp.positions if leader in p.blocked_option_ids]

    groups: dict[str, list[str]] = {}
    for uid, oid in top.items():
        groups.setdefault(oid, []).append(uid)
    factions = [Faction(option_id=o, user_ids=u) for o, u in sorted(groups.items(), key=lambda kv: -len(kv[1]))]

    unanimous = len(groups) == 1
    if score <= threshold:
        reason = f"Rankings differ too much (similarity {score:.2f}, needs more than {threshold:.2f})."
    elif not unanimous:
        reason = "Agents rank the same options similarly but disagree on the top choice."
    elif blockers:
        reason = "A red line is flagged against the leading option by: " + ", ".join(blockers) + "."
    else:
        reason = f"All agents agree on the top choice (similarity {score:.2f})."
    return ConvergenceOutput(
        converged=score > threshold and unanimous and not blockers,
        score=score, reason=reason, leading_option_id=leader, top_choices=top, blockers=blockers, factions=factions,
    )
