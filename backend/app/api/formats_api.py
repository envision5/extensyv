"""HTTP API of the formats workstream: meeting formats (inputs, contributions, outcomes, promotion) and action items."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session, select

from .. import crypto
from ..db import get_session
from ..models import ACTION_STATUSES, ActionItem, Decision, FormatEntry, LedgerEvent, Mandate, Extensyv, User
from ..orchestrator import jobs
from ..orchestrator.authority import AuthorityError
from ..runtime import Runtime
from ..schemas.api import (
    ActionItemIn,
    ActionItemPatch,
    FormatAckIn,
    FormatAnswerIn,
    FormatNotesIn,
    FormatUpdateIn,
    OutcomeApproveIn,
    OutcomePromoteIn,
)
from ..services import actions, ledger, formats
from ..services import extensyvs as extensyv_svc
from ..services.errors import Conflict, Forbidden, Invalid, NotFound
from ..services.formats import alignment, engine, learning, outcomes, promote as promote_svc
from ..util import iso
from .deps import Auth, auth_context, require_participant, require_reader, runtime

router = APIRouter(prefix="/api", tags=["formats"])


def _names(s: Session, ids: set[str]) -> dict[str, str]:
    ids = {i for i in ids if i}
    return {u.id: u.name for u in s.exec(select(User).where(User.id.in_(ids))).all()} if ids else {}


def _writer(auth: Auth) -> None:
    if auth.role == "auditor":
        raise AuthorityError(auth.user.id, "write", "auditors have read-only access")


def _format(m: Extensyv, *names: str) -> None:
    if m.format not in names:
        raise Invalid(f"A {m.format} Extensyv does not take this input (only {', '.join(names)})")


def _open(m: Extensyv) -> None:
    if m.status == "closed":
        raise Conflict("This Extensyv is closed")


def _state(s: Session, m: Extensyv) -> str:
    """waiting (not started) | running | outcome_ready (draft) | approved | failed | n/a (decision formats)."""
    if formats.uses_protocol(m.format):
        return "n/a"
    if m.status in ("setup", "locked"):
        return "waiting"
    # The outcome outranks the job row. A job that is queued but not yet claimed, or one left behind by a worker
    # that died, used to report "running" while a finished digest sat there unreachable: the page only offers the
    # outcome on outcome_ready or approved, so the artifact was hidden by bookkeeping. A pass running over an
    # existing draft is a refresh of something the reader can already open.
    o = outcomes.get(s, m.id)
    if o is not None:
        return "approved" if o.status == "approved" else "outcome_ready"
    if jobs.has_active_job(m.id):
        return "running"
    last = s.exec(select(LedgerEvent.event_type).where(LedgerEvent.extensyv_id == m.id, LedgerEvent.event_type.in_(
        ["format_started", "format_failed"])).order_by(LedgerEvent.seq.desc())).first()
    return "failed" if last == "format_failed" else "running"


def _outcome_view(s: Session, m: Extensyv) -> dict[str, Any]:
    o = outcomes.require(s, m.id)
    items = s.exec(select(ActionItem).where(ActionItem.extensyv_id == m.id).order_by(ActionItem.created_at)).all()
    names = _names(s, {i.owner_id for i in items})
    return {**outcomes.outcome_out(o), "format": m.format, "state": _state(s, m),
            "action_items": [actions.out(i, names) for i in items]}


# ----------------------------------------------------------------------------------------------- formats
@router.get("/formats")
def list_formats(auth: Auth = Depends(auth_context)):
    return [formats.spec_out(spec) for spec in formats.FORMATS.values()]


@router.get("/extensyvs/{extensyv_id}/format")
def format_view(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """The format, its inputs, the contributions this viewer may see and the outcome (if any)."""
    m = require_reader(s, extensyv_id, auth)
    rows = engine.list_entries(s, extensyv_id, auth.user.id)
    names = _names(s, {e.user_id for e in rows})
    o = outcomes.get(s, extensyv_id)
    return {"extensyv_id": m.id, "format": m.format, "effort": m.effort, "effort_auto": m.effort_auto,
            "format_config": m.format_config or {}, "spec": formats.spec_out(formats.get(m.format)),
            "state": _state(s, m), "entries": [engine.entry_out(e, names) for e in rows],
            "outcome": outcomes.outcome_out(o) if o else None}


@router.post("/extensyvs/{extensyv_id}/format/run")
async def rerun(extensyv_id: str, auth: Auth = Depends(auth_context), rt: Runtime = Depends(runtime),
                s: Session = Depends(get_session)):
    """Owner: run the format again (after a failure, or to refresh a draft outcome)."""
    m, _ = require_participant(s, extensyv_id, auth)
    if auth.user.id != m.owner_id:
        raise AuthorityError(auth.user.id, "run_format", "only the owner can re-run the format")
    if formats.uses_protocol(m.format):
        raise Invalid("Decision formats run per decision (resume the decision instead)")
    if m.status != "running":
        raise Conflict("Start the Extensyv first" if m.status in ("setup", "locked") else "This Extensyv is closed")
    o = outcomes.get(s, extensyv_id)
    if o and o.status == "approved":
        raise Conflict("The outcome is already approved")
    rt.orchestrator.spawn_format(extensyv_id)
    return {"extensyv_id": extensyv_id, "state": "running"}


@router.post("/extensyvs/{extensyv_id}/updates", status_code=201)
async def post_update(extensyv_id: str, body: FormatUpdateIn, auth: Auth = Depends(auth_context),
                      rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    """Status (or retro): a person posts their own update. After the digest exists, it is recompiled."""
    m, _ = require_participant(s, extensyv_id, auth)
    _writer(auth)
    _format(m, "status", "retro")
    _open(m)
    o = outcomes.get(s, extensyv_id)
    if o and o.status == "approved":
        raise Conflict("The outcome is already approved")
    blockers = [b.strip()[:500] for b in body.blockers if b.strip()]
    e = engine.add_entry(extensyv_id, auth.user.id, "update", body.text.strip(),
                         {"text": body.text.strip(), "blockers": blockers}, actor_kind="human")
    ledger.record(extensyv_id, "update_posted", auth.user.id,
                  {"entry_id": e.id, "text": crypto.seal(auth.user.id, body.text.strip())})
    # A pass that is already running read its input before this post existed; the runner notices the entry when the
    # pass ends and runs one more, so the post does reach the digest. `queued` tells the person that is what will
    # happen, instead of leaving them to wonder why the digest they just got does not mention their update.
    queued = jobs.has_active_job(extensyv_id)
    if m.status == "running" and o is not None:
        rt.orchestrator.spawn_format(extensyv_id)
    return {**engine.entry_out(e, {auth.user.id: auth.user.name}), "queued": queued}


@router.post("/extensyvs/{extensyv_id}/answers")
def answer(extensyv_id: str, body: FormatAnswerIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """Alignment or learning: the owner answers a question or concern an agent raised."""
    m, _ = require_participant(s, extensyv_id, auth)
    _format(m, "alignment", "learning")
    if auth.user.id != m.owner_id:
        raise AuthorityError(auth.user.id, "answer", "only the owner answers briefing questions")
    _open(m)
    if outcomes.get(s, extensyv_id) is None:
        raise Conflict("The agents are still reading the briefing")
    q = next((e for e in s.exec(select(FormatEntry).where(FormatEntry.extensyv_id == extensyv_id,
                                                           FormatEntry.kind == "question")).all()
              if e.payload.get("question_id") == body.question_id), None)
    if q is None:
        raise NotFound("Question not found")
    e = engine.add_entry(extensyv_id, auth.user.id, "answer", body.answer.strip(), {"question_id": body.question_id},
                         actor_kind="human", round=1)
    ledger.record(extensyv_id, "question_answered", auth.user.id,
                  {"entry_id": e.id, "question_id": body.question_id,
                   "answer": crypto.seal(auth.user.id, body.answer.strip())})
    if m.format == "learning":
        learning.compile_outcome(extensyv_id, actor_id=auth.user.id)
    else:
        alignment.compile_outcome(extensyv_id, actor_id=auth.user.id)
    s.expire_all()
    return _outcome_view(s, m)


@router.post("/extensyvs/{extensyv_id}/acknowledge")
def acknowledge(extensyv_id: str, body: FormatAckIn, auth: Auth = Depends(auth_context),
                s: Session = Depends(get_session)):
    """Alignment: a participant acknowledges understanding, or flags disagreement (with a note)."""
    m, _ = require_participant(s, extensyv_id, auth)
    _writer(auth)
    _format(m, "alignment")
    _open(m)
    if outcomes.get(s, extensyv_id) is None:
        raise Conflict("The agents are still reading the briefing")
    if body.status == "disagree" and not body.note.strip():
        raise Invalid("Say what you disagree with")
    e = engine.add_entry(extensyv_id, auth.user.id, "ack", body.status,
                         {"status": body.status, "note": body.note.strip()}, actor_kind="human", round=1)
    ledger.record(extensyv_id, "briefing_acknowledged", auth.user.id,
                  {"entry_id": e.id, "status": body.status, "note": crypto.seal(auth.user.id, body.note.strip())})
    alignment.compile_outcome(extensyv_id, actor_id=auth.user.id)
    s.expire_all()
    return _outcome_view(s, m)


@router.get("/extensyvs/{extensyv_id}/outcome")
def get_outcome(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    m = require_reader(s, extensyv_id, auth)
    return _outcome_view(s, m)


@router.post("/extensyvs/{extensyv_id}/outcome/approve")
def approve_outcome(extensyv_id: str, body: OutcomeApproveIn | None = None, auth: Auth = Depends(auth_context),
                    s: Session = Depends(get_session)):
    m, _ = require_participant(s, extensyv_id, auth)
    if m.format == "learning":
        learning.finish_for_approval(s, m, auth.user.id)  # the course ends before its results are signed off
    outcomes.approve(extensyv_id, auth.user.id, (body.note if body else "").strip())
    s.expire_all()
    return _outcome_view(s, s.get(Extensyv, m.id))


@router.post("/extensyvs/{extensyv_id}/outcome/promote", status_code=201)
async def promote_outcome(extensyv_id: str, body: OutcomePromoteIn, auth: Auth = Depends(auth_context),
                          rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    """Brainstorm shortlist or a status digest's decision-needed -> a Decision (same or new Extensyv), deliberated."""
    require_participant(s, extensyv_id, auth)
    record = await promote_svc.promote(rt, extensyv_id, auth.user.id, target=body.target, option_ids=body.option_ids,
                                       item_id=body.item_id, title=body.title, description=body.description,
                                       decider_id=body.decider_id, decision_type=body.decision_type)
    s.expire_all()
    d = s.get(Decision, record["decision_id"])
    return {**record, "decision": extensyv_svc.decision_out(s, d) if d else None}


