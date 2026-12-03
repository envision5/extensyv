"""HTTP API of the built-in follow-up actions: polls, courses with grading, and signature requests.
Everything hangs under an Extensyv (`/api/extensyvs/{id}/...`), so a guest with a grant for that Extensyv can vote, learn or sign.
Only the owner creates follow-ups. Everyone acts for themselves: the voter, learner or signer is always the signed-in person."""
from __future__ import annotations
from typing import Any
from fastapi import APIRouter, Depends
from sqlmodel import Session
from ..db import get_session
from ..models import Course, Extensyv, Poll, SignatureRequest
from ..orchestrator.authority import AuthorityError
from ..runtime import Runtime
from ..schemas.followups import (
    AttemptIn, CourseIn, CoursePatch, DeclineIn, GradeIn, ModuleDoneIn, PollIn, QuestionIdsIn, SignatureIn, SignIn,
    SuggestQuestionsIn, VoteIn,
)
from ..services import courses, polls, signatures
from ..services.errors import NotFound
from ..util import iso
from .deps import Auth, auth_context, require_participant, require_reader, runtime
router = APIRouter(prefix="/api", tags=["followups"])
def _writer(auth: Auth) -> None:
    if auth.role == "auditor":
        raise AuthorityError(auth.user.id, "write", "auditors have read-only access")
def _own(entity: Any, extensyv_id: str, auth: Auth, what: str) -> Any:  # noqa: ANN401
    if entity is None or entity.extensyv_id != extensyv_id or entity.org_id != auth.org.id:
        raise NotFound(f"{what} not found")
    return entity
def _poll(s: Session, extensyv_id: str, pid: str, auth: Auth) -> Poll:
    return _own(s.get(Poll, pid), extensyv_id, auth, "Poll")
def _course(s: Session, extensyv_id: str, cid: str, auth: Auth) -> Course:
    return _own(s.get(Course, cid), extensyv_id, auth, "Course")
def _request(s: Session, extensyv_id: str, rid: str, auth: Auth) -> SignatureRequest:
    return _own(s.get(SignatureRequest, rid), extensyv_id, auth, "Signature request")
def _poll_out(s: Session, p: Poll, auth: Auth) -> dict[str, Any]:
    owner = s.get(Extensyv, p.extensyv_id).owner_id
    return polls.out(s, p, auth.user.id, can_see_pending=auth.user.id == owner)
