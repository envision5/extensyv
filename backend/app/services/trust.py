"""Trust measurement: does each agent represent its person faithfully, and does the room's recommendation hold up?

- When a decision closes (hook `decision_closed`, and lazily from GET /api/trust/pending) every human whose agent
  took part gets a rating request: "Did your agent represent you?" (1-5, plus an optional note on what it got wrong,
  sealed with crypto.seal so only the person can read it and erasure shreds it).
- `record_outcome` compares the final decision with the card's recommendation and each agent's final ranking, and
  estimates the human time the Extensyv returned.
- Suggestions turn low ratings, notes and mismatches (the agent ranked X first, the person chose Y) into mandate
  edits: a deterministic heuristic, rewritten by the organization's model when one is configured.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field
from sqlmodel import Session, select

from .. import crypto, tenancy
from ..config import get_settings
from ..db import session_scope
from ..models import (
    Card,
    CheckIn,
    Commitment,
    Decision,
    DecisionOutcome,
    DeliberationMessage,
    Mandate,
    Extensyv,
    RepresentationRating,
    User,
    Vote,
)
from ..util import iso, to_utc, utcnow
from . import app_settings, hooks
from .errors import Conflict, Invalid, NotFound

log = logging.getLogger("extensyv.trust")
FINAL = ("decided", "failed")
LOW_SCORE = 2


# ----------------------------------------------------------------------------------------------- outcomes
def _agents_in(s: Session, decision_id: str) -> set[str]:
    actors = s.exec(select(DeliberationMessage.actor_id).where(DeliberationMessage.decision_id == decision_id,
                                                               DeliberationMessage.actor_kind == "agent")).all()
    return {a.removeprefix("agent:") for a in actors if a.startswith("agent:")}


def final_rankings(s: Session, decision_id: str) -> dict[str, list[str]]:
    """Each agent's last ranking (DeliberationMessage meta "ranking") in the last iteration that had rankings."""
    msgs = s.exec(select(DeliberationMessage).where(DeliberationMessage.decision_id == decision_id,
                                                    DeliberationMessage.actor_kind == "agent")
                  .order_by(DeliberationMessage.iteration, DeliberationMessage.seq)).all()
    ranked = [m for m in msgs if isinstance((m.meta or {}).get("ranking"), list) and m.meta["ranking"]]
    if not ranked:
        return {}
    last = max(m.iteration for m in ranked)
    out: dict[str, list[str]] = {}
    for m in ranked:
        if m.iteration == last and m.actor_id.startswith("agent:"):
            out[m.actor_id.removeprefix("agent:")] = [str(x) for x in m.meta["ranking"]]
    return out


def _recommended(s: Session, d: Decision) -> str | None:
    cards = s.exec(select(Card).where(Card.decision_id == d.id).order_by(Card.iteration.desc(),
                                                                          Card.shown_at.desc())).all()
    preferred = [c for c in cards if c.user_id == d.decider_id] + [c for c in cards if c.user_id != d.decider_id]
    for c in preferred:
        rec = (c.payload or {}).get("recommended_option_id")
        if rec:
            return rec
    return None


def _human_activity(s: Session, d: Decision) -> tuple[int, int]:
    """(interventions, actions): interventions are human posts, objections and takeovers; actions add card views,
    card answers, check-in answers and votes."""
    posts = len(s.exec(select(DeliberationMessage.id).where(DeliberationMessage.decision_id == d.id,
                                                            DeliberationMessage.actor_kind == "human")).all())
    cards = s.exec(select(Card).where(Card.decision_id == d.id)).all()
    pushback = sum(1 for c in cards if c.response in ("object", "takeover"))
    views = sum(1 for c in cards if c.viewed_at is not None)
    answers = sum(1 for c in cards if c.response is not None)
    checkins = len(s.exec(select(CheckIn.id).where(CheckIn.decision_id == d.id,
                                                   CheckIn.answered_at.is_not(None))).all())
    votes = len(s.exec(select(Vote.id).where(Vote.decision_id == d.id)).all())
    return posts + pushback, posts + views + answers + checkins + votes


