"""Courses: lessons and an optional quiz that people of an Extensyv work through, with grading.
Who does what
  owner     writes the course, publishes it (this freezes the content and hashes it), closes it, and may grade.
  graders   people the owner names; they grade free-text answers. Nobody grades their own attempt.
  learners  read the modules, take the quiz, see their result. Their agents never see the quiz or the answer key.
Grading
  Choice questions (single, multi, true/false) are graded by code from the key the owner wrote, at submission. Free-text
  questions wait for a person. An agent may *suggest* points for them (`suggest_grades`); a suggestion is stored apart and is
  never counted. The grade is the grader's own call, ledgered with the grader as the actor.
A course with no questions is reading with an acknowledgment: it is complete when every module is marked done.
The answer key lives in `questions[*].correct` and is stripped from everything a learner may read until `reveal` allows it.
Nothing from the key or from an answer is written to the ledger: events carry ids, counts, hashes and sealed feedback."""
from __future__ import annotations
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any
from sqlalchemy import update
from sqlmodel import Session, select
from .. import crypto
from ..db import session_scope
from ..models import QUESTION_TYPES, REVEAL_MODES, Course, CourseAttempt, CourseEnrollment, Extensyv
from ..orchestrator.authority import AuthorityError
from ..util import iso, to_utc, utcnow
from . import followups, ledger
from .errors import Conflict, Forbidden, Invalid, NotFound
if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime
MAX_MODULES, MAX_QUESTIONS, MAX_OPTIONS = 40, 100, 10
RESOLVED = ("passed", "failed", "expired")
KEY_FIELDS = ("correct", "explanation", "rubric", "model_answer")
TF_OPTIONS = [{"id": "true", "label": "True"}, {"id": "false", "label": "False"}]
# ----------------------------------------------------------------------------------------------- content
def _letter_ids(n: int) -> list[str]:
    return [chr(ord("a") + i) for i in range(n)]
def _norm_options(raw: Any, qn: int) -> tuple[list[dict], list[str]]:
    """Options and the ids marked correct inside them. Accepts strings or {"id", "label", "correct"}."""
    if not isinstance(raw, list) or not 2 <= len(raw) <= MAX_OPTIONS:
        raise Invalid(f"Question {qn} needs 2 to {MAX_OPTIONS} options")
    ids = _letter_ids(len(raw))
    options: list[dict] = []
    marked: list[str] = []
    seen: set[str] = set()
    for oid, item in zip(ids, raw):
        label = item.get("label") if isinstance(item, dict) else item
        label = followups.clean_text(label, f"question {qn} option", 300, required=True)
        if label.lower() in seen:
            raise Invalid(f"Question {qn} repeats an option")
        seen.add(label.lower())
        options.append({"id": oid, "label": label})
        if isinstance(item, dict) and item.get("correct") is True:
            marked.append(oid)
    return options, marked
def _norm_question(raw: Any, n: int) -> dict:
    if not isinstance(raw, dict):
        raise Invalid(f"Question {n} must be an object")
    qtype = raw.get("type", "single")
    if qtype not in QUESTION_TYPES:
        raise Invalid(f"Question {n}: type must be one of {list(QUESTION_TYPES)}")
    points = raw.get("points", 1)
    if isinstance(points, bool) or not isinstance(points, (int, float)) or not 0 < points <= 100:
        raise Invalid(f"Question {n}: points must be a number above 0 and at most 100")
    q: dict[str, Any] = {"id": str(raw.get("id") or f"q{n}")[:40], "type": qtype, "points": float(points),
                         "prompt": followups.clean_text(raw.get("prompt"), f"question {n} prompt", 2000, required=True),
                         "explanation": followups.clean_text(raw.get("explanation"), f"question {n} explanation", 2000),
                         "options": [], "correct": [], "partial": bool(raw.get("partial", False)), "rubric": "",
                         "model_answer": ""}
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", q["id"]):
        raise Invalid(f"Question {n}: id may hold letters, digits, - and _")
    if qtype == "short":
        q["rubric"] = followups.clean_text(raw.get("rubric"), f"question {n} rubric", 2000)
        q["model_answer"] = followups.clean_text(raw.get("model_answer"), f"question {n} model answer", 4000)
        q["partial"] = True
        return q
    if qtype == "true_false":
        q["options"] = [dict(o) for o in TF_OPTIONS]
        answer = raw.get("answer")
        if answer is None:
            answer = raw.get("correct")
        if isinstance(answer, list) and len(answer) == 1:
            answer = answer[0]
        if isinstance(answer, str):
            answer = {"true": True, "false": False}.get(answer.strip().lower())
        if not isinstance(answer, bool):
            raise Invalid(f"Question {n}: say whether the statement is true or false")
        q["correct"] = ["true" if answer else "false"]
        q["partial"] = False
        return q
    q["options"], marked = _norm_options(raw.get("options"), n)
    given = raw.get("correct")
    if given is not None:
        if not isinstance(given, list):
            raise Invalid(f"Question {n}: correct must be a list")
        by_label = {o["label"].lower(): o["id"] for o in q["options"]}
        ids = {o["id"] for o in q["options"]}
        marked = []
        for c in given:
            cid = c if c in ids else by_label.get(str(c).strip().lower())
            if cid is None:
                raise Invalid(f"Question {n}: {c!r} is not one of the options")
            marked.append(cid)
    marked = list(dict.fromkeys(marked))
    if not marked:
        raise Invalid(f"Question {n} needs at least one correct option")
    if qtype == "single" and len(marked) != 1:
        raise Invalid(f"Question {n} takes exactly one correct option")
    q["correct"] = marked
    if qtype == "single":
        q["partial"] = False
    return q
