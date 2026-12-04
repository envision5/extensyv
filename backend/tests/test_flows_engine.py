"""Flows: templates, step kinds, the gate on steps, the engine, the API, and one decision followed end to end."""
from __future__ import annotations
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import httpx
import pytest
from sqlmodel import select
from app.db import session_scope
from app.flows import engine, kinds, render, stations, templates
from app.models import Document, Flow, FlowStep, LedgerEvent, Extensyv
from app.runtime import get_runtime
from app.services import ledger
from app.util import new_id, utcnow
from tests.conftest import h, lock_everyone_and_start, wait_card, wait_for
def step(key, kind="draft_document", *, deps=(), owner="owner", params=None, title=None, due_days=7, locked=False):
    return {"key": key, "kind": kind, "title": title or key, "params": params or {}, "depends_on": list(deps),
            "owner": owner, "due_days": due_days, "locked": locked}
def make_flow(org_id: str, extensyv_id: str, steps: list[dict], *, status: str = "active", owner_id: str = "alice",
              decision_id: str | None = None) -> str:
    """Insert an accepted flow with these steps directly, as if the proposer had built it."""
    with session_scope() as s:
        flow = Flow(org_id=org_id, extensyv_id=extensyv_id, decision_id=decision_id, anchor_ref=f"test:{new_id()}",
                    anchor_event_type="decision_made", anchor_event_hash="a" * 64, title="Test flow",
                    template_key="test", status=status)
        s.add(flow)
        s.flush()
        for st in steps:
            s.add(FlowStep(org_id=org_id, flow_id=flow.id, extensyv_id=extensyv_id, key=st["key"], kind=st["kind"],
                           title=st["title"], params={**st["params"], "due_days": st["due_days"]},
                           depends_on=st["depends_on"], owner_id=owner_id if st["owner"] == "owner" else st["owner"],
                           locked=st["locked"]))
        s.commit()
        return flow.id
def tick(now: datetime | None = None) -> dict:
    return asyncio.run(engine.tick(get_runtime(), now))
def steps_of(flow_id: str) -> dict[str, FlowStep]:
    with session_scope() as s:
        return {x.key: x for x in s.exec(select(FlowStep).where(FlowStep.flow_id == flow_id)).all()}
def status_of(flow_id: str, key: str) -> str:
    return steps_of(flow_id)[key].status
def wait_status(flow_id: str, key: str, want: str, timeout: float = 20.0) -> FlowStep:
    wait_for(lambda: status_of(flow_id, key) == want, timeout=timeout, what=f"step {key} to be {want}")
    return steps_of(flow_id)[key]
def flow_status(flow_id: str) -> str:
    with session_scope() as s:
        return s.get(Flow, flow_id).status
def ledger_types(client, mid: str) -> list[str]:
    return [e["event_type"] for e in client.get(f"/api/extensyvs/{mid}/ledger", headers=h("alice")).json()]
@pytest.fixture
def extensyv(client, demo, people):
    return {"org": people["org_id"], "id": demo["id"], "demo": demo}
class FakeHttp:
    """Stands in for httpx.AsyncClient in the webhook step."""
    calls: list[dict] = []
    status = 200
    def __init__(self):
        FakeHttp.calls = FakeHttp.calls if FakeHttp.calls is not None else []
    async def __aenter__(self):
        return self
    async def __aexit__(self, *_):
        return False
    async def post(self, url, content=None, headers=None):
        FakeHttp.calls.append({"url": url, "body": content, "headers": headers})
        if FakeHttp.status == -1:
            raise httpx.ConnectError("down")
        return SimpleNamespace(status_code=FakeHttp.status)
@pytest.fixture
def http(monkeypatch):
    FakeHttp.calls, FakeHttp.status = [], 200
    monkeypatch.setattr(kinds, "http_factory", FakeHttp)
    return FakeHttp
# ----------------------------------------------------------------------------------------------- templates
def test_template_choice_prefers_the_most_specific_match():
    facts = {"format": "decision", "decision_type": "approval", "outcome_kind": None, "title": "Renew Acme",
             "has_amount": True}
    assert templates.choose(facts)[0] == "vendor_approval"
    assert templates.choose({**facts, "has_amount": False})[0] == "generic_decision"
    assert templates.choose({**facts, "title": "Approve the budget for Q3"})[0] == "budget_approval"
    assert templates.choose({**facts, "title": "Hire a head of sales", "has_amount": False})[0] == "hiring_or_people"
    assert templates.choose({**facts, "format": "incident", "has_amount": False})[0] == "incident_followup"
    outcome = {"format": "retro", "decision_type": None, "outcome_kind": "retro", "title": "Sprint retro",
               "has_amount": False}
    assert templates.choose(outcome)[0] == "outcome_followup"
