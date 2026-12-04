"""Decision lifecycle: create, commit (the only way a decision closes), take over, resume, sign off, expire."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, select

from .. import crypto
from ..db import session_scope
from ..events import hub
from ..models import Card, Commitment, Decision, Mandate, Extensyv, Signoff, User
from ..orchestrator import authority, constraints
from ..orchestrator.authority import AuthorityError
from ..util import iso, to_utc, utcnow
from . import ledger
from .errors import Blocked, Conflict, Invalid, NotFound

if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime

DECISION_TYPES = {"vote", "approval", "prioritization", "resource", "other"}
FINAL = {"decided", "failed"}


# ----------------------------------------------------------------------------------------------- lookups
def get_decision(s: Session, decision_id: str) -> Decision:
    d = s.get(Decision, decision_id)
    if not d:
        raise NotFound("Decision not found")
    return d


def get_extensyv(s: Session, extensyv_id: str) -> Extensyv:
    m = s.get(Extensyv, extensyv_id)
    if not m:
        raise NotFound("Space not found")
    return m


def participants(s: Session, extensyv_id: str) -> list[str]:
    return list(s.exec(select(Mandate.user_id).where(Mandate.extensyv_id == extensyv_id)).all())


def signoff_roles(s: Session, decision_id: str) -> set[str]:
    return {x.role for x in s.exec(select(Signoff).where(Signoff.decision_id == decision_id)).all()}


# ----------------------------------------------------------------------------------------------- create
def _normalise_options(raw: list[dict]) -> list[dict]:
    if not raw:
        raise Invalid("A decision needs at least one option")
    out, seen = [], set()
    for i, o in enumerate(raw, 1):
        o = dict(o)
        o.setdefault("id", f"opt-{i}")
        o.setdefault("detail", "")
        if not o.get("label"):
            raise Invalid("Every option needs a label")
        if o["id"] in seen:
            raise Invalid(f"Duplicate option id {o['id']}")
        seen.add(o["id"])
        out.append(o)
    return out


def create_decision(s: Session, extensyv: Extensyv, actor_id: str, *, title: str, description: str = "",
                    decision_type: str = "approval", options: list[dict], decider_id: str | None = None,
                    deadline: datetime | None = None, rule: str = "single", threshold: float | None = None,
                    approver_ids: list[str] | None = None, veto_ids: list[str] | None = None,
                    quorum: float | None = None, voters: list[str] | None = None, notice_hours: float = 0,
                    voting_deadline: datetime | None = None) -> Decision:
    from . import governance
    if actor_id != extensyv.owner_id:
        raise AuthorityError(actor_id, "create_decision", "only the owner can add decisions")
    if extensyv.status == "closed":
        raise Conflict("This space is closed")
    if decision_type not in DECISION_TYPES:
        raise Invalid(f"decision_type must be one of {sorted(DECISION_TYPES)}")
    decider_id = decider_id or extensyv.owner_id
    if decider_id not in participants(s, extensyv.id):
        raise Invalid(f"Decider {decider_id} is not a participant of this space")
    options = _normalise_options(options)
    cons = constraints.parse(extensyv.constraints)
    violations = [v for o in options for v in constraints.check_option(cons, o)]
    violations += constraints.check_authority(cons, options, decider_id, extensyv.owner_id)
    if violations:
        raise Blocked("Decision breaks owner constraints: " + "; ".join(v.reason for v in violations), violations)
    deadline = to_utc(deadline) if deadline else to_utc(extensyv.start_time) + timedelta(
        minutes=max(extensyv.duration_minutes, 1440))
    now = utcnow()
    gov = governance.validate_spec(s, extensyv, rule=rule, threshold=threshold, approver_ids=approver_ids or [],
                                   veto_ids=veto_ids or [], quorum=quorum, voters=voters or [],
                                   notice_hours=notice_hours, voting_deadline=voting_deadline, deadline=deadline,
                                   created_at=now)
    d = Decision(extensyv_id=extensyv.id, title=title.strip(), description=description.strip(),
                 decision_type=decision_type, options=options, decider_id=decider_id, deadline=deadline,
                 created_at=now, **gov)
    s.add(d)
    s.commit()
    payload = {"title": d.title, "decider_id": decider_id, "decision_type": decision_type, "options": options,
               "deadline": iso(deadline)}
    if gov["rule"] != "single":  # single-rule payloads stay exactly as in v0.1
        payload["governance"] = {**gov, "voting_deadline": iso(gov["voting_deadline"]),
                                 "eligible": governance.eligible_voters(s, d)}
    ledger.record(extensyv.id, "decision_created", actor_id, payload, d.id)
    return d


# ----------------------------------------------------------------------------------------------- commit
def _rules_key(cons: list[constraints.Constraint], option: dict) -> str:
    import hashlib
    import json
    raw = json.dumps([[c.id, c.params.get("text")] for c in constraints.rule_constraints(cons)] + [option],
                     sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def cached_rule_violations(s: Session, decision: Decision, option: dict) -> list[constraints.Violation]:
    """Rule-judge verdicts already computed for this option (see judge_option); [] if none or stale."""
    extensyv = s.get(Extensyv, decision.extensyv_id)
    cons = constraints.parse(extensyv.constraints)
    if not constraints.rule_constraints(cons):
        return []
    hit = (decision.rule_verdicts or {}).get(option["id"])
    if not hit or hit.get("key") != _rules_key(cons, option):
        return []
    return [constraints.Violation.model_validate(v) for v in hit.get("violations", [])]


async def judge_option(rt: "Runtime", decision_id: str, option: dict) -> list[constraints.Violation]:
    """Run the neutral rule judge for one option (cached on the decision until rules or option change)."""
    with session_scope() as s:
        d = get_decision(s, decision_id)
        extensyv = s.get(Extensyv, d.extensyv_id)
        cons = constraints.parse(extensyv.constraints)
        if not constraints.rule_constraints(cons):
            return []
        key = _rules_key(cons, option)
        hit = (d.rule_verdicts or {}).get(option["id"])
        if hit and hit.get("key") == key:
            return [constraints.Violation.model_validate(v) for v in hit.get("violations", [])]
    out = await constraints.judge_rules(cons, option, rt.llm if rt else None)
    with session_scope() as s:
        d = get_decision(s, decision_id)
        d.rule_verdicts = {**(d.rule_verdicts or {}),
                           option["id"]: {"key": key, "violations": [v.model_dump() for v in out]}}
        s.add(d)
        s.commit()
    return out


def commit_blockers(s: Session, decision: Decision, option: dict, actor_id: str,
                    endorsed_by: set[str] | None = None) -> list[constraints.Violation]:
    from . import orgs

    extensyv = s.get(Extensyv, decision.extensyv_id)
    cons = constraints.parse(extensyv.constraints)
    # Who could still sign, so the blocker says "from Carol Okafor" and not just "legal".
    holders = {c.params["role"]: [u.name for u in orgs.role_holders(s, extensyv.org_id, c.params["role"])]
               for c in cons if c.kind == "required_signoff"}
    return constraints.check_commit(
        cons, decision_type=decision.decision_type, option=option,
        actor_id=actor_id, owner_id=extensyv.owner_id, signoff_roles=signoff_roles(s, decision.id),
        endorsed_by=endorsed_by, role_holders=holders) + cached_rule_violations(s, decision, option)


async def commit(rt: "Runtime", *, decision_id: str, user_id: str, option_id: str, note: str | None = None,
                 card_id: str | None = None, via: str = "card", endorsed_by: set[str] | None = None) -> Decision:
    """Close a decision. Single rule: on behalf of its decider. Voting rules: only via="vote" (the tally, see
    services/governance.py), with `endorsed_by` the voters who approved the option. Authority, constraints,
    sign-offs and the rule judge are checked here."""
    from . import messages

    with session_scope() as s:
        d = get_decision(s, decision_id)
        extensyv_id = d.extensyv_id
        try:
            authority.check_close(user_id, d, via)
        except AuthorityError as e:
            ledger.record(extensyv_id, "authority_denied", user_id, {"action": e.action, "reason": e.reason}, decision_id)
            raise
        if d.status in FINAL:
            raise Conflict(f"Decision already {d.status}")
        option = next((o for o in d.options if o["id"] == option_id), None)
        if option is None:
            raise Invalid(f"Unknown option {option_id}")
    judged = await judge_option(rt, decision_id, option)
    with session_scope() as s:
        d = get_decision(s, decision_id)
        if d.status in FINAL:
            raise Conflict(f"Decision already {d.status}")
        violations = commit_blockers(s, d, option, user_id, endorsed_by)
        violations += [v for v in judged if v.constraint_id not in {x.constraint_id for x in violations}]
        if violations:
            ledger.record(extensyv_id, "commit_blocked", user_id,
                          {"option_id": option_id, "violations": [v.model_dump() for v in violations]}, decision_id)
            raise Blocked("; ".join(v.reason for v in violations), violations)

        card = s.get(Card, card_id) if card_id else None
        now = utcnow()
        shown: dict[str, Any] | None = None
        if card:
            card.status, card.response, card.response_option_id = "answered", "approve", option_id
            card.response_at, card.user_note = now, note
            s.add(card)
            shown = {"card_id": card.id, "shown_at": iso(card.shown_at), "viewed_at": iso(card.viewed_at),
                     "card": card.payload}
        for other in s.exec(select(Card).where(Card.decision_id == d.id, Card.status == "pending")).all():
            if not card or other.id != card.id:
                # a voter's card was answered by their vote; anything else is superseded
                other.status = "answered" if via == "vote" and other.response else "superseded"
                s.add(other)
        d.status, d.phase, d.chosen_option_id, d.takeover_by = "decided", "idle", option_id, None
        s.add(d)
        s.add(Commitment(extensyv_id=extensyv_id, decision_id=d.id, option_id=option_id, committed_by=user_id,
                         summary=f"{d.title}: {option['label']}", terms={k: v for k, v in option.items()
                                                                           if k not in ("id", "label", "detail")},
                         card_id=card_id))
        s.commit()
        label, title, rule = option["label"], d.title, d.rule

    payload = {"decision_title": title, "option_id": option_id, "option": option, "via": via,
               "note": crypto.seal(user_id, note), "response": "approve", "card_shown": shown,
               "signoffs": sorted(_roles(decision_id))}
    if via == "vote":
        payload.update(rule=rule, endorsed_by=sorted(endorsed_by or []))
    ledger.record(extensyv_id, "decision_made", user_id, payload, decision_id)
    who = f"{rule} vote" if via == "vote" else _name(user_id)
    await messages.post_system(rt, decision_id, f"Decision made by {who}: {label}.",
                               {"decision": True, "option_id": option_id})
    _emit(extensyv_id, "decision_made", f"Decided: {title}", f"{who} chose {label}." if via != "vote"
          else f"Carried by {who}: {label}.", f"/extensyvs/{extensyv_id}/ledger")
    hub.publish({"type": "decision_updated", "decision_id": decision_id}, extensyv_id)
    _closed(decision_id, "decided")
    await maybe_close(rt, extensyv_id)
    with session_scope() as s:
        return get_decision(s, decision_id)


def _emit(extensyv_id: str, event: str, title: str, text: str, path: str) -> None:
    """Queue a Slack/Teams/webhook notification for the Extensyv's organization (never blocks the caller)."""
    from . import webhooks
    try:
        with session_scope() as s:
            m = s.get(Extensyv, extensyv_id)
        if m and not (m.shadow and event in ("decision_made", "decision_failed")):  # never tell other systems about a shadow decision
            webhooks.emit(m.org_id, event, title, text, path)
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger("extensyv.webhooks").exception("could not queue %s", event)


