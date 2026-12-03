"""Polls, courses and signature requests as steps of a flow: they open when the step runs, finish when the people have, and
a signature step is always a reserved action done by a person."""
from __future__ import annotations
import json
import pytest
from sqlmodel import select
from app.db import session_scope
from app.flows import engine, kinds, templates
from app.models import Course, Flow, Poll, SignatureRequest
from tests.conftest import h
from tests.helpers_followups import get, ledger_events, post, set_status
from tests.conftest import wait_for
from tests.test_flows_engine import flow_status, make_flow, status_of, step, steps_of, tick, wait_status
@pytest.fixture
def run(client, demo, people):
    set_status(demo["id"], "running")
    return {"org": people["org_id"], "id": demo["id"]}
def vote_all(client, mid, pid, choice="opt-1"):
    for u in ("alice", "bob", "carol"):
        post(client, u, f"/api/extensyvs/{mid}/polls/{pid}/vote", {"options": [choice]}, 200)
# ----------------------------------------------------------------------------------------------- poll
def test_a_poll_step_opens_a_poll_and_finishes_when_it_closes_and_later_steps_can_use_the_winner(client, run):
    fid = make_flow(run["org"], run["id"], [
        step("vote", "poll", title="Which day for the review?", params={"options": ["Tuesday", "Friday"]}, due_days=3),
        step("tell", "notify", deps=("vote",), params={"to": ["owner"], "subject": "Chosen: {{steps.vote.winner_label}}",
                                                      "body": "The group chose {{steps.vote.winner_label}}."})])
    tick()
    st = wait_status(fid, "vote", "awaiting_human")
    assert st.status == "awaiting_human" and st.output["poll_id"] and st.due_at is not None
    poll_id = st.output["poll_id"]
    view = get(client, "bob", f"/api/extensyvs/{run['id']}/flows").json()[0]["steps"][0]
    assert view["ref"]["type"] == "poll" and view["ref"]["pending"] == 3 and view["can_act"] is True
    assert get(client, "dana", f"/api/extensyvs/{run['id']}/flows", None).status_code in (200, 404)
    waiting = get(client, "bob", "/api/flows/waiting").json()
    assert [x["key"] for x in waiting["waiting_on_me"]] == ["vote"]
    for u in ("alice", "bob"):
        post(client, u, f"/api/extensyvs/{run['id']}/polls/{poll_id}/vote", {"options": ["opt-2"]}, 200)
    assert status_of(fid, "vote") == "awaiting_human"
    post(client, "carol", f"/api/extensyvs/{run['id']}/polls/{poll_id}/vote", {"options": ["opt-1"]}, 200)
    assert status_of(fid, "vote") == "done"  # the last vote closed the poll and the hook finished the step
    out = steps_of(fid)["vote"].output
    assert out["winner_label"] == "Friday" and out["outcome"] == "winner" and out["turnout"] == 3
    tick()
    wait_status(fid, "tell", "done")
    wait_for(lambda: flow_status(fid) == "done", what="the flow to finish")
    with session_scope() as s:
        assert s.get(Poll, poll_id).flow_step_id == steps_of(fid)["vote"].id
def test_skipping_a_poll_step_withdraws_the_poll(client, run):
    fid = make_flow(run["org"], run["id"], [step("vote", "poll", title="Q?", params={"options": ["a", "b"]})])
    tick()
    pid = wait_status(fid, "vote", "awaiting_human").output["poll_id"]
    sid = steps_of(fid)["vote"].id
    assert post(client, "alice", f"/api/flow-steps/{sid}/skip", None, 200)
    tick()
    def withdrawn():
        with session_scope() as s:
            return s.get(Poll, pid).status == "cancelled"
    wait_for(withdrawn, what="the poll to be withdrawn")
    assert post(client, "bob", f"/api/extensyvs/{run['id']}/polls/{pid}/vote", {"options": ["opt-1"]}).status_code == 409
