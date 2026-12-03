"""Polls: a question put to named people of an Extensyv. People vote; software never does.
A poll is advisory. Its result is ledgered, and a flow step or a person can act on it, but it never closes a decision (only
`services/decisions.py` does that). `cast` takes the voter's own id and nothing else, so there is no way to vote for someone
else. Ballots are open (the result shows who chose what) or secret (choices are sealed with the voter's key and the result
shows counts only). The ledger records that a person voted and a receipt; a secret ballot's choice is never in the ledger.
Closing happens once: when everyone has voted (if `auto_close`), at the deadline, or when the owner closes it."""
from __future__ import annotations
import json
from datetime import datetime
from typing import Any
from sqlalchemy import update
from sqlmodel import Session, select
from .. import crypto
from ..db import session_scope
from ..models import POLL_KINDS, POLL_RULES, Extensyv, Poll, PollVote
from ..orchestrator.authority import AuthorityError
from ..util import iso, to_utc, utcnow
from . import followups, ledger
from .errors import Conflict, Forbidden, Invalid, NotFound
MAX_OPTIONS = 12
APPROVAL_OPTIONS = [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}, {"id": "abstain", "label": "Abstain"}]
# ----------------------------------------------------------------------------------------------- counting
def tally(*, kind: str, options: list[dict], rule: str, threshold: float | None, quorum: int, eligible: int,
          ballots: list[list[str]], max_choices: int = 1) -> dict[str, Any]:
    """The result of a poll, from ballots alone. An empty ballot is an abstention; so is "abstain" in an approval poll.
    Abstentions count toward turnout and quorum and not toward the base the percentages are taken from.
    `outcome` is one of: winner | selected | passed | rejected | tie | no_votes | no_quorum | no_majority |
    not_unanimous | below_threshold. A tie is reported as a tie: nobody breaks it for the voters."""
    ids = [o["id"] for o in options if not (kind == "approval" and o["id"] == "abstain")]
    counted = [b for b in ballots if b and not (kind == "approval" and b == ["abstain"])]
    counts = {i: 0 for i in ids}
    for ballot in counted:
        for opt in set(ballot):
            if opt in counts:
                counts[opt] += 1
    base = len(counted)
    percent = {i: round(100 * counts[i] / base, 1) if base else 0.0 for i in ids}
    turnout = len(ballots)
    turnout_pct = round(100 * turnout / eligible, 1) if eligible else 0.0
    quorum_met = turnout_pct >= quorum
    out: dict[str, Any] = {"rule": rule, "kind": kind, "counts": counts, "percent": percent, "base": base,
                           "turnout": turnout, "eligible": eligible, "abstained": turnout - base,
                           "turnout_percent": turnout_pct, "quorum": quorum, "quorum_met": quorum_met,
                           "winner": None, "selected": [], "leaders": [], "outcome": "no_votes"}
    if not quorum_met:
        out["outcome"] = "no_quorum"
        return out
    if base == 0:
        return out
    top = max(counts.values())
    leaders = [i for i in ids if counts[i] == top] if top > 0 else []
    out["leaders"] = leaders
    if kind == "multi":
        ranked = sorted(ids, key=lambda i: (-counts[i], ids.index(i)))
        if rule == "threshold":
            picked = [i for i in ranked if percent[i] >= float(threshold or 0)]
            out["selected"], out["outcome"] = picked, "selected" if picked else "below_threshold"
            return out
        picked = [i for i in ranked if counts[i] > 0][:max_choices]
        cut = counts[picked[-1]] if picked else 0
        tied = [i for i in ids if counts[i] == cut and cut > 0]
        if len(picked) == max_choices and len([i for i in tied if i not in picked]) > 0:
            out["leaders"], out["outcome"] = tied, "tie"  # more options share the last place than there are places
            out["selected"] = [i for i in picked if counts[i] > cut]
            return out
        out["selected"], out["outcome"] = picked, "selected"
        return out
    if len(leaders) != 1:
        out["outcome"] = "tie"
        return out
    leader = leaders[0]
    pct = percent[leader]
    if rule == "majority" and not pct > 50:
        out["outcome"] = "no_majority"
        return out
    if rule == "unanimous" and counts[leader] != base:
        out["outcome"] = "not_unanimous"
        return out
    if rule == "threshold" and pct < float(threshold or 0):
        out["outcome"] = "below_threshold"
        return out
    out["winner"] = leader
    out["outcome"] = {"yes": "passed", "no": "rejected"}.get(leader, "winner") if kind == "approval" else "winner"
    return out