def norm_questions(raw: Any) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_QUESTIONS:
        raise Invalid(f"A course takes at most {MAX_QUESTIONS} questions")
    out = [_norm_question(q, n) for n, q in enumerate(raw, 1)]
    ids = [q["id"] for q in out]
    if len(ids) != len(set(ids)):
        raise Invalid("Question ids must be unique")
    return out
def norm_modules(raw: Any) -> list[dict]:
    if not isinstance(raw, list) or len(raw) > MAX_MODULES:
        raise Invalid(f"A course takes at most {MAX_MODULES} modules")
    out = []
    for n, m in enumerate(raw, 1):
        if not isinstance(m, dict):
            raise Invalid(f"Module {n} must be an object")
        minutes = m.get("minutes", 5)
        if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or not 0 <= minutes <= 600:
            raise Invalid(f"Module {n}: minutes must be between 0 and 600")
        out.append({"id": str(m.get("id") or f"m{n}")[:40],
                    "title": followups.clean_text(m.get("title"), f"module {n} title", 200, required=True),
                    "body": followups.clean_text(m.get("body"), f"module {n} body", 40_000), "minutes": int(minutes)})
    ids = [m["id"] for m in out]
    if len(ids) != len(set(ids)) or any(not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", i) for i in ids):
        raise Invalid("Module ids must be unique and may hold letters, digits, - and _")
    return out
def _freeze(c: Course) -> str:
    """The hash of what learners are shown and graded against."""
    return followups.digest({"title": c.title, "summary": c.summary, "modules": c.modules, "questions": c.questions,
                             "pass_percent": c.pass_percent, "max_attempts": c.max_attempts})
def max_points(c: Course) -> float:
    return round(sum(q["points"] for q in c.questions), 2)
def has_quiz(c: Course) -> bool:
    return bool(c.questions)
# ----------------------------------------------------------------------------------------------- authority
def _owner_of(s: Session, c: Course) -> str:
    return s.get(Extensyv, c.extensyv_id).owner_id
def _get(s: Session, course_id: str) -> Course:
    c = s.get(Course, course_id)
    if c is None:
        raise NotFound("Course not found")
    return c
def can_grade(s: Session, c: Course, user_id: str) -> bool:
    return user_id == _owner_of(s, c) or user_id in c.graders
def _require_owner(s: Session, c: Course, actor_id: str, action: str) -> None:
    if actor_id != _owner_of(s, c):
        raise AuthorityError(actor_id, action, "only the owner of this Extensyv can do that")
# ----------------------------------------------------------------------------------------------- authoring
def create(s: Session, *, extensyv_id: str, actor_id: str, title: str, summary: str = "", modules: list | None = None,
           questions: list | None = None, pass_percent: int = 70, max_attempts: int = 3, require_modules: bool = True,
           reveal: str = "after_pass", learners: list[str] | None = None, graders: list[str] | None = None,
           due_at: datetime | None = None, flow_step_id: str | None = None) -> Course:
    m = followups.for_owner(s, extensyv_id, actor_id, "create_course")
    c = Course(org_id=m.org_id, extensyv_id=m.id, flow_step_id=flow_step_id, created_by=actor_id,
               title=followups.clean_text(title, "title", 200, required=True),
               summary=followups.clean_text(summary, "summary", 4000))
    _apply(s, m, c, modules=modules or [], questions=questions or [], pass_percent=pass_percent,
           max_attempts=max_attempts, require_modules=require_modules, reveal=reveal,
           learners=learners if learners is not None else [u for u in followups.participants(s, m.id) if u != m.owner_id],
           graders=graders or [], due_at=due_at)
    s.add(c)
    s.commit()
    ledger.record(m.id, "course_created", actor_id, {
        "course_id": c.id, "modules": len(c.modules), "questions": len(c.questions), "learners": c.learners,
        "flow_step_id": flow_step_id, "title": crypto.seal(actor_id, c.title)})
    followups.changed("course", c.id, m.id, flow_step_id, event="created")
    return c
def _apply(s: Session, m: Extensyv, c: Course, **f: Any) -> None:
    c.modules = norm_modules(f["modules"])
    c.questions = norm_questions(f["questions"])
    pp = f["pass_percent"]
    if isinstance(pp, bool) or not isinstance(pp, int) or not 1 <= pp <= 100:
        raise Invalid("pass_percent must be a whole number from 1 to 100")
    c.pass_percent = pp
    ma = f["max_attempts"]
    if isinstance(ma, bool) or not isinstance(ma, int) or not 0 <= ma <= 20:
        raise Invalid("max_attempts must be from 0 (no limit) to 20")
    c.max_attempts = ma
    c.require_modules = bool(f["require_modules"])
    if f["reveal"] not in REVEAL_MODES:
        raise Invalid(f"reveal must be one of {list(REVEAL_MODES)}")
    c.reveal = f["reveal"]
    c.learners = followups.people(s, m, f["learners"], default="participants") if f["learners"] else []
    c.graders = [g for g in followups.people(s, m, f["graders"]) if g != m.owner_id] if f["graders"] else []
    c.due_at = followups.future(f["due_at"], "due_at")
    c.updated_at = utcnow()
def update_draft(s: Session, course_id: str, actor_id: str, **changes: Any) -> Course:
    c = _get(s, course_id)
    _require_owner(s, c, actor_id, "edit_course")
    if c.status != "draft":
        raise Conflict("A published course cannot be edited: close it and make a new one")
    m = s.get(Extensyv, c.extensyv_id)
    allowed = {"title", "summary", "modules", "questions", "pass_percent", "max_attempts", "require_modules", "reveal",
               "learners", "graders", "due_at"}
    unknown = set(changes) - allowed
    if unknown:
        raise Invalid(f"Cannot change: {', '.join(sorted(unknown))}")
    if "title" in changes:
        c.title = followups.clean_text(changes["title"], "title", 200, required=True)
    if "summary" in changes:
        c.summary = followups.clean_text(changes["summary"], "summary", 4000)
    current = {"modules": c.modules, "questions": c.questions, "pass_percent": c.pass_percent,
               "max_attempts": c.max_attempts, "require_modules": c.require_modules, "reveal": c.reveal,
               "learners": c.learners, "graders": c.graders, "due_at": c.due_at}
    _apply(s, m, c, **{**current, **{k: v for k, v in changes.items() if k in current}})
    s.add(c)
    s.commit()
    followups.changed("course", c.id, c.extensyv_id, c.flow_step_id, event="edited")
    return c
def accept_suggested(s: Session, course_id: str, actor_id: str, ids: list[str]) -> Course:
    """Move questions an agent drafted into the course. The owner reads each one before it counts."""
    c = _get(s, course_id)
    _require_owner(s, c, actor_id, "accept_questions")
    if c.status != "draft":
        raise Conflict("Questions can only be added to a draft course")
    picked = [q for q in c.suggested_questions if q["id"] in ids]
    if not picked:
        raise Invalid("None of those questions are suggested")
    taken = {q["id"] for q in c.questions}
    new = []
    for q in picked:
        qid = f"q{len(c.questions) + len(new) + 1}"
        while qid in taken:
            qid += "x"
        taken.add(qid)
        new.append({**q, "id": qid})
    c.questions = norm_questions(c.questions + new)
    c.suggested_questions = [q for q in c.suggested_questions if q["id"] not in ids]
    c.updated_at = utcnow()
    s.add(c)
    s.commit()
    ledger.record(c.extensyv_id, "course_questions_accepted", actor_id, {"course_id": c.id, "count": len(picked)})
    followups.changed("course", c.id, c.extensyv_id, c.flow_step_id, event="edited")
    return c
def discard_suggested(s: Session, course_id: str, actor_id: str, ids: list[str] | None = None) -> Course:
    c = _get(s, course_id)
    _require_owner(s, c, actor_id, "discard_questions")
    c.suggested_questions = [] if not ids else [q for q in c.suggested_questions if q["id"] not in ids]
    s.add(c)
    s.commit()
    return c
def publish(s: Session, course_id: str, actor_id: str) -> Course:
    c = _get(s, course_id)
    _require_owner(s, c, actor_id, "publish_course")
    m = followups.get_extensyv(s, c.extensyv_id)
    followups.require_actionable(m)
    if c.status != "draft":
        raise Conflict("This course is already published")
    if not c.modules and not c.questions:
        raise Invalid("A course needs at least one module or one question")
    if not c.learners:
        raise Invalid("A course needs at least one learner")
    if has_quiz(c) and c.require_modules and not c.modules:
        raise Invalid("The quiz waits for the modules, and there are none: remove the requirement or add a module")
    if c.due_at is not None and to_utc(c.due_at) <= utcnow():
        raise Invalid("due_at must be in the future")
    c.content_hash = _freeze(c)
    c.status, c.published_at, c.updated_at, c.suggested_questions = "published", utcnow(), utcnow(), []
    s.add(c)
    for uid in c.learners:
        s.add(CourseEnrollment(org_id=c.org_id, extensyv_id=c.extensyv_id, course_id=c.id, user_id=uid))
    s.commit()
    ledger.record(c.extensyv_id, "course_published", actor_id, {
        "course_id": c.id, "content_hash": c.content_hash, "learners": c.learners, "graders": c.graders,
        "modules": len(c.modules), "questions": len(c.questions), "pass_percent": c.pass_percent,
        "max_attempts": c.max_attempts, "reveal": c.reveal, "due_at": iso(c.due_at), "flow_step_id": c.flow_step_id,
        "title": crypto.seal(actor_id, c.title)})
    followups.tell(s, m, [u for u in c.learners if u != actor_id], f"A course for you: {c.title}",
                   f"You are asked to complete \"{c.title}\" in \"{m.title}\"." + (f" Due {iso(c.due_at)}." if c.due_at else ""))
    followups.changed("course", c.id, c.extensyv_id, c.flow_step_id, event="published")
    return c
def create_published(s: Session, **kw: Any) -> Course:
    """Create and publish in one go (a flow step the owner accepted, or the learning format)."""
    c = create(s, **kw)
    return publish(s, c.id, kw["actor_id"])
# ----------------------------------------------------------------------------------------------- learning
def _enrollment(s: Session, c: Course, user_id: str) -> CourseEnrollment:
    e = s.exec(select(CourseEnrollment).where(CourseEnrollment.course_id == c.id,
                                              CourseEnrollment.user_id == user_id)).first()
    if e is None:
        raise Forbidden("You are not asked to take this course")
    return e
def _open_for_learning(c: Course) -> None:
    if c.status != "published":
        raise Conflict("This course is not open")
    if c.due_at is not None and to_utc(c.due_at) <= utcnow():
        raise Conflict("The deadline for this course has passed")
def mark_module(s: Session, course_id: str, user_id: str, module_id: str, done: bool = True) -> CourseEnrollment:
    c = _get(s, course_id)
    e = _enrollment(s, c, user_id)
    _open_for_learning(c)
    if module_id not in {m["id"] for m in c.modules}:
        raise NotFound("Module not found")
    if e.status in ("passed", "failed", "expired"):
        raise Conflict("You have finished this course")
    done_ids = [m for m in e.modules_done if m != module_id] + ([module_id] if done else [])
    e.modules_done = [m["id"] for m in c.modules if m["id"] in done_ids]
    e.started_at = e.started_at or utcnow()
    _refresh(s, c, e)
    return e
def _correct_choice(q: dict, picked: list[str]) -> tuple[float, bool]:
    key, got = set(q["correct"]), set(picked)
    if got == key:
        return float(q["points"]), True
    if q["type"] == "multi" and q.get("partial") and got:
        right, wrong = len(got & key), len(got - key)
        return round(max(0.0, (right - wrong) / len(key)) * q["points"], 2), False
    return 0.0, False
def grade_choices(c: Course, answers: dict[str, Any]) -> dict[str, dict]:
    """Points for each choice question, by code, from the key. Free-text questions are not included."""
    out: dict[str, dict] = {}
    for q in c.questions:
        if q["type"] == "short":
            continue
        picked = answers.get(q["id"]) or []
        pts, ok = _correct_choice(q, picked if isinstance(picked, list) else [])
        out[q["id"]] = {"points": pts, "max": q["points"], "correct": ok}
    return out
def _check_answers(c: Course, answers: Any) -> dict[str, Any]:
    if not isinstance(answers, dict):
        raise Invalid("answers must be an object keyed by question id")
    by_id = {q["id"]: q for q in c.questions}
    clean: dict[str, Any] = {}
    for qid, value in answers.items():
        q = by_id.get(qid)
        if q is None:
            raise Invalid(f"Unknown question: {qid}")
        if q["type"] == "short":
            if not isinstance(value, str):
                raise Invalid(f"The answer to {qid} must be text")
            if len(value) > 8000:
                raise Invalid(f"The answer to {qid} is longer than 8000 characters")
            clean[qid] = value.strip()
            continue
        if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
            raise Invalid(f"The answer to {qid} must be a list of option ids")
        value = list(dict.fromkeys(value))
        valid = {o["id"] for o in q["options"]}
        if any(v not in valid for v in value):
            raise Invalid(f"The answer to {qid} names an option that does not exist")
        if q["type"] in ("single", "true_false") and len(value) > 1:
            raise Invalid(f"Choose one option for {qid}")
        clean[qid] = value
    return clean
def submit(s: Session, course_id: str, user_id: str, answers: Any) -> CourseAttempt:
    """A learner's own quiz. Choice questions are graded now; free-text ones wait for a grader."""
    c = _get(s, course_id)
    e = _enrollment(s, c, user_id)
    _open_for_learning(c)
    if not has_quiz(c):
        raise Conflict("This course has no quiz")
    if e.status in ("passed", "failed", "expired"):
        raise Conflict("You have finished this course")
    if c.require_modules and set(e.modules_done) < {m["id"] for m in c.modules}:
        raise Conflict("Finish every module before the quiz")
    if c.max_attempts and e.attempts_used >= c.max_attempts:
        raise Conflict("You have used every attempt")
    if e.status == "awaiting_grade":
        raise Conflict("Your last attempt is waiting to be graded")
    clean = _check_answers(c, answers)
    auto = grade_choices(c, clean)
    needs = any(q["type"] == "short" for q in c.questions)
    a = CourseAttempt(org_id=c.org_id, extensyv_id=c.extensyv_id, course_id=c.id, user_id=user_id,
                      number=e.attempts_used + 1, answers=clean, auto=auto, max_points=max_points(c),
                      content_hash=c.content_hash, status="needs_grading" if needs else "graded")
    a.points = round(sum(v["points"] for v in auto.values()), 2)
    if not needs:
        _finalize(a, c, None)
    s.add(a)
    e.attempts_used += 1
    e.started_at = e.started_at or utcnow()
    s.commit()
    ledger.record(c.extensyv_id, "course_attempt_submitted", user_id, {
        "course_id": c.id, "attempt_id": a.id, "number": a.number, "content_hash": c.content_hash,
        "status": a.status, **({"percent": a.percent, "passed": a.passed} if not needs else {})})
    _refresh(s, c, e)
    followups.changed("course", c.id, c.extensyv_id, c.flow_step_id, event="attempt")
    return a
def _finalize(a: CourseAttempt, c: Course, grader_id: str | None) -> None:
    a.max_points = max_points(c)
    a.percent = round(100 * a.points / a.max_points, 1) if a.max_points else 0.0
    a.passed = a.percent >= c.pass_percent
    a.status, a.graded_by, a.graded_at = "graded", grader_id, utcnow()
# ----------------------------------------------------------------------------------------------- grading
def pending_grading(s: Session, course_id: str) -> list[CourseAttempt]:
    return list(s.exec(select(CourseAttempt).where(CourseAttempt.course_id == course_id,
                                                   CourseAttempt.status == "needs_grading")
                       .order_by(CourseAttempt.submitted_at)).all())
def grade(s: Session, attempt_id: str, grader_id: str, grades: list[dict]) -> CourseAttempt:
    """A person grades the free-text answers of one attempt. Every ungraded free-text question must get points in the same
    call, from 0 to the question's points. A grader never grades their own attempt."""
    a = s.get(CourseAttempt, attempt_id)
    if a is None:
        raise NotFound("Attempt not found")
    c = _get(s, a.course_id)
    if not can_grade(s, c, grader_id):
        raise AuthorityError(grader_id, "grade_attempt", "only the owner or a grader of this course can grade")
    if a.user_id == grader_id:
        raise AuthorityError(grader_id, "grade_attempt", "nobody grades their own attempt: ask the owner or another grader")
    if a.status != "needs_grading":
        raise Conflict("This attempt has no answers left to grade")
    shorts = {q["id"]: q for q in c.questions if q["type"] == "short"}
    given: dict[str, dict] = {}
    for g in grades:
        qid = g.get("question_id")
        q = shorts.get(qid)
        if q is None:
            raise Invalid(f"{qid} is not a free-text question of this course")
        pts = g.get("points")
        if isinstance(pts, bool) or not isinstance(pts, (int, float)) or not 0 <= pts <= q["points"]:
            raise Invalid(f"Points for {qid} must be between 0 and {q['points']:g}")
        given[qid] = {"points": round(float(pts), 2), "max": q["points"],
                      "feedback": followups.clean_text(g.get("feedback"), "feedback", 2000), "by": grader_id}
    missing = set(shorts) - set(given)
    if missing:
        raise Invalid(f"Grade every free-text question: missing {', '.join(sorted(missing))}")
    a.manual = given
    a.points = round(sum(v["points"] for v in a.auto.values()) + sum(v["points"] for v in given.values()), 2)
    _finalize(a, c, grader_id)
    s.add(a)
    s.commit()
    ledger.record(c.extensyv_id, "course_attempt_graded", grader_id, {
        "course_id": c.id, "attempt_id": a.id, "learner": a.user_id, "percent": a.percent, "passed": a.passed,
        "content_hash": a.content_hash,
        "feedback": {qid: crypto.seal(grader_id, g["feedback"]) for qid, g in given.items() if g["feedback"]},
        "suggestion_used": {qid: a.suggestions.get(qid, {}).get("points") == g["points"] for qid, g in given.items()}
        if a.suggestions else None})
    _refresh(s, c, _enrollment(s, c, a.user_id))
    followups.changed("course", c.id, c.extensyv_id, c.flow_step_id, event="graded")
    return a
async def suggest_grades(rt: "Runtime", attempt_id: str, grader_id: str) -> CourseAttempt:
    """Ask the model for points on the free-text answers. The answer is stored beside the attempt as a suggestion and
    counts for nothing until a grader grades. If the model cannot answer, the grader is told and grades by hand."""
    from ..agents.format_schemas import GradeInput
    from ..llm import metering
    from .formats import engine as format_engine
    with session_scope() as s:
        a = s.get(CourseAttempt, attempt_id)
        if a is None:
            raise NotFound("Attempt not found")
        c = _get(s, a.course_id)
        if not can_grade(s, c, grader_id):
            raise AuthorityError(grader_id, "grade_attempt", "only the owner or a grader of this course can grade")
        if a.user_id == grader_id:
            raise AuthorityError(grader_id, "grade_attempt", "nobody grades their own attempt")
        if a.status != "needs_grading":
            raise Conflict("This attempt has no answers left to grade")
        items = [{"question_id": q["id"], "prompt": q["prompt"], "rubric": q["rubric"], "model_answer": q["model_answer"],
                  "max_points": q["points"], "answer": str(a.answers.get(q["id"], ""))}
                 for q in c.questions if q["type"] == "short"]
        ctx = format_engine.load_context(s, c.extensyv_id, rt)
        org_id = c.org_id
    with metering.for_org(org_id):
        out = await rt.stations.formats["grade"].run(GradeInput(items=items), ctx)
    with session_scope() as s:
        a = s.get(CourseAttempt, attempt_id)
        if a.status != "needs_grading":
            raise Conflict("This attempt was graded while the suggestion was being written")
        a.suggestions = {g.question_id: {"points": g.points, "reason": g.reason} for g in out.suggestions}
        s.add(a)
        s.commit()
        s.refresh(a)
    ledger.record(a.extensyv_id, "course_grade_suggested", "system", {
        "course_id": a.course_id, "attempt_id": a.id, "requested_by": grader_id, "questions": sorted(a.suggestions)})
    return a
async def suggest_questions(rt: "Runtime", course_id: str, actor_id: str, count: int = 5) -> Course:
    """Ask the model to draft quiz questions from the modules. They wait in `suggested_questions` until the owner accepts."""
    from ..agents.format_schemas import QuizInput
    from ..llm import metering
    from .formats import engine as format_engine
    if not 1 <= count <= 10:
        raise Invalid("Ask for 1 to 10 questions")
    with session_scope() as s:
        c = _get(s, course_id)
        _require_owner(s, c, actor_id, "suggest_questions")
        if c.status != "draft":
            raise Conflict("Questions can only be drafted for a draft course")
        if not c.modules:
            raise Invalid("Write at least one module first: the questions come from the lessons")
        inp = QuizInput(modules=[{"id": m["id"], "title": m["title"], "body": m["body"]} for m in c.modules],
                        count=count, existing=[q["prompt"] for q in c.questions])
        ctx = format_engine.load_context(s, c.extensyv_id, rt)
        org_id = c.org_id
    with metering.for_org(org_id):
        out = await rt.stations.formats["quiz"].run(inp, ctx)
    with session_scope() as s:
        c = _get(s, course_id)
        n = len(c.suggested_questions)
        drafted = []
        for i, d in enumerate(out.questions, n + 1):
            try:
                raw = {"id": f"sq{i}", "type": d.type, "prompt": d.prompt, "options": d.options, "correct": d.correct,
                       "answer": d.answer, "explanation": d.explanation, "rubric": d.rubric,
                       "model_answer": d.model_answer, "points": 1}
                drafted.append({**_norm_question(raw, i), "module_id": d.module_id, "suggested": True})
            except Invalid:
                continue  # a draft the rules refuse is dropped, not repaired
        if not drafted:
            raise Invalid("The agent could not draft valid questions from this material")
        c.suggested_questions = c.suggested_questions + drafted
        s.add(c)
        s.commit()
        s.refresh(c)
    ledger.record(c.extensyv_id, "course_questions_suggested", "system", {
        "course_id": c.id, "requested_by": actor_id, "count": len(drafted)})
    followups.changed("course", c.id, c.extensyv_id, c.flow_step_id, event="edited")
    return c
# ----------------------------------------------------------------------------------------------- progress
def _certificate(c: Course, e: CourseEnrollment, percent: float, attempt_id: str | None) -> dict:
    at = utcnow()
    data = {"course": c.id, "content_hash": c.content_hash, "learner": e.user_id, "percent": percent,
            "attempt": attempt_id, "issued_at": iso(at)}
    h = followups.digest(data)
    return {"hash": h, "mac": crypto.keyring().mac(f"course-certificate|{h}"), "issued_at": iso(at), "percent": percent,
            "attempt": attempt_id}
def certificate_valid(c: Course, e: CourseEnrollment) -> bool:
    cert = e.certificate or {}
    if not cert or e.status != "passed":
        return False
    data = {"course": c.id, "content_hash": c.content_hash, "learner": e.user_id, "percent": cert.get("percent"),
            "attempt": cert.get("attempt"), "issued_at": cert.get("issued_at")}
    h = followups.digest(data)
    return h == cert.get("hash") and crypto.keyring().check_mac(f"course-certificate|{h}", cert.get("mac", ""))
def _refresh(s: Session, c: Course, e: CourseEnrollment) -> None:
    """Recompute one learner's standing from their modules and graded attempts. Ledgers a pass or a failure once."""
    before = e.status
    attempts = list(s.exec(select(CourseAttempt).where(CourseAttempt.course_id == c.id,
                                                       CourseAttempt.user_id == e.user_id)
                           .order_by(CourseAttempt.number)).all())
    graded = [a for a in attempts if a.status == "graded"]
    best = max(graded, key=lambda a: (a.percent or 0, -a.number), default=None)
    e.best_percent, e.best_attempt_id = (best.percent, best.id) if best else (None, None)
    mods_done = {m["id"] for m in c.modules} <= set(e.modules_done)
    passed_attempt = next((a for a in graded if a.passed), None)
    if e.status == "expired":
        pass
    elif not has_quiz(c):
        e.status = "passed" if mods_done and c.modules else "in_progress" if e.modules_done else "assigned"
    elif passed_attempt:
        e.status = "passed"
    elif any(a.status == "needs_grading" for a in attempts):
        e.status = "awaiting_grade"
    elif c.max_attempts and e.attempts_used >= c.max_attempts:
        e.status = "failed"
    else:
        e.status = "in_progress" if (e.modules_done or attempts) else "assigned"
    e.updated_at = utcnow()
    if e.status in RESOLVED and not e.finished_at:
        e.finished_at = utcnow()
    if e.status == "passed" and not e.certificate:
        e.certificate = _certificate(c, e, (passed_attempt.percent if passed_attempt else 100.0), passed_attempt.id if passed_attempt else None)
    s.add(e)
    s.commit()
    if e.status != before and e.status in ("passed", "failed"):
        ledger.record(c.extensyv_id, "course_learner_passed" if e.status == "passed" else "course_learner_failed", "system", {
            "course_id": c.id, "user_id": e.user_id, "percent": e.best_percent, "attempts": e.attempts_used,
            "content_hash": c.content_hash, **({"certificate": e.certificate.get("hash")} if e.certificate else {})})
        if e.status == "passed":
            from . import webhooks
            webhooks.emit(c.org_id, "course_completed", "Course completed", "A learner completed a course.",
                          f"/extensyvs/{c.extensyv_id}/followups", {"extensyv_id": c.extensyv_id, "course_id": c.id})
    if e.status != before:
        followups.changed("course", c.id, c.extensyv_id, c.flow_step_id, event="progress")
# ----------------------------------------------------------------------------------------------- closing
def summary(s: Session, c: Course) -> dict[str, Any]:
    rows = list(s.exec(select(CourseEnrollment).where(CourseEnrollment.course_id == c.id)).all())
    counts = {k: 0 for k in ("assigned", "in_progress", "awaiting_grade", "passed", "failed", "expired")}
    for r in rows:
        counts[r.status] = counts.get(r.status, 0) + 1
    scored = [r.best_percent for r in rows if r.best_percent is not None]
    return {"learners": len(rows), **counts, "resolved": sum(counts[k] for k in RESOLVED),
            "average_percent": round(sum(scored) / len(scored), 1) if scored else None,
            "pass_rate": round(100 * counts["passed"] / len(rows), 1) if rows else None}
def is_resolved(s: Session, c: Course) -> bool:
    """Every learner has passed, failed or run out of time, and nothing waits for a grader."""
    rows = list(s.exec(select(CourseEnrollment.status).where(CourseEnrollment.course_id == c.id)).all())
    return bool(rows) and all(r in RESOLVED for r in rows)
def close(s: Session, course_id: str, actor_id: str, reason: str = "owner") -> Course:
    """End a course. Learners still working are marked expired (they did not finish); attempts waiting for a grader keep
    their place so the grade is not lost."""
    c = _get(s, course_id)
    if actor_id != "system":
        _require_owner(s, c, actor_id, "close_course")
    if c.status != "published":
        raise Conflict("This course is not open")
    waiting = pending_grading(s, c.id)
    claimed = s.execute(update(Course).where(Course.id == c.id, Course.status == "published")
                        .values(status="closed", closed_at=utcnow(), updated_at=utcnow())).rowcount
    s.commit()
    if not claimed:
        raise Conflict("This course is not open")
    waiting_users = {a.user_id for a in waiting}
    for e in s.exec(select(CourseEnrollment).where(CourseEnrollment.course_id == c.id)).all():
        if e.status in ("assigned", "in_progress") and e.user_id not in waiting_users:
            e.status, e.finished_at, e.updated_at = "expired", utcnow(), utcnow()
            s.add(e)
    s.commit()
    s.expire_all()
    c = _get(s, course_id)
    ledger.record(c.extensyv_id, "course_closed", actor_id, {"course_id": c.id, "reason": reason, **summary(s, c)})
    followups.changed("course", c.id, c.extensyv_id, c.flow_step_id, event="closed")
    return c
def cancel(s: Session, course_id: str, actor_id: str) -> Course:
    c = _get(s, course_id)
    if actor_id != "system":
        _require_owner(s, c, actor_id, "cancel_course")
    if c.status in ("closed", "cancelled"):
        raise Conflict("This course is already finished")
    c.status, c.closed_at, c.updated_at = "cancelled", utcnow(), utcnow()
    s.add(c)
    s.commit()
    ledger.record(c.extensyv_id, "course_cancelled", actor_id, {"course_id": c.id})
    followups.changed("course", c.id, c.extensyv_id, c.flow_step_id, event="cancelled")
    return c
def close_due(now: datetime | None = None) -> int:
    """Scheduler duty: a course past its deadline closes once nothing waits for a grader."""
    now = to_utc(now or utcnow())
    n = 0
    with session_scope() as s:
        due = list(s.exec(select(Course).where(Course.status == "published", Course.due_at.is_not(None),
                                               Course.due_at <= now)).all())
        for c in due:
            if not pending_grading(s, c.id):
                try:
                    close(s, c.id, "system", "deadline")
                    n += 1
                except Conflict:  # the owner closed it first
                    s.rollback()
    return n
# ----------------------------------------------------------------------------------------------- reading
def key_visible(c: Course, e: CourseEnrollment | None) -> bool:
    """May this learner see the answer key and the explanations?"""
    if c.reveal == "never" or e is None:
        return False
    if c.reveal == "after_close":
        return c.status == "closed"
    if c.reveal == "after_submit":
        return e.attempts_used > 0 and e.status != "awaiting_grade"
    return e.status in ("passed", "failed") or c.status == "closed"
def _question_out(q: dict, *, key: bool) -> dict:
    base = {k: v for k, v in q.items() if k not in KEY_FIELDS}
    return {**base, **({k: q[k] for k in KEY_FIELDS if k in q} if key else {})}
def attempt_out(a: CourseAttempt, c: Course, *, grader: bool, show_key: bool) -> dict[str, Any]:
    per_question = []
    for q in c.questions:
        qid = q["id"]
        got = a.manual.get(qid) or a.auto.get(qid)
        row: dict[str, Any] = {"question_id": qid, "answer": a.answers.get(qid), "max": q["points"],
                               "points": got["points"] if got else None}
        if qid in a.auto and (grader or show_key):
            row["correct"] = a.auto[qid]["correct"]
        if qid in a.manual:
            row["feedback"] = a.manual[qid].get("feedback", "")
        if grader and qid in a.suggestions:
            row["suggestion"] = a.suggestions[qid]
        per_question.append(row)
    return {"id": a.id, "course_id": a.course_id, "user_id": a.user_id, "number": a.number, "status": a.status,
            "points": a.points if a.status == "graded" else None, "max_points": a.max_points, "percent": a.percent,
            "passed": a.passed, "graded_by": a.graded_by, "graded_at": iso(a.graded_at),
            "submitted_at": iso(a.submitted_at), "questions": per_question}
def enrollment_out(e: CourseEnrollment, names: dict[str, str]) -> dict[str, Any]:
    return {"id": e.id, "user_id": e.user_id, "name": names.get(e.user_id, e.user_id), "status": e.status,
            "modules_done": e.modules_done, "attempts_used": e.attempts_used, "best_percent": e.best_percent,
            "started_at": iso(e.started_at), "finished_at": iso(e.finished_at),
            "certificate": e.certificate.get("hash") if e.certificate else None}
def _roster(s: Session, c: Course) -> list[CourseEnrollment]:
    """The learners of a course in a stable order: the order the owner listed them, then anyone else.

    A query without ORDER BY has no order the caller can rely on, and the roster is shown to people.
    """
    rows = list(s.exec(select(CourseEnrollment).where(CourseEnrollment.course_id == c.id)).all())
    order = {uid: i for i, uid in enumerate(c.learners or [])}
    return sorted(rows, key=lambda r: (order.get(r.user_id, len(order)), r.user_id))


def out(s: Session, c: Course, viewer_id: str) -> dict[str, Any]:
    """A course as `viewer_id` sees it. The owner and graders see the key. A learner sees their own progress and attempts
    and the key only when `reveal` allows it. Everyone else (a participant not asked to learn) sees the outline."""
    grader = can_grade(s, c, viewer_id)
    mine = s.exec(select(CourseEnrollment).where(CourseEnrollment.course_id == c.id,
                                                 CourseEnrollment.user_id == viewer_id)).first()
    key = grader or key_visible(c, mine)
    ids = set(c.learners) | set(c.graders) | {c.created_by}
    nm = followups.names(s, ids)
    data: dict[str, Any] = {
        "id": c.id, "extensyv_id": c.extensyv_id, "flow_step_id": c.flow_step_id, "title": c.title, "summary": c.summary,
        "status": c.status, "pass_percent": c.pass_percent, "max_attempts": c.max_attempts,
        "require_modules": c.require_modules, "reveal": c.reveal, "due_at": iso(c.due_at),
        "published_at": iso(c.published_at), "closed_at": iso(c.closed_at), "content_hash": c.content_hash,
        "created_by": c.created_by, "created_by_name": nm.get(c.created_by), "learners": c.learners,
        "graders": c.graders, "has_quiz": has_quiz(c), "max_points": max_points(c), "is_grader": grader,
        "is_owner": viewer_id == _owner_of(s, c), "is_learner": viewer_id in c.learners,
        "modules": [{**m, "body": m["body"]} for m in c.modules] if (grader or mine or c.status != "draft") else [],
        "questions": [_question_out(q, key=key) for q in c.questions] if (grader or mine) else [],
        "question_count": len(c.questions), "mine": None, "attempts": [], "roster": None, "suggested_questions": None,
        "stats": summary(s, c) if c.status != "draft" else None,
    }
    if mine is not None:
        mine_attempts = list(s.exec(select(CourseAttempt).where(CourseAttempt.course_id == c.id,
                                                                CourseAttempt.user_id == viewer_id)
                                    .order_by(CourseAttempt.number)).all())
        data["mine"] = {**enrollment_out(mine, nm), "can_attempt": _can_attempt(c, mine)}
        data["attempts"] = [attempt_out(a, c, grader=False, show_key=key) for a in mine_attempts]
    if grader:
        roster = _roster(s, c)
        nm.update(followups.names(s, [r.user_id for r in roster]))
        data["roster"] = [enrollment_out(r, nm) for r in roster]
        data["pending_grading"] = [attempt_out(a, c, grader=True, show_key=True) | {"name": nm.get(a.user_id, a.user_id)}
                                   for a in pending_grading(s, c.id) if a.user_id != viewer_id]
        data["suggested_questions"] = c.suggested_questions
        data["draft_questions"] = c.questions if c.status == "draft" else None
    return data
def _can_attempt(c: Course, e: CourseEnrollment) -> bool:
    if c.status != "published" or not has_quiz(c) or e.status in ("passed", "failed", "expired", "awaiting_grade"):
        return False
    if c.due_at is not None and to_utc(c.due_at) <= utcnow():
        return False
    if c.max_attempts and e.attempts_used >= c.max_attempts:
        return False
    return not c.require_modules or {m["id"] for m in c.modules} <= set(e.modules_done)
def list_for(s: Session, extensyv_id: str) -> list[Course]:
    return list(s.exec(select(Course).where(Course.extensyv_id == extensyv_id).order_by(Course.created_at)).all())
def waiting_for(s: Session, org_id: str, user_id: str) -> list[tuple[Course, CourseEnrollment]]:
    """Courses I must still finish, and (as a grader) none: grading shows up through `grading_waiting`."""
    rows = s.exec(select(Course, CourseEnrollment).where(
        CourseEnrollment.course_id == Course.id, Course.org_id == org_id, Course.status == "published",
        CourseEnrollment.user_id == user_id, CourseEnrollment.status.in_(["assigned", "in_progress"]))).all()
    return list(rows)
def grading_waiting(s: Session, org_id: str, user_id: str) -> list[tuple[Course, int]]:
    out = []
    for c in s.exec(select(Course).where(Course.org_id == org_id, Course.status.in_(["published", "closed"]))).all():
        if can_grade(s, c, user_id):
            n = sum(1 for a in pending_grading(s, c.id) if a.user_id != user_id)
            if n:
                out.append((c, n))
    return out
def certificate_out(s: Session, c: Course, user_id: str) -> dict[str, Any]:
    e = _enrollment(s, c, user_id)
    if e.status != "passed" or not e.certificate:
        raise NotFound("No certificate: this course is not passed yet")
    nm = followups.names(s, [user_id, c.created_by])
    return {"course_id": c.id, "title": c.title, "learner": nm.get(user_id, user_id), "issued_by": nm.get(c.created_by),
            "percent": e.certificate.get("percent"), "issued_at": e.certificate.get("issued_at"),
            "content_hash": c.content_hash, "hash": e.certificate["hash"], "valid": certificate_valid(c, e),
            "extensyv_id": c.extensyv_id}
