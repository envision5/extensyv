"""Courses: lessons, the quiz, grading by people, certificates, and the answer key staying where it belongs."""
from __future__ import annotations
import json
from datetime import timedelta
import pytest
from sqlmodel import select
from app.agents.format_context import FormatContext  # noqa: F401
from app.db import session_scope
from app.models import Course, CourseAttempt, CourseEnrollment
from app.services import courses
from app.services.errors import Invalid
from app.services.formats import engine as format_engine
from app.util import utcnow
from tests.conftest import h
from tests.helpers_followups import get, in_hours, ledger_events, post, room, set_status  # noqa: F401
KEY = "A password manager"
COURSE = {
    "title": "Vendor security basics", "summary": "How we handle credentials.", "pass_percent": 60, "max_attempts": 2,
    "learners": ["bob", "carol"],
    "modules": [
        {"title": "Passwords", "body": "Use a password manager. Never reuse passwords across vendors. Rotate keys every "
                                       "ninety days.", "minutes": 5},
        {"title": "Phishing", "body": "Phishing is a deceptive email that tricks people into giving up credentials. "
                                      "Report suspicious messages to security.", "minutes": 5},
    ],
    "questions": [
        {"id": "q1", "type": "single", "prompt": "What should you use to store passwords?",
         "options": ["A notebook", KEY, "Your browser history"], "correct": [KEY]},
        {"id": "q2", "type": "multi", "prompt": "Which are good habits?", "points": 2, "partial": True,
         "options": [{"label": "Rotate keys", "correct": True}, {"label": "Reuse passwords"},
                     {"label": "Use a manager", "correct": True}]},
        {"id": "q3", "type": "true_false", "prompt": "Reusing passwords across vendors is fine.", "answer": False},
        {"id": "q4", "type": "short", "prompt": "Explain phishing.", "points": 3,
         "rubric": "Mentions a deceptive email and stolen credentials",
         "model_answer": "Phishing is a deceptive email that tricks people into giving up credentials"},
    ],
}
GOOD = {"q1": ["b"], "q2": ["a", "c"], "q3": ["false"],
        "q4": "Phishing is a deceptive email that tricks people into giving up credentials."}
def base(mid):
    return f"/api/extensyvs/{mid}/courses"
def make(client, mid, **over):
    return post(client, "alice", base(mid), {**COURSE, **over}, 201).json()
def learn(client, mid, cid, user, answers=None):
    for m in ("m1", "m2"):
        post(client, user, f"{base(mid)}/{cid}/modules/{m}/done", None, 200)
    if answers is not None:
        return post(client, user, f"{base(mid)}/{cid}/attempts", {"answers": answers}, 201).json()
# ----------------------------------------------------------------------------------------------- content and grading rules
def test_questions_are_validated_and_normalised():
    q = courses.norm_questions(COURSE["questions"])
    assert [x["id"] for x in q] == ["q1", "q2", "q3", "q4"]
    assert q[0]["correct"] == ["b"] and q[1]["correct"] == ["a", "c"] and q[2]["correct"] == ["false"]
    assert q[3]["partial"] is True and q[3]["rubric"]
    for bad in ({"type": "single", "prompt": "x", "options": ["a", "b"]},  # no correct option
                {"type": "single", "prompt": "x", "options": ["a", "b"], "correct": ["a", "b"]},
                {"type": "single", "prompt": "x", "options": ["a"], "correct": ["a"]},
                {"type": "single", "prompt": "x", "options": ["a", "A"], "correct": ["a"]},
                {"type": "true_false", "prompt": "x"},
                {"type": "essay", "prompt": "x"},
                {"type": "short", "prompt": "x", "points": 0},
                {"type": "short", "prompt": ""}):
        with pytest.raises(Invalid):
            courses.norm_questions([bad])
    with pytest.raises(Invalid):
        courses.norm_questions([COURSE["questions"][0], COURSE["questions"][0]])  # the same id twice