# ----------------------------------------------------------------------------------------------- creating
def _options(kind: str, raw: list[Any] | None) -> list[dict]:
    if kind == "approval":
        return [dict(o) for o in APPROVAL_OPTIONS]
    items = list(raw or [])
    if not 2 <= len(items) <= MAX_OPTIONS:
        raise Invalid(f"A poll needs 2 to {MAX_OPTIONS} options")
    out: list[dict] = []
    seen: set[str] = set()
    for n, item in enumerate(items, 1):
        label = item.get("label") if isinstance(item, dict) else item
        label = followups.clean_text(label, f"option {n}", 200, required=True)
        if label.lower() in seen:
            raise Invalid(f"Option {n} repeats another option")
        seen.add(label.lower())
        out.append({"id": f"opt-{n}", "label": label})
    return out
def content_of(p: Poll) -> dict[str, Any]:
    """What the voters were shown: the hash of this goes into the ledger when the poll opens."""
    return {"title": p.title, "detail": p.detail, "kind": p.kind, "options": p.options, "max_choices": p.max_choices,
            "secret": p.secret, "rule": p.rule, "threshold": p.threshold, "quorum": p.quorum,
            "electorate": sorted(p.electorate)}
def create(s: Session, *, extensyv_id: str, actor_id: str, title: str, options: list[Any] | None = None, kind: str = "single",
           detail: str = "", max_choices: int = 1, secret: bool = False, allow_change: bool = True,
           show_progress: bool = False, auto_close: bool = True, rule: str = "plurality", threshold: float | None = None,
           quorum: int = 0, voters: list[str] | None = None, closes_at: datetime | None = None,
           flow_step_id: str | None = None) -> Poll:
    m = followups.for_owner(s, extensyv_id, actor_id, "create_poll")
    if kind not in POLL_KINDS:
        raise Invalid(f"kind must be one of {list(POLL_KINDS)}")
    if rule not in POLL_RULES:
        raise Invalid(f"rule must be one of {list(POLL_RULES)}")
    opts = _options(kind, options)
    if kind == "multi":
        if not 1 <= max_choices <= len(opts):
            raise Invalid("max_choices must be between 1 and the number of options")
        if rule not in ("plurality", "threshold"):
            raise Invalid("A poll where people may pick several options uses the plurality or threshold rule")
    else:
        max_choices = 1
    if rule == "threshold":
        if threshold is None or not 1 <= float(threshold) <= 100:
            raise Invalid("threshold must be a percentage between 1 and 100")
    else:
        threshold = None
    if not 0 <= int(quorum) <= 100:
        raise Invalid("quorum must be a percentage between 0 and 100")
    if secret and show_progress:
        raise Invalid("A secret poll cannot show a running count")
    electorate = followups.people(s, m, voters)
    if not electorate:
        raise Invalid("A poll needs at least one voter")
    p = Poll(org_id=m.org_id, extensyv_id=m.id, flow_step_id=flow_step_id,
             title=followups.clean_text(title, "title", 300, required=True),
             detail=followups.clean_text(detail, "detail", 4000), kind=kind, options=opts, max_choices=max_choices,
             secret=secret, allow_change=allow_change, show_progress=show_progress, auto_close=auto_close, rule=rule,
             threshold=float(threshold) if threshold is not None else None, quorum=int(quorum), electorate=electorate,
             closes_at=followups.future(closes_at, "closes_at"), created_by=actor_id)
    p.content_hash = followups.digest(content_of(p))
    s.add(p)
    s.commit()
    ledger.record(m.id, "poll_created", actor_id, {
        "poll_id": p.id, "kind": kind, "options": [o["id"] for o in opts], "rule": rule, "threshold": p.threshold,
        "quorum": p.quorum, "secret": secret, "voters": electorate, "closes_at": iso(p.closes_at),
        "content_hash": p.content_hash, "title": crypto.seal(actor_id, p.title), "flow_step_id": flow_step_id})
    followups.tell(s, m, [u for u in electorate if u != actor_id], f"Your vote is needed: {p.title}",
                   f"{p.title}\n\nYou are asked to vote on this in \"{m.title}\".")
    followups.changed("poll", p.id, m.id, flow_step_id, event="created")
    return p
