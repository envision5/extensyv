"""Cards: synthesis (objector first, then synthesizer), delivery, and the human's response."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlmodel import Session, select

from ..agents.offline import fmt_money, profile
from ..agents.schemas import CardInput, ConvergenceOutput, ObjectionInput
from .. import crypto
from ..db import session_scope
from ..events import hub
from ..models import Card, Decision, Extensyv, User
from ..orchestrator import authority
from ..orchestrator.authority import AuthorityError
from ..orchestrator.context import load_context
from ..orchestrator.deadlock import card_kind, no_consensus_reason
from ..orchestrator.protocol import Halted
from ..util import iso, utcnow
from . import notify
from . import decisions, ledger, mandate_basis, messages
from .errors import Conflict, Invalid, NotFound

if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime

OBJECT_ACTION = {"id": "object", "label": "Object — tell my agent why"}
TAKEOVER_ACTION = {"id": "takeover", "label": "Take over deliberation"}


def _escalations(ctx, leader) -> list[dict]:
    """Non-decider principals whose own escalation threshold the leading option crosses."""
    out = []
    for uid, m in ctx.mandates.items():
        if uid == ctx.decider_id or m.authority == "informed":
            continue
        t = profile(m).escalate_above
        if t is not None and leader.amount is not None and leader.amount > t:
            out.append({"user_id": uid, "name": m.name, "threshold": t,
                        "note": f"{leader.label} ({fmt_money(leader.amount)}) is above {m.name}'s "
                                f"{fmt_money(t)} escalation threshold."})
    return out


async def create_card(rt: "Runtime", decision_id: str, conv: ConvergenceOutput) -> Card:
    """Red-team first (separate station call), then the synthesizer. The objection cannot be omitted."""
    with session_scope() as s:
        ctx = load_context(s, decision_id, rt.llm, rt.settings)
        basis = mandate_basis.for_decision(s, ctx.extensyv_id, ctx.mandates)
    leader_id = conv.leading_option_id or ctx.options[0].id
    leader = ctx.option(leader_id)
    kind = card_kind(conv)

    objection = await rt.stations.objection.run(
        ObjectionInput(user_id=ctx.decider_id, target_option_id=leader_id, purpose="card"), ctx)
    out = await rt.stations.card.run(CardInput(kind=kind, leading_option_id=leader_id, objection=objection,
                                               convergence=conv), ctx)

    options_shown = [o.model_dump(exclude_none=True) for o in ctx.options]
    if kind == "recommendation":
        # The agents converged on one option, but the decider may disagree. They get every option, recommended
        # first, so "no, do the other thing" is a click and not a dead end.
        actions = [{"id": "approve", "label": f"Approve {leader.label}", "option_id": leader_id}]
        actions += [{"id": "approve", "label": o.label, "option_id": o.id} for o in ctx.options if o.id != leader_id]
        actions += [OBJECT_ACTION, TAKEOVER_ACTION]
    else:
        actions = [{"id": "approve", "label": f"Go with {ctx.label(f.option_id)}", "option_id": f.option_id}
                   for f in conv.factions] or [{"id": "approve", "label": f"Go with {leader.label}", "option_id": leader_id}]
        actions += [OBJECT_ACTION, TAKEOVER_ACTION]
    summaries = {f.option_id: f.summary for f in out.factions}
    payload: dict[str, Any] = {
        "decision_id": decision_id,
        "title": ctx.decision_title,
        "card_type": kind,
        "summary": out.summary,
        "recommendation": out.recommendation,
        "recommended_option_id": leader_id if kind == "recommendation" else None,
        "confidence": out.confidence,
        "strongest_objection": out.strongest_objection,
        "objection_severity": objection.severity,
        "stakes": out.stakes,
        "reversible": out.reversible,
        "deadline": ctx.deadline,
        "options": actions,
        "options_shown": options_shown,
        "factions": [{"option_id": f.option_id, "label": ctx.label(f.option_id),
                      "agents": [ctx.name(u) for u in f.user_ids],
                      "summary": summaries.get(f.option_id, "")} for f in conv.factions]
        if kind == "disagreement" else [],
        # why there is no recommendation: a real split, a red line, or a disagreement about the order
        "no_consensus": no_consensus_reason(conv) if kind == "disagreement" else None,
        "escalations": _escalations(ctx, leader),
        # how alike the agents' rankings are, computed in code. It is not a probability that the option is right.
        # The reason says so when any position had no written mandate behind it, so "all agree" is never read as
        # agreement between people's stated positions.
        "convergence": {"score": conv.score, "reason": " ".join(x for x in (conv.reason, mandate_basis.caveat(basis)) if x),
                        "converged": conv.converged},
        "basis": basis,
        "iteration": ctx.iteration,
    }
    # the neutral rule judge looks at every option on the card; its violations show as blockers
    with session_scope() as s:
        d0 = s.get(Decision, decision_id)
        raw_options, collective = list(d0.options), authority.is_collective(d0)
    for o in raw_options:
        await decisions.judge_option(rt, decision_id, o)
    if collective:
        return await _create_vote_cards(rt, ctx, decision_id, conv, kind, leader_id, payload)

    with session_scope() as s:
        d = s.get(Decision, decision_id)
        if d.takeover_by or d.status in decisions.FINAL:  # a human stepped in while the card was being written
            raise Halted()
        for old in s.exec(select(Card).where(Card.decision_id == decision_id, Card.status == "pending")).all():
            old.status = "superseded"
            s.add(old)
        card = Card(decision_id=decision_id, extensyv_id=d.extensyv_id, user_id=d.decider_id, card_type=kind,
                    iteration=d.iteration, recommendation=out.recommendation, confidence=out.confidence,
                    strongest_objection=out.strongest_objection, options_shown=options_shown, payload=payload)
        s.add(card)
        d.phase = "awaiting_human"
        d.status = "converging" if kind == "recommendation" else "escalated"
        s.add(d)
        s.commit()
        extensyv_id, decider, title = d.extensyv_id, d.decider_id, d.title
        org_id = s.get(Extensyv, extensyv_id).org_id
    ledger.record(extensyv_id, "card_shown", decider, {"card_id": card.id, "card": payload}, decision_id)
    why = {"split": "agents are split", "red_line": "a red line blocks the option everyone prefers",
           "ranking": "agents agree on the option but not on the order behind it"}.get(payload.get("no_consensus"), "")
    await messages.post_system(
        rt, decision_id,
        "A card is waiting for " + ctx.name(decider) + (" (agents converged)." if kind == "recommendation"
                                                          else f" ({why})."),
        {"card_id": card.id, "card_type": kind})
    hub.publish({"type": "card_created", "card_id": card.id, "decision_id": decision_id}, extensyv_id, {decider})
    hub.publish({"type": "decision_updated", "decision_id": decision_id}, extensyv_id)
    notify.card_waiting(org_id, decider, title)
    from . import webhooks
    webhooks.emit(org_id, "card_created", f"Decision needed: {title}",
                  f"A {kind} card is waiting for {ctx.name(decider)}.", "/inbox")
    from . import hooks
    hooks.emit("card_created", card_id=card.id, decision_id=decision_id, user_id=decider)
    return card


async def _create_vote_cards(rt: "Runtime", ctx, decision_id: str, conv: ConvergenceOutput, kind: str,
                             leader_id: str, payload: dict[str, Any]) -> Card:
    """Voting rules: every eligible voter gets the card, with their own agent's recommendation. Humans vote."""
    from . import governance

    with session_scope() as s:
        d = s.get(Decision, decision_id)
        if d.takeover_by or d.status in decisions.FINAL:
            raise Halted()
        roll = governance.eligible_voters(s, d)
        rule = d.rule
        if rule == "consent":
            actions = [{"id": "approve", "label": f"Consent to {ctx.label(leader_id)}", "option_id": leader_id},
                       {"id": "reject", "label": "Object (say why)"}, {"id": "abstain", "label": "Abstain"}]
        else:
            actions = [{"id": "approve", "label": f"Vote for {o.label}", "option_id": o.id} for o in ctx.options]
            actions += [{"id": "reject", "label": "Vote against all options"}, {"id": "abstain", "label": "Abstain"}]
        base = {**payload, "options": actions, "vote": True, "rule": rule, "threshold": d.threshold,
                "approver_ids": list(d.approver_ids or []), "veto_ids": list(d.veto_ids or []),
                "quorum": d.quorum, "eligible": roll, "proposal_option_id": leader_id if rule == "consent" else None,
                "opens_at": iso(governance.opens_at(d)), "closes_at": iso(governance.closes_at(d)),
                "recommended_option_id": leader_id if kind == "recommendation" or rule == "consent" else None}
        for old in s.exec(select(Card).where(Card.decision_id == decision_id, Card.status == "pending")).all():
            old.status = "superseded"
            s.add(old)
        made: list[Card] = []
        for uid in roll:
            p = {**base, "agent_recommendation": governance.agent_recommendation(ctx, uid, leader_id, rule)}
            card = Card(decision_id=decision_id, extensyv_id=d.extensyv_id, user_id=uid, card_type=kind,
                        iteration=d.iteration, recommendation=payload["recommendation"],
                        confidence=payload["confidence"], strongest_objection=payload["strongest_objection"],
                        options_shown=payload["options_shown"], payload=p)
            s.add(card)
            made.append(card)
        governance.mark_voting_opened(s, d, leader_id)
        s.commit()
        extensyv_id, title = d.extensyv_id, d.title
        org_id = s.get(Extensyv, extensyv_id).org_id
    for card in made:
        ledger.record(extensyv_id, "card_shown", card.user_id, {"card_id": card.id, "card": card.payload}, decision_id)
        hub.publish({"type": "card_created", "card_id": card.id, "decision_id": decision_id}, extensyv_id,
                    {card.user_id})
    await messages.post_system(
        rt, decision_id, f"Put to a {rule} vote: {len(made)} voter(s) have the card. Agents may recommend; "
                         "only people vote.", {"card_ids": [c.id for c in made], "card_type": kind, "vote": True})
    hub.publish({"type": "decision_updated", "decision_id": decision_id}, extensyv_id)
    governance.notify_if_open(decision_id)
    from . import webhooks
    webhooks.emit(org_id, "card_created", f"Vote needed: {title}",
                  f"A {rule} vote is open for {len(made)} voter(s).", "/inbox")
    from . import hooks
    for card in made:
        hooks.emit("card_created", card_id=card.id, decision_id=decision_id, user_id=card.user_id)
    return made[0]