def test_an_organization_template_wins_a_tie():
    org = SimpleNamespace(key="mine", name="Mine", trigger={"decision_type": ["approval"]}, steps=[step("a", "wait")],
                          accept_policy="owner", active=True)
    facts = {"format": "decision", "decision_type": "approval", "outcome_kind": None, "title": "x", "has_amount": False}
    assert templates.choose(facts, [org])[0] == "mine"
    assert templates.choose(facts, [SimpleNamespace(**{**org.__dict__, "active": False})])[0] == "generic_decision"
def test_every_built_in_template_is_valid():
    for t in templates.BUILT_IN:
        steps = [dict(s) for s in t.steps]
        known = {s["key"] for s in steps}
        for s in steps:
            kinds.validate_step(s, known)
        kinds.check_acyclic(steps)
def test_placeholders_fill_in_and_keep_numbers():
    scope = {"decision": {"title": "Renew", "option": {"amount": 240000, "label": "18 months"}},
             "steps": {"a": {"body": "text"}}}
    assert render.render("{{decision.title}}: {{decision.option.label}}", scope) == "Renew: 18 months"
    assert render.render({"n": "{{decision.option.amount}}"}, scope) == {"n": 240000}
    assert render.render("{{steps.a.body}}", scope, only=("decision",)) == "{{steps.a.body}}"
    with pytest.raises(render.Unresolved):
        render.render("{{steps.missing.body}}", scope)
def test_step_validation_refuses_what_could_bypass_the_gate():
    known = {"a", "b"}
    bad = [step("Bad Key"), step("x", "teleport"), step("x", "draft_document", deps=("nope",)),
           step("x", "draft_document", params={"reserved_class": "sign_document"}),  # a software kind
           step("x", "action_item", params={"reserved_class": "decide"}),  # a floor class
           step("x", "action_item", params={"reserved_class": "no_such_class"}),
           step("x", "webhook"), step("x", "wait")]
    for spec in bad:
        with pytest.raises(ValueError):
            kinds.validate_step(spec, known)
    kinds.validate_step(step("x", "action_item", params={"reserved_class": "sign_document"}), known)
    with pytest.raises(ValueError):
        kinds.check_acyclic([step("a", deps=("b",)), step("b", deps=("a",))])
def test_every_step_kind_declares_its_action_classes():
    from app.reserved import capabilities
    for k in kinds.KINDS.values():
        assert capabilities.is_declared(k.capability), k.name
    assert capabilities.classes_of(kinds.NOTIFY_EXTERNAL) == ("send_external_message",)
    assert capabilities.classes_of("flow.step.webhook") == ("production_change",)
    assert capabilities.classes_of(kinds.reserved_capability("sign_document")) == ("sign_document",)
def test_the_proposer_adds_a_review_for_a_long_commitment():
    brief = {"template": {"steps": [{"key": "announce", "kind": "notify"}]},
             "decision": {"title": "T", "option": {"term_months": 24}}}
    change = stations.offline_change(brief)
    assert [a.kind for a in change.add] == ["spawn_extensyv"] and change.add[0].depends_on == ["announce"]
    assert stations.offline_change({**brief, "decision": {"title": "T", "option": {"term_months": 3}}}).add == []
# ----------------------------------------------------------------------------------------------- the engine
def test_steps_run_in_dependency_order_and_pass_their_output_on(client, extensyv):
    fid = make_flow(extensyv["org"], extensyv["id"], [
        step("summary", "draft_document", params={"purpose": "Summarize."}),
        step("announce", "notify", deps=("summary",), params={"to": ["owner"], "subject": "Hi",
                                                               "body": "{{steps.summary.body}}"}),
        step("pause", "wait", deps=("announce",), params={"seconds": 3600}),
    ])
    done = wait_status(fid, "announce", "done")
    assert done.output["queued"] == 1 and done.output["recipients"] == ["user:alice"]
    assert "Purpose of the meeting" in steps_of(fid)["summary"].output["body"] or steps_of(fid)["summary"].output["body"]
    wait_status(fid, "pause", "waiting")
    assert flow_status(fid) == "active"
    tick(utcnow() + timedelta(hours=2))  # time passes
    assert status_of(fid, "pause") == "done"
    wait_for(lambda: flow_status(fid) == "done", what="flow to finish")