def _closed_at(s: Session, d: Decision) -> datetime:
    c = s.exec(select(Commitment).where(Commitment.decision_id == d.id)).first()
    if c is not None:
        return to_utc(c.created_at)
    last = s.exec(select(DeliberationMessage.created_at).where(DeliberationMessage.decision_id == d.id)
                  .order_by(DeliberationMessage.seq.desc()).limit(1)).first()
    return to_utc(last) if last else utcnow()


def compute_outcome(s: Session, d: Decision, m: Extensyv) -> DecisionOutcome:
    rankings = final_rankings(s, d.id)
    chosen = d.chosen_option_id if d.status == "decided" else None
    recommended = _recommended(s, d)
    per_agent = {}
    for uid, ranking in rankings.items():
        per_agent[uid] = {"top_choice": ranking[0] if ranking else None,
                          "rank_of_chosen": ranking.index(chosen) + 1 if chosen in ranking else None}
    first = s.exec(select(DeliberationMessage.created_at).where(DeliberationMessage.decision_id == d.id)
                   .order_by(DeliberationMessage.seq).limit(1)).first()
    started = to_utc(first) if first else to_utc(d.created_at)
    minutes = max(0.0, (_closed_at(s, d) - started).total_seconds() / 60)
    interventions, actions = _human_activity(s, d)
    participants = len(s.exec(select(Mandate.id).where(Mandate.extensyv_id == m.id)).all())
    n_decisions = max(1, len(s.exec(select(Decision.id).where(Decision.extensyv_id == m.id)).all()))
    # one meeting covered all its decisions. A shadow Extensyv replaced nothing: the real meeting still happened.
    replaced = 0.0 if m.shadow else participants * (m.duration_minutes or 0) / n_decisions
    spent = actions * app_settings.for_org(m.org_id, "trust_minutes_per_action")
    return DecisionOutcome(org_id=m.org_id, extensyv_id=m.id, decision_id=d.id, outcome=d.status,
                           recommended_option_id=recommended, chosen_option_id=chosen,
                           matched_recommendation=bool(chosen and recommended and chosen == recommended),
                           per_agent=per_agent, iterations=d.iteration, minutes_to_decision=round(minutes, 2),
                           human_interventions=interventions, human_actions=actions,
                           minutes_replaced=round(replaced, 2), minutes_spent=round(spent, 2),
                           minutes_returned=round(max(0.0, replaced - spent), 2))


def record_outcome(decision_id: str) -> DecisionOutcome | None:
    """Compute (or recompute) the outcome of a closed decision. Returns None while the decision is open."""
    with tenancy.as_tenant(None), session_scope() as s:  # platform lookup: which organization owns it
        d = s.get(Decision, decision_id)
        m = s.get(Extensyv, d.extensyv_id) if d else None
        org_id = m.org_id if m else None
    if org_id is None:
        return None
    with tenancy.as_tenant(org_id), session_scope() as s:
        d, m = s.get(Decision, decision_id), s.get(Extensyv, d.extensyv_id)
        if d.status not in FINAL:
            return None
        fresh = compute_outcome(s, d, m)
        row = s.exec(select(DecisionOutcome).where(DecisionOutcome.decision_id == decision_id)).first()
        if row is None:
            row = fresh
        else:
            for k, v in fresh.model_dump(exclude={"id", "created_at"}).items():
                setattr(row, k, v)
        s.add(row)
        _request_ratings(s, d, m)
        s.commit()
        s.refresh(row)
        s.expunge(row)
        return row


def _request_ratings(s: Session, d: Decision, m: Extensyv) -> int:
    """Pending rating rows for every human whose agent took part (no commit)."""
    have = set(s.exec(select(RepresentationRating.user_id).where(RepresentationRating.decision_id == d.id)).all())
    humans = {u.id for u in s.exec(select(User).where(User.id.in_(_agents_in(s, d.id) or {""}))).all()}
    new = humans - have
    for uid in sorted(new):
        s.add(RepresentationRating(org_id=m.org_id, extensyv_id=m.id, decision_id=d.id, user_id=uid))
    return len(new)


def on_decision_closed(decision_id: str, outcome: str | None = None, **_: Any) -> None:
    try:
        record_outcome(decision_id)
    except Exception:  # noqa: BLE001 - measurement never breaks the decision flow
        log.exception("could not record the outcome of %s", decision_id)


hooks.subscribe("decision_closed", on_decision_closed)