def test_choice_questions_are_graded_by_code_with_optional_partial_credit():
    c = Course(org_id="o", extensyv_id="m", title="t", created_by="x", questions=courses.norm_questions(COURSE["questions"]))
    full = courses.grade_choices(c, {"q1": ["b"], "q2": ["a", "c"], "q3": ["false"]})
    assert [full[k]["points"] for k in ("q1", "q2", "q3")] == [1, 2, 1] and all(v["correct"] for v in full.values())
    part = courses.grade_choices(c, {"q1": ["a"], "q2": ["a", "b"], "q3": []})
    assert part["q1"]["points"] == 0 and part["q2"]["points"] == 0 and part["q3"]["points"] == 0  # (1 right - 1 wrong) / 2
    half = courses.grade_choices(c, {"q2": ["a"]})
    assert half["q2"]["points"] == 1.0 and half["q2"]["correct"] is False
    assert "q4" not in full  # free text is never graded by code
def test_a_course_is_validated_when_it_is_made(client, room):
    for bad in ({"pass_percent": 0}, {"pass_percent": 101}, {"max_attempts": -1}, {"reveal": "sometimes"},
                {"learners": ["dana"]}, {"modules": [{"title": "", "body": "x"}]},
                {"modules": [{"id": "m1", "title": "a", "body": "x"}, {"id": "m1", "title": "b", "body": "y"}]},
                {"due_at": "2001-01-01T00:00:00Z"}):
        assert post(client, "alice", base(room), {**COURSE, **bad}).status_code == 422, bad
    assert post(client, "bob", base(room), COURSE).status_code == 403  # only the owner makes a course
    assert post(client, "alice", base(room), {"title": "Empty", "learners": ["bob"], "publish": True}).status_code == 422
# ----------------------------------------------------------------------------------------------- the whole course
def test_a_course_runs_from_draft_to_certificate_with_people_grading_the_free_text(client, room):
    c = make(client, room)
    assert c["status"] == "draft" and len(c["questions"]) == 4
    assert get(client, "bob", f"{base(room)}/{c['id']}", None).status_code == 404  # a draft is the owner's until published
    pub = post(client, "alice", f"{base(room)}/{c['id']}/publish", None, 200).json()
    assert pub["status"] == "published" and len(pub["content_hash"]) == 64
    assert post(client, "alice", f"{base(room)}/{c['id']}/publish").status_code == 409
    edit = client.patch(f"{base(room)}/{c['id']}", json={"title": "New"}, headers=h("alice"))
    assert edit.status_code == 409  # content is frozen once it is published
    mine = get(client, "bob", f"{base(room)}/{c['id']}").json()
    assert mine["mine"]["status"] == "assigned" and mine["is_learner"] and not mine["is_grader"]
    assert all("correct" not in q and "model_answer" not in q and "rubric" not in q for q in mine["questions"])
    early = post(client, "bob", f"{base(room)}/{c['id']}/attempts", {"answers": GOOD})
    assert early.status_code == 409  # the quiz opens after the modules
    first = learn(client, room, c["id"], "bob", GOOD)
    assert first["mine"]["status"] == "awaiting_grade" and first["attempts"][0]["status"] == "needs_grading"
    assert first["attempts"][0]["percent"] is None  # no percent until a person has graded the free text
    assert post(client, "bob", f"{base(room)}/{c['id']}/attempts", {"answers": GOOD}).status_code == 409
    teacher = get(client, "alice", f"{base(room)}/{c['id']}").json()
    waiting = teacher["pending_grading"]
    assert len(waiting) == 1 and waiting[0]["name"] == "Bob Rivera" and teacher["questions"][0]["correct"] == ["b"]
    aid = waiting[0]["id"]
    assert post(client, "bob", f"{base(room)}/{c['id']}/attempts/{aid}/grade",
                {"grades": [{"question_id": "q4", "points": 3}]}).status_code == 403  # a learner does not grade
    suggested = post(client, "alice", f"{base(room)}/{c['id']}/attempts/{aid}/suggest", None, 200).json()
    sug = suggested["pending_grading"][0]["questions"]
    assert next(q for q in sug if q["question_id"] == "q4")["suggestion"]["points"] == 3
    with session_scope() as s:  # a suggestion is stored apart and counts for nothing
        a = s.get(CourseAttempt, aid)
        assert a.status == "needs_grading" and a.manual == {} and a.percent is None
    short = post(client, "alice", f"{base(room)}/{c['id']}/attempts/{aid}/grade", {"grades": []})
    assert short.status_code == 422
    over = post(client, "alice", f"{base(room)}/{c['id']}/attempts/{aid}/grade",
                {"grades": [{"question_id": "q4", "points": 9}]})
    assert over.status_code == 422
    graded = post(client, "alice", f"{base(room)}/{c['id']}/attempts/{aid}/grade",
                  {"grades": [{"question_id": "q4", "points": 2.5, "feedback": "Good, add where to report it."}]}, 200).json()
    assert graded["roster"][0]["status"] == "passed" and graded["roster"][0]["best_percent"] == 92.9  # 6.5 of 7
    done = get(client, "bob", f"{base(room)}/{c['id']}").json()
    assert done["mine"]["status"] == "passed" and done["attempts"][0]["passed"] is True
    assert done["attempts"][0]["questions"][3]["feedback"] == "Good, add where to report it."
    assert all("correct" in q for q in done["questions"])  # reveal is after_pass: the key opens now
    cert = get(client, "bob", f"{base(room)}/{c['id']}/certificate").json()
    assert cert["valid"] is True and cert["learner"] == "Bob Rivera" and cert["percent"] == 92.9
    assert get(client, "carol", f"{base(room)}/{c['id']}/certificate", None).status_code == 404
    events = [e.event_type for e in ledger_events(room)]
    for want in ("course_created", "course_published", "course_attempt_submitted", "course_attempt_graded",
                 "course_learner_passed"):
        assert want in events
    payloads = json.dumps([e.payload for e in ledger_events(room) if e.event_type.startswith("course_")])
    assert KEY not in payloads and "Phishing is a deceptive" not in payloads and "Good, add where" not in payloads
    assert client.get(f"/api/extensyvs/{room}/ledger/verify", headers=h("alice")).json()["ok"] is True