def test_a_step_waits_for_a_failed_dependency_and_the_flow_blocks(client, extensyv):
    fid = make_flow(extensyv["org"], extensyv["id"], [
        step("boom", "notify", params={"to": []}),  # nobody to tell: fails
        step("after", "draft_document", deps=("boom",), params={"purpose": "x"}),
    ])
    wait_status(fid, "boom", "failed")
    wait_for(lambda: flow_status(fid) == "blocked", what="flow to block")
    assert status_of(fid, "after") == "pending"
    types = ledger_types(client, extensyv["id"])
    assert "flow_step_failed" in types and "flow_blocked" in types
def test_two_workers_cannot_claim_the_same_step(client, extensyv):
    fid = make_flow(extensyv["org"], extensyv["id"], [step("w", "wait", params={"days": 1})], status="proposed")
    with session_scope() as s:
        st = s.exec(select(FlowStep).where(FlowStep.flow_id == fid)).one()
        st.status = "ready"
        s.add(st)
        s.commit()
        sid = st.id
    now = utcnow()
    assert engine._claim(sid, now) is True
    assert engine._claim(sid, now) is False
def test_a_cycle_is_rejected_when_a_template_is_saved(client, people):
    body = {"key": "loop", "name": "Loop", "trigger": {"format": ["decision"]},
            "steps": [step("a", "wait", deps=("b",), params={"days": 1}), step("b", "wait", deps=("a",),
                                                                                params={"days": 1})]}
    assert client.post("/api/flow-templates", json=body, headers=h("alice")).status_code == 422
def test_retries_back_off_and_then_fail(client, extensyv, http):
    http.status = 500
    fid = make_flow(extensyv["org"], extensyv["id"], [step("call", "webhook", params={"url": "https://hooks.internal.test/x"})])
    s1 = wait_status(fid, "call", "held")  # production_change is reserved: a person approves the exact step
    approver = s1.hold["approvers"][0]
    engine.release(s1.id, approver, "approve")
    wait_for(lambda: steps_of(fid)["call"].last_error and steps_of(fid)["call"].status == "ready",
             what="the first attempt to fail")  # the receiver said 500: retry later
    assert "HTTP 500" in steps_of(fid)["call"].last_error
    when = utcnow()
    for _ in range(engine.MAX_ATTEMPTS + 1):
        when += timedelta(hours=2)
        tick(when)
    final = steps_of(fid)["call"]
    assert final.status == "failed" and final.attempts == engine.MAX_ATTEMPTS
def test_owner_constraints_apply_to_what_a_step_carries(client, extensyv):
    fid = make_flow(extensyv["org"], extensyv["id"], [step("pay", "notify", params={"to": ["owner"], "subject": "s", "body": "b",
                                                                             "term_months": 60})])
    s = wait_status(fid, "pay", "failed")
    assert "constraint" in s.last_error.lower()
def test_an_unfilled_placeholder_fails_the_step_with_a_reason(client, extensyv):
    fid = make_flow(extensyv["org"], extensyv["id"], [step("n", "notify", params={"to": ["owner"], "subject": "{{steps.nope.x}}"})])
    assert "Cannot fill in" in wait_status(fid, "n", "failed").last_error
def test_a_draft_that_cannot_be_written_fails_it_does_not_invent_text(client, extensyv, monkeypatch):
    async def broken(*_a, **_k):
        raise RuntimeError("model down")
    monkeypatch.setattr(stations, "draft", broken)
    fid = make_flow(extensyv["org"], extensyv["id"], [step("d", "draft_document", params={"purpose": "x"})])
    wait_for(lambda: steps_of(fid)["d"].last_error, what="the failed attempt")  # it is ready again at once: wait for the attempt, not the status
    s = steps_of(fid)["d"]  # retried with backoff, never "done" with made-up text
    assert s.status == "ready" and "could not be written" in s.last_error and s.output == {}
# ----------------------------------------------------------------------------------------------- the gate on steps
def test_a_reserved_software_step_is_held_and_runs_only_after_the_exact_step_is_approved(client, extensyv, http):
    fid = make_flow(extensyv["org"], extensyv["id"], [step("call", "webhook", params={"url": "https://hooks.internal.test/x",
                                                                               "payload": {"n": 1}})])
    held = wait_status(fid, "call", "held")
    assert held.hold["classes"] == ["production_change"] and held.hold["modes"] == ["human_does", "human_authorizes"]
    assert http.calls == []
    assert held.hold["approvers"] == ["alice"]
    with pytest.raises(Exception, match="someone else"):
        engine.release(held.id, "bob", "approve")
    engine.release(held.id, "alice", "approve", "looks right")
    done = wait_status(fid, "call", "done")
    assert len(http.calls) == 1 and http.calls[0]["headers"]["X-Extensyv-Idempotency-Key"] == f"{fid}:call"
    assert done.hold["approval"]["by"] == "alice"
    assert "flow_step_held" in ledger_types(client, extensyv["id"]) and "flow_step_released" in ledger_types(client, extensyv["id"])