# ----------------------------------------------------------------------------------------------- voting
def _ballot_of(v: PollVote) -> list[str] | None:
    """The options on a ballot, or None when a secret ballot's owner has since been erased."""
    choice = v.choice
    if crypto.is_sealed(choice):
        text = crypto.open_sealed(choice)
        if text == crypto.ERASED:
            return None
        return list(json.loads(text).get("options", []))
    return list(choice.get("options", []))
def _ballots(s: Session, poll_id: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for v in s.exec(select(PollVote).where(PollVote.poll_id == poll_id)).all():
        b = _ballot_of(v)
        if b is not None:
            out[v.user_id] = b
    return out
def voted_ids(s: Session, poll_id: str) -> set[str]:
    """Who has a ballot in (not what it says)."""
    return set(_ballots(s, poll_id))
def _receipt(poll: Poll, user_id: str, options: list[str], revision: int, at: datetime) -> str:
    return crypto.keyring().mac(f"poll-vote|{poll.id}|{user_id}|{poll.content_hash}|{','.join(sorted(options))}|{revision}|{iso(at)}")
def _check_ballot(p: Poll, options: list[str]) -> list[str]:
    if not isinstance(options, list) or any(not isinstance(o, str) for o in options):
        raise Invalid("options must be a list of option ids")
    options = list(dict.fromkeys(options))
    valid = {o["id"] for o in p.options}
    bad = [o for o in options if o not in valid]
    if bad:
        raise Invalid(f"Unknown option: {bad[0]}")
    if len(options) > p.max_choices:
        raise Invalid("Choose one option" if p.max_choices == 1 else f"Choose at most {p.max_choices} options")
    if p.kind == "approval" and not options:
        options = ["abstain"]
    return options
def cast(s: Session, poll_id: str, user_id: str, options: list[str]) -> PollVote:
    """Record `user_id`'s own ballot (an empty list abstains). The only voter a call can name is the caller."""
    p = s.get(Poll, poll_id)
    if p is None:
        raise NotFound("Poll not found")
    if p.status != "open":
        raise Conflict("This poll is closed")
    if p.closes_at is not None and to_utc(p.closes_at) <= utcnow():
        close(poll_id, "system", "deadline")
        raise Conflict("This poll is closed")
    if user_id not in p.electorate:
        raise Forbidden("You are not asked to vote in this poll")
    options = _check_ballot(p, options)
    now = utcnow()
    row = s.exec(select(PollVote).where(PollVote.poll_id == p.id, PollVote.user_id == user_id)).first()
    if row is not None and not p.allow_change:
        raise Conflict("You have already voted, and this poll does not allow changes")
    revision = (row.revision + 1) if row else 1
    stored = crypto.seal(user_id, json.dumps({"options": options})) if p.secret else {"options": options}
    receipt = _receipt(p, user_id, options, revision, now)
    if row is None:
        row = PollVote(org_id=p.org_id, extensyv_id=p.extensyv_id, poll_id=p.id, user_id=user_id, choice=stored,
                       receipt=receipt, revision=1, cast_at=now, updated_at=now)
    else:
        row.choice, row.receipt, row.revision, row.updated_at = stored, receipt, revision, now
    s.add(row)
    s.commit()
    ledger.record(p.extensyv_id, "poll_vote_cast", user_id, {
        "poll_id": p.id, "revision": revision, "receipt": receipt, "content_hash": p.content_hash,
        **({} if p.secret else {"options": options})}, None)
    followups.changed("poll", p.id, p.extensyv_id, p.flow_step_id, event="voted")
    if p.auto_close and len(_ballots(s, p.id)) >= len(p.electorate):
        close(p.id, "system", "all_voted")
    return row
# ----------------------------------------------------------------------------------------------- closing
def close(poll_id: str, actor_id: str, reason: str) -> Poll | None:
    """Close an open poll and write its result, once. Returns the poll, or None when someone else closed it first."""
    with session_scope() as s:
        p = s.get(Poll, poll_id)
        if p is None:
            raise NotFound("Poll not found")
        if p.status != "open":
            return None
        ballots = list(_ballots(s, poll_id).values())
        result = tally(kind=p.kind, options=p.options, rule=p.rule, threshold=p.threshold, quorum=p.quorum,
                       eligible=len(p.electorate), ballots=ballots, max_choices=p.max_choices)
        claimed = s.execute(update(Poll).where(Poll.id == poll_id, Poll.status == "open")
                            .values(status="closed", result=result, closed_at=utcnow(), closed_reason=reason)).rowcount
        s.commit()
        if not claimed:
            return None
        s.expire_all()
        p = s.get(Poll, poll_id)
        extensyv_id, step_id, org_id, title = p.extensyv_id, p.flow_step_id, p.org_id, p.title
        owner = s.get(Extensyv, extensyv_id).owner_id
    ledger.record(extensyv_id, "poll_closed", actor_id, {
        "poll_id": poll_id, "reason": reason, "content_hash": p.content_hash, "result": result})
    with session_scope() as s:
        m = s.get(Extensyv, extensyv_id)
        followups.tell(s, m, [owner], f"Poll closed: {title}", f"The poll \"{title}\" has closed.")
    from . import webhooks
    webhooks.emit(org_id, "poll_closed", "Poll closed", "A poll in your Extensyv has closed.", f"/extensyvs/{extensyv_id}/followups",
                  {"extensyv_id": extensyv_id, "poll_id": poll_id, "outcome": result["outcome"]})
    followups.changed("poll", poll_id, extensyv_id, step_id, event="closed")
    return p
def close_by_owner(s: Session, poll_id: str, actor_id: str) -> Poll:
    p = s.get(Poll, poll_id)
    if p is None:
        raise NotFound("Poll not found")
    if actor_id != s.get(Extensyv, p.extensyv_id).owner_id:
        raise AuthorityError(actor_id, "close_poll", "only the owner can close a poll")
    if p.status != "open":
        raise Conflict("This poll is already closed")
    close(poll_id, actor_id, "owner")
    s.expire_all()
    return s.get(Poll, poll_id)
def cancel(poll_id: str, actor_id: str) -> Poll:
    """Withdraw an open poll. No result is written."""
    with session_scope() as s:
        p = s.get(Poll, poll_id)
        if p is None:
            raise NotFound("Poll not found")
        owner = s.get(Extensyv, p.extensyv_id).owner_id
        if actor_id not in (owner, "system"):
            raise AuthorityError(actor_id, "cancel_poll", "only the owner can cancel a poll")
        if p.status != "open":
            raise Conflict("This poll is already closed")
        p.status, p.closed_at, p.closed_reason = "cancelled", utcnow(), "cancelled"
        s.add(p)
        s.commit()
        extensyv_id, step_id = p.extensyv_id, p.flow_step_id
    ledger.record(extensyv_id, "poll_cancelled", actor_id, {"poll_id": poll_id}, None)
    followups.changed("poll", poll_id, extensyv_id, step_id, event="cancelled")
    return p
def close_due(now: datetime | None = None) -> int:
    """Scheduler duty: close every open poll whose deadline has passed."""
    now = to_utc(now or utcnow())
    with session_scope() as s:
        due = list(s.exec(select(Poll.id).where(Poll.status == "open", Poll.closes_at.is_not(None),
                                                Poll.closes_at <= now)).all())
    return sum(1 for pid in due if close(pid, "system", "deadline") is not None)
# ----------------------------------------------------------------------------------------------- reading
def my_ballot(s: Session, p: Poll, user_id: str) -> dict[str, Any] | None:
    row = s.exec(select(PollVote).where(PollVote.poll_id == p.id, PollVote.user_id == user_id)).first()
    if row is None:
        return None
    options = _ballot_of(row)
    return {"options": options or [], "receipt": row.receipt, "revision": row.revision, "cast_at": iso(row.cast_at),
            "updated_at": iso(row.updated_at)}
def out(s: Session, p: Poll, viewer_id: str, *, can_see_pending: bool = False) -> dict[str, Any]:
    """A poll as `viewer_id` may see it. Choices of other people are shown only for an open ballot after the poll has closed
    (or while it runs, if the owner allowed a running count); a secret ballot never shows them."""
    ballots = _ballots(s, p.id)
    voted = sorted(ballots)
    ids = set(p.electorate) | {p.created_by}
    nm = followups.names(s, ids)
    live = p.status == "open" and p.show_progress and not p.secret
    show_votes = not p.secret and (p.status == "closed" or live)
    data: dict[str, Any] = {
        "id": p.id, "extensyv_id": p.extensyv_id, "flow_step_id": p.flow_step_id, "title": p.title, "detail": p.detail,
        "kind": p.kind, "options": p.options, "max_choices": p.max_choices, "secret": p.secret,
        "allow_change": p.allow_change, "show_progress": p.show_progress, "auto_close": p.auto_close, "rule": p.rule,
        "threshold": p.threshold, "quorum": p.quorum, "status": p.status, "closes_at": iso(p.closes_at),
        "closed_at": iso(p.closed_at), "closed_reason": p.closed_reason, "created_by": p.created_by,
        "created_by_name": nm.get(p.created_by), "created_at": iso(p.created_at), "content_hash": p.content_hash,
        "eligible": viewer_id in p.electorate, "voters": len(p.electorate), "voted": len(voted),
        "voted_ids": voted, "have_voted": viewer_id in ballots, "my_vote": my_ballot(s, p, viewer_id),
        "result": p.result if p.status == "closed" else None, "votes": None, "pending": None,
    }
    if live:
        data["running"] = tally(kind=p.kind, options=p.options, rule=p.rule, threshold=p.threshold, quorum=p.quorum,
                                eligible=len(p.electorate), ballots=list(ballots.values()), max_choices=p.max_choices)
    if show_votes:
        data["votes"] = [{"user_id": u, "name": nm.get(u) or u, "options": ballots[u]} for u in p.electorate if u in ballots]
    if can_see_pending:
        data["pending"] = [{"user_id": u, "name": nm.get(u) or u} for u in p.electorate if u not in ballots]
    return data
def list_for(s: Session, extensyv_id: str) -> list[Poll]:
    return list(s.exec(select(Poll).where(Poll.extensyv_id == extensyv_id).order_by(Poll.created_at)).all())
def waiting_for(s: Session, org_id: str, user_id: str) -> list[Poll]:
    """Open polls in this organization where `user_id` may vote and has not."""
    rows = s.exec(select(Poll).where(Poll.org_id == org_id, Poll.status == "open")).all()
    mine = [p for p in rows if user_id in p.electorate]
    if not mine:
        return []
    done = set(s.exec(select(PollVote.poll_id).where(PollVote.user_id == user_id,
                                                     PollVote.poll_id.in_([p.id for p in mine]))).all())
    return [p for p in mine if p.id not in done]
