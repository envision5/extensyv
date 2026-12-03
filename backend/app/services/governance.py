"""Decision rules beyond a single decider: voter rolls, votes, quorum, veto, notice, deadlines and the tally.

Rules (Decision.rule):
  single         v0.1 behaviour: the decider's card response or direct decision closes it (not handled here)
  majority       an option approved by more than half of the non-abstaining votes
  supermajority  an option approved by at least `threshold` (0.5 < t <= 1) of the non-abstaining votes
  unanimous      every eligible voter votes; nobody rejects; all approvals are for the same option
  approvers      every user in `approver_ids` approves the same option
  consent        the proposal on the card passes unless someone objects (a reject with a reason)
Modifiers: `veto_ids` (any of them rejecting fails the decision), `quorum` (<= 1: fraction of eligible voters,
> 1: head count, who must cast a vote, abstentions included), `notice_hours` (no voting before created_at + notice),
`voting_deadline` (the tally is final then; default: the decision deadline).

Only humans vote. A passed tally closes the decision through decisions.commit(via="vote"), so owner constraints,
sign-offs, approval_above and the rule judge still apply.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, select

from .. import crypto
from ..db import session_scope
from ..events import hub
from ..models import Card, Decision, Mandate, Extensyv, User, Vote
from ..orchestrator import authority
from ..orchestrator.authority import AuthorityError
from ..util import iso, to_utc, utcnow
from . import ledger
from .errors import Blocked, Conflict, Invalid, NotFound

if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime

RULES = {"single", "majority", "supermajority", "unanimous", "approvers", "consent"}
CHOICES = {"approve", "reject", "abstain"}
DEFAULT_SUPERMAJORITY = 2 / 3
FINAL = {"decided", "failed"}
VOTE_ACTOR = "vote"  # Commitment.committed_by / ledger actor when a tally closes a decision


# ----------------------------------------------------------------------------------------------- setup
def validate_spec(s: Session, extensyv: Extensyv, *, rule: str, threshold: float | None, approver_ids: list[str],
                  veto_ids: list[str], quorum: float | None, voters: list[str], notice_hours: float,
                  voting_deadline: datetime | None, deadline: datetime | None, created_at: datetime) -> dict[str, Any]:
    """Normalised governance columns for a new Decision. Raises Invalid on anything inconsistent."""
    rule = rule or "single"
    if rule not in RULES:
        raise Invalid(f"rule must be one of {sorted(RULES)}")
    mandates = {m.user_id: m for m in s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv.id)).all()}

    def ids(field: str, raw: list[str] | None) -> list[str]:
        out = list(dict.fromkeys(x.strip() for x in raw or [] if isinstance(x, str) and x.strip()))
        unknown = [x for x in out if x not in mandates]
        if unknown:
            raise Invalid(f"{field}: {', '.join(unknown)} not a participant of this Extensyv")
        return out

    voters, approver_ids, veto_ids = ids("voters", voters), ids("approver_ids", approver_ids), ids("veto_ids", veto_ids)
    notice_hours = float(notice_hours or 0)
    if notice_hours < 0:
        raise Invalid("notice_hours cannot be negative")
    if rule == "single":
        if threshold is not None or approver_ids or veto_ids or quorum is not None or voters or notice_hours \
                or voting_deadline is not None:
            raise Invalid("threshold, approver_ids, veto_ids, quorum, voters, notice_hours and voting_deadline "
                          "only apply to voting rules (majority, supermajority, unanimous, approvers, consent)")
        return {"rule": "single"}
    if threshold is not None and not (0.5 < float(threshold) <= 1):
        raise Invalid("threshold must be greater than 0.5 and at most 1")
    if rule == "supermajority":
        threshold = float(threshold) if threshold is not None else DEFAULT_SUPERMAJORITY
    elif threshold is not None:
        raise Invalid("threshold only applies to the supermajority rule")
    if rule == "approvers" and not approver_ids:
        raise Invalid("the approvers rule needs approver_ids")
    if rule != "approvers" and approver_ids:
        raise Invalid("approver_ids only apply to the approvers rule")
    informed = [u for u in voters if mandates[u].authority_level == "informed"]
    if informed:
        raise Invalid(f"voters: {', '.join(informed)} only observe this Extensyv (informed)")
    roll = _roll(voters, approver_ids, veto_ids, mandates)
    if not roll:
        raise Invalid("this decision has no eligible voters")
    if quorum is not None:
        quorum = float(quorum)
        if quorum <= 0:
            raise Invalid("quorum must be positive")
        if quorum > 1 and (quorum != int(quorum) or quorum > len(roll)):
            raise Invalid(f"quorum as a head count must be a whole number of at most {len(roll)} eligible voters")
    opens = to_utc(created_at) + timedelta(hours=notice_hours)
    if voting_deadline is not None:
        voting_deadline = to_utc(voting_deadline)
        if voting_deadline <= opens:
            raise Invalid("voting_deadline must be after the notice period ends")
        if deadline is not None and voting_deadline > to_utc(deadline):
            raise Invalid("voting_deadline cannot be after the decision deadline")
    if deadline is not None and to_utc(deadline) <= opens:
        raise Invalid("the decision deadline falls inside the notice period")
    return {"rule": rule, "threshold": threshold, "approver_ids": approver_ids, "veto_ids": veto_ids,
            "quorum": quorum, "voters": voters, "notice_hours": notice_hours, "voting_deadline": voting_deadline}


def _roll(voters: list[str], approver_ids: list[str], veto_ids: list[str], mandates: dict[str, Mandate]) -> list[str]:
    base = voters or [u for u, m in mandates.items() if m.authority_level != "informed"]
    return list(dict.fromkeys([*base, *approver_ids, *veto_ids]))


def eligible_voters(s: Session, d: Decision) -> list[str]:
    """The voter roll: `voters` (default every non-informed participant), plus approvers and veto holders."""
    if not authority.is_collective(d):
        return []
    mandates = {m.user_id: m for m in s.exec(select(Mandate).where(Mandate.extensyv_id == d.extensyv_id)
                                              .order_by(Mandate.created_at)).all()}
    return [u for u in _roll(list(d.voters or []), list(d.approver_ids or []), list(d.veto_ids or []), mandates)
            if u in mandates]


def opens_at(d: Decision) -> datetime:
    return to_utc(d.created_at) + timedelta(hours=float(d.notice_hours or 0))


def closes_at(d: Decision) -> datetime:
    dl = to_utc(d.deadline)
    return min(to_utc(d.voting_deadline), dl) if d.voting_deadline else dl


def quorum_needed(d: Decision, n: int) -> int:
    if d.quorum is None:
        return 0
    q = float(d.quorum)
    return math.ceil(q * n - 1e-9) if q <= 1 else int(q)


# ----------------------------------------------------------------------------------------------- the tally
def _votes(s: Session, d: Decision) -> list[Vote]:
    return list(s.exec(select(Vote).where(Vote.decision_id == d.id, Vote.iteration == d.iteration)
                       .order_by(Vote.created_at)).all())


def _meets(approvals: int, denom: int, d: Decision) -> bool:
    if denom <= 0 or approvals <= 0:
        return False
    if d.rule == "majority":
        return approvals * 2 > denom
    return approvals >= (d.threshold or DEFAULT_SUPERMAJORITY) * denom - 1e-9


def evaluate(d: Decision, votes: list[Vote], eligible: list[str], now: datetime,
             names: dict[str, str] | None = None) -> dict[str, Any]:
    """Pure tally. `status`: waiting_notice | open | passed | failed; `option_id` and `reason` say why."""
    names = names or {}
    nm = lambda u: names.get(u, u)  # noqa: E731
    roll = set(eligible)
    by_user = {v.user_id: v for v in votes if v.user_id in roll}
    n, cast = len(eligible), len(by_user)
    remaining = n - cast
    approve: dict[str, int] = {o["id"]: 0 for o in d.options}
    for v in by_user.values():
        if v.choice == "approve" and v.option_id:
            approve[v.option_id] = approve.get(v.option_id, 0) + 1
    rejects = [u for u, v in by_user.items() if v.choice == "reject"]
    abstain = sum(1 for v in by_user.values() if v.choice == "abstain")
    need = quorum_needed(d, n)
    quorum_met = cast >= need
    final = remaining == 0 or now >= closes_at(d)
    tally: dict[str, Any] = {
        "rule": d.rule, "eligible": n, "cast": cast, "approve_by_option": approve, "reject": len(rejects),
        "abstain": abstain, "quorum_required": need, "quorum_met": quorum_met, "voting_open": False,
        "opens_at": iso(opens_at(d)), "closes_at": iso(closes_at(d)), "status": "open", "option_id": None,
        "reason": None,
    }
    if d.status == "decided":
        return {**tally, "status": "passed", "option_id": d.chosen_option_id, "reason": d.outcome_reason}
    if d.status == "failed":
        return {**tally, "status": "failed", "reason": d.outcome_reason}
    if now < opens_at(d):
        return {**tally, "status": "waiting_notice", "reason": f"voting opens at {iso(opens_at(d))}"}
    if d.voting_opened_at is None:
        return {**tally, "reason": "the agents are still deliberating"}
    tally["voting_open"] = True

    def done(status: str, reason: str, option_id: str | None = None) -> dict[str, Any]:
        return {**tally, "status": status, "reason": reason, "option_id": option_id}

    vetoed = [u for u in rejects if u in set(d.veto_ids or [])]
    if vetoed:
        return done("failed", f"vetoed by {nm(vetoed[0])}")
    vetoes_pending = any(u not in by_user for u in d.veto_ids or [])
    can_close_early = not vetoes_pending

    if d.rule in ("majority", "supermajority"):
        counted = cast - abstain
        label = "a majority" if d.rule == "majority" else f"a {(d.threshold or DEFAULT_SUPERMAJORITY):.0%} supermajority"
        if final:
            if not quorum_met:
                return done("failed", f"quorum not met ({cast} of {need} required votes)")
            best = max(approve, key=lambda o: approve[o], default=None)
            if best and _meets(approve[best], counted, d):
                return done("passed", f"{approve[best]} of {counted} votes for {_label(d, best)}", best)
            return done("failed", f"no option reached {label}")
        for o, a in approve.items():
            if quorum_met and can_close_early and _meets(a, counted + remaining, d):
                return done("passed", f"{a} of {n} eligible voters approved {_label(d, o)}", o)
        if not any(_meets(a + remaining, counted + remaining, d) for a in approve.values()):
            return done("failed", f"no option can reach {label} any more")
        return tally

    if d.rule == "unanimous":
        if rejects:
            return done("failed", f"{nm(rejects[0])} voted against")
        chosen = [o for o, a in approve.items() if a]
        if len(chosen) > 1:
            return done("failed", "voters approved different options")
        if remaining == 0:
            if not chosen:
                return done("failed", "nobody approved an option")
            return done("passed", f"unanimous for {_label(d, chosen[0])}", chosen[0])
        if final:
            return done("failed", f"not every voter voted ({cast} of {n})")
        return tally

    if d.rule == "approvers":
        approvers = list(d.approver_ids or [])
        for u in approvers:
            v = by_user.get(u)
            if v and v.choice != "approve":
                return done("failed", f"required approver {nm(u)} {'rejected' if v.choice == 'reject' else 'abstained'}")
        picked = {by_user[u].option_id for u in approvers if u in by_user}
        if len(picked) > 1:
            return done("failed", "required approvers approved different options")
        missing = [u for u in approvers if u not in by_user]
        if not missing and (can_close_early or final):
            if not quorum_met:
                if final:
                    return done("failed", f"quorum not met ({cast} of {need} required votes)")
                return tally
            o = picked.pop()
            return done("passed", f"approved by every required approver: {_label(d, o)}", o)
        if final:
            return done("failed", f"required approver {nm(missing[0])} did not vote" if missing
                        else f"quorum not met ({cast} of {need} required votes)")
        return tally

    if d.rule == "consent":
        proposal = d.proposal_option_id
        if rejects:
            return done("failed", f"{nm(rejects[0])} objected")
        if remaining == 0 or final:
            if not quorum_met:
                return done("failed", f"quorum not met ({cast} of {need} required votes)")
            return done("passed", f"no objection to {_label(d, proposal)}", proposal)
        return tally
    return tally


def _label(d: Decision, option_id: str | None) -> str:
    o = next((o for o in d.options if o["id"] == option_id), None)
    return o["label"] if o else str(option_id)


def _names(s: Session, ids: list[str] | set[str]) -> dict[str, str]:
    ids = set(ids)
    return {u.id: u.name for u in s.exec(select(User).where(User.id.in_(ids))).all()} if ids else {}


def tally(s: Session, d: Decision, now: datetime | None = None) -> dict[str, Any] | None:
    """The live tally (None for single-rule decisions). Includes current commit blockers once passed."""
    if not authority.is_collective(d):
        return None
    eligible = eligible_voters(s, d)
    out = evaluate(d, _votes(s, d), eligible, now or utcnow(), _names(s, eligible))
    out["blockers"] = []
    if out["status"] == "passed" and d.status not in FINAL and out["option_id"]:
        from . import decisions
        option = next(o for o in d.options if o["id"] == out["option_id"])
        out["blockers"] = [v.reason for v in decisions.commit_blockers(
            s, d, option, VOTE_ACTOR, endorsed_by=endorsers(s, d, out["option_id"]))]
    return out


def endorsers(s: Session, d: Decision, option_id: str) -> set[str]:
    return {v.user_id for v in _votes(s, d) if v.choice == "approve" and v.option_id == option_id}


def decision_fields(s: Session, d: Decision) -> dict[str, Any]:
    """Governance fields for decision_out."""
    return {"rule": d.rule or "single", "threshold": d.threshold, "approver_ids": list(d.approver_ids or []),
            "veto_ids": list(d.veto_ids or []), "quorum": d.quorum, "voters": eligible_voters(s, d),
            "notice_hours": d.notice_hours or 0, "voting_deadline": iso(d.voting_deadline),
            "proposal_option_id": d.proposal_option_id, "outcome_reason": d.outcome_reason, "tally": tally(s, d)}


# ----------------------------------------------------------------------------------------------- recommendations
def agent_recommendation(ctx: Any, user_id: str, proposal_option_id: str | None, rule: str) -> dict[str, Any] | None:
    """What the voter's own advocate agent recommends, from its latest position in this iteration. Advisory only."""
    pos = ctx.latest_positions().get(user_id)
    if pos is None:
        return None
    blocked = {b.option_id: b.red_line for b in pos.blocked_options}
    valid = [o for o in pos.ranking if any(x.id == o for x in ctx.options)]
    if rule == "consent":
        target = proposal_option_id
        choice = "reject" if target in blocked else "approve"
    else:
        target = next((o for o in valid if o not in blocked), None)
        choice = "approve" if target else "reject"
    reason = blocked.get(target) if choice == "reject" else None
    return {"choice": choice, "option_id": target if choice == "approve" else None,
            "label": ctx.label(target) if target else None, "confidence": pos.confidence,
            "position": pos.position[:600], "reason": reason, "source": f"agent:{user_id}"}