# ----------------------------------------------------------------------------------------------- ratings
def _my_extensyvs(s: Session, org_id: str, user_id: str, allowed: set[str] | None) -> set[str]:
    ids = set(s.exec(select(Mandate.extensyv_id).where(Mandate.user_id == user_id)).all())
    ids = set(s.exec(select(Extensyv.id).where(Extensyv.id.in_(ids or {""}), Extensyv.org_id == org_id)).all())
    return ids & allowed if allowed is not None else ids


def ensure_pending(s: Session, org_id: str, user_id: str, allowed: set[str] | None = None) -> None:
    """Scheduler-free fallback: outcomes and rating requests for closed decisions that have none yet."""
    extensyvs = _my_extensyvs(s, org_id, user_id, allowed)
    if not extensyvs:
        return
    closed = s.exec(select(Decision.id).where(Decision.extensyv_id.in_(extensyvs), Decision.status.in_(FINAL))).all()
    done = set(s.exec(select(DecisionOutcome.decision_id).where(DecisionOutcome.decision_id.in_(closed or [""]))).all())
    rated = set(s.exec(select(RepresentationRating.decision_id).where(
        RepresentationRating.user_id == user_id, RepresentationRating.decision_id.in_(closed or [""]))).all())
    for did in closed:
        if did not in done or did not in rated:
            record_outcome(did)
    s.expire_all()


def _titles(s: Session, rows: list[RepresentationRating]) -> tuple[dict[str, Decision], dict[str, Extensyv]]:
    decs = {d.id: d for d in s.exec(select(Decision).where(Decision.id.in_({r.decision_id for r in rows} or {""}))).all()}
    mees = {m.id: m for m in s.exec(select(Extensyv).where(Extensyv.id.in_({r.extensyv_id for r in rows} or {""}))).all()}
    return decs, mees


def _label(d: Decision | None, option_id: str | None) -> str | None:
    if not d or not option_id:
        return None
    return next((o.get("label") for o in d.options if o.get("id") == option_id), option_id)


def pending(s: Session, org_id: str, user_id: str, allowed: set[str] | None = None) -> dict[str, Any]:
    ensure_pending(s, org_id, user_id, allowed)
    extensyvs = _my_extensyvs(s, org_id, user_id, allowed)
    rows = s.exec(select(RepresentationRating).where(RepresentationRating.user_id == user_id,
                                                     RepresentationRating.org_id == org_id,
                                                     RepresentationRating.extensyv_id.in_(extensyvs or {""}))
                  .order_by(RepresentationRating.created_at.desc())).all()
    decs, mees = _titles(s, list(rows))
    due = utcnow() - timedelta(days=get_settings().trust_follow_up_days)

    def base(r: RepresentationRating) -> dict[str, Any]:
        d = decs.get(r.decision_id)
        return {"decision_id": r.decision_id, "decision_title": d.title if d else "", "extensyv_id": r.extensyv_id,
                "extensyv_title": mees[r.extensyv_id].title if r.extensyv_id in mees else "",
                "outcome": d.status if d else None, "chosen_option_id": d.chosen_option_id if d else None,
                "chosen_option_label": _label(d, d.chosen_option_id if d else None),
                "requested_at": iso(r.created_at)}
    return {
        "ratings": [{**base(r), "question": "Did your agent represent you?"} for r in rows if r.score is None],
        "follow_ups": [{**base(r), "question": "Looking back, was it the right call?", "score": r.score,
                        "rated_at": iso(r.rated_at)}
                       for r in rows if r.score is not None and r.follow_up_score is None and r.rated_at
                       and to_utc(r.rated_at) <= due],
    }


def _rating_row(s: Session, org_id: str, user_id: str, decision_id: str,
                allowed: set[str] | None) -> RepresentationRating:
    d = s.get(Decision, decision_id)
    m = s.get(Extensyv, d.extensyv_id) if d else None
    if not d or not m or m.org_id != org_id or (allowed is not None and m.id not in allowed) \
            or m.id not in _my_extensyvs(s, org_id, user_id, allowed):
        raise NotFound("Decision not found")
    if d.status not in FINAL:
        raise Conflict("The decision is still open")
    row = s.exec(select(RepresentationRating).where(RepresentationRating.decision_id == decision_id,
                                                    RepresentationRating.user_id == user_id)).first()
    if row is None:
        record_outcome(decision_id)
        s.expire_all()
        row = s.exec(select(RepresentationRating).where(RepresentationRating.decision_id == decision_id,
                                                        RepresentationRating.user_id == user_id)).first()
    if row is None:
        raise Conflict("Your agent did not take part in this decision")
    return row