def test_a_learner_who_runs_out_of_attempts_fails_and_the_course_can_close(client, room):
    c = make(client, room, questions=[COURSE["questions"][0]], max_attempts=2)
    post(client, "alice", f"{base(room)}/{c['id']}/publish", None, 200)
    learn(client, room, c["id"], "bob", {"q1": ["a"]})
    second = post(client, "bob", f"{base(room)}/{c['id']}/attempts", {"answers": {"q1": ["c"]}}, 201).json()
    assert second["mine"]["status"] == "failed" and second["mine"]["attempts_used"] == 2
    assert post(client, "bob", f"{base(room)}/{c['id']}/attempts", {"answers": {"q1": ["b"]}}).status_code == 409
    learn(client, room, c["id"], "carol", {"q1": ["b"]})  # all choice questions: graded at once
    view = get(client, "alice", f"{base(room)}/{c['id']}").json()
    assert view["stats"]["passed"] == 1 and view["stats"]["failed"] == 1 and view["stats"]["resolved"] == 2
    assert view["stats"]["pass_rate"] == 50.0
    closed = post(client, "alice", f"{base(room)}/{c['id']}/close", None, 200).json()
    assert closed["status"] == "closed"
    assert post(client, "alice", f"{base(room)}/{c['id']}/close").status_code == 409
    assert post(client, "bob", f"{base(room)}/{c['id']}/attempts", {"answers": {}}).status_code == 409