# ----------------------------------------------------------------------------------------------- opening a round
def mark_voting_opened(s: Session, d: Decision, proposal_option_id: str | None) -> None:
    """Called by cards.create_card for voting rules, inside its transaction."""
    d.voting_opened_at = utcnow()
    d.voting_notified = False
    d.proposal_option_id = proposal_option_id
    d.status, d.phase = "voting", "awaiting_human"
    s.add(d)


def notify_if_open(decision_id: str, now: datetime | None = None) -> bool:
    """E-mail every voter once voting is actually open (after the notice period)."""
    from . import notify
    now = now or utcnow()
    with session_scope() as s:
        d = s.get(Decision, decision_id)
        if (not d or d.status in FINAL or not authority.is_collective(d) or d.voting_opened_at is None
                or d.voting_notified or now < opens_at(d)):
            return False
        d.voting_notified = True
        s.add(d)
        s.commit()
        m = s.get(Extensyv, d.extensyv_id)
        if m is None:
            return False  # the Extensyv was removed out of band: nobody to notify
        roll = eligible_voters(s, d)
        users = [u for u in s.exec(select(User).where(User.id.in_(roll))).all() if u.status == "active"]
        org_id, title, extensyv_id = m.org_id, d.title, d.extensyv_id
        closes = iso(closes_at(d))
        rule = d.rule
    for u in users:
        notify.enqueue(u.email, f"Voting is open: {title}",
                       f"\"{title}\" is decided by {rule} vote. Cast your vote before {closes}:\n"
                       f"{notify._link('/inbox')}\n", org_id)
    ledger.record(extensyv_id, "voting_opened", "system", {"rule": rule, "eligible": roll, "closes_at": closes},
                  decision_id)
    hub.publish({"type": "decision_updated", "decision_id": decision_id}, extensyv_id)
    return True


