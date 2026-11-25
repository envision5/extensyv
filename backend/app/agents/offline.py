"""Deterministic stand-ins for the LLM stations (LLM_PROVIDER=mock).

They read the same inputs a model would (mandates, options, constraints, transcript) and produce the same
structured outputs, so the loop can be developed, demoed and tested with no model. They are heuristics, not
intelligence: the protocol, authority and constraint enforcement around them is the real code under test.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..orchestrator.constraints import check_commit
from .base import DeliberationContext, MandateView
from .schemas import (
    AmendedOption,
    BlockedOption,
    CardInput,
    CardOutput,
    EvidenceInput,
    EvidenceOutput,
    Fact,
    FactionSummary,
    ObjectionInput,
    ObjectionOutput,
    Option,
    ProposalInput,
    ProposalOutput,
)

TOPICS = {
    "cost": ("cost", "price", "budget", "spend", "save", "cheap", "margin"),
    "optionality": ("optionality", "flexib", "option", "lock-in", "lock in", "short"),
    "risk": ("risk", "legal", "compliance", "contract", "liabil", "safe"),
    "speed": ("speed", "fast", "time", "deliver", "quick"),
}
DEFAULT_WEIGHTS = {"cost": 0.4, "optionality": 0.25, "risk": 0.2, "speed": 0.2}
POSITION_WEIGHTS = [1.0, 0.6, 0.35]
# signs that the disagreement is between people rather than about facts: agents then ask for a live conversation
INTERPERSONAL = re.compile(r"interpersonal|personal conflict|conflict between|conflict with \w+|tension|friction|"
                           r"clash|bad blood|(?:don't|do not|doesn't|does not) trust|feel(?:s)? (?:unheard|ignored|"
                           r"dismissed|undermined)|talk (?:to|with) \w+ directly", re.I)


def interpersonal_reason(m: MandateView, directives: list[str] | None = None) -> str | None:
    """Why this principal's agent thinks the humans should talk live, or None. Reads the principal's own notes and
    rules and the human directives in the room; the reason names the signal, never quotes the mandate."""
    own = " ".join([str((m.preferences or {}).get("notes", ""))] + [str(r) for r in m.rules])
    if INTERPERSONAL.search(own):
        return f"{m.name}'s agent sees a disagreement between people, not about the facts; a short live " \
               "conversation will resolve it faster than more rounds."
    for d in directives or []:
        if INTERPERSONAL.search(d):
            return "A human directive points to interpersonal conflict; agents should not negotiate that."
    return None

TERM_CAP = re.compile(r"(?:>|over|more than|longer than|exceed\w*|beyond|above)\s*(\d+(?:\.\d+)?)\s*-?\s*months?", re.I)
TERM_CAP2 = re.compile(r"(\d+(?:\.\d+)?)\s*-?\s*months?\s*(?:max|maximum|or less|limit|cap)", re.I)
MONEY = re.compile(r"\$\s*(\d[\d,]*(?:\.\d+)?)\s*([kKmM])?")
AMOUNT_CAP = re.compile(r"(?:>|over|more than|exceed\w*|above)\s*\$\s*(\d[\d,]*(?:\.\d+)?)\s*([kKmM])?", re.I)


def _money(num: str, suffix: str | None) -> float:
    v = float(num.replace(",", ""))
    return v * {"k": 1e3, "m": 1e6}.get((suffix or "").lower(), 1)


def fmt_money(v: float | None) -> str:
    if v is None:
        return "n/a"
    if v >= 1e6:
        return f"${v / 1e6:.2f}M".replace(".00M", "M")
    if v >= 1e3:
        return f"${v / 1e3:.1f}k".replace(".0k", "k")
    return f"${v:,.0f}"


@dataclass
class Profile:
    weights: dict[str, float]
    max_term: float | None = None
    max_amount: float | None = None
    escalate_above: float | None = None
    red_lines: list[str] = field(default_factory=list)


def profile(m: MandateView) -> Profile:
    prefs = m.preferences or {}
    priorities = [str(p).lower() for p in prefs.get("priorities", [])]
    weights = dict(DEFAULT_WEIGHTS)
    for pos, text in enumerate(priorities):
        topic = next((t for t, kws in TOPICS.items() if any(k in text for k in kws)), None)
        if topic:
            weights[topic] = max(weights[topic], POSITION_WEIGHTS[pos] if pos < len(POSITION_WEIGHTS) else 0.2)
    red_lines = [str(r) for r in prefs.get("red_lines", [])]
    texts = red_lines + [str(r) for r in m.rules]
    max_term = prefs.get("max_term_months")
    max_amount = prefs.get("max_amount")
    escalate = (m.escalation_thresholds or {}).get("stakes_above")
    for t in texts:
        if max_term is None:
            hit = TERM_CAP.search(t) or TERM_CAP2.search(t)
            if hit:
                max_term = float(hit.group(1))
        hit = AMOUNT_CAP.search(t)
        if hit:
            amount = _money(hit.group(1), hit.group(2))
            if re.search(r"without me|unless|escalat|ask me|check with me", t, re.I):
                escalate = escalate if escalate is not None else amount
            elif max_amount is None:
                max_amount = amount
    return Profile(weights, max_term, max_amount, escalate, red_lines)


# ------------------------------------------------------------------------------------------------ scoring
def score_options(ctx: DeliberationContext, user_id: str) -> dict[str, tuple[float, str | None]]:
    """option id -> (score, red-line reason if the option crosses one of this principal's lines)."""
    prof = profile(ctx.mandate(user_id))
    amounts = [o.amount for o in ctx.options if o.amount is not None]
    terms = [o.term_months or 0 for o in ctx.options]
    lo_a, hi_a = (min(amounts), max(amounts)) if amounts else (0, 0)
    lo_t, hi_t = (min(terms), max(terms)) if terms else (0, 0)

    def norm(v: float, lo: float, hi: float) -> float:
        return 0.0 if hi == lo else (v - lo) / (hi - lo)

    out: dict[str, tuple[float, str | None]] = {}
    w = prof.weights
    for o in ctx.options:
        cost_n = norm(o.amount, lo_a, hi_a) if o.amount is not None else 0.5
        term_n = norm(o.term_months or 0, lo_t, hi_t)
        s = -w["cost"] * cost_n - w["optionality"] * term_n
        if o.exit_clause:
            s += 0.6 * w["risk"] + 0.3 * w["optionality"]
        if o.reversible:
            s += 0.3 * w["optionality"]
        if o.amended:
            s -= 0.05  # an agent-drafted amendment is unverified until the counterparty agrees
        reason = None
        if prof.max_term is not None and (o.term_months or 0) > prof.max_term:
            reason = f"{o.term_months:g}-month term is longer than the {prof.max_term:g}-month limit"
        elif prof.max_amount is not None and o.amount is not None and o.amount > prof.max_amount:
            reason = f"{fmt_money(o.amount)} is above the {fmt_money(prof.max_amount)} limit"
        if reason:
            s -= 10
        out[o.id] = (s, reason)
    return out


def _ranked(scores: dict[str, tuple[float, str | None]]) -> list[str]:
    """Best first. Ties go to the newer option: an amendment refines its parent, so it wins a tie against it."""
    order = {k: i for i, k in enumerate(scores)}
    return [k for k, _ in sorted(scores.items(), key=lambda kv: (-round(kv[1][0], 6), -order[kv[0]]))]


def borda_leader(ctx: DeliberationContext) -> str | None:
    positions = ctx.latest_positions()
    if not positions:
        return None
    n = len(ctx.options)
    tally: dict[str, float] = {o.id: 0 for o in ctx.options}
    for p in positions.values():
        for r, oid in enumerate(p.ranking):
            if oid in tally:
                tally[oid] += n - r
    return max(tally.items(), key=lambda kv: (kv[1], kv[0]))[0]


# ------------------------------------------------------------------------------------------------ proposal
def _reasons(ctx: DeliberationContext, user_id: str, top: Option) -> str:
    prof = profile(ctx.mandate(user_id))
    cheapest = min((o for o in ctx.options if o.amount is not None), key=lambda o: o.amount, default=None)
    parts: list[str] = []
    topic = max(prof.weights, key=prof.weights.get)
    if topic == "cost" and top.amount is not None:
        parts.append(f"cost is my principal's priority and {fmt_money(top.amount)}/yr is "
                     f"{'the lowest on the table' if cheapest and cheapest.id == top.id else 'competitive'}")
    elif topic == "optionality":
        parts.append("optionality matters most" + (f" and the {top.term_months:g}-month term keeps it" if top.term_months else ""))
    elif topic == "risk":
        parts.append("contract risk matters most" + (", and it includes an exit clause" if top.exit_clause else ""))
    else:
        parts.append("it best fits the stated priorities")
    return "; ".join(parts)


def pending_directives(ctx: DeliberationContext) -> list[str]:
    """Human guidance posted after the last synthesis step (not yet reflected in any amendment)."""
    last = max((m.seq for m in ctx.messages if m.meta.get("synthesis")), default=0)
    return [m.content for m in ctx.directives() if m.seq > last]


def draft_amendment(ctx: DeliberationContext) -> AmendedOption | None:
    guide = " ".join(pending_directives(ctx))
    if not guide:
        return None
    term = None
    if (m := re.search(r"(\d+(?:\.\d+)?)\s*-?\s*months?", guide, re.I)):
        term = float(m.group(1))
    elif (m := re.search(r"(\d+(?:\.\d+)?)\s*-?\s*years?", guide, re.I)):
        term = float(m.group(1)) * 12
    exit_clause = True if re.search(r"exit|termination for convenience|opt[- ]out", guide, re.I) else None
    walk = bool(re.search(r"\bwalk\b|take it or leave", guide, re.I))
    amount = None
    if (m := MONEY.search(guide)):
        amount = _money(m.group(1), m.group(2))
    if term is None and exit_clause is None and not walk and amount is None:
        return None
    parent = ctx.option(borda_leader(ctx)) or (ctx.options[0] if ctx.options else None)
    if parent is None:
        return None
    vendor = parent.label.split(" — ")[0]
    new_term = term if term is not None else parent.term_months
    new_amount = amount if amount is not None else parent.amount
    new_exit = exit_clause or parent.exit_clause
    label = vendor
    bits = []
    if new_term is not None:
        bits.append(f"{new_term:g} months")
    if new_exit:
        bits.append("exit clause")
    label += " — " + " + ".join(bits) if bits else ""
    if new_amount is not None:
        label += f" @ {fmt_money(new_amount)}/yr"
    if walk:
        label += " (firm: walk away if declined)"
    if any(o.label == label for o in ctx.options):
        return None
    return AmendedOption(
        label=label,
        detail=f"Amendment of '{parent.label}' drafted from human guidance: {guide.strip()[:200]}",
        amount=new_amount, term_months=new_term, exit_clause=new_exit or None,
        reversible=True if new_exit else parent.reversible, parent_id=parent.id,
    )


def offline_proposal(inp: ProposalInput, ctx: DeliberationContext) -> ProposalOutput:
    scores = score_options(ctx, inp.user_id)
    ranking = _ranked(scores)
    prof = profile(ctx.mandate(inp.user_id))
    blocked = [BlockedOption(option_id=oid, red_line=reason) for oid, (_, reason) in scores.items() if reason]
    top = ctx.option(ranking[0])
    ordered = sorted(scores.values(), key=lambda v: -v[0])
    gap = (ordered[0][0] - ordered[1][0]) if len(ordered) > 1 else 1.0
    confidence = round(min(0.95, 0.55 + min(0.4, max(0.0, gap) * 0.4)), 2)
    prefix = {"position": "My principal's position", "revision": "After the discussion", "synthesis": "Synthesis"}[inp.mode]
    text = f"{prefix}: {top.label} ranks first. {_reasons(ctx, inp.user_id, top).capitalize()}."
    if blocked:
        text += " Blocked for my principal: " + "; ".join(
            f"{ctx.label(b.option_id)} ({b.red_line})" for b in blocked) + "."
    amended = draft_amendment(ctx) if inp.mode == "synthesis" else None
    if amended:
        text += f" Proposing an amendment from my principal's guidance: {amended.label}."
    live = interpersonal_reason(ctx.mandate(inp.user_id), [m.content for m in ctx.directives()])
    return ProposalOutput(position=text, ranking=ranking, confidence=confidence,
                          red_lines=prof.red_lines, blocked_options=blocked,
                          amended_option=amended, needs_live_conversation=live is not None,
                          live_conversation_reason=live or "")


# ------------------------------------------------------------------------------------------------ evidence
def offline_evidence(inp: EvidenceInput, ctx: DeliberationContext) -> EvidenceOutput:
    scores = score_options(ctx, inp.user_id)
    ranking = _ranked(scores)
    top, rest = ctx.option(ranking[0]), [ctx.option(r) for r in ranking[1:]]
    cheapest = min((o for o in ctx.options if o.amount is not None), key=lambda o: o.amount, default=None)
    support, oppose = [], []
    if top.amount is not None and cheapest and cheapest.id == top.id and len(ctx.options) > 1:
        runner = min((o for o in ctx.options if o.id != top.id and o.amount is not None), key=lambda o: o.amount, default=None)
        if runner and top.amount:
            pct = round((runner.amount - top.amount) / top.amount * 100)
            support.append(Fact(option_id=top.id, fact=f"Lowest annual cost at {fmt_money(top.amount)}; "
                                                       f"{runner.label} is {pct}% higher."))
    if top.exit_clause:
        support.append(Fact(option_id=top.id, fact="Includes an exit clause, which limits downside if needs change."))
    if top.term_months:
        support.append(Fact(option_id=top.id, fact=f"{top.term_months:g}-month commitment."))
    for oid, (_, reason) in scores.items():
        if reason:
            oppose.append(Fact(option_id=oid, fact=f"Crosses {ctx.mandate(inp.user_id).name}'s line: {reason}."))
    for o in rest[:1]:
        if o and o.amount and top.amount and o.amount > top.amount:
            oppose.append(Fact(option_id=o.id, fact=f"Costs {round((o.amount - top.amount) / top.amount * 100)}% "
                                                    f"more than {top.label}."))
    if top.amended:
        oppose.append(Fact(option_id=top.id, fact="Agent-drafted amendment: the counterparty has not agreed to it yet."))
    if not support:
        support.append(Fact(option_id=top.id, fact=f"Best fit with {ctx.mandate(inp.user_id).name}'s stated priorities."))
    return EvidenceOutput(support=support[:3], oppose=oppose[:3])


# ------------------------------------------------------------------------------------------------ objection
def offline_objection(inp: ObjectionInput, ctx: DeliberationContext) -> ObjectionOutput:
    """Strongest disconfirming fact against the target option, computed from THIS principal's mandate and the
    owner's constraints. Candidates are scored; the highest severity wins."""
    m = ctx.mandate(inp.user_id)
    prof = profile(m)
    target = ctx.option(inp.target_option_id)
    card = inp.purpose == "card"
    your = "your" if card else f"{m.name}'s"
    cands: list[tuple[float, str]] = []

    reason = score_options(ctx, inp.user_id)[target.id][1]
    if reason:
        cands.append((0.92, f"{target.label} crosses {your} red line: {reason}."))

    priorities = " ".join(str(p) for p in (m.preferences or {}).get("priorities", [])).lower()
    if target.term_months and target.term_months >= 12 and any(k in priorities for k in TOPICS["optionality"]):
        cands.append((0.55 + min(0.2, target.term_months / 120),
                      f"The {target.term_months:g}-month term conflicts with {your} optionality priority"
                      + ("; it locks the budget in past the next review." if target.term_months > 12 else ".")))

    priced = [o for o in ctx.options if o.amount is not None and o.id != target.id and not o.amended]
    if target.amended:
        parent = ctx.option(target.parent_id)
        fallbacks = [f"the prior terms ({parent.label})"] if parent else []
        others = [o for o in priced if not parent or o.id != parent.id]
        if others and target.amount:
            alt = min(others, key=lambda o: o.amount)
            pct = round((alt.amount - target.amount) / target.amount * 100)
            fallbacks.append(f"{alt.label}, {abs(pct)}% {'more' if pct >= 0 else 'less'}")
        cands.append((0.78, "This is an agent-drafted amendment, not a quote: the counterparty has not agreed to it."
                      + (f" If they refuse, the fallbacks are {' or '.join(fallbacks)}." if fallbacks else "")))
    elif target.amount is not None and priced:
        alt = min(priced, key=lambda o: o.amount)
        if alt.amount < target.amount:
            pct = round((target.amount - alt.amount) / alt.amount * 100)
            cands.append((min(0.75, 0.3 + pct / 60),
                          f"{alt.label} costs {fmt_money(alt.amount)}, {pct}% less than {fmt_money(target.amount)}."))

    if not target.exit_clause and any(k in priorities for k in TOPICS["risk"]):
        cands.append((0.5, f"No exit clause, and contract risk is {your} stated priority."))

    for c in ctx.constraints:
        if c.kind == "approval_above" and target.amount and target.amount > c.params["amount"]:
            who = c.params.get("approver_id") or ctx.owner_id
            if who != inp.user_id:
                cands.append((0.35, f"{fmt_money(target.amount)} is above the {fmt_money(c.params['amount'])} "
                                    f"threshold that needs {ctx.name(who)}'s approval."))
    if prof.escalate_above and target.amount and target.amount > prof.escalate_above:
        cands.append((0.4, f"{fmt_money(target.amount)} is above {your} {fmt_money(prof.escalate_above)} escalation threshold."))
    missing = [c.params["role"] for c in ctx.constraints if c.kind == "required_signoff"
               and c.params["role"] not in ctx.signoff_roles
               and (not c.params.get("applies_to") or ctx.decision_type in c.params["applies_to"])]
    if missing:
        cands.append((0.32, f"Cannot be committed until {', '.join(missing)} sign-off is recorded."))

    if card:  # on a card, teammates' unresolved objections count, but weigh less than the decider's own conflicts
        for msg in ctx.objections(target.id):
            sev = float(msg.meta.get("severity", 0.4))
            who = ctx.name(msg.actor_id.removeprefix("agent:"))
            cands.append((sev * 0.7, f"{who}'s agent objected: {msg.content}"))

    if not cands:
        others = [o for o in ctx.options if o.id != target.id]
        text = (f"No strong objection found against {target.label}; the closest alternative is {others[0].label}."
                if others else f"No strong objection found against {target.label}.")
        return ObjectionOutput(objection=text, severity=0.1, option_id=target.id)
    sev, text = max(cands, key=lambda c: c[0])
    live = interpersonal_reason(m, [d.content for d in ctx.directives()]) if not card else None
    return ObjectionOutput(objection=text, severity=round(sev, 2), option_id=target.id,
                           needs_live_conversation=live is not None, live_conversation_reason=live or "")


# ------------------------------------------------------------------------------------------------ card
def stakes_of(option: Option | None) -> str:
    amount = option.amount if option and option.amount else 0
    return "low" if amount < 25_000 else "medium" if amount < 500_000 else "high"


def reversible_of(option: Option | None) -> bool:
    if option is None:
        return True
    if option.reversible is not None:
        return option.reversible
    return bool(option.exit_clause) or (option.term_months or 0) <= 3


def offline_card(inp: CardInput, ctx: DeliberationContext) -> CardOutput:
    leader = ctx.option(inp.leading_option_id)
    conv = inp.convergence
    positions = ctx.latest_positions()
    mean_conf = sum(p.confidence for p in positions.values()) / len(positions) if positions else 0.5
    if inp.kind == "recommendation":
        return CardOutput(
            summary=f"Approve {leader.label}.",
            recommendation="Approve",
            confidence=round(max(0.0, min(0.99, conv.score * mean_conf)), 2),
            stakes=stakes_of(leader),
            reversible=reversible_of(leader),
        )
    factions = []
    for f in conv.factions:
        names = ", ".join(ctx.name(u) + "'s agent" for u in f.user_ids)
        lead = next((p for u, p in positions.items() if u == f.user_ids[0]), None)
        why = (lead.position.split(". ", 1)[-1] if lead else "").strip()
        factions.append(FactionSummary(option_id=f.option_id,
                                       summary=f"{names} back {ctx.label(f.option_id)}. {why}".strip()))
    return CardOutput(
        summary="The agents are split. You decide.",
        recommendation="No consensus",
        confidence=round(max(0.0, min(0.99, conv.score)), 2),
        stakes=stakes_of(leader),
        reversible=reversible_of(leader),
        factions=factions,
    )


def commit_blockers(ctx: DeliberationContext, option: Option, actor_id: str) -> list[str]:
    return [v.reason for v in check_commit(
        ctx.constraints, decision_type=ctx.decision_type, option=option.model_dump(exclude_none=True),
        actor_id=actor_id, owner_id=ctx.owner_id, signoff_roles=ctx.signoff_roles)]