def test_nobody_grades_their_own_attempt(client, room):
    c = make(client, room, graders=["carol"])
    post(client, "alice", f"{base(room)}/{c['id']}/publish", None, 200)
    learn(client, room, c["id"], "carol", GOOD)
    aid = get(client, "alice", f"{base(room)}/{c['id']}").json()["pending_grading"][0]["id"]
    own = post(client, "carol", f"{base(room)}/{c['id']}/attempts/{aid}/grade", {"grades": [{"question_id": "q4", "points": 3}]})
    assert own.status_code == 403
    assert post(client, "carol", f"{base(room)}/{c['id']}/attempts/{aid}/suggest").status_code == 403
    assert get(client, "carol", f"{base(room)}/{c['id']}").json()["pending_grading"] == []  # her own is not hers to grade
    learn(client, room, c["id"], "bob", GOOD)  # a named grader may grade someone else's
    bob = next(a for a in get(client, "carol", f"{base(room)}/{c['id']}").json()["pending_grading"])
    ok = post(client, "carol", f"{base(room)}/{c['id']}/attempts/{bob['id']}/grade",
              {"grades": [{"question_id": "q4", "points": 3}]}, 200).json()
    assert {r["name"]: r["status"] for r in ok["roster"]}["Bob Rivera"] == "passed"
    assert ledger_events(room, "course_attempt_graded")[0].actor_id == "carol"
def test_the_answer_key_opens_only_when_the_course_says_so(client, room):
    keyed = lambda v: any("correct" in q for q in v["questions"])  # noqa: E731
    c = make(client, room, reveal="never", questions=[COURSE["questions"][0]])
    post(client, "alice", f"{base(room)}/{c['id']}/publish", None, 200)
    after = learn(client, room, c["id"], "bob", {"q1": ["b"]})
    assert after["mine"]["status"] == "passed" and not keyed(after)
    assert keyed(get(client, "alice", f"{base(room)}/{c['id']}").json())
    d = make(client, room, reveal="after_submit", questions=[COURSE["questions"][0]], title="Second")
    post(client, "alice", f"{base(room)}/{d['id']}/publish", None, 200)
    before = get(client, "carol", f"{base(room)}/{d['id']}").json()
    assert not keyed(before)
    assert keyed(learn(client, room, d["id"], "carol", {"q1": ["a"]}))
def test_agents_draft_questions_and_the_owner_decides_which_count(client, room):
    c = make(client, room, questions=[])
    out = post(client, "alice", f"{base(room)}/{c['id']}/suggest-questions", {"count": 3}, 200).json()
    drafted = out["suggested_questions"]
    assert 1 <= len(drafted) <= 3 and out["questions"] == []  # suggestions are not questions yet
    assert all(q["suggested"] and q["module_id"] in ("m1", "m2") for q in drafted)
    assert post(client, "bob", f"{base(room)}/{c['id']}/suggest-questions", {"count": 3}).status_code == 403
    taken = post(client, "alice", f"{base(room)}/{c['id']}/questions/accept", {"ids": [drafted[0]["id"]]}, 200).json()
    assert len(taken["questions"]) == 1 and len(taken["suggested_questions"]) == len(drafted) - 1
    assert taken["questions"][0]["correct"]  # a drafted question has a key like any other
    gone = post(client, "alice", f"{base(room)}/{c['id']}/questions/discard", {"ids": []}, 200).json()
    assert gone["suggested_questions"] == []
    events = [e.event_type for e in ledger_events(room)]
    assert "course_questions_suggested" in events and "course_questions_accepted" in events
    assert post(client, "alice", f"{base(room)}/{c['id']}/questions/accept", {"ids": ["sq99"]}).status_code == 422
def test_grading_suggestions_never_change_a_grade_on_their_own(client, room):
    c = make(client, room)
    post(client, "alice", f"{base(room)}/{c['id']}/publish", None, 200)
    learn(client, room, c["id"], "bob", GOOD)
    aid = get(client, "alice", f"{base(room)}/{c['id']}").json()["pending_grading"][0]["id"]
    post(client, "alice", f"{base(room)}/{c['id']}/attempts/{aid}/suggest", None, 200)
    with session_scope() as s:
        a = s.get(CourseAttempt, aid)
        e = s.exec(select(CourseEnrollment).where(CourseEnrollment.user_id == "bob")).one()
        assert a.suggestions["q4"]["points"] == 3 and a.manual == {} and a.points == 4  # only the choice points
        assert e.status == "awaiting_grade" and e.certificate == {}
    assert [x.event_type for x in ledger_events(room, "course_grade_suggested")] == ["course_grade_suggested"]