# ----------------------------------------------------------------------------------------------- voting
async def cast_vote(rt: "Runtime", decision_id: str, user_id: str, choice: str, option_id: str | None = None,
                    note: str | None = None) -> dict[str, Any]:
    """Record (or replace) a human's vote for the current round, ledger it, re-tally, close if decided."""
    note = (note or "").strip() or None
    with session_scope() as s:
        d = s.get(Decision, decision_id)
        if not d:
            raise NotFound("Decision not found")
        extensyv_id = d.extensyv_id
        eligible = eligible_voters(s, d)
        try:
            authority.check_vote(user_id, d, set(eligible))
        except AuthorityError as e:
            ledger.record(extensyv_id, "authority_denied", user_id, {"action": "vote", "reason": e.reason}, decision_id)
            raise
        if d.status in FINAL:
            raise Conflict(f"Decision already {d.status}")
        now = utcnow()
        if now < opens_at(d):
            raise Conflict(f"Voting opens at {iso(opens_at(d))} (notice period)")
        if d.voting_opened_at is None:
            raise Conflict("Voting has not opened: the agents are still deliberating")
        if now >= closes_at(d):
            raise Conflict("Voting has closed")
        if choice not in CHOICES:
            raise Invalid("choice must be approve, reject or abstain")
        valid = {o["id"] for o in d.options}
        if choice == "approve":
            if d.rule == "consent":
                option_id = option_id or d.proposal_option_id
                if option_id != d.proposal_option_id:
                    raise Invalid(f"Consent is given to the proposal on the table ({d.proposal_option_id})")
            if not option_id or option_id not in valid:
                raise Invalid("Choose one of the decision's options to approve")
        else:
            if option_id is not None:
                raise Invalid("option_id only goes with an approve vote")
            if choice == "reject" and d.rule == "consent" and not note:
                raise Invalid("An objection needs a reason: say what would make it acceptable")
        card = s.exec(select(Card).where(Card.decision_id == d.id, Card.user_id == user_id,
                                         Card.status == "pending")).first()
        sealed = crypto.seal(user_id, note)
        row = s.exec(select(Vote).where(Vote.decision_id == d.id, Vote.iteration == d.iteration,
                                        Vote.user_id == user_id)).first()
        changed = row is not None
        if row is None:
            row = Vote(extensyv_id=extensyv_id, decision_id=d.id, iteration=d.iteration, user_id=user_id, choice=choice)
        row.choice, row.option_id, row.note, row.updated_at = choice, option_id, sealed, now
        row.card_id = card.id if card else row.card_id
        s.add(row)
        if card:
            card.response, card.response_option_id, card.response_at = choice, option_id, now
            s.add(card)  # stays pending until the decision closes (votes may be changed until then)
        s.commit()
        iteration, rule = d.iteration, d.rule
    ledger.record(extensyv_id, "vote_cast", user_id,
                  {"choice": choice, "option_id": option_id, "note": sealed, "iteration": iteration, "rule": rule,
                   "changed": changed}, decision_id)
    if choice == "reject" and rule == "consent":
        ledger.record(extensyv_id, "consent_objection", user_id, {"note": sealed, "iteration": iteration}, decision_id)
    return await settle(rt, decision_id, record_tally=True)