@router.post("/extensyvs/{extensyv_id}/notes", status_code=201)
def record_notes(extensyv_id: str, body: FormatNotesIn, auth: Auth = Depends(auth_context),
                 s: Session = Depends(get_session)):
    """Conversation prep: after the live conversation the owner records notes and action items."""
    m, _ = require_participant(s, extensyv_id, auth)
    _format(m, "conversation_prep")
    if auth.user.id != m.owner_id:
        raise AuthorityError(auth.user.id, "notes", "only the owner records the conversation notes")
    if outcomes.get(s, extensyv_id) is None:
        raise Conflict("The agenda is not ready yet")
    for a in body.action_items:
        _check_owner(s, m, a.owner_id)
        _check_decision(s, m, a.decision_id)
    e = engine.add_entry(extensyv_id, auth.user.id, "notes", body.notes.strip(), {}, actor_kind="human", round=2)
    created = [actions.create(s, extensyv_id=extensyv_id, title=a.title, created_by=auth.user.id, detail=a.detail,
                              owner_id=a.owner_id, due_date=a.due_date, decision_id=a.decision_id,
                              source="human").id for a in body.action_items]
    notes = outcomes.payload_of(extensyv_id).get("notes", []) + [
        {"entry_id": e.id, "text": body.notes.strip(), "by": auth.user.id, "at": iso(e.created_at),
         "action_item_ids": created}]
    outcomes.update_payload(extensyv_id, auth.user.id, {"notes": notes}, "conversation_notes_recorded")
    s.expire_all()
    return _outcome_view(s, m)