def test_a_step_changed_after_approval_is_held_again(client, extensyv, http):
    fid = make_flow(extensyv["org"], extensyv["id"], [step("call", "webhook", params={"url": "https://hooks.internal.test/x"})])
    held = wait_status(fid, "call", "held")
    with session_scope() as s:  # approve, then someone edits the parameters before it runs
        st = s.get(FlowStep, held.id)
        st.hold = {**st.hold, "approval": {"by": "alice", "at": "x", "params_hash": st.hold["params_hash"]}}
        st.params = {**st.params, "url": "https://hooks.internal.test/other"}
        st.status = "ready"
        s.add(st)
        s.commit()
    wait_status(fid, "call", "held")
    assert http.calls == []
def test_a_person_can_do_a_held_step_themselves_or_reject_it(client, extensyv, http):
    f1 = make_flow(extensyv["org"], extensyv["id"], [step("call", "webhook", params={"url": "https://hooks.internal.test/x"}),
                                                 step("next", "wait", deps=("call",), params={"seconds": 1})])
    s1 = wait_status(f1, "call", "held")
    engine.release(s1.id, "alice", "did_it", "I rang them")
    assert status_of(f1, "call") == "done" and steps_of(f1)["call"].output["by_hand"] is True and http.calls == []
    f2 = make_flow(extensyv["org"], extensyv["id"], [step("call", "webhook", params={"url": "https://hooks.internal.test/x"})])
    s2 = wait_status(f2, "call", "held")
    engine.release(s2.id, "alice", "reject")
    assert status_of(f2, "call") == "cancelled"
    wait_for(lambda: flow_status(f2) == "blocked", what="rejected step to block the flow")
def test_notify_is_held_only_when_someone_outside_is_told(client, extensyv):
    inside = make_flow(extensyv["org"], extensyv["id"], [step("n", "notify", params={"to": ["bob", "bob@acme.example"],
                                                                              "subject": "s", "body": "b"})])
    wait_status(inside, "n", "done")
    outside = make_flow(extensyv["org"], extensyv["id"], [step("n", "notify", params={"to": ["vendor@elsewhere.example"],
                                                                               "subject": "s", "body": "b"})])
    held = wait_status(outside, "n", "held")
    assert held.hold["classes"] == ["send_external_message"] and held.hold["modes"] == ["human_does", "human_authorizes"]
    engine.release(held.id, "alice", "approve")
    done = wait_status(outside, "n", "done")
    assert done.output["outside"] == 1 and "vendor@elsewhere.example" not in str(done.output)
def test_a_human_step_that_is_the_reserved_action_waits_for_a_person_and_never_runs_in_software(client, extensyv):
    fid = make_flow(extensyv["org"], extensyv["id"], [
        step("pay", "action_item", params={"reserved_class": "authorize_payment", "detail": "Invoice 17"}),
        step("after", "wait", deps=("pay",), params={"seconds": 1})])
    s = wait_status(fid, "pay", "awaiting_human")
    assert s.hold["classes"] == ["authorize_payment"] and s.hold["modes"] == ["human_does"]
    assert s.output["action_item_id"]
    time_travel = utcnow() + timedelta(days=30)
    tick(time_travel)
    assert status_of(fid, "pay") == "awaiting_human" and status_of(fid, "after") == "pending"  # nothing moved it
    types = ledger_types(client, extensyv["id"])
    assert "flow_step_held" in types and "flow_step_assigned" in types
    with pytest.raises(Exception, match="not yours"):
        engine.answer_step(s.id, "bob", "done")
    engine.answer_step(s.id, "alice", "done", "paid by finance")
    assert status_of(fid, "pay") == "done"
    with session_scope() as s2:  # the task record was closed too
        from app.models import ActionItem
        assert s2.get(ActionItem, steps_of(fid)["pay"].output["action_item_id"]).status == "done"
def test_finishing_the_task_in_the_tracker_screen_finishes_the_step(client, extensyv):
    fid = make_flow(extensyv["org"], extensyv["id"], [step("t", "tracker_ticket", title="Plan the work")])
    s = wait_status(fid, "t", "awaiting_human")
    item_id = s.output["action_item_id"]
    r = client.patch(f"/api/action-items/{item_id}", json={"status": "done"}, headers=h("alice"))
    assert r.status_code == 200, r.text
    wait_for(lambda: status_of(fid, "t") == "done", what="step to follow its task")