def _closed(decision_id: str, outcome: str) -> None:
    from . import hooks
    hooks.emit("decision_closed", decision_id=decision_id, outcome=outcome)


def _roles(decision_id: str) -> set[str]:
    with session_scope() as s:
        return signoff_roles(s, decision_id)


def _name(user_id: str) -> str:
    with session_scope() as s:
        u = s.get(User, user_id)
        return u.name if u else user_id


async def maybe_close(rt: "Runtime", extensyv_id: str) -> None:
    with session_scope() as s:
        m = get_extensyv(s, extensyv_id)
        if m.status != "running":
            return
        open_left = s.exec(select(Decision).where(Decision.extensyv_id == extensyv_id,
                                                  Decision.status.not_in(FINAL))).first()
        if open_left:
            return
        m.status = "closed"
        s.add(m)
        s.commit()
        outcomes = {d.id: d.status for d in s.exec(select(Decision).where(Decision.extensyv_id == extensyv_id)).all()}
    ledger.record(extensyv_id, "extensyv_closed", "system", {"outcomes": outcomes})
    hub.publish({"type": "extensyv_updated"}, extensyv_id)
    from . import hooks
    hooks.emit("extensyv_closed", extensyv_id=extensyv_id)


# ----------------------------------------------------------------------------------------------- takeover etc.
async def takeover(rt: "Runtime", decision_id: str, user_id: str, via: str = "button") -> Decision:
    from . import messages

    with session_scope() as s:
        d = get_decision(s, decision_id)
        authority.check_takeover(user_id, d)
        if d.status in FINAL:
            raise Conflict(f"Decision already {d.status}")
        d.takeover_by, d.phase, d.status = user_id, "takeover", "open"
        s.add(d)
        for c in s.exec(select(Card).where(Card.decision_id == d.id, Card.status == "pending")).all():
            c.status = "superseded"
            s.add(c)
        s.commit()
        extensyv_id = d.extensyv_id
    ledger.record(extensyv_id, "takeover_started", user_id, {"via": via}, decision_id)
    await messages.post_system(rt, decision_id, f"{_name(user_id)} took over. The agents are paused.",
                               {"takeover": True})
    hub.publish({"type": "decision_updated", "decision_id": decision_id}, extensyv_id)
    with session_scope() as s:
        return get_decision(s, decision_id)