# ----------------------------------------------------------------------------------------------- action items
def _check_owner(s: Session, m: Extensyv, owner_id: str | None) -> None:
    if owner_id is None:
        return
    from ..services.orgs import get_membership
    ms = get_membership(s, m.org_id, owner_id)
    u = s.get(User, owner_id)
    if not ms or ms.status != "active" or not u or u.status != "active":
        raise Invalid(f"Unknown user {owner_id}")


def _check_decision(s: Session, m: Extensyv, decision_id: str | None) -> None:
    if decision_id is None:
        return
    d = s.get(Decision, decision_id)
    if not d or d.extensyv_id != m.id:
        raise Invalid("decision_id must be a decision of this Extensyv")


def _status_param(status: str | None) -> str | None:
    if status is not None and status not in ACTION_STATUSES:
        raise Invalid(f"status must be one of {list(ACTION_STATUSES)}")
    return status


def _items_out(s: Session, rows: list[ActionItem]) -> list[dict]:
    names = _names(s, {i.owner_id for i in rows})
    titles = {m.id: m.title for m in s.exec(select(Extensyv).where(Extensyv.id.in_({i.extensyv_id for i in rows} or {""})))}
    return [{**actions.out(i, names), "extensyv_title": titles.get(i.extensyv_id)} for i in rows]