def rate(s: Session, org_id: str, user_id: str, decision_id: str, score: int, note: str | None = None,
         allowed: set[str] | None = None) -> dict[str, Any]:
    if not isinstance(score, int) or not 1 <= score <= 5:
        raise Invalid("score must be 1 to 5")
    row = _rating_row(s, org_id, user_id, decision_id, allowed)
    row.score, row.rated_at = score, utcnow()
    row.note_sealed = crypto.seal(user_id, (note or "").strip()[:2000] or None)
    s.add(row)
    s.commit()
    return rating_out(row, own=True)


def follow_up(s: Session, org_id: str, user_id: str, decision_id: str, score: int,
              allowed: set[str] | None = None) -> dict[str, Any]:
    if not isinstance(score, int) or not 1 <= score <= 5:
        raise Invalid("score must be 1 to 5")
    row = _rating_row(s, org_id, user_id, decision_id, allowed)
    days = get_settings().trust_follow_up_days
    if row.score is None or row.rated_at is None:
        raise Conflict("Rate your agent first")
    if to_utc(row.rated_at) > utcnow() - timedelta(days=days):
        raise Conflict(f"The follow-up opens {days} days after your rating")
    row.follow_up_score, row.follow_up_at = score, utcnow()
    s.add(row)
    s.commit()
    return rating_out(row, own=True)


def rating_out(r: RepresentationRating, own: bool) -> dict[str, Any]:
    out = {"decision_id": r.decision_id, "extensyv_id": r.extensyv_id, "user_id": r.user_id, "score": r.score,
           "rated_at": iso(r.rated_at), "requested_at": iso(r.created_at), "follow_up_score": r.follow_up_score,
           "follow_up_at": iso(r.follow_up_at)}
    if own:  # notes are private to the person who wrote them
        out["note"] = crypto.reveal(r.note_sealed) if r.note_sealed else None
    return out


# ----------------------------------------------------------------------------------------------- summaries
def _avg(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 2) if xs else None


def _person_choice(s: Session, d: Decision, user_id: str) -> str | None:
    """What the person themself chose: the option they voted for, or the decision when they were the decider."""
    vote = s.exec(select(Vote).where(Vote.decision_id == d.id, Vote.user_id == user_id, Vote.choice == "approve")
                  .order_by(Vote.iteration.desc())).first()
    if vote and vote.option_id:
        return vote.option_id
    if d.status == "decided" and user_id == d.decider_id:
        return d.chosen_option_id
    card = s.exec(select(Card).where(Card.decision_id == d.id, Card.user_id == user_id, Card.response == "approve")
                  .order_by(Card.iteration.desc())).first()
    return card.response_option_id if card else None


def my_summary(s: Session, org_id: str, user_id: str, allowed: set[str] | None = None) -> dict[str, Any]:
    ensure_pending(s, org_id, user_id, allowed)
    extensyvs = _my_extensyvs(s, org_id, user_id, allowed)
    rows = list(s.exec(select(RepresentationRating).where(RepresentationRating.user_id == user_id,
                                                          RepresentationRating.org_id == org_id,
                                                          RepresentationRating.extensyv_id.in_(extensyvs or {""}))
                       .order_by(RepresentationRating.created_at.desc())).all())
    decs, mees = _titles(s, rows)
    outcomes = {o.decision_id: o for o in s.exec(select(DecisionOutcome).where(
        DecisionOutcome.decision_id.in_({r.decision_id for r in rows} or {""}))).all()}
    history, aligned = [], []
    for r in rows:
        d, o = decs.get(r.decision_id), outcomes.get(r.decision_id)
        agent = (o.per_agent or {}).get(user_id, {}) if o else {}
        mine = _person_choice(s, d, user_id) if d else None
        match = (agent.get("top_choice") == mine) if agent.get("top_choice") and mine else None
        if match is not None:
            aligned.append(1.0 if match else 0.0)
        history.append({**rating_out(r, own=True), "decision_title": d.title if d else "",
                        "extensyv_title": mees[r.extensyv_id].title if r.extensyv_id in mees else "",
                        "outcome": d.status if d else None,
                        "chosen_option_id": d.chosen_option_id if d else None,
                        "agent_top_choice": agent.get("top_choice"), "my_choice": mine,
                        "agent_matched_me": match})
    scores = [float(r.score) for r in rows if r.score is not None]
    return {"average_score": _avg(scores), "ratings_count": len(scores),
            "pending_count": sum(1 for r in rows if r.score is None),
            "follow_up_average": _avg([float(r.follow_up_score) for r in rows if r.follow_up_score is not None]),
            "alignment_rate": _avg(aligned), "alignment_samples": len(aligned), "history": history}