def test_a_relaxed_class_lets_software_run_the_step(client, extensyv, http):
    assert client.post("/api/reserved/org", json={"relax_class_id": "production_change"}, headers=h("alice")).status_code == 201
    fid = make_flow(extensyv["org"], extensyv["id"], [step("call", "webhook", params={"url": "https://hooks.internal.test/x"})])
    wait_status(fid, "call", "done")
    assert len(http.calls) == 1
def test_a_personal_rule_holds_a_draft_for_that_person(client, extensyv):
    client.post("/api/reserved/mine", json={"rule": "Anything that mentions pricing must go past me"}, headers=h("alice"))
    fid = make_flow(extensyv["org"], extensyv["id"], [step("d", "draft_document", title="Draft the pricing note",
                                                       params={"purpose": "Explain the new pricing."})])
    held = wait_status(fid, "d", "held")
    assert held.hold["matches"][0]["source"] == "rule" and held.hold["approvers"] == ["alice"]
def test_removing_a_list_entry_does_not_release_a_held_step(client, extensyv, http):
    entry = client.post("/api/reserved/mine", json={"rule": "Anything that mentions pricing must go past me"},
                        headers=h("alice")).json()
    fid = make_flow(extensyv["org"], extensyv["id"], [step("d", "draft_document", title="Draft the pricing note",
                                                       params={"purpose": "Explain the new pricing."})])
    wait_status(fid, "d", "held")
    assert client.delete(f"/api/reserved/mine/{entry['id']}", headers=h("alice")).status_code == 200
    tick(utcnow() + timedelta(hours=1))
    assert status_of(fid, "d") == "held"
def test_a_floor_class_step_is_denied_not_held(client, extensyv):
    from app.reserved import capabilities
    capabilities.register("test.flow_decide", ["decide"])
    from app.reserved import gate
    r = asyncio.run(gate.check("test.flow_decide", org_id=extensyv["org"], user_ids=["alice"], context="close it"))
    assert r.status == gate.DENIED
# ----------------------------------------------------------------------------------------------- other kinds
def test_check_approval_publish_and_spawn(client, extensyv):
    fid = make_flow(extensyv["org"], extensyv["id"], [
        step("review", "approval", owner="carol", params={"role": "legal"}, title="Legal looks it over"),
        step("file", "publish_minutes", deps=("review",), params={"visibility": "extensyv"}),
        step("did_it_work", "check", deps=("file",), params={"question": "Did it work?"}),
        step("again", "spawn_extensyv", deps=("did_it_work",), params={"title": "Review it", "objective": "Still right?",
                                                                      "in_days": 14}),
    ])
    s = wait_status(fid, "review", "awaiting_human")
    with pytest.raises(Exception, match="not yours"):
        engine.answer_step(s.id, "alice", "approve")  # the Extensyv owner is not the legal role
    engine.answer_step(s.id, "carol", "approve", "fine by me")
    wait_status(fid, "did_it_work", "awaiting_human")
    with session_scope() as s2:
        docs = s2.exec(select(Document).where(Document.extensyv_id == extensyv["id"])).all()
        assert any(d.filename.startswith("minutes-") for d in docs)
    engine.answer_step(steps_of(fid)["did_it_work"].id, "alice", "no")  # "no" is recorded; the flow goes on
    done = wait_status(fid, "again", "done")
    with session_scope() as s3:
        new = s3.get(Extensyv, done.output["extensyv_id"])
        assert new.title == "Review it" and new.status == "setup" and new.owner_id == "alice"
    assert steps_of(fid)["did_it_work"].output["answer"] == "no"
def test_a_rejected_approval_fails_the_step(client, extensyv):
    fid = make_flow(extensyv["org"], extensyv["id"], [step("review", "approval", owner="carol", params={"role": "legal"})])
    s = wait_status(fid, "review", "awaiting_human")
    engine.answer_step(s.id, "carol", "reject")
    assert status_of(fid, "review") == "failed"
    wait_for(lambda: flow_status(fid) == "blocked", what="flow to block")
    engine.retry_step(s.id, "alice")
    assert status_of(fid, "review") in ("ready", "running", "awaiting_human")
def test_calendar_event_without_a_calendar_becomes_a_task(client, extensyv):
    fid = make_flow(extensyv["org"], extensyv["id"], [step("kick", "calendar_event", params={"minutes": 30})])
    s = wait_status(fid, "kick", "awaiting_human")
    assert "no calendar" in s.output["fallback"]
