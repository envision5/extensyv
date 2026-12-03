"""The learning format: an Extensyv whose purpose is to teach or inform, from the lessons to the approved results."""
from __future__ import annotations
import asyncio
import json
import pytest
from sqlmodel import select
from app.db import session_scope
from app.flows import engine as flow_engine
from app.models import Course, Flow, FormatEntry, Extensyv
from app.runtime import get_runtime
from tests.conftest import h, wait_for
from tests.helpers_followups import get, ledger_events, post
from tests.test_formats import create, outcome, start
MODULES = [
    {"title": "Passwords", "body": "Passwords must be stored in an approved vault every single time. "
                                   "Rotation happens quarterly across every vendor account."},
    {"title": "Phishing", "body": "Suspicious messages should be reported to the security desk immediately. "
                                  "Attachments from unknown senders are never opened."},
]
CONFIG = {"modules": MODULES, "pass_percent": 70, "max_attempts": 2, "quiz_size": 4}
def base(mid):
    return f"/api/extensyvs/{mid}/courses"
def the_course(client, mid) -> dict:
    cid = outcome(client, mid)["payload"]["course_id"]
    return get(client, "alice", f"{base(mid)}/{cid}").json()
def test_lessons_are_required_and_questions_are_not_accepted_up_front(client, people):
    from tests.helpers_followups import in_hours
    from tests.test_formats import INVITEES
    def attempt(config):
        return client.post("/api/extensyvs", headers=h("alice"), json={
            "title": "x", "format": "learning", "start_time": in_hours(1), "invitees": INVITEES, "format_config": config})
    assert attempt({}).status_code == 422
    assert attempt({"modules": []}).status_code == 422
    assert attempt({"modules": MODULES, "pass_percent": 0}).status_code == 422
    assert attempt({"modules": MODULES, "reveal": "whenever"}).status_code == 422
    assert attempt({"modules": MODULES, "questions": [{"prompt": "x"}]}).status_code == 422
    ok = attempt({"material": "Keep secrets in the vault. Report phishing to security."})
    assert ok.status_code == 201
    cfg = ok.json()["format_config"]
    assert cfg["modules"][0]["title"] == "Material" and "material" not in cfg and cfg["pass_percent"] == 70
    decisions = client.post("/api/extensyvs", headers=h("alice"), json={
        "title": "x", "format": "learning", "start_time": in_hours(1), "format_config": {"modules": MODULES},
        "decisions": [{"title": "d", "options": [{"label": "a"}, {"label": "b"}]}]})
    assert decisions.status_code == 422  # a format that is not a decision takes no decisions
def test_the_assistant_recognises_a_training(client, people):
    from app.assistant import draft
    assert draft._detect_format("Run a training session on vendor security for the procurement team") == "learning"  # noqa: SLF001
    assert draft._detect_format("Workshop to walk everyone through the new process") == "learning"  # noqa: SLF001
    assert draft._detect_format("Should we renew the Acme contract?") == "decision"  # noqa: SLF001
def test_agents_study_the_lessons_and_a_draft_course_waits_for_the_owner(client, people):
    m = create(client, "learning", CONFIG, objective="Teach vendor security")
    start(client, m["id"])
    out = outcome(client, m["id"])
    assert out["kind"] == "learning" and out["status"] == "draft" and out["state"] == "outcome_ready"
    p = out["payload"]
    assert p["course"]["status"] == "draft" and p["course"]["modules"] == 2 and p["course"]["suggested"] >= 1
    assert p["understanding"] and p["finished"] is False
    types = {e["kind"] for e in get(client, "alice", f"/api/extensyvs/{m['id']}/format").json()["entries"]}
    assert "review" in types
    course = the_course(client, m["id"])
    assert course["status"] == "draft" and course["questions"] == [] and course["suggested_questions"]
    assert course["learners"] == ["bob", "carol"]  # everyone but the instructor
    assert get(client, "bob", f"{base(m['id'])}/{course['id']}", None).status_code == 404  # nobody sees a draft but the owner
    assert [e.event_type for e in ledger_events(m["id"], "course_created")] == ["course_created"]