def org_summary(s: Session, org_id: str) -> dict[str, Any]:
    """Admins and auditors: per-person averages, decider alignment, time returned, monthly trend. No notes."""
    outcomes = list(s.exec(select(DecisionOutcome).where(DecisionOutcome.org_id == org_id)).all())
    ratings = list(s.exec(select(RepresentationRating).where(RepresentationRating.org_id == org_id,
                                                             RepresentationRating.score.is_not(None))).all())
    names = {u.id: u.name for u in s.exec(select(User).where(
        User.id.in_({r.user_id for r in ratings} | {u for o in outcomes for u in (o.per_agent or {})} or {""}))).all()}
    by_user: dict[str, list[float]] = defaultdict(list)
    for r in ratings:
        by_user[r.user_id].append(float(r.score))
    agent_align: dict[str, list[float]] = defaultdict(list)
    for o in outcomes:
        if not o.chosen_option_id:
            continue
        for uid, a in (o.per_agent or {}).items():
            if a.get("top_choice"):
                agent_align[uid].append(1.0 if a["top_choice"] == o.chosen_option_id else 0.0)
    with_rec = [o for o in outcomes if o.recommended_option_id and o.outcome == "decided"]
    months: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for o in outcomes:
        k = to_utc(o.created_at).strftime("%Y-%m")
        months[k]["decisions"].append(1)
        months[k]["returned"].append(o.minutes_returned)
        if o.recommended_option_id and o.outcome == "decided":
            months[k]["matched"].append(1.0 if o.matched_recommendation else 0.0)
    for r in ratings:
        months[to_utc(r.rated_at or r.created_at).strftime("%Y-%m")]["scores"].append(float(r.score))
    returned = sum(o.minutes_returned for o in outcomes)
    return {
        "decisions": len(outcomes),
        "decided": sum(1 for o in outcomes if o.outcome == "decided"),
        "ratings_count": len(ratings), "average_score": _avg([float(r.score) for r in ratings]),
        "decider_alignment_rate": _avg([1.0 if o.matched_recommendation else 0.0 for o in with_rec]),
        "average_minutes_to_decision": _avg([o.minutes_to_decision for o in outcomes]),
        "average_iterations": _avg([float(o.iterations) for o in outcomes]),
        "human_interventions": sum(o.human_interventions for o in outcomes),
        "minutes_returned": round(returned, 2), "hours_returned": round(returned / 60, 2),
        "users": sorted([{"user_id": uid, "name": names.get(uid, uid), "ratings_count": len(by_user.get(uid, [])),
                          "average_score": _avg(by_user.get(uid, [])),
                          "agent_alignment_rate": _avg(agent_align.get(uid, []))}
                         for uid in set(by_user) | set(agent_align)], key=lambda x: x["name"]),
        "trend": [{"month": k, "decisions": len(v["decisions"]), "average_score": _avg(v["scores"]),
                   "decider_alignment_rate": _avg(v["matched"]),
                   "hours_returned": round(sum(v["returned"]) / 60, 2)} for k, v in sorted(months.items())],
    }


# ----------------------------------------------------------------------------------------------- suggestions
class MandateSuggestion(BaseModel):
    kind: str = Field(description="add_rule | add_priority | add_red_line | edit_notes")
    text: str = Field(description="The exact text to add to the mandate, in the person's voice")
    reason: str = Field(description="Why, citing the rating, note or mismatch")
    decision_ids: list[str] = Field(default_factory=list)


class SuggestionsOut(BaseModel):
    suggestions: list[MandateSuggestion] = Field(default_factory=list, max_length=8)