async def settle(rt: "Runtime", decision_id: str, *, record_tally: bool = False,
                 now: datetime | None = None) -> dict[str, Any]:
    """Re-tally and act on it: commit on pass (unless blocked), fail when it can no longer pass."""
    from . import decisions
    with session_scope() as s:
        d = decisions.get_decision(s, decision_id)
        extensyv_id = d.extensyv_id
        t = tally(s, d, now)
        endorsed = endorsers(s, d, t["option_id"]) if t and t["option_id"] else set()
        status = d.status
    if t is None:
        raise Invalid("This decision has a single decider and is not put to a vote")
    public = {k: t[k] for k in ("eligible", "cast", "approve_by_option", "reject", "abstain", "quorum_met",
                                "status", "option_id", "reason")}
    if record_tally:
        ledger.record(extensyv_id, "vote_tallied", "system", public, decision_id)
    if status not in FINAL:
        if t["status"] == "passed":
            await _close_passed(rt, decision_id, t, endorsed)
        elif t["status"] == "failed":
            ledger.record(extensyv_id, "decision_failed", "system", {"reason": t["reason"], "tally": public},
                          decision_id)
            await decisions.fail(rt, decision_id, t["reason"], record=False)
    hub.publish({"type": "decision_updated", "decision_id": decision_id, "tally": public}, extensyv_id)
    with session_scope() as s:
        return tally(s, decisions.get_decision(s, decision_id), now)