# ----------------------------------------------------------------------------------------------- reading
def get_card(s: Session, card_id: str) -> Card:
    c = s.get(Card, card_id)
    if not c:
        raise NotFound("Card not found")
    return c


def view(s: Session, card: Card) -> dict[str, Any]:
    """The card as the API shows it: the immutable payload plus live state and what currently blocks approval."""
    d = s.get(Decision, card.decision_id)
    m = s.get(Extensyv, card.extensyv_id)
    blockers: dict[str, list[str]] = {}
    collective = authority.is_collective(d)
    if card.status == "pending":
        from . import governance
        for o in d.options:
            if any(a.get("option_id") == o["id"] for a in card.payload.get("options", [])):
                if collective:
                    vs = decisions.commit_blockers(s, d, o, governance.VOTE_ACTOR,
                                                   endorsed_by=governance.endorsers(s, d, o["id"]))
                else:
                    vs = decisions.commit_blockers(s, d, o, card.user_id)
                blockers[o["id"]] = [v.reason for v in vs]
    extra: dict[str, Any] = {}
    if collective:
        from . import governance
        mine = next((v for v in governance.list_votes(s, d) if v["user_id"] == card.user_id
                     and v["iteration"] == card.iteration), None)
        extra = {"rule": d.rule, "tally": governance.tally(s, d), "my_vote": mine}
    return {**extra,
        "id": card.id, "decision_id": card.decision_id, "extensyv_id": card.extensyv_id, "extensyv_title": m.title,
        "org_id": m.org_id,
        "decision_title": d.title, "user_id": card.user_id, "card_type": card.card_type, "status": card.status,
        "iteration": card.iteration, "shown_at": iso(card.shown_at), "viewed_at": iso(card.viewed_at),
        "response": card.response, "response_option_id": card.response_option_id,
        "response_at": iso(card.response_at), "user_note": card.user_note, "payload": card.payload,
        "blockers": blockers, "decision_status": d.status,
    }