@router.get("/extensyvs/{extensyv_id}/action-items")
def extensyv_action_items(extensyv_id: str, status: str | None = Query(None), auth: Auth = Depends(auth_context),
                        s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    q = select(ActionItem).where(ActionItem.extensyv_id == extensyv_id)
    if _status_param(status):
        q = q.where(ActionItem.status == status)
    return _items_out(s, list(s.exec(q.order_by(ActionItem.created_at)).all()))


@router.post("/extensyvs/{extensyv_id}/action-items", status_code=201)
def create_action_item(extensyv_id: str, body: ActionItemIn, auth: Auth = Depends(auth_context),
                       s: Session = Depends(get_session)):
    m, _ = require_participant(s, extensyv_id, auth)
    _writer(auth)
    _check_owner(s, m, body.owner_id)
    _check_decision(s, m, body.decision_id)
    item = actions.create(s, extensyv_id=extensyv_id, title=body.title, created_by=auth.user.id, detail=body.detail,
                          owner_id=body.owner_id, due_date=body.due_date, decision_id=body.decision_id, source="human")
    return _items_out(s, [item])[0]


@router.get("/action-items")
def list_action_items(mine: bool = Query(False), status: str | None = Query(None),
                      auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """`mine=true`: items assigned to me across the organization. Otherwise: items of the Extensyvs I take part in."""
    q = select(ActionItem).where(ActionItem.org_id == auth.org.id)
    if mine:
        q = q.where(ActionItem.owner_id == auth.user.id)
    else:
        ids = list(s.exec(select(Mandate.extensyv_id).where(Mandate.user_id == auth.user.id)).all())
        q = q.where(ActionItem.extensyv_id.in_(ids or [""]))
    if _status_param(status):
        q = q.where(ActionItem.status == status)
    return _items_out(s, list(s.exec(q.order_by(ActionItem.due_date, ActionItem.created_at)).all()))


@router.patch("/action-items/{item_id}")
def patch_action_item(item_id: str, body: ActionItemPatch, auth: Auth = Depends(auth_context),
                      s: Session = Depends(get_session)):
    """The Extensyv owner may change anything (and accept proposals with `proposed: false`); the assignee may change
    the status."""
    item = s.get(ActionItem, item_id)
    if item is None or item.org_id != auth.org.id:
        raise NotFound("Action item not found")
    try:
        m, _ = require_participant(s, item.extensyv_id, auth)
    except NotFound as e:
        raise NotFound("Action item not found") from e
    _writer(auth)
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise Invalid("Nothing to change")
    if "title" in changes and changes["title"] is None:
        raise Invalid("title cannot be empty")
    if auth.user.id != m.owner_id:
        if auth.user.id != item.owner_id:
            raise Forbidden("Only the Extensyv owner or the assignee can change this action item")
        if set(changes) - {"status"}:
            raise Forbidden("The assignee can only change the status")
    if "owner_id" in changes:
        _check_owner(s, m, changes["owner_id"])
    if changes.get("detail") is None and "detail" in changes:
        changes["detail"] = ""
    updated = actions.update(s, item_id, auth.user.id, **changes)
    return _items_out(s, [updated])[0]