_PERMANENT = {"max_amount", "max_term_months", "field_max", "field_min", "field_required", "rule"}


async def _close_passed(rt: "Runtime", decision_id: str, t: dict[str, Any], endorsed: set[str]) -> None:
    from . import decisions
    with session_scope() as s:
        d = decisions.get_decision(s, decision_id)
        extensyv_id = d.extensyv_id
        if not d.outcome_reason:
            d.outcome_reason = t["reason"]
            s.add(d)
            s.commit()
            first = True
        else:
            first = False
    public = {k: t[k] for k in ("eligible", "cast", "approve_by_option", "reject", "abstain", "quorum_met")}
    if first:
        ledger.record(extensyv_id, "decision_passed", "system",
                      {"option_id": t["option_id"], "reason": t["reason"], "tally": public}, decision_id)
    try:
        await decisions.commit(rt, decision_id=decision_id, user_id=VOTE_ACTOR, option_id=t["option_id"],
                               note=None, via="vote", endorsed_by=endorsed)
    except Blocked as e:
        permanent = [v for v in e.violations if v.kind in _PERMANENT]
        approval = [v for v in e.violations if v.kind == "approval_above"]
        if permanent or (approval and t["cast"] >= t["eligible"]):
            reason = "passed option is blocked by owner constraints: " + "; ".join(
                v.reason for v in (permanent or approval))
            ledger.record(extensyv_id, "decision_failed", "system", {"reason": reason, "tally": public}, decision_id)
            await decisions.fail(rt, decision_id, reason, record=False)
        # otherwise: waiting for a sign-off (or the approver's vote); settle() runs again when that arrives