def test_a_bad_poll_step_fails_with_a_reason_a_person_can_read(client, run):
    fid = make_flow(run["org"], run["id"], [step("vote", "poll", title="Q?", params={
        "options": ["a", "b"], "voters": ["participants"], "rule": "dictator"})])
    tick()
    st = wait_status(fid, "vote", "failed")
    assert st.status == "failed" and "rule" in st.last_error
# ----------------------------------------------------------------------------------------------- signature
def test_a_signature_step_is_reserved_and_waits_for_people_to_sign(client, run):
    fid = make_flow(run["org"], run["id"], [
        step("sign", "signature", title="Sign the policy", params={"body": "We adopt the policy.", "signers": ["bob", "carol"]},
             owner="owner")])
    tick()
    st = wait_status(fid, "sign", "awaiting_human")
    assert st.status == "awaiting_human" and st.hold["classes"] == ["sign_document"] and st.hold["human"] is True
    rid = st.output["signature_request_id"]
    held = [e for e in ledger_events(run["id"], "flow_step_held") if e.payload.get("key") == "sign"]
    assert held and held[0].payload["classes"] == ["sign_document"] and held[0].payload["modes"] == ["human_does"]
    view = get(client, "bob", f"/api/extensyvs/{run['id']}/flows").json()[0]["steps"][0]
    assert view["ref"]["type"] == "signature" and view["can_act"] is True
    assert post(client, "alice", f"/api/flow-steps/{st.id}/answer", {"answer": "done"}).status_code in (403, 422)  # not answerable
    body_hash = get(client, "bob", f"/api/extensyvs/{run['id']}/signatures/{rid}").json()["body_hash"]
    for user, name in (("bob", "Bob Rivera"), ("carol", "Carol Okafor")):
        post(client, user, f"/api/extensyvs/{run['id']}/signatures/{rid}/sign",
             {"typed_name": name, "body_hash": body_hash, "intent": True}, 200)
    done = steps_of(fid)["sign"]
    assert done.status == "done" and done.output["evidence_hash"] and flow_status(fid) in ("active", "done")
    tick()
    wait_for(lambda: flow_status(fid) == "done", what="the flow to finish")
def test_a_decline_blocks_the_flow_and_a_retry_asks_again(client, run):
    fid = make_flow(run["org"], run["id"], [
        step("sign", "signature", title="Sign it", params={"body": "Text.", "signers": ["bob"]})])
    tick()
    st = wait_status(fid, "sign", "awaiting_human")
    first = st.output["signature_request_id"]
    post(client, "bob", f"/api/extensyvs/{run['id']}/signatures/{first}/decline", {"reason": "No"}, 200)
    assert status_of(fid, "sign") == "failed" and "declined" in steps_of(fid)["sign"].last_error
    tick()
    wait_for(lambda: flow_status(fid) == "blocked", what="the flow to block")
    assert post(client, "alice", f"/api/flow-steps/{st.id}/retry", None, 200)
    tick()
    again = wait_status(fid, "sign", "awaiting_human")
    assert again.status == "awaiting_human" and again.output["signature_request_id"] != first
    with session_scope() as s:
        assert {r.status for r in s.exec(select(SignatureRequest)).all()} == {"declined", "open"}
def test_a_signature_step_is_never_auto_accepted_and_is_validated():
    assert engine.touches_reserved({"kind": "signature", "params": {"body": "x"}}) is True
    assert engine.touches_reserved({"kind": "poll", "params": {}}) is False
    known = {"a"}
    for bad in (step("x", "signature"), step("x", "poll"), step("x", "poll", params={"options": ["only one"]}),
                step("x", "course")):
        with pytest.raises(ValueError):
            kinds.validate_step(bad, known)
    kinds.validate_step(step("x", "poll", params={"kind": "approval"}), known)
    kinds.validate_step(step("x", "signature", params={"source": "minutes"}), known)
    kinds.validate_step(step("x", "course", params={"modules": [{"title": "a", "body": "b"}]}), known)
