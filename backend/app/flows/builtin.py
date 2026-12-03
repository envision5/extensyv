"""Built-in follow-ups inside a flow: finishing the step when the people have finished the poll, course or signature request,
and cancelling the follow-up when a person skips the step.
A `poll`, `course` or `signature` step opens its follow-up (flows/kinds.py) and waits as `awaiting_human`. The people involved
act on their own screens (`services/polls.py`, `courses.py`, `signatures.py`). Whenever one of those changes, the hook
`followup_changed` calls `settle_step`; the scheduler's `sweep` does the same for anything the hook missed (another worker, a
restart) and closes what is overdue. Both are idempotent: a step that is already done is left alone."""
from __future__ import annotations
import logging
from datetime import datetime
from typing import Any
from sqlmodel import Session, select
from .. import tenancy
from ..db import session_scope
from ..models import Course, FlowStep, Poll, SignatureRequest
from ..services import courses, polls, signatures
from ..util import utcnow
from . import engine
log = logging.getLogger("extensyv.flows")
KINDS = ("poll", "course", "signature")
def _latest(s: Session, model: Any, step_id: str) -> Any:  # noqa: ANN401
    return s.exec(select(model).where(model.flow_step_id == step_id).order_by(model.created_at.desc()).limit(1)).first()
def _entity(s: Session, st: FlowStep) -> Any:  # noqa: ANN401
    return _latest(s, {"poll": Poll, "course": Course, "signature": SignatureRequest}[st.kind], st.id)
def pending_users(s: Session, st: FlowStep) -> tuple[str, str, str, set[str]] | None:
    """(type, id, status, people who still have something to do) for the follow-up a step opened."""
    e = _entity(s, st)
    if e is None:
        return None
    if st.kind == "poll":
        voted = polls.voted_ids(s, e.id)
        return "poll", e.id, e.status, ({u for u in e.electorate} - voted) if e.status == "open" else set()
    if st.kind == "signature":
        done = signatures.answered_ids(s, e.id)
        return "signature", e.id, e.status, ({x["user_id"] for x in e.signers} - done) if e.status == "open" else set()
    if e.status != "published":
        return "course", e.id, e.status, set()
    from ..models import CourseEnrollment
    mine = s.exec(select(CourseEnrollment).where(CourseEnrollment.course_id == e.id,
                                                 CourseEnrollment.status.in_(["assigned", "in_progress"]))).all()
    return "course", e.id, e.status, {m.user_id for m in mine}
def ref_out(s: Session, st: FlowStep) -> dict[str, Any] | None:
    got = pending_users(s, st)
    if got is None:
        return None
    kind, eid, status, pending = got
    return {"type": kind, "id": eid, "status": status, "pending": len(pending), "pending_ids": sorted(pending)}
# ----------------------------------------------------------------------------------------------- finishing steps
def _decide(s: Session, st: FlowStep) -> tuple[str, dict[str, Any], str | None] | None:
    """(new status, output, reason) when the follow-up is over, else None."""
    e = _entity(s, st)
    if e is None:
        return None
    if st.kind == "poll":
        if e.status == "closed":
            r = e.result or {}
            labels = {o["id"]: o["label"] for o in e.options}
            win = r.get("winner")
            return "done", {"poll_id": e.id, "outcome": r.get("outcome"), "winner": win, "winner_label": labels.get(win, ""),
                            "selected": r.get("selected", []), "selected_labels": ", ".join(labels.get(i, i) for i in r.get("selected", [])),
                            "counts": r.get("counts", {}), "turnout": r.get("turnout"), "eligible": r.get("eligible")}, None
        if e.status == "cancelled":
            return "cancelled", {"poll_id": e.id}, "The poll was cancelled"
    elif st.kind == "signature":
        out = {"signature_request_id": e.id, "evidence_hash": e.evidence_hash or None}
        if e.status == "completed":
            return "done", out, None
        if e.status == "declined":
            return "failed", out, "A signer declined to sign"
        if e.status == "expired":
            return "failed", out, "The request expired before everyone signed"
        if e.status == "cancelled":
            return "cancelled", out, "The request was cancelled"
    else:
        if e.status == "cancelled":
            return "cancelled", {"course_id": e.id}, "The course was cancelled"
        if e.status in ("published", "closed") and courses.is_resolved(s, e):
            summ = courses.summary(s, e)
            out = {"course_id": e.id, **{k: summ[k] for k in ("learners", "passed", "failed", "expired", "average_percent",
                                                                 "pass_rate")}}
            if bool((st.params or {}).get("require_all")) and (summ["failed"] or summ["expired"]):
                return "failed", out, "Not every learner passed"
            return "done", out, None
    return None