def list_votes(s: Session, d: Decision) -> list[dict[str, Any]]:
    rows = _votes(s, d)
    names = _names(s, {v.user_id for v in rows})
    return [{"user_id": v.user_id, "name": names.get(v.user_id, v.user_id), "choice": v.choice,
             "option_id": v.option_id, "option_label": _label(d, v.option_id) if v.option_id else None,
             "note": crypto.reveal(v.note), "iteration": v.iteration, "created_at": iso(v.created_at),
             "updated_at": iso(v.updated_at)} for v in rows]


# ----------------------------------------------------------------------------------------------- scheduler
async def tick(rt: "Runtime", now: datetime | None = None) -> int:
    """Voting housekeeping (called from decisions.expire_overdue on each scheduler tick): announce voting once the
    notice period ends, and settle tallies whose voting deadline has passed. Returns decisions settled."""
    now = now or utcnow()
    with session_scope() as s:
        rows = [(d.id, d.voting_notified, closes_at(d) <= now, bool(d.outcome_reason), to_utc(d.deadline) <= now)
                for d in s.exec(select(Decision).where(Decision.rule != "single", Decision.status.not_in(FINAL),
                                                       Decision.voting_opened_at.is_not(None))).all()
                if s.get(Extensyv, d.extensyv_id).status == "running"]
    from . import decisions
    settled = 0
    for did, notified, due, passed_waiting, overdue in rows:
        if not notified:
            notify_if_open(did, now)
        if not due:
            continue
        if passed_waiting:  # carried, but waiting for a sign-off: give up at the decision deadline
            if overdue:
                with session_scope() as s:
                    t = tally(s, decisions.get_decision(s, did), now)
                await decisions.fail(rt, did, "deadline passed before the carried motion could be committed: "
                                     + "; ".join(t["blockers"] if t else []))
                settled += 1
            continue
        await settle(rt, did, record_tally=True, now=now)
        settled += 1
    return settled