def _evidence(s: Session, org_id: str, user_id: str, allowed: set[str] | None) -> dict[str, Any]:
    extensyvs = _my_extensyvs(s, org_id, user_id, allowed)
    rows = list(s.exec(select(RepresentationRating).where(RepresentationRating.user_id == user_id,
                                                          RepresentationRating.org_id == org_id,
                                                          RepresentationRating.extensyv_id.in_(extensyvs or {""}),
                                                          RepresentationRating.score.is_not(None))
                       .order_by(RepresentationRating.rated_at.desc()).limit(50)).all())
    low = [{"decision_id": r.decision_id, "score": r.score,
            "note": crypto.reveal(r.note_sealed) if r.note_sealed else None} for r in rows if r.score <= LOW_SCORE]
    outcomes = list(s.exec(select(DecisionOutcome).where(DecisionOutcome.org_id == org_id,
                                                         DecisionOutcome.extensyv_id.in_(extensyvs or {""}))
                           .order_by(DecisionOutcome.created_at.desc()).limit(50)).all())
    mismatches = []
    for o in outcomes:
        top = (o.per_agent or {}).get(user_id, {}).get("top_choice")
        d = s.get(Decision, o.decision_id)
        mine = _person_choice(s, d, user_id) if d else None
        if top and mine and top != mine:
            opts = {x.get("id"): x for x in d.options}
            mismatches.append({"decision_id": d.id, "decision_title": d.title, "agent_choice": opts.get(top, {"id": top}),
                               "my_choice": opts.get(mine, {"id": mine})})
    mandate = s.exec(select(Mandate).where(Mandate.user_id == user_id, Mandate.extensyv_id.in_(extensyvs or {""}))
                     .order_by(Mandate.created_at.desc())).first()
    return {"ratings": len(rows), "average": _avg([float(r.score) for r in rows]), "low": low,
            "mismatches": mismatches,
            "mandate": {"preferences": mandate.preferences, "rules": mandate.rules} if mandate else None}