def test_the_policy_template_asks_the_decider_to_sign_and_waits_for_it():
    t = templates.by_key("policy_adoption")
    sign = next(s for s in t.steps if s["kind"] == "signature")
    assert sign["owner"] == "decider" and sign["locked"] is True and sign["params"]["signers"] == ["decider"]
    ann = next(s for s in t.steps if s["key"] == "announce")
    assert "sign" in ann["depends_on"]
    assert templates.choose({"format": "decision", "decision_type": "other", "outcome_kind": None,
                             "title": "Adopt the travel policy", "has_amount": False})[0] == "policy_adoption"
    assert templates.choose({"format": "learning", "decision_type": None, "outcome_kind": "learning", "title": "x",
                             "has_amount": False})[0] == "learning_followup"
# ----------------------------------------------------------------------------------------------- course
COURSE_PARAMS = {"modules": [{"title": "Rules", "body": "Always use the approved manager for secrets."}],
                 "questions": [{"id": "q1", "type": "single", "prompt": "What stores secrets?",
                                "options": ["The approved manager", "A sticky note"], "correct": ["The approved manager"]}],
                 "pass_percent": 100, "max_attempts": 1}
def test_a_course_step_assigns_the_course_and_finishes_when_every_learner_has(client, run):
    fid = make_flow(run["org"], run["id"], [step("learn", "course", title="Secrets 101", params=dict(COURSE_PARAMS))])
    tick()
    st = wait_status(fid, "learn", "awaiting_human")
    assert st.status == "awaiting_human"
    cid = st.output["course_id"]
    flows = get(client, "alice", f"/api/extensyvs/{run['id']}/flows")
    assert "questions" not in flows.json()[0]["steps"][0]["params"]  # the quiz key is never in a flow screen
    assert "approved manager" not in json.dumps(flows.json()).replace("Always use the approved manager for secrets.", "")
    for user, pick in (("bob", ["a"]), ("carol", ["b"])):
        post(client, user, f"/api/extensyvs/{run['id']}/courses/{cid}/modules/m1/done", None, 200)
        post(client, user, f"/api/extensyvs/{run['id']}/courses/{cid}/attempts", {"answers": {"q1": pick}}, 201)
    done = steps_of(fid)["learn"]
    assert done.status == "done" and done.output["passed"] == 1 and done.output["failed"] == 1 and done.output["learners"] == 2
    with session_scope() as s:
        assert s.get(Course, cid).flow_step_id == done.id
def test_require_all_makes_a_failed_learner_fail_the_step(client, run):
    fid = make_flow(run["org"], run["id"], [step("learn", "course", title="Secrets 101",
                                                  params={**COURSE_PARAMS, "require_all": True})])
    tick()
    cid = wait_status(fid, "learn", "awaiting_human").output["course_id"]
    for user, pick in (("bob", ["a"]), ("carol", ["b"])):
        post(client, user, f"/api/extensyvs/{run['id']}/courses/{cid}/modules/m1/done", None, 200)
        post(client, user, f"/api/extensyvs/{run['id']}/courses/{cid}/attempts", {"answers": {"q1": pick}}, 201)
    st = steps_of(fid)["learn"]
    assert st.status == "failed" and "Not every learner passed" in st.last_error
def test_follow_up_steps_of_a_shadow_extensyv_never_open(client, run):
    from app.models import Extensyv
    with session_scope() as s:
        m = s.get(Extensyv, run["id"])
        m.shadow = True
        s.add(m)
        s.commit()
    fid = make_flow(run["org"], run["id"], [step("vote", "poll", title="Q?", params={"options": ["a", "b"]})])
    tick()
    wait_status(fid, "vote", "failed")
    with session_scope() as s:
        assert s.exec(select(Poll)).all() == []