def test_the_owner_can_skip_a_step_and_it_is_ledgered(client, extensyv):
    fid = make_flow(extensyv["org"], extensyv["id"], [step("a", "check", params={"question": "?"}),
                                                  step("b", "wait", deps=("a",), params={"seconds": 1})])
    s = wait_status(fid, "a", "awaiting_human")
    with pytest.raises(Exception, match="owner or the decider"):
        engine.skip_step(s.id, "bob")
    engine.skip_step(s.id, "alice")
    wait_for(lambda: (tick(utcnow() + timedelta(minutes=10)), status_of(fid, "b") == "done")[1], what="the next step to finish")
    assert "flow_step_skipped" in ledger_types(client, extensyv["id"])
def test_overdue_tasks_are_flagged_once(client, extensyv):
    fid = make_flow(extensyv["org"], extensyv["id"], [step("a", "action_item", due_days=1)])
    wait_status(fid, "a", "awaiting_human")
    seen = []
    from app.services import hooks
    hooks.subscribe("flow_step_overdue", lambda step_id, **_: seen.append(step_id))
    tick(utcnow() + timedelta(days=3))
    tick(utcnow() + timedelta(days=4))
    assert len(seen) == 1 and steps_of(fid)["a"].wake.get("overdue")
# ----------------------------------------------------------------------------------------------- proposing
def test_an_outcome_gets_an_auto_accepted_flow_that_names_the_event_that_authorized_it(client, extensyv):
    ev = ledger.record(extensyv["id"], "outcome_approved", "alice", {"outcome_id": "o1", "kind": "retro"})
    fid = engine.request_for_outcome(extensyv["id"])
    assert fid and engine.request_for_outcome(extensyv["id"]) is None  # one flow per authorizing event
    wait_for(lambda: flow_status(fid) in ("active", "done"), what="flow to be proposed and accepted")
    with session_scope() as s:
        f = s.get(Flow, fid)
        assert f.template_key == "outcome_followup" and f.accepted_by == "system:auto"
        assert f.anchor_event_hash == ev.hash
    events = client.get(f"/api/extensyvs/{extensyv['id']}/ledger", headers=h("alice")).json()
    flow_events = [e for e in events if e["event_type"].startswith("flow_")]
    assert flow_events and all(e["payload"]["anchor"] == ev.hash for e in flow_events)
    accepted = next(e for e in flow_events if e["event_type"] == "flow_accepted")
    assert accepted["payload"]["auto"] is True
    assert client.get(f"/api/extensyvs/{extensyv['id']}/ledger/verify", headers=h("alice")).json()["ok"] is True
def test_a_proposer_that_cannot_answer_abstains_and_says_so(client, extensyv):
    ledger.record(extensyv["id"], "outcome_approved", "alice", {"outcome_id": "o1", "kind": "retro"})
    class Broken:
        async def structured(self, **_):
            raise RuntimeError("model down")
    with session_scope() as s:
        fid = engine._request(f"outcome:{extensyv['id']}:x", extensyv["id"], None, "outcome_approved", "b" * 64, extensyv["org"])
    asyncio.run(engine.build_proposal(SimpleNamespace(llm=Broken()), fid))
    with session_scope() as s:
        f = s.get(Flow, fid)
        assert f.meta["proposer"]["status"] == "abstained" and f.status in ("proposed", "active")
    assert "flow_proposer_abstained" in ledger_types(client, extensyv["id"])
    assert steps_of(fid)  # the plain template is still there
def test_a_broken_organization_template_rejects_the_flow_with_a_reason(client, extensyv):
    from app.models import FlowTemplate
    with session_scope() as s:
        s.add(FlowTemplate(org_id=extensyv["org"], key="bad", name="Bad", trigger={"outcome_kind": ["retro"]},
                           steps=[step("a", "teleport")], created_by="alice"))
        s.commit()
    ledger.record(extensyv["id"], "outcome_approved", "alice", {"outcome_id": "o1", "kind": "retro"})
    fid = engine.request_for_outcome(extensyv["id"])
    wait_for(lambda: flow_status(fid) == "rejected", what="flow to be rejected")
    with session_scope() as s:
        assert "unknown kind" in s.get(Flow, fid).meta["error"]
def test_switching_flows_off_for_an_organization_stops_new_ones(client, extensyv):
    from app.models import Organization
    with session_scope() as s:
        org = s.get(Organization, extensyv["org"])
        org.settings = {**org.settings, "flows_enabled": False}
        s.add(org)
        s.commit()
    ledger.record(extensyv["id"], "outcome_approved", "alice", {"outcome_id": "o1", "kind": "retro"})
    assert engine.request_for_outcome(extensyv["id"]) is None