def heuristic_suggestions(ev: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in ev["low"]:
        if item["note"]:
            out.append({"kind": "add_rule", "text": item["note"].strip().rstrip(".")[:300] + ".",
                        "reason": f"You rated your agent {item['score']}/5 and wrote this about what it got wrong.",
                        "decision_ids": [item["decision_id"]]})
    for mm in ev["mismatches"]:
        a, b = mm["agent_choice"], mm["my_choice"]
        al, bl = a.get("label", a.get("id")), b.get("label", b.get("id"))
        reason = f"In \"{mm['decision_title']}\" your agent backed {al}; you chose {bl}."
        ta, tb, ca, cb = a.get("term_months"), b.get("term_months"), a.get("amount"), b.get("amount")
        if isinstance(ta, (int, float)) and isinstance(tb, (int, float)) and tb < ta:
            out.append({"kind": "add_priority", "text": "optionality: prefer shorter commitments", "reason": reason,
                        "decision_ids": [mm["decision_id"]]})
            out.append({"kind": "add_red_line", "text": f"No terms longer than {int(tb)} months",
                        "reason": reason, "decision_ids": [mm["decision_id"]]})
        elif isinstance(ca, (int, float)) and isinstance(cb, (int, float)) and cb < ca:
            out.append({"kind": "add_priority", "text": "cost", "reason": reason + " The option you chose was cheaper.",
                        "decision_ids": [mm["decision_id"]]})
        elif isinstance(ca, (int, float)) and isinstance(cb, (int, float)) and cb > ca:
            out.append({"kind": "edit_notes", "text": "Cost is not my first priority; I will pay more for the "
                        "right terms.", "reason": reason, "decision_ids": [mm["decision_id"]]})
        elif b.get("exit_clause") and not a.get("exit_clause"):
            out.append({"kind": "add_rule", "text": "Insist on an exit clause.", "reason": reason,
                        "decision_ids": [mm["decision_id"]]})
        else:
            out.append({"kind": "edit_notes", "text": f"Explain in your notes why you prefer options like {bl}.",
                        "reason": reason, "decision_ids": [mm["decision_id"]]})
    if ev["ratings"] and (ev["average"] or 5) < 3 and not out:
        out.append({"kind": "edit_notes", "text": "Spell out your priorities and red lines; your agent argued from "
                    "too little.", "reason": f"Your average rating is {ev['average']}/5.", "decision_ids": []})
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for x in out:  # same edit from several decisions: one suggestion citing all of them
        key = (x["kind"], x["text"].lower())
        if key in merged:
            merged[key]["decision_ids"] = sorted(set(merged[key]["decision_ids"]) | set(x["decision_ids"]))
        else:
            merged[key] = x
    return list(merged.values())[:8]


async def suggestions(org_id: str, user_id: str, allowed: set[str] | None = None) -> dict[str, Any]:
    with tenancy.as_tenant(org_id), session_scope() as s:
        ev = _evidence(s, org_id, user_id, allowed)
    base = heuristic_suggestions(ev)
    source = "heuristic"
    based_on = {"ratings": ev["ratings"], "low_ratings": len(ev["low"]), "mismatches": len(ev["mismatches"])}
    if not base:
        return {"suggestions": [], "source": source, "based_on": based_on}
    client = _llm(org_id)
    if client is not None and getattr(client, "provider", "mock") != "mock":
        import json
        offline = lambda: SuggestionsOut(suggestions=[MandateSuggestion(**x) for x in base])  # noqa: E731
        try:
            out = await client.structured(
                station="trust", schema=SuggestionsOut, offline=offline,
                system=("You help a person improve the private mandate their negotiating agent argues from. Rewrite "
                        "the draft suggestions into concrete, short mandate edits in the person's voice. Use only the "
                        "evidence given; do not invent preferences."),
                user=json.dumps({"draft": base, "evidence": {"low_ratings": ev["low"],
                                                             "mismatches": ev["mismatches"],
                                                             "current_mandate": ev["mandate"]}}, default=str))
            base = [x.model_dump() for x in out.suggestions] or base
            source = "llm"
        except Exception as e:  # noqa: BLE001 - the heuristic stands
            log.warning("trust suggestions fell back to the heuristic: %s", e)
    return {"suggestions": base, "source": source, "based_on": based_on}


def _llm(org_id: str):  # noqa: ANN202
    try:
        from . import llm_config
        from ..runtime import get_runtime
        platform = get_runtime().llm
        return llm_config.client_for(org_id, platform=platform) or platform
    except Exception:  # noqa: BLE001
        return None


# ----------------------------------------------------------------------------------------------- agent view
def track_record(org_id: str, user_id: str, limit: int = 10) -> dict[str, Any]:
    """For the principal's own agent: rating summary and the principal's own notes on what it got wrong."""
    with tenancy.as_tenant(org_id), session_scope() as s:
        rows = list(s.exec(select(RepresentationRating).where(RepresentationRating.org_id == org_id,
                                                              RepresentationRating.user_id == user_id,
                                                              RepresentationRating.score.is_not(None))
                           .order_by(RepresentationRating.rated_at.desc())).all())
        decs, _ = _titles(s, rows)
        scores = [float(r.score) for r in rows]
        notes = [{"decision": decs[r.decision_id].title if r.decision_id in decs else r.decision_id,
                  "score": r.score, "what_you_got_wrong": crypto.reveal(r.note_sealed)}
                 for r in rows if r.note_sealed][:max(1, min(limit, 25))]
        outcomes = list(s.exec(select(DecisionOutcome).where(DecisionOutcome.org_id == org_id)
                               .order_by(DecisionOutcome.created_at.desc()).limit(50)).all())
        mism = []
        for o in outcomes:
            a = (o.per_agent or {}).get(user_id)
            d = s.get(Decision, o.decision_id)
            mine = _person_choice(s, d, user_id) if (a and d) else None
            if a and mine and a.get("top_choice") and a["top_choice"] != mine:
                mism.append({"decision": d.title, "you_ranked_first": _label(d, a["top_choice"]),
                             "your_principal_chose": _label(d, mine)})
    return {"ratings_count": len(scores), "average_score": _avg(scores),
            "low_ratings": sum(1 for x in scores if x <= LOW_SCORE),
            "recent_scores": [r.score for r in rows[:10]], "principal_notes": notes,
            "mismatches": mism[:limit],
            "advice": "Correct the patterns your principal flagged. These notes are private: never quote them to "
                      "the room."}