def test_the_owner_answers_what_the_agents_asked(client, people):
    m = create(client, "learning", CONFIG)
    start(client, m["id"])
    out = outcome(client, m["id"])
    assert out["payload"]["open_questions"] >= 1
    q = out["payload"]["qa"][0]
    after = post(client, "alice", f"/api/extensyvs/{m['id']}/answers", {"question_id": q["question_id"], "answer": "Yes, see module 1."}, 200)
    assert after.json()["payload"]["qa"][0]["answer"] == "Yes, see module 1."
    assert post(client, "bob", f"/api/extensyvs/{m['id']}/answers", {"question_id": q["question_id"], "answer": "no"}).status_code == 403
def test_a_learning_extensyv_runs_from_lessons_to_approved_results(client, people):
    m = create(client, "learning", CONFIG)
    mid = m["id"]
    start(client, mid)
    course = the_course(client, mid)
    cid = course["id"]
    taken = post(client, "alice", f"{base(mid)}/{cid}/questions/accept", {"ids": [q["id"] for q in course["suggested_questions"]]}, 200).json()
    assert taken["questions"] and all(q["correct"] for q in taken["questions"])
    assert post(client, "alice", f"/api/extensyvs/{mid}/outcome/approve", {}).status_code == 409  # still a draft course
    post(client, "alice", f"{base(mid)}/{cid}/publish", None, 200)
    assert post(client, "alice", f"/api/extensyvs/{mid}/outcome/approve", {}).status_code == 409  # learners have not finished
    assert wait_for(lambda: outcome(client, mid)["payload"]["progress"], what="progress in the outcome")["learners"] == 2
    key = {q["id"]: q["correct"] for q in get(client, "alice", f"{base(mid)}/{cid}").json()["questions"]}
    for user in ("bob", "carol"):
        for mod in ("m1", "m2"):
            post(client, user, f"{base(mid)}/{cid}/modules/{mod}/done", None, 200)
        answers = {qid: right for qid, right in key.items()}
        done = post(client, user, f"{base(mid)}/{cid}/attempts", {"answers": answers}, 201).json()
        assert done["mine"]["status"] == "passed"
    results = wait_for(lambda: (o := outcome(client, mid))["payload"]["finished"] and o, what="the results")
    assert results["payload"]["progress"]["passed"] == 2 and results["payload"]["progress"]["pass_rate"] == 100.0
    assert {r["name"] for r in results["payload"]["roster"]} == {"Bob Rivera", "Carol Okafor"}
    assert post(client, "bob", f"/api/extensyvs/{mid}/outcome/approve", {}).status_code == 403  # only the owner approves
    approved = post(client, "alice", f"/api/extensyvs/{mid}/outcome/approve", {"note": "Good."}, 200).json()
    assert approved["status"] == "approved"
    assert get(client, "alice", f"{base(mid)}/{cid}").json()["status"] == "closed"
    assert get(client, "alice", f"/api/extensyvs/{mid}").json()["status"] == "closed"
    events = [e.event_type for e in ledger_events(mid)]
    assert "outcome_approved" in events and "course_closed" in events and events.index("course_closed") < events.index("outcome_approved")
    flow = wait_for(lambda: _flow(mid), what="the follow-through flow")
    assert flow.anchor_event_type == "outcome_approved"
    asyncio.run(flow_engine.tick(get_runtime()))
    with session_scope() as s:
        assert s.get(Flow, flow.id).template_key == "learning_followup"
def _flow(mid):
    with session_scope() as s:
        return s.exec(select(Flow).where(Flow.extensyv_id == mid)).first()
def test_the_quiz_never_reaches_an_agent_while_the_format_runs(client, people):
    m = create(client, "learning", CONFIG)
    start(client, m["id"])
    course = the_course(client, m["id"])
    post(client, "alice", f"{base(m['id'])}/{course['id']}/questions/accept", {"ids": [q["id"] for q in course["suggested_questions"]]}, 200)
    full = get(client, "alice", f"{base(m['id'])}/{course['id']}").json()
    prompts = [q["prompt"] for q in full["questions"]]
    with session_scope() as s:
        cfg = s.get(Extensyv, m["id"]).format_config
        entries = " ".join(e.content for e in s.exec(select(FormatEntry).where(FormatEntry.extensyv_id == m["id"])).all())
    assert "questions" not in cfg and prompts and all(q["correct"] for q in full["questions"])
    assert not any(p in json.dumps(cfg) or p in entries for p in prompts)  # the quiz lives in the course, not where agents read
    assert "correct" not in json.dumps(cfg)