# ----------------------------------------------------------------------------------------------- reading only, and closing
def test_a_course_without_a_quiz_is_complete_when_every_module_is_read(client, room):
    c = make(client, room, questions=[])
    post(client, "alice", f"{base(room)}/{c['id']}/publish", None, 200)
    assert post(client, "bob", f"{base(room)}/{c['id']}/attempts", {"answers": {}}).status_code == 409
    post(client, "bob", f"{base(room)}/{c['id']}/modules/m1/done", None, 200)
    assert get(client, "bob", f"{base(room)}/{c['id']}").json()["mine"]["status"] == "in_progress"
    post(client, "bob", f"{base(room)}/{c['id']}/modules/m1/done", {"done": False}, 200)  # a module can be unmarked
    post(client, "bob", f"{base(room)}/{c['id']}/modules/m1/done", None, 200)
    done = post(client, "bob", f"{base(room)}/{c['id']}/modules/m2/done", None, 200).json()
    assert done["mine"]["status"] == "passed" and done["mine"]["certificate"]
    assert post(client, "bob", f"{base(room)}/{c['id']}/modules/m9/done").status_code == 404
    assert post(client, "alice", f"{base(room)}/{c['id']}/modules/m1/done").status_code == 403  # the owner was not asked
def test_closing_marks_unfinished_learners_expired_and_keeps_a_waiting_attempt(client, room):
    c = make(client, room)
    post(client, "alice", f"{base(room)}/{c['id']}/publish", None, 200)
    learn(client, room, c["id"], "bob", GOOD)  # waits for a grader
    closed = post(client, "alice", f"{base(room)}/{c['id']}/close", None, 200).json()
    status = {r["name"]: r["status"] for r in closed["roster"]}
    assert status == {"Bob Rivera": "awaiting_grade", "Carol Okafor": "expired"}
    aid = closed["pending_grading"][0]["id"]
    post(client, "alice", f"{base(room)}/{c['id']}/attempts/{aid}/grade", {"grades": [{"question_id": "q4", "points": 3}]}, 200)
    assert {r["name"]: r["status"] for r in get(client, "alice", f"{base(room)}/{c['id']}").json()["roster"]}["Bob Rivera"] \
        == "passed"
def test_the_deadline_closes_a_course_once_nothing_waits_for_a_grader(client, room):
    c = make(client, room, due_at=in_hours(1), questions=[COURSE["questions"][0]])
    post(client, "alice", f"{base(room)}/{c['id']}/publish", None, 200)
    # the deadline is an hour away, so only this call can close it: the scheduler sweeps every few hundred
    # milliseconds and would close a course that is already overdue before the test could count it
    assert courses.close_due(utcnow() + timedelta(hours=2)) == 1
    view = get(client, "alice", f"{base(room)}/{c['id']}").json()
    assert view["status"] == "closed" and {r["status"] for r in view["roster"]} == {"expired"}
    assert ledger_events(room, "course_closed")[0].payload["reason"] == "deadline"
# ----------------------------------------------------------------------------------------------- the key stays away from agents
def test_the_answer_key_is_never_in_what_an_agent_reads(client, room):
    c = make(client, room)
    post(client, "alice", f"{base(room)}/{c['id']}/publish", None, 200)
    learn(client, room, c["id"], "bob", GOOD)
    with session_scope() as s:
        ctx = format_engine.load_context(s, room)
    seen = json.dumps([ctx.brief(uid) for uid in ctx.mandates] + [ctx.brief(None)], default=str)
    assert KEY not in seen and "Phishing is a deceptive email that tricks people into giving up credentials." not in seen
    assert "model_answer" not in seen and "rubric" not in seen
def test_questions_are_refused_in_a_learning_extensyvs_config(client, people):
    from tests.test_formats import INVITEES
    r = client.post("/api/extensyvs", headers=h("alice"), json={
        "title": "x", "format": "learning", "start_time": in_hours(1), "invitees": INVITEES,
        "format_config": {"modules": COURSE["modules"], "questions": COURSE["questions"]}})
    assert r.status_code == 422 and "questions" in json.dumps(r.json())