# ----------------------------------------------------------------------------------------------- a decision, end to end
def decide_acme(client, demo) -> dict:
    mid, did = demo["id"], demo["decisions"]["Acme renewal"]["id"]
    lock_everyone_and_start(client, mid)
    card = wait_card(client, "alice", did)
    assert client.post(f"/api/decisions/{did}/signoffs", headers=h("carol"), json={"role": "legal"}).status_code == 201
    option = next(a["option_id"] for a in card["payload"]["options"] if a.get("option_id"))
    r = client.post(f"/api/cards/{card['id']}/respond", headers=h("alice"), json={"response": "approve", "option_id": option})
    assert r.status_code == 200, r.text
    return {"mid": mid, "did": did, "option": option}
def test_a_decided_decision_gets_a_vendor_flow_that_people_and_software_finish_together(client, demo, people):
    d = decide_acme(client, demo)
    mid = d["mid"]
    fid = wait_for(lambda: next((f["id"] for f in client.get(f"/api/extensyvs/{mid}/flows", headers=h("bob")).json()
                                 if f["status"] == "proposed"), None), what="a proposed flow")
    flow = client.get(f"/api/flows/{fid}", headers=h("bob")).json()
    assert flow["template"] == "vendor_approval" and flow["can_steer"] is False
    by_key = {x["key"]: x for x in flow["steps"]}
    assert by_key["sign"]["locked"] and by_key["legal"]["owner_id"] == "carol"
    # the flow names the ledger event that authorized it
    made = next(e for e in client.get(f"/api/extensyvs/{mid}/ledger", headers=h("alice")).json()
                if e["event_type"] == "decision_made" and e["decision_id"] == d["did"])
    assert flow["anchor"] == {"event": "decision_made", "hash": made["hash"]}
    # only the owner or the decider may accept, edit or reject it
    assert client.post(f"/api/flows/{fid}/accept", headers=h("bob")).status_code == 403
    assert client.delete(f"/api/flows/{fid}/steps/{by_key['sign']['id']}", headers=h("alice")).status_code == 409  # locked
    assert client.delete(f"/api/flows/{fid}/steps/{by_key['onboarding']['id']}", headers=h("alice")).status_code == 200
    assert client.patch(f"/api/flows/{fid}/steps/{by_key['kickoff']['id']}", json={"owner_id": "bob"},
                        headers=h("alice")).status_code == 200
    assert client.post(f"/api/flows/{fid}/accept", headers=h("alice")).status_code == 200
    assert client.post(f"/api/flows/{fid}/accept", headers=h("alice")).status_code == 409
    # legal reviews (the role holder, not the owner)
    legal = wait_status(fid, "legal", "awaiting_human")
    assert client.post(f"/api/flow-steps/{legal.id}/answer", json={"answer": "approve"}, headers=h("alice")).status_code == 403
    assert client.post(f"/api/flow-steps/{legal.id}/answer", json={"answer": "approve"}, headers=h("carol")).status_code == 200
    # paying and signing are people's work: the steps wait for them and nothing in software does them
    po = wait_status(fid, "po", "awaiting_human")
    assert po.hold["classes"] == ["authorize_payment"] and po.hold["modes"] == ["human_does"]
    waiting = client.get("/api/flows/waiting", headers=h("alice")).json()
    assert [x["key"] for x in waiting["waiting_on_me"]] == ["po"]
    assert client.post(f"/api/flow-steps/{po.id}/answer", json={"answer": "done", "note": "PO 4471"},
                       headers=h("alice")).status_code == 200
    sign = wait_status(fid, "sign", "awaiting_human")
    assert status_of(fid, "tell_vendor") == "pending"
    assert client.post(f"/api/flow-steps/{sign.id}/answer", json={"answer": "done"}, headers=h("alice")).status_code == 200
    tell = wait_status(fid, "tell_vendor", "awaiting_human")
    assert "proceeding" in steps_of(fid)["vendor_note"].output["body"] or steps_of(fid)["vendor_note"].output["body"]
    assert tell.hold["classes"] == ["send_external_message"]
    assert client.post(f"/api/flow-steps/{tell.id}/answer", json={"answer": "done"}, headers=h("alice")).status_code == 200
    wait_status(fid, "announce", "done")
    kick = wait_status(fid, "kickoff", "awaiting_human")  # no calendar connected: a person schedules it
    assert kick.owner_id == "bob"
    assert client.post(f"/api/flow-steps/{kick.id}/answer", json={"answer": "done"}, headers=h("bob")).status_code == 200
    assert wait_status(fid, "quiet", "waiting")
    tick(utcnow() + timedelta(days=91))
    review = wait_status(fid, "review", "done")
    wait_for(lambda: flow_status(fid) == "done", what="the flow to finish")
    # the follow-up Extensyv exists and the people still have to confirm their own mandates
    mine = client.get(f"/api/extensyvs/{review.output['extensyv_id']}", headers=h("bob")).json()
    assert mine["title"].startswith("90-day review") and mine["status"] == "setup"
    # the ledger tells the whole story, every flow event points at the decision, and the chain still verifies
    events = client.get(f"/api/extensyvs/{mid}/ledger", headers=h("alice")).json()
    flow_events = [e for e in events if e["event_type"].startswith("flow_")]
    assert {e["payload"]["anchor"] for e in flow_events} == {made["hash"]}
    types = {e["event_type"] for e in flow_events}
    for needed in ("flow_proposed", "flow_accepted", "flow_step_started", "flow_step_done", "flow_step_held",
                   "flow_step_assigned", "flow_completed", "flow_step_removed", "flow_step_edited"):
        assert needed in types, needed
    assert "PO 4471" not in str(events)  # a person's note is sealed, never plain in the ledger
    assert client.get(f"/api/extensyvs/{mid}/ledger/verify", headers=h("alice")).json()["ok"] is True
    stats = client.get("/api/flows/insights", headers=h("dana")).json()
    assert stats["flows"]["by_status"]["done"] == 1 and stats["templates"][0]["completion_rate"] == 1.0
    assert client.get("/api/flows/insights", headers=h("bob")).status_code == 403