def mark_viewed(card_id: str, user_id: str) -> None:
    """First time the decider opens a card: the moment 'shown' becomes 'seen' (audit trail)."""
    with session_scope() as s:
        card = get_card(s, card_id)
        if card.user_id != user_id or card.viewed_at is not None:
            return
        card.viewed_at = utcnow()
        s.add(card)
        s.commit()
        extensyv_id, decision_id = card.extensyv_id, card.decision_id
    ledger.record(extensyv_id, "card_viewed", user_id, {"card_id": card_id}, decision_id)


# ----------------------------------------------------------------------------------------------- responding
async def respond(rt: "Runtime", card_id: str, user_id: str, response: str, option_id: str | None = None,
                  note: str | None = None) -> dict[str, Any]:
    with session_scope() as s:
        card = get_card(s, card_id)
        d = decisions.get_decision(s, card.decision_id)
        extensyv_id, decision_id, payload = card.extensyv_id, card.decision_id, card.payload
        card_user, status = card.user_id, card.status
        if authority.is_collective(d):
            raise Conflict(f"This decision is put to a {d.rule} vote: vote with POST /api/decisions/{d.id}/votes")
        try:
            authority.check_close(user_id, d)  # only the decider's response counts
            if card_user != user_id:
                raise AuthorityError(user_id, "respond", "this card was issued to someone else")
        except AuthorityError as e:
            ledger.record(extensyv_id, "authority_denied", user_id,
                          {"action": "card_response", "reason": e.reason, "card_id": card_id}, decision_id)
            raise
        if status != "pending":
            raise Conflict(f"This card is {status}")
        valid_ids = {a["option_id"] for a in payload["options"] if a.get("option_id")}

    if response == "approve":
        chosen = option_id or payload.get("recommended_option_id")
        if not chosen or chosen not in valid_ids:
            raise Invalid("Choose one of the options on the card")
        await decisions.commit(rt, decision_id=decision_id, user_id=user_id, option_id=chosen, note=note,
                               card_id=card_id, via="card")
        ledger.record(extensyv_id, "card_response", user_id,
                      {"card_id": card_id, "response": "approve", "option_id": chosen, "note": crypto.seal(user_id, note)}, decision_id)
    elif response == "object":
        if not (note and note.strip()):
            raise Invalid("Say why you object: your agents need it")
        await _object(rt, card_id, user_id, note.strip())
    elif response == "takeover":
        with session_scope() as s:
            c = get_card(s, card_id)
            c.status, c.response, c.response_at, c.user_note = "answered", "takeover", utcnow(), note
            s.add(c)
            s.commit()
        ledger.record(extensyv_id, "card_response", user_id,
                      {"card_id": card_id, "response": "takeover", "note": crypto.seal(user_id, note)}, decision_id)
        await decisions.takeover(rt, decision_id, user_id, via="card")
        if note and note.strip():
            await messages.post_human(rt, user_id=user_id, decision_id=decision_id, content=note.strip())
    else:
        raise Invalid("response must be approve, object or takeover")

    hub.publish({"type": "card_updated", "card_id": card_id, "decision_id": decision_id}, extensyv_id)
    with session_scope() as s:
        return view(s, get_card(s, card_id))


