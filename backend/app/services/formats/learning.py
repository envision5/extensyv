"""Learning: an Extensyv whose purpose is to teach or inform.
The owner supplies the lessons (`format_config.modules`, or `material` as one lesson). When it starts:
  R0  each learner's agent reads the lessons against that person's mandate and raises questions for the owner (shared with
      the room, never quoting the mandate), like the alignment format. Agents do not see the quiz and never take it.
  R1  the course is created as a draft (code), with quiz questions drafted by a neutral agent if `draft_quiz` is on. Those
      are suggestions; the owner reads, accepts and publishes. Publishing freezes the content and tells the learners.
People then learn, take the quiz, are graded (choice questions by code, free text by a person) and the owner approves the
results. The outcome is rebuilt each time anything changes: questions and answers, who has finished, who passed.
Nothing here marks anyone as passed except the rules in `services/courses.py` applied to a grader's or a learner's own work."""
from __future__ import annotations
from typing import Any
from sqlmodel import Session, select
from ...agents.format_schemas import FormatTask
from ...db import session_scope
from ...models import Course, FormatEntry, Mandate, Extensyv, User
from ...orchestrator.authority import AuthorityError
from ...util import iso, utcnow
from .. import courses
from ..errors import Conflict
from . import outcomes
from .engine import Engine, add_entry, advocates
async def run(eng: Engine) -> None:
    mid = eng.extensyv_id
    ctx = eng.ctx()
    st = eng.station("study")
    users = advocates(ctx)
    outs = await eng.each(ctx, users, lambda u: st.run(FormatTask(user_id=u, round=0), ctx))
    n = 0
    for u in users:
        out = outs.get(u)
        if out is None:
            continue
        add_entry(mid, u, "review", out.understanding, out.model_dump(), round=0)
        for kind, texts in (("question", out.questions), ("concern", out.concerns)):
            for text in texts:
                n += 1
                add_entry(mid, u, "question", text, {"question_id": f"q-{n}", "type": kind}, round=0)
        await eng.pause()
    course_id = await _ensure_course(eng)
    compile_outcome(mid, announce=True, course_id=course_id)
async def _ensure_course(eng: Engine) -> str | None:
    """The draft course, created once from the lessons. Re-running the format keeps the course the owner already has."""
    mid = eng.extensyv_id
    known = outcomes.payload_of(mid).get("course_id")
    with session_scope() as s:
        m = s.get(Extensyv, mid)
        if known and s.get(Course, known) is not None:
            return known
        if m.shadow:
            eng.system("This is a shadow Extensyv, which takes no follow-ups, so no course was created.")
            return None
        cfg = m.format_config or {}
        due = None
        if cfg.get("due_days"):
            from datetime import timedelta
            due = utcnow() + timedelta(days=float(cfg["due_days"]))
        c = courses.create(s, extensyv_id=mid, actor_id=m.owner_id, title=m.title, summary=m.objective,
                           modules=cfg.get("modules") or [], questions=[], pass_percent=cfg.get("pass_percent", 70),
                           max_attempts=cfg.get("max_attempts", 3), require_modules=cfg.get("require_modules", True),
                           reveal=cfg.get("reveal", "after_pass"), learners=cfg.get("learners"),
                           graders=cfg.get("graders") or [], due_at=due)
        course_id, owner_id = c.id, m.owner_id
    if cfg.get("draft_quiz", True):
        try:
            await courses.suggest_questions(eng.rt, course_id, owner_id, count=int(cfg.get("quiz_size", 5)))
        except Exception as e:  # noqa: BLE001 - the owner writes the quiz by hand; the room is told, nothing is made up
            eng.system(f"The agent could not draft quiz questions ({str(e)[:120]}). The owner can add them by hand.",
                       {"abstain": "quiz"})
    return course_id