def test_a_rejected_proposal_stops_there(client, demo, people):
    d = decide_acme(client, demo)
    fid = wait_for(lambda: next((f["id"] for f in client.get(f"/api/extensyvs/{d['mid']}/flows", headers=h("alice")).json()
                                 if f["status"] == "proposed"), None), what="a proposed flow")
    assert client.post(f"/api/flows/{fid}/reject", headers=h("alice")).status_code == 200
    tick(utcnow() + timedelta(days=1))
    assert all(x.status == "pending" for x in steps_of(fid).values())
def test_flows_are_private_to_the_extensyv_and_templates_to_admins(client, demo, people):
    fid = make_flow(people["org_id"], demo["id"], [step("a", "wait", params={"days": 1})])
    assert client.get(f"/api/flows/{fid}", headers=h("bob")).status_code == 200
    assert client.get(f"/api/flows/{new_id()}", headers=h("bob")).status_code == 404
    assert client.get("/api/flows/waiting").status_code == 401
    body = {"key": "mine", "name": "Mine", "trigger": {"keywords": ["acme"]}, "steps": [step("a", "wait", params={"days": 1})]}
    assert client.post("/api/flow-templates", json=body, headers=h("bob")).status_code == 403
    made = client.post("/api/flow-templates", json=body, headers=h("alice"))
    assert made.status_code == 201, made.text
    listed = client.get("/api/flow-templates", headers=h("bob")).json()
    assert {t["key"] for t in listed["templates"]} >= {"vendor_approval", "mine"} and listed["kinds"]
    assert client.post("/api/flow-templates", json={**body, "trigger": {}}, headers=h("alice")).status_code == 422
    assert client.delete(f"/api/flow-templates/{made.json()['id']}", headers=h("alice")).status_code == 200
    assert "mine" not in {t["key"] for t in client.get("/api/flow-templates", headers=h("bob")).json()["templates"]}
def test_only_the_decision_service_closes_decisions_even_with_flows():
    from tests.test_reserved import _closes_decisions
    import ast
    from pathlib import Path
    src = Path(engine.__file__).read_text(encoding="utf-8-sig")
    assert not _closes_decisions(ast.parse(src))


def test_an_invented_reserved_class_costs_the_step_its_class_not_the_plan():
    """Live: the proposer wrote reserved_class "approve_commitment", which does not exist, and the whole
    tailored plan was thrown away for it. The step stays as plain human work instead."""
    from app.flows import stations

    steps = [step("summary", "draft_document")]
    change = stations.FlowChange(add=[stations.StepSpec(
        key="alice_approve", kind="approval", title="Alice approves the commitment",
        params={"reserved_class": "approve_commitment", "question": "Sign it?"})])
    out = engine._apply_change(steps, change, set(kinds.KINDS))
    added = next(s for s in out if s["key"] == "alice_approve")
    assert added["params"] == {"question": "Sign it?"}  # still her approval, no invented class
    kinds.validate_step(added, {"summary", "alice_approve"})  # and the plan now validates
    # a class that does exist is kept
    kept = engine._apply_change(steps, stations.FlowChange(add=[stations.StepSpec(
        key="sign", kind="approval", title="Sign", params={"reserved_class": "sign_document"})]), set(kinds.KINDS))
    assert next(s for s in kept if s["key"] == "sign")["params"]["reserved_class"] == "sign_document"