async def _object(rt: "Runtime", card_id: str, user_id: str, note: str) -> None:
    with session_scope() as s:
        card = get_card(s, card_id)
        d = decisions.get_decision(s, card.decision_id)
        card.status, card.response, card.response_at, card.user_note = "answered", "object", utcnow(), note
        s.add(card)
        s.commit()
        extensyv_id, decision_id, iteration = card.extensyv_id, d.id, d.iteration
    ledger.record(extensyv_id, "card_response", user_id, {"card_id": card_id, "response": "object", "note": crypto.seal(user_id, note)},
                  decision_id)
    await messages.post_human(rt, user_id=user_id, decision_id=decision_id, content=note, kind="directive",
                              meta={"source": "card_objection", "card_id": card_id})
    if iteration >= rt.settings.max_iterations:
        await decisions.fail(rt, decision_id, f"no agreement after {iteration} rounds of deliberation")
        return
    with session_scope() as s:
        d = decisions.get_decision(s, decision_id)
        d.phase, d.status = "idle", "open"
        s.add(d)
        s.commit()
    await messages.post_system(rt, decision_id, "Objection recorded. The agents are deliberating again.",
                               {"re_deliberation": True})
    rt.orchestrator.spawn(decision_id)


def inbox(s: Session, user_id: str, status: str | None = None) -> list[dict[str, Any]]:
    q = select(Card).where(Card.user_id == user_id)
    if status:
        q = q.where(Card.status == status)
    return [view(s, c) for c in s.exec(q.order_by(Card.shown_at.desc())).all()]


def user_name(s: Session, user_id: str) -> str:
    u = s.get(User, user_id)
    return u.name if u else user_id