def compile_outcome(extensyv_id: str, announce: bool = False, actor_id: str = "system", course_id: str | None = None) -> Any:  # noqa: ANN401
    """Rebuild the learning outcome from the entries and the course. A draft until the owner approves it."""
    with session_scope() as s:
        extensyv = s.get(Extensyv, extensyv_id)
        rows = s.exec(select(FormatEntry).where(FormatEntry.extensyv_id == extensyv_id,
                                                FormatEntry.kind.in_(["review", "question", "answer"]))
                      .order_by(FormatEntry.created_at)).all()
        participants = list(s.exec(select(Mandate.user_id).where(Mandate.extensyv_id == extensyv_id)
                                   .order_by(Mandate.created_at)).all())
        names = {u.id: u.name for u in s.exec(select(User).where(User.id.in_(participants))).all()}
        cid = course_id or outcomes.payload_of(extensyv_id).get("course_id")
        course = s.get(Course, cid) if cid else None
        progress = courses.summary(s, course) if course and course.status != "draft" else None
        roster = None
        if course and course.status != "draft":
            from ...models import CourseEnrollment
            roster = [courses.enrollment_out(e, names) for e in s.exec(
                select(CourseEnrollment).where(CourseEnrollment.course_id == course.id)).all()]
        course_info = None if course is None else {
            "id": course.id, "status": course.status, "title": course.title, "pass_percent": course.pass_percent,
            "has_quiz": courses.has_quiz(course), "questions": len(course.questions),
            "suggested": len(course.suggested_questions), "modules": len(course.modules),
            "learners": len(course.learners), "due_at": iso(course.due_at),
            "resolved": courses.is_resolved(s, course) if course.status != "draft" else False}
        materials = len((extensyv.format_config or {}).get("modules") or [])
    answers: dict[str, FormatEntry] = {}
    for e in rows:
        if e.kind == "answer":
            answers[e.payload.get("question_id")] = e
    qa = []
    for e in rows:
        if e.kind != "question":
            continue
        a = answers.get(e.payload["question_id"])
        qa.append({"question_id": e.payload["question_id"], "type": e.payload.get("type", "question"),
                   "raised_by": e.user_id, "raised_by_name": names.get(e.user_id, e.user_id), "text": e.content,
                   "answer": a.content if a else None, "answered_at": iso(a.created_at) if a else None})
    payload = {
        "course_id": course.id if course else None, "course": course_info, "modules": materials,
        "understanding": [{"user_id": e.user_id, "name": names.get(e.user_id, e.user_id), "text": e.content}
                          for e in rows if e.kind == "review"],
        "qa": qa, "open_questions": sum(1 for q in qa if q["answer"] is None), "progress": progress, "roster": roster,
        "finished": bool(course_info and course_info["status"] in ("published", "closed") and course_info["resolved"]),
    }
    return outcomes.save(extensyv_id, "learning", payload, announce=announce, actor_id=actor_id)
def recompile(extensyv_id: str) -> None:
    """Called when a course of this Extensyv changes. An Extensyv whose outcome is approved is left as it was."""
    with session_scope() as s:
        m = s.get(Extensyv, extensyv_id)
        if m is None or m.format != "learning":
            return
        o = outcomes.get(s, extensyv_id)
        if o is None or o.status == "approved":
            return
    compile_outcome(extensyv_id)
def finish_for_approval(s: Session, m: Extensyv, actor_id: str) -> None:
    """Results can be approved once the course has ended: closed by the owner, or every learner has finished (then it is
    closed here, so nothing changes after the owner signs off)."""
    if actor_id != m.owner_id:
        raise AuthorityError(actor_id, "approve_outcome", "only the owner can approve the results")
    cid = outcomes.payload_of(m.id).get("course_id")
    c = s.get(Course, cid) if cid else None
    if c is None:
        return  # a shadow Extensyv with no course
    if c.status == "draft":
        raise Conflict("Publish the course (or cancel it) before approving the results")
    if c.status == "published":
        if not courses.is_resolved(s, c):
            raise Conflict("Learners are still working: close the course first, or wait until they finish")
        courses.close(s, c.id, actor_id, "outcome_approved")