def settle_step(step_id: str) -> bool:
    """Finish the step if its follow-up is over. True when the step changed."""
    with session_scope() as s:
        st = s.get(FlowStep, step_id)
        if st is None or st.kind not in KINDS or st.status not in engine.HUMAN_WAIT:
            return False
        verdict = _decide(s, st)
        org_id = st.org_id
    if verdict is None:
        return False
    status, output, reason = verdict
    actor = "system"
    with tenancy.as_tenant(org_id):
        if status == "done":
            return engine.complete_waiting(step_id, actor, "done", output, "flow_step_done")
        return engine.complete_waiting(step_id, actor, status, {**output, "reason": reason}, "flow_step_failed",
                                       {"retryable": False})
def _cancel_orphans(now: datetime) -> int:
    """A person skipped or cancelled the step, or the flow was cancelled: the follow-up it opened must not keep asking."""
    n = 0
    with session_scope() as s:
        gone = {x.id for x in s.exec(select(FlowStep).where(FlowStep.kind.in_(list(KINDS)),
                                                            FlowStep.status.in_(["skipped", "cancelled"]))).all()}
        if not gone:
            return 0
        polls_ = [p.id for p in s.exec(select(Poll).where(Poll.status == "open", Poll.flow_step_id.in_(gone))).all()]
        sigs = [r.id for r in s.exec(select(SignatureRequest).where(SignatureRequest.status == "open",
                                                                    SignatureRequest.flow_step_id.in_(gone))).all()]
        crs = [c.id for c in s.exec(select(Course).where(Course.status.in_(["draft", "published"]),
                                                         Course.flow_step_id.in_(gone))).all()]
    for pid in polls_:
        try:
            polls.cancel(pid, "system")
            n += 1
        except Exception:  # noqa: BLE001 - someone closed it first
            log.debug("poll %s was already finished", pid, exc_info=True)
    for rid in sigs:
        try:
            with session_scope() as s:
                signatures.cancel(s, rid, "system")
            n += 1
        except Exception:  # noqa: BLE001
            log.debug("signature request %s was already finished", rid, exc_info=True)
    for cid in crs:
        try:
            with session_scope() as s:
                courses.cancel(s, cid, "system")
            n += 1
        except Exception:  # noqa: BLE001
            log.debug("course %s was already finished", cid, exc_info=True)
    return n
def sweep(now: datetime | None = None) -> int:
    """Scheduler duty: close what is overdue, cancel what a person skipped, finish the steps whose follow-up is over."""
    now = now or utcnow()
    n = polls.close_due(now) + signatures.expire_due(now) + courses.close_due(now) + _cancel_orphans(now)
    with session_scope() as s:
        waiting = list(s.exec(select(FlowStep.id).where(FlowStep.kind.in_(list(KINDS)),
                                                        FlowStep.status.in_(list(engine.HUMAN_WAIT)))).all())
    for step_id in waiting:
        try:
            n += int(settle_step(step_id))
        except Exception:  # noqa: BLE001 - one step's trouble does not stop the others
            log.exception("could not settle step %s", step_id)
    return n
def on_followup_changed(kind: str = "", entity_id: str = "", extensyv_id: str = "", flow_step_id: str | None = None,
                        **_: Any) -> None:
    """Hook: a poll, course or signature request changed."""
    if flow_step_id:
        settle_step(flow_step_id)
    if kind == "course" and extensyv_id:
        from ..services.formats import learning
        learning.recompile(extensyv_id)