async def resume(rt: "Runtime", decision_id: str, user_id: str) -> Decision:
    """Structured handback: the agents deliberate again with everything the human said in context."""
    from . import messages

    with session_scope() as s:
        d = get_decision(s, decision_id)
        extensyv = get_extensyv(s, d.extensyv_id)
        if user_id not in (d.decider_id, extensyv.owner_id):
            raise AuthorityError(user_id, "resume", "only the decider or the owner can hand back to the agents")
        if d.status in FINAL:
            raise Conflict(f"Decision already {d.status}")
        if d.phase == "running":
            raise Conflict("Deliberation is already running")
        if extensyv.status != "running":
            raise Conflict("The space is not running")
        if d.iteration >= rt.settings.max_iterations:
            raise Conflict("Maximum deliberation iterations reached; decide directly")
        d.takeover_by = None
        s.add(d)
        s.commit()
        extensyv_id = d.extensyv_id
    ledger.record(extensyv_id, "handback", user_id, {}, decision_id)
    await messages.post_system(rt, decision_id, f"{_name(user_id)} handed back to the agents.", {"handback": True})
    rt.orchestrator.spawn(decision_id)
    with session_scope() as s:
        return get_decision(s, decision_id)


async def signoff(rt: "Runtime", decision_id: str, user_id: str, role: str, note: str = "") -> Signoff:
    from . import messages

    with session_scope() as s:
        d = get_decision(s, decision_id)
        user = s.get(User, user_id)
        if not user:
            raise NotFound("User not found")
        if user_id not in participants(s, d.extensyv_id):
            raise AuthorityError(user_id, "signoff", "only participants can sign off")
        from .orgs import functional_roles
        extensyv = s.get(Extensyv, d.extensyv_id)
        authority.check_signoff(user.id, user.name, functional_roles(s, extensyv.org_id, user.id), role)
        if d.status in FINAL:
            raise Conflict(f"Decision already {d.status}")
        row = Signoff(extensyv_id=d.extensyv_id, decision_id=d.id, role=role, user_id=user_id, note=note)
        s.add(row)
        s.commit()
        extensyv_id, name = d.extensyv_id, user.name
    ledger.record(extensyv_id, "signoff_recorded", user_id, {"role": role, "note": crypto.seal(user_id, note)}, decision_id)
    await messages.post_system(rt, decision_id, f"{name} signed off as {role}.", {"signoff": role})
    hub.publish({"type": "decision_updated", "decision_id": decision_id}, extensyv_id)
    with session_scope() as s:
        d = get_decision(s, decision_id)
        waiting = authority.is_collective(d) and d.voting_opened_at is not None and d.status not in FINAL
    if waiting:  # a passed vote may have been waiting for this sign-off
        from . import governance
        await governance.settle(rt, decision_id)
    return row