# ----------------------------------------------------------------------------------------------- everything of an Extensyv
@router.get("/extensyvs/{extensyv_id}/followups")
def extensyv_followups(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """The polls, courses and signature requests of an Extensyv, as this person may see them."""
    m = require_reader(s, extensyv_id, auth)
    me = auth.user.id
    return {"extensyv_id": m.id, "can_create": me == m.owner_id and m.status in ("running", "closed") and not m.shadow,
            "polls": [_poll_out(s, p, auth) for p in polls.list_for(s, m.id)],
            "courses": [courses.out(s, c, me) for c in courses.list_for(s, m.id)
                        if c.status != "draft" or courses.can_grade(s, c, me)],
            "signatures": [signatures.out(s, r, me) for r in signatures.list_for(s, m.id)]}
@router.get("/me/followups")
def my_followups(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """What is waiting on me across the organization: ballots, courses to finish, documents to sign, answers to grade."""
    org, me = auth.org.id, auth.user.id
    titles: dict[str, str] = {}
    def title(extensyv_id: str) -> str:
        if extensyv_id not in titles:
            titles[extensyv_id] = s.get(Extensyv, extensyv_id).title
        return titles[extensyv_id]
    poll_rows = [{"id": p.id, "extensyv_id": p.extensyv_id, "extensyv_title": title(p.extensyv_id), "title": p.title,
                  "closes_at": iso(p.closes_at)} for p in polls.waiting_for(s, org, me)]
    sign_rows = [{"id": r.id, "extensyv_id": r.extensyv_id, "extensyv_title": title(r.extensyv_id), "title": r.title,
                  "due_at": iso(r.due_at)} for r in signatures.waiting_for(s, org, me)]
    course_rows = [{"id": c.id, "extensyv_id": c.extensyv_id, "extensyv_title": title(c.extensyv_id), "title": c.title,
                    "due_at": iso(c.due_at), "status": e.status} for c, e in courses.waiting_for(s, org, me)]
    grading = [{"id": c.id, "extensyv_id": c.extensyv_id, "extensyv_title": title(c.extensyv_id), "title": c.title, "count": n}
               for c, n in courses.grading_waiting(s, org, me)]
    return {"polls": poll_rows, "signatures": sign_rows, "courses": course_rows, "grading": grading,
            "count": len(poll_rows) + len(sign_rows) + len(course_rows) + sum(g["count"] for g in grading)}
# ----------------------------------------------------------------------------------------------- polls
@router.post("/extensyvs/{extensyv_id}/polls", status_code=201)
def create_poll(extensyv_id: str, body: PollIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    p = polls.create(s, extensyv_id=extensyv_id, actor_id=auth.user.id, **body.model_dump())
    return _poll_out(s, p, auth)
@router.get("/extensyvs/{extensyv_id}/polls/{poll_id}")
def get_poll(extensyv_id: str, poll_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_reader(s, extensyv_id, auth)
    return _poll_out(s, _poll(s, extensyv_id, poll_id, auth), auth)
@router.post("/extensyvs/{extensyv_id}/polls/{poll_id}/vote")
def vote(extensyv_id: str, poll_id: str, body: VoteIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """Cast my own ballot. An empty list abstains."""
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    p = _poll(s, extensyv_id, poll_id, auth)
    polls.cast(s, p.id, auth.user.id, body.options)
    s.expire_all()
    return _poll_out(s, s.get(Poll, p.id), auth)
@router.post("/extensyvs/{extensyv_id}/polls/{poll_id}/close")
def close_poll(extensyv_id: str, poll_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    p = polls.close_by_owner(s, _poll(s, extensyv_id, poll_id, auth).id, auth.user.id)
    return _poll_out(s, p, auth)
@router.post("/extensyvs/{extensyv_id}/polls/{poll_id}/cancel")
def cancel_poll(extensyv_id: str, poll_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    polls.cancel(_poll(s, extensyv_id, poll_id, auth).id, auth.user.id)
    s.expire_all()
    return _poll_out(s, s.get(Poll, poll_id), auth)
# ----------------------------------------------------------------------------------------------- courses
def _course_out(s: Session, c: Course, auth: Auth) -> dict[str, Any]:
    s.expire_all()
    return courses.out(s, s.get(Course, c.id), auth.user.id)
@router.post("/extensyvs/{extensyv_id}/courses", status_code=201)
def create_course(extensyv_id: str, body: CourseIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    data = body.model_dump()
    publish = data.pop("publish")
    c = courses.create(s, extensyv_id=extensyv_id, actor_id=auth.user.id, **data)
    if publish:
        courses.publish(s, c.id, auth.user.id)
    return _course_out(s, c, auth)
@router.get("/extensyvs/{extensyv_id}/courses/{course_id}")
def get_course(extensyv_id: str, course_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_reader(s, extensyv_id, auth)
    c = _course(s, extensyv_id, course_id, auth)
    if c.status == "draft" and not courses.can_grade(s, c, auth.user.id):
        raise NotFound("Course not found")
    return courses.out(s, c, auth.user.id)
@router.patch("/extensyvs/{extensyv_id}/courses/{course_id}")
def edit_course(extensyv_id: str, course_id: str, body: CoursePatch, auth: Auth = Depends(auth_context),
                s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    c = _course(s, extensyv_id, course_id, auth)
    courses.update_draft(s, c.id, auth.user.id, **body.model_dump(exclude_unset=True))
    return _course_out(s, c, auth)
@router.post("/extensyvs/{extensyv_id}/courses/{course_id}/publish")
def publish_course(extensyv_id: str, course_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    c = _course(s, extensyv_id, course_id, auth)
    courses.publish(s, c.id, auth.user.id)
    return _course_out(s, c, auth)
@router.post("/extensyvs/{extensyv_id}/courses/{course_id}/close")
def close_course(extensyv_id: str, course_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    c = _course(s, extensyv_id, course_id, auth)
    courses.close(s, c.id, auth.user.id)
    return _course_out(s, c, auth)
@router.post("/extensyvs/{extensyv_id}/courses/{course_id}/cancel")
def cancel_course(extensyv_id: str, course_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    c = _course(s, extensyv_id, course_id, auth)
    courses.cancel(s, c.id, auth.user.id)
    return _course_out(s, c, auth)
@router.post("/extensyvs/{extensyv_id}/courses/{course_id}/suggest-questions")
async def suggest_questions(extensyv_id: str, course_id: str, body: SuggestQuestionsIn, auth: Auth = Depends(auth_context),
                            rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    """An agent drafts quiz questions from the lessons. They wait for the owner to accept each one."""
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    c = _course(s, extensyv_id, course_id, auth)
    await courses.suggest_questions(rt, c.id, auth.user.id, body.count)
    return _course_out(s, c, auth)
@router.post("/extensyvs/{extensyv_id}/courses/{course_id}/questions/accept")
def accept_questions(extensyv_id: str, course_id: str, body: QuestionIdsIn, auth: Auth = Depends(auth_context),
                     s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    c = _course(s, extensyv_id, course_id, auth)
    courses.accept_suggested(s, c.id, auth.user.id, body.ids)
    return _course_out(s, c, auth)
@router.post("/extensyvs/{extensyv_id}/courses/{course_id}/questions/discard")
def discard_questions(extensyv_id: str, course_id: str, body: QuestionIdsIn, auth: Auth = Depends(auth_context),
                      s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    c = _course(s, extensyv_id, course_id, auth)
    courses.discard_suggested(s, c.id, auth.user.id, body.ids or None)
    return _course_out(s, c, auth)
@router.post("/extensyvs/{extensyv_id}/courses/{course_id}/modules/{module_id}/done")
def module_done(extensyv_id: str, course_id: str, module_id: str, body: ModuleDoneIn | None = None,
                auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """Mark a module read (or unmark it). Only the learner themselves can."""
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    c = _course(s, extensyv_id, course_id, auth)
    courses.mark_module(s, c.id, auth.user.id, module_id, body.done if body else True)
    return _course_out(s, c, auth)
@router.post("/extensyvs/{extensyv_id}/courses/{course_id}/attempts", status_code=201)
def submit_attempt(extensyv_id: str, course_id: str, body: AttemptIn, auth: Auth = Depends(auth_context),
                   s: Session = Depends(get_session)):
    """Submit my own quiz."""
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    c = _course(s, extensyv_id, course_id, auth)
    courses.submit(s, c.id, auth.user.id, body.answers)
    return _course_out(s, c, auth)
@router.post("/extensyvs/{extensyv_id}/courses/{course_id}/attempts/{attempt_id}/suggest")
async def suggest_grades(extensyv_id: str, course_id: str, attempt_id: str, auth: Auth = Depends(auth_context),
                         rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    """A grader asks for suggested points on the free-text answers. Suggestions count for nothing until the grader grades."""
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    c = _course(s, extensyv_id, course_id, auth)
    await courses.suggest_grades(rt, attempt_id, auth.user.id)
    return _course_out(s, c, auth)
@router.post("/extensyvs/{extensyv_id}/courses/{course_id}/attempts/{attempt_id}/grade")
def grade_attempt(extensyv_id: str, course_id: str, attempt_id: str, body: GradeIn, auth: Auth = Depends(auth_context),
                  s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    c = _course(s, extensyv_id, course_id, auth)
    courses.grade(s, attempt_id, auth.user.id, [g.model_dump() for g in body.grades])
    return _course_out(s, c, auth)
@router.get("/extensyvs/{extensyv_id}/courses/{course_id}/certificate")
def certificate(extensyv_id: str, course_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """My certificate, once I have passed."""
    require_participant(s, extensyv_id, auth)
    return courses.certificate_out(s, _course(s, extensyv_id, course_id, auth), auth.user.id)
# ----------------------------------------------------------------------------------------------- signatures
@router.post("/extensyvs/{extensyv_id}/signatures", status_code=201)
def request_signatures(extensyv_id: str, body: SignatureIn, auth: Auth = Depends(auth_context),
                       s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    r = signatures.create(s, extensyv_id=extensyv_id, actor_id=auth.user.id, **body.model_dump())
    return signatures.out(s, r, auth.user.id)
@router.get("/extensyvs/{extensyv_id}/signatures/{request_id}")
def get_signature_request(extensyv_id: str, request_id: str, auth: Auth = Depends(auth_context),
                          s: Session = Depends(get_session)):
    require_reader(s, extensyv_id, auth)
    return signatures.out(s, _request(s, extensyv_id, request_id, auth), auth.user.id)
@router.post("/extensyvs/{extensyv_id}/signatures/{request_id}/sign")
def sign(extensyv_id: str, request_id: str, body: SignIn, auth: Auth = Depends(auth_context),
         s: Session = Depends(get_session)):
    """Sign as myself: type my name, say I mean it, and name the hash of the text I read."""
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    r = _request(s, extensyv_id, request_id, auth)
    signatures.sign(s, r.id, auth.user.id, typed_name=body.typed_name, body_hash=body.body_hash, intent=body.intent)
    s.expire_all()
    return signatures.out(s, s.get(SignatureRequest, r.id), auth.user.id)
@router.post("/extensyvs/{extensyv_id}/signatures/{request_id}/decline")
def decline(extensyv_id: str, request_id: str, body: DeclineIn, auth: Auth = Depends(auth_context),
            s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    r = _request(s, extensyv_id, request_id, auth)
    signatures.decline(s, r.id, auth.user.id, body.reason)
    s.expire_all()
    return signatures.out(s, s.get(SignatureRequest, r.id), auth.user.id)
@router.post("/extensyvs/{extensyv_id}/signatures/{request_id}/cancel")
def cancel_request(extensyv_id: str, request_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    _writer(auth)
    r = _request(s, extensyv_id, request_id, auth)
    signatures.cancel(s, r.id, auth.user.id)
    s.expire_all()
    return signatures.out(s, s.get(SignatureRequest, r.id), auth.user.id)
@router.get("/extensyvs/{extensyv_id}/signatures/{request_id}/verify")
def verify_request(extensyv_id: str, request_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """Recompute the document hash and every seal, and compare them with the ledger."""
    require_reader(s, extensyv_id, auth)
    return signatures.verify(s, _request(s, extensyv_id, request_id, auth).id)