async def expire_overdue(rt: "Runtime", now: datetime | None = None) -> int:
    """Decisions past their deadline without a decision are marked failed."""
    now = now or utcnow()
    expired: list[tuple[str, str]] = []
    with session_scope() as s:
        for d in s.exec(select(Decision).where(Decision.status.not_in(FINAL))).all():
            if authority.is_collective(d) and d.voting_opened_at is not None:
                continue  # an open vote is settled by its tally (governance.tick below)
            extensyv = s.get(Extensyv, d.extensyv_id)
            if extensyv is None:
                continue  # the Extensyv was removed out of band: there is nothing to expire, and nothing to crash on
            if extensyv.status == "running" and to_utc(d.deadline) < now:
                d.status, d.phase = "failed", "idle"
                s.add(d)
                for c in s.exec(select(Card).where(Card.decision_id == d.id, Card.status == "pending")).all():
                    c.status = "superseded"
                    s.add(c)
                expired.append((d.extensyv_id, d.id))
        s.commit()
    from . import messages

    for extensyv_id, did in expired:
        ledger.record(extensyv_id, "decision_failed", "system", {"reason": "deadline passed"}, did)
        await messages.post_system(rt, did, "Deadline passed without a decision.", {"expired": True})
        _emit(extensyv_id, "decision_failed", "A decision expired", "The deadline passed without a decision.",
              f"/extensyvs/{extensyv_id}/room")
        hub.publish({"type": "decision_updated", "decision_id": did}, extensyv_id)
        _closed(did, "failed")
        await maybe_close(rt, extensyv_id)
    from . import governance
    await governance.tick(rt, now)
    return len(expired)


async def fail(rt: "Runtime", decision_id: str, reason: str, record: bool = True) -> None:
    """Mark a decision failed. `record=False` when the caller already ledgered decision_failed (with a tally)."""
    from . import messages

    with session_scope() as s:
        d = get_decision(s, decision_id)
        if d.status in FINAL:
            return
        d.status, d.phase, d.outcome_reason = "failed", "idle", reason
        s.add(d)
        if authority.is_collective(d):  # voters' cards close with the vote
            for c in s.exec(select(Card).where(Card.decision_id == d.id, Card.status == "pending")).all():
                c.status = "answered" if c.response else "superseded"
                s.add(c)
        s.commit()
        extensyv_id = d.extensyv_id
    if record:
        ledger.record(extensyv_id, "decision_failed", "system", {"reason": reason}, decision_id)
    await messages.post_system(rt, decision_id, f"Decision failed: {reason}", {"failed": True})
    _emit(extensyv_id, "decision_failed", "A decision failed", reason, f"/extensyvs/{extensyv_id}/room")
    hub.publish({"type": "decision_updated", "decision_id": decision_id}, extensyv_id)
    _closed(decision_id, "failed")
    await maybe_close(rt, extensyv_id)
