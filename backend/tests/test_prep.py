"""Prep: guided preparation before a person sets their mandate. Neutral questions, private sessions, three ways to answer,
an origin on every field, a readback with cases, and a mandate that is only written when the person says so."""
from __future__ import annotations
import ast
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from sqlmodel import select
from app.db import session_scope
from app.models import AuditEvent, Mandate, PrepSession
from app.prep import service, stations
from app.runtime import get_runtime
from app.services.errors import Invalid
from tests.conftest import h
APP = Path(__file__).resolve().parents[1] / "app"
def start(client, mid: str, user: str = "bob", mode: str = "form") -> dict:
    r = client.post(f"/api/extensyvs/{mid}/prep", json={"mode": mode}, headers=h(user))
    assert r.status_code == 201, r.text
    return r.json()
def ans(client, mid: str, qid: str, value, user: str = "bob"):
    return client.post(f"/api/extensyvs/{mid}/prep/answer", json={"question_id": qid, "value": value}, headers=h(user))
def answer_all(client, mid: str, user: str = "bob", *, term=12, stakes=100000, never="Never accept auto-renewal", rule="") -> dict:
    s = client.get(f"/api/extensyvs/{mid}/prep", headers=h(user)).json()
    values = {"notes": None, "priorities": ["flexibility", "cost", "risk"], "stakes": stakes, "term": term, "never": never,
              "rule": rule or None}
    for q in s["questions"]:
        v = values.get(q["id"], f"I know that {q['id']}")
        r = ans(client, mid, q["id"], v, user)
        assert r.status_code == 200, (q["id"], r.text)
    return client.get(f"/api/extensyvs/{mid}/prep", headers=h(user)).json()
def prepare(client, mid: str, user: str = "bob", **kw) -> dict:
    start(client, mid, user)
    answer_all(client, mid, user, **kw)
    d = client.post(f"/api/extensyvs/{mid}/prep/draft", headers=h(user))
    assert d.status_code == 200, d.text
    return d.json()
def readback_ok(client, mid: str, user: str = "bob") -> dict:
    rb = client.post(f"/api/extensyvs/{mid}/prep/readback", headers=h(user))
    assert rb.status_code == 200, rb.text
    for sc in rb.json()["scenarios"]:
        assert client.post(f"/api/extensyvs/{mid}/prep/marks", json={"scenario_id": sc["id"], "ok": True}, headers=h(user)).status_code == 200
    return rb.json()
def mandate_of(user: str, mid: str) -> Mandate:
    with session_scope() as s:
        return s.exec(select(Mandate).where(Mandate.extensyv_id == mid, Mandate.user_id == user)).one()
@pytest.fixture
def fresh(client, demo):
    """A second Extensyv in setup, where people have not typed a mandate yet (the demo's people already have one elsewhere)."""
    from app.demo_data import extensyv_payload
    r = client.post("/api/extensyvs", json=extensyv_payload(datetime.now(timezone.utc) + timedelta(hours=30)), headers=h("alice"))
    assert r.status_code == 201
    return r.json()["id"]
# ----------------------------------------------------------------------------------------------- the questions
def test_the_plan_is_built_from_the_extensyv_and_is_neutral(client, fresh):
    s = start(client, fresh)
    qs = s["questions"]
    assert qs[0]["type"] == "notes" and "anything else I should read" in qs[0]["text"]  # it asks about notes, mail and documents first
    ids = {q["id"] for q in qs}
    assert {"priorities", "stakes", "term", "never", "rule"} <= ids  # the demo's options carry amounts and terms
    pr = next(q for q in qs if q["id"] == "priorities")
    assert pr["type"] == "rank" and {"cost", "flexibility"} <= set(pr["options"])
    labels = [o["label"] for d in client.get(f"/api/extensyvs/{fresh}/decisions", headers=h("bob")).json() for o in d["options"]]
    for q in qs:
        assert stations.neutral(q["text"]) and stations.neutral(q["purpose"])
        assert not any(label.split(" — ")[0] in q["text"] for label in labels)  # no option is named, so none is favored
    assert s["plan_source"] == "standard" and s["status"] == "started" and s["current"]["id"] == "notes"
def test_a_leading_plan_is_refused():
    leading = stations.QuestionPlan(questions=[
        stations.Question(id="notes", type="notes", text="Anything else to read?", field="notes_extra"),
        stations.Question(id="p", type="rank", options=["cost", "speed"], field="priorities",
                          text="Most people recommend the cheaper one. Rank what matters.")])
    with pytest.raises(Invalid, match="leans"):
        stations.check_plan(leading)
    with pytest.raises(Invalid, match="first question"):
        stations.check_plan(stations.QuestionPlan(questions=[stations.Question(id="p", type="rank", options=["a", "b"],
                                                                               field="priorities", text="Rank these")]))
    assert not stations.neutral("You should choose the longer contract") and stations.neutral("What is your longest term?")
class FakeLLM:
    provider = "openai"
    def __init__(self, **by_station):
        self.by_station, self.calls = by_station, []
    async def structured(self, *, station, system, user, schema, offline):
        self.calls.append((station, user))
        out = self.by_station[station]
        if isinstance(out, Exception):
            raise out
        return out
def test_an_assistant_plan_is_used_when_valid_and_the_person_is_told_when_it_is_not(client, fresh, monkeypatch):
    good = stations.QuestionPlan(questions=[
        stations.Question(id="notes", type="notes", text="Anything else I should read first?", field="notes_extra", required=False),
        stations.Question(id="priorities", type="rank", options=["cost", "speed"], field="priorities", text="Rank what matters.")])
    monkeypatch.setattr(get_runtime(), "llm", FakeLLM(prep_plan=good))
    s = start(client, fresh)
    assert s["plan_source"] == "assistant" and [q["id"] for q in s["questions"]] == ["notes", "priorities"] and s["plan_note"] == ""
    client.delete(f"/api/extensyvs/{fresh}/prep", headers=h("bob"))
    bad = stations.QuestionPlan(questions=[
        stations.Question(id="notes", type="notes", text="Anything else?", field="notes_extra"),
        stations.Question(id="p", type="rank", options=["a", "b"], field="priorities", text="The best option is clear, rank anyway.")])
    monkeypatch.setattr(get_runtime(), "llm", FakeLLM(prep_plan=bad))
    s = start(client, fresh)
    assert s["plan_source"] == "standard" and "could not tailor" in s["plan_note"] and len(s["questions"]) > 3
    client.delete(f"/api/extensyvs/{fresh}/prep", headers=h("bob"))
    monkeypatch.setattr(get_runtime(), "llm", FakeLLM(prep_plan=RuntimeError("model down")))
    assert "could not tailor" in start(client, fresh)["plan_note"]
# ----------------------------------------------------------------------------------------------- privacy
def test_a_session_is_private_to_its_person_and_sealed_at_rest(client, fresh):
    start(client, fresh, "bob")
    ans(client, fresh, "never", "Never accept the Zorblax clause")
    assert client.get(f"/api/extensyvs/{fresh}/prep", headers=h("alice")).json()["status"] == "none"  # the owner sees nothing
    assert client.get(f"/api/extensyvs/{fresh}/prep", headers=h("carol")).json()["status"] == "none"
    assert client.get(f"/api/extensyvs/{fresh}/prep", headers=h("dana")).status_code == 404  # not even a participant
    rows = client.get(f"/api/extensyvs/{fresh}/prep/overview", headers=h("alice")).json()
    by = {r["user_id"]: r for r in rows}
    assert by["bob"]["prep_status"] == "answering" and by["carol"]["prep_status"] == "none" and by["bob"]["mode"] == "form"
    assert set(by["bob"]) == {"user_id", "name", "prep_status", "mode", "modes_used"}  # status only
    assert "Zorblax" not in json.dumps(rows)
    with session_scope() as s:
        row = s.exec(select(PrepSession).where(PrepSession.user_id == "bob")).one()
        raw = json.dumps([row.plan_sealed, row.answers_sealed, row.transcript_sealed, row.briefing_sealed, row.draft_sealed])
        assert "Zorblax" not in raw and "priorities" not in raw and row.answer_count == 1  # counts are clear, content is not
    assert client.post(f"/api/extensyvs/{fresh}/prep/answer", json={"question_id": "never", "value": "x"}, headers=h("dana")).status_code == 404
    assert client.get(f"/api/extensyvs/{fresh}/prep").status_code == 401
def test_erasing_a_person_removes_their_prep_and_the_export_holds_it(client, fresh):
    start(client, fresh, "bob")
    ans(client, fresh, "never", "Never accept the Zorblax clause")
    export = client.get("/api/me/export", headers=h("bob")).json()
    assert export["prep_sessions"][0]["answers"]["never"] == "Never accept the Zorblax clause"
    assert client.post("/api/org/members/bob/erase", headers=h("alice")).status_code == 200
    with session_scope() as s:
        assert s.exec(select(PrepSession).where(PrepSession.user_id == "bob")).all() == []
def test_a_person_can_discard_their_session(client, fresh):
    start(client, fresh)
    assert client.delete(f"/api/extensyvs/{fresh}/prep", headers=h("bob")).status_code == 200
    assert client.get(f"/api/extensyvs/{fresh}/prep", headers=h("bob")).json()["status"] == "none"
# ----------------------------------------------------------------------------------------------- sources
def test_sources_are_listed_removable_and_only_what_the_person_may_see(client, fresh):
    up = client.post(f"/api/extensyvs/{fresh}/documents", files={"file": ("vendor-notes.txt", b"Acme renewal: the term and price matter most.", "text/plain")},
                     data={"visibility": "private"}, headers=h("bob"))
    assert up.status_code == 201, up.text
    s = start(client, fresh, "bob")
    by = {x["id"]: x for x in s["sources"]}
    doc = next(x for x in s["sources"] if x["kind"] == "document")
    assert doc["title"] == "vendor-notes.txt" and doc["included"] and by["extensyv"]["included"]
    assert not any(x["kind"] == "document" for x in start(client, fresh, "carol")["sources"])  # a private file stays private
    r = client.patch(f"/api/extensyvs/{fresh}/prep", json={"exclude": [doc["id"], "extensyv", "role"]}, headers=h("bob")).json()
    states = {x["id"]: x["included"] for x in r["sources"]}
    assert states[doc["id"]] is False and states["extensyv"] is True and states["role"] is True  # the Extensyv itself cannot be removed
    assert client.get(f"/api/extensyvs/{fresh}/prep", headers=h("bob")).json()["sources"] == r["sources"]
def test_earlier_mandates_and_decisions_are_offered_as_sources(client, demo, fresh):
    s = start(client, fresh, "bob")  # bob configured a mandate in the demo Extensyv
    assert any(x["kind"] == "own_mandate" and x["title"] == "Q4 Vendor Consolidation" for x in s["sources"])
# ----------------------------------------------------------------------------------------------- answering in three ways
def test_answers_are_checked_against_their_question(client, fresh):
    start(client, fresh)
    assert ans(client, fresh, "stakes", "lots").status_code == 422
    assert ans(client, fresh, "stakes", "$250k").json()["answers"]["stakes"] == 250000
    assert ans(client, fresh, "stakes", "1.5m").json()["answers"]["stakes"] == 1_500_000
    assert ans(client, fresh, "priorities", "speed, cost").json()["answers"]["priorities"][:2] == ["speed", "cost"]
    assert ans(client, fresh, "priorities", "banana").status_code == 422
    assert ans(client, fresh, "notes", "none").json()["answers"]["notes"] is None  # an optional question may be skipped
    assert ans(client, fresh, "priorities", None).status_code == 422  # a required one may not
    assert ans(client, fresh, "no_such_question", "x").status_code == 422
    assert ans(client, fresh, "never", "x" * 5000).json()["answers"]["never"] == "x" * 2000
def test_chat_walks_the_same_plan_and_keeps_the_transcript_private(client, fresh):
    start(client, fresh, "bob", "chat")
    r = client.post(f"/api/extensyvs/{fresh}/prep/chat", json={"message": "No notes, nothing else to read"}, headers=h("bob")).json()
    assert r["answered"] == "notes" and "what matters to you in order" in r["reply"] and r["done"] is False
    r = client.post(f"/api/extensyvs/{fresh}/prep/chat", json={"message": "flexibility then cost then risk"}, headers=h("bob")).json()
    assert r["answered"] == "priorities" and r["session"]["answers"]["priorities"][:3] == ["flexibility", "cost", "risk"]
    r = client.post(f"/api/extensyvs/{fresh}/prep/chat", json={"message": "not sure"}, headers=h("bob")).json()
    assert r["answered"] is None and r["reply"].startswith("I could not use that") and "yearly amount" in r["reply"]
    for msg in ("200k", "12 months", "none", "none"):
        r = client.post(f"/api/extensyvs/{fresh}/prep/chat", json={"message": msg}, headers=h("bob")).json()
    assert r["answered"] and r["session"]["current"] is not None or r["done"]
    transcript = client.get(f"/api/extensyvs/{fresh}/prep", headers=h("bob")).json()["transcript"]
    assert transcript[0] == {**transcript[0], "role": "person", "text": "No notes, nothing else to read", "via": "chat"}
    assert client.get(f"/api/extensyvs/{fresh}/prep", headers=h("alice")).json().get("transcript") is None
def test_switching_mode_midway_keeps_the_answers(client, fresh):
    start(client, fresh, "bob", "form")
    ans(client, fresh, "priorities", ["risk", "cost", "speed"])
    r = client.patch(f"/api/extensyvs/{fresh}/prep", json={"mode": "chat"}, headers=h("bob")).json()
    assert r["mode"] == "chat" and r["modes_used"] == ["form", "chat"] and r["answers"]["priorities"][0] == "risk"
    r = client.post(f"/api/extensyvs/{fresh}/prep/chat", json={"message": "400k"}, headers=h("bob")).json()
    assert r["session"]["answers"]["priorities"][0] == "risk"
    assert start(client, fresh, "bob", "voice")["modes_used"] == ["form", "chat", "voice"]
def test_the_assistant_cannot_slip_in_an_answer_that_does_not_fit_or_lean_on_the_person(client, fresh, monkeypatch):
    start(client, fresh, "bob", "chat")
    ans(client, fresh, "notes", None)
    lying = stations.ChatTurn(reply="Sure.", answer=stations.ChatAnswer(question_id="stakes", value="a lot"))
    monkeypatch.setattr(get_runtime(), "llm", FakeLLM(prep_chat=lying))
    r = client.post(f"/api/extensyvs/{fresh}/prep/chat", json={"message": "something"}, headers=h("bob")).json()
    assert r["answered"] is None and "stakes" not in r["session"]["answers"]  # "a lot" is not a number
    leaning = stations.ChatTurn(reply="The cheaper one is clearly the best option, so rank cost first.",
                                answer=stations.ChatAnswer(question_id="priorities", value=["cost", "speed"]))
    monkeypatch.setattr(get_runtime(), "llm", FakeLLM(prep_chat=leaning))
    r = client.post(f"/api/extensyvs/{fresh}/prep/chat", json={"message": "cost, speed, risk"}, headers=h("bob")).json()
    assert "best option" not in r["reply"] and r["answered"] == "priorities"
    monkeypatch.setattr(get_runtime(), "llm", FakeLLM(prep_chat=RuntimeError("down")))
    r = client.post(f"/api/extensyvs/{fresh}/prep/chat", json={"message": "400k"}, headers=h("bob")).json()
    assert r["reply"].startswith("(The assistant is not available")
# ----------------------------------------------------------------------------------------------- the draft
def test_every_field_says_where_it_came_from_and_only_stated_ones_start_accepted(client, demo, fresh):
    d = prepare(client, fresh, "bob")["draft"]
    by = {}
    for f in d["fields"]:
        by.setdefault(f["origin"], []).append(f)
    assert {f["field"] for f in by["stated"]} >= {"priorities", "red_line", "term_limit", "stakes_above", "notes"}
    assert all(f["accepted"] for f in by["stated"])
    inferred = by["inferred"]  # from bob's own mandate in the demo Extensyv
    assert inferred and all(not f["accepted"] and "Q4 Vendor Consolidation" in f["source"] for f in inferred)
    assert any(f["value"] == "Never approve terms longer than 12 months" for f in inferred if f["field"] == "red_line")
    assert all(f["id"] and f["source"] for f in d["fields"])
def test_a_suggestion_comes_from_the_owners_constraints_and_the_persons_role(client, demo, fresh):
    d = prepare(client, fresh, "carol")["draft"]
    sug = [f for f in d["fields"] if f["origin"] == "suggested"]
    assert len(sug) == 1 and sug[0]["field"] == "rule" and "sign-off as legal" in sug[0]["value"] and not sug[0]["accepted"]
    assert not [f for f in prepare_fields(client, fresh, "bob") if f["origin"] == "suggested"]  # bob holds no such role
def prepare_fields(client, mid: str, user: str) -> list[dict]:
    return prepare(client, mid, user)["draft"]["fields"]
def test_a_draft_needs_every_required_answer(client, fresh):
    start(client, fresh)
    assert client.post(f"/api/extensyvs/{fresh}/prep/draft", headers=h("bob")).status_code == 409
def test_changing_an_answer_makes_the_old_draft_and_readback_stale(client, fresh):
    prepare(client, fresh)
    readback_ok(client, fresh)
    assert ans(client, fresh, "never", "Something new").json()["draft"] is None
    assert client.get(f"/api/extensyvs/{fresh}/prep", headers=h("bob")).json()["readback"] is None
# ----------------------------------------------------------------------------------------------- the readback
def test_the_readback_gives_at_least_three_cases_computed_from_the_persons_own_numbers(client, fresh):
    prepare(client, fresh, term=12, stakes=250000)
    rb = client.post(f"/api/extensyvs/{fresh}/prep/readback", headers=h("bob")).json()
    assert len(rb["scenarios"]) >= 3 and rb["all_ok"] is False
    assert "flexibility, cost, risk" in rb["summary"] and "Never approve terms longer than 12 months" in rb["summary"]
    prompts = {sc["prompt"]: sc["agent_would"] for sc in rb["scenarios"]}
    over_term = next(v for k, v in prompts.items() if "Acme" in k and "18 months" in k)
    assert over_term.startswith("Object") and "12 months" in over_term
    over_amount = next(v for k, v in prompts.items() if "Switch to Beta" in k)
    assert over_amount.startswith("Stop and ask you") and "250,000" in over_amount  # 292.8k a year is above 250k
    assert any("18 months long" in k and v.startswith("Object") for k, v in prompts.items())  # the edge of the term limit
    assert any("10% above your limit" in k and v.startswith("Stop and ask") for k, v in prompts.items())
def test_a_numberless_mandate_still_gets_three_cases(client, fresh):
    start(client, fresh)
    for q in client.get(f"/api/extensyvs/{fresh}/prep", headers=h("bob")).json()["questions"]:
        ans(client, fresh, q["id"], ["cost", "speed", "risk", "flexibility"] if q["type"] == "rank" else (None if not q["required"] else "x"))
    client.post(f"/api/extensyvs/{fresh}/prep/draft", headers=h("bob"))
    sc = client.post(f"/api/extensyvs/{fresh}/prep/readback", headers=h("bob")).json()["scenarios"]
    assert len(sc) >= 3 and any("nothing you said covers" in x["prompt"] for x in sc)
def test_a_wrong_case_sends_the_person_back_to_the_question_behind_it(client, fresh):
    prepare(client, fresh, term=12)
    rb = client.post(f"/api/extensyvs/{fresh}/prep/readback", headers=h("bob")).json()
    bad = next(sc for sc in rb["scenarios"] if sc["question_id"] == "term")
    r = client.post(f"/api/extensyvs/{fresh}/prep/marks", json={"scenario_id": bad["id"], "ok": False}, headers=h("bob")).json()
    assert r["ok"] is False and r["reopen_question_id"] == "term"
    s = client.get(f"/api/extensyvs/{fresh}/prep", headers=h("bob")).json()
    assert s["current"]["id"] == "term" and s["status"] == "answering" and s["draft"] is None and "term" not in s["answers"]
    assert client.post(f"/api/extensyvs/{fresh}/prep/marks", json={"scenario_id": "s99", "ok": True}, headers=h("bob")).status_code == 404
# ----------------------------------------------------------------------------------------------- writing the mandate
def test_nothing_reaches_the_mandate_until_the_person_confirms_and_then_only_what_they_accepted(client, demo, fresh):
    before = mandate_of("bob", fresh)
    assert not before.configured
    prepare(client, fresh, term=12, stakes=300000, never="Never accept the Zorblax clause")
    assert not mandate_of("bob", fresh).configured  # drafting wrote nothing
    assert client.post(f"/api/extensyvs/{fresh}/prep/confirm", headers=h("bob")).status_code == 409  # no readback yet
    rb = client.post(f"/api/extensyvs/{fresh}/prep/readback", headers=h("bob")).json()
    assert client.post(f"/api/extensyvs/{fresh}/prep/confirm", headers=h("bob")).status_code == 409  # cases not checked
    for sc in rb["scenarios"]:
        client.post(f"/api/extensyvs/{fresh}/prep/marks", json={"scenario_id": sc["id"], "ok": True}, headers=h("bob"))
    r = client.post(f"/api/extensyvs/{fresh}/prep/confirm", headers=h("bob"))
    assert r.status_code == 200, r.text
    m = mandate_of("bob", fresh)
    assert m.configured and not m.locked  # prep never locks
    assert m.preferences["priorities"][:3] == ["flexibility", "cost", "risk"]  # what was said, in order; the rest follow
    assert "Never accept the Zorblax clause" in m.preferences["red_lines"] and "Never approve terms longer than 12 months" in m.preferences["red_lines"]
    assert m.escalation_thresholds["stakes_above"] == 300000
    assert "never approve" not in " ".join(m.rules).lower()  # inferred fields were not accepted, so they are not written
    assert client.get(f"/api/extensyvs/{fresh}/prep", headers=h("bob")).json()["status"] == "confirmed"
def test_an_inferred_field_is_written_only_when_the_person_accepts_it(client, demo, fresh):
    d = prepare(client, fresh, "bob")["draft"]
    inferred = next(f for f in d["fields"] if f["origin"] == "inferred" and f["field"] == "rule")
    r = client.patch(f"/api/extensyvs/{fresh}/prep/draft", json={"accept": {inferred["id"]: True}}, headers=h("bob"))
    assert r.status_code == 200 and next(f for f in r.json()["draft"]["fields"] if f["id"] == inferred["id"])["accepted"] is True
    readback_ok(client, fresh)
    assert client.post(f"/api/extensyvs/{fresh}/prep/confirm", headers=h("bob")).status_code == 200
    assert inferred["value"] in mandate_of("bob", fresh).rules
    assert client.patch(f"/api/extensyvs/{fresh}/prep/draft", json={"accept": {"f999": True}}, headers=h("bob")).status_code in (404, 409, 422)
def test_a_stated_field_can_be_left_out_and_changing_the_draft_asks_for_a_fresh_readback(client, fresh):
    d = prepare(client, fresh, "bob", never="Never accept the Zorblax clause")["draft"]
    zorb = next(f for f in d["fields"] if f["value"] == "Never accept the Zorblax clause")
    readback_ok(client, fresh)
    client.patch(f"/api/extensyvs/{fresh}/prep/draft", json={"accept": {zorb["id"]: False}}, headers=h("bob"))
    assert client.post(f"/api/extensyvs/{fresh}/prep/confirm", headers=h("bob")).status_code == 409  # the readback is stale
    readback_ok(client, fresh)
    assert client.post(f"/api/extensyvs/{fresh}/prep/confirm", headers=h("bob")).status_code == 200
    assert "Never accept the Zorblax clause" not in mandate_of("bob", fresh).preferences["red_lines"]
def test_an_existing_mandate_is_kept_unless_the_person_changes_it(client, demo, fresh):
    client.put(f"/api/extensyvs/{fresh}/mandates/me", json={"preferences": {"priorities": ["speed"], "red_lines": ["No exclusivity"], "notes": "Keep it simple"},
                                                          "rules": ["Ask me first"], "escalation_thresholds": {"stakes_above": 50000}}, headers=h("bob"))
    start(client, fresh)
    for q in client.get(f"/api/extensyvs/{fresh}/prep", headers=h("bob")).json()["questions"]:
        if q["required"]:
            ans(client, fresh, q["id"], ["cost", "speed", "risk"] if q["type"] == "rank" else "x")
    d = client.post(f"/api/extensyvs/{fresh}/prep/draft", headers=h("bob")).json()["draft"]
    kept = [f for f in d["fields"] if f["source"] == "already in your mandate"]
    assert {f["value"] for f in kept if f["field"] in ("red_line", "rule")} == {"No exclusivity", "Ask me first"} and all(f["accepted"] for f in kept)
    readback_ok(client, fresh)
    client.post(f"/api/extensyvs/{fresh}/prep/confirm", headers=h("bob"))
    m = mandate_of("bob", fresh)
    assert "No exclusivity" in m.preferences["red_lines"] and "Ask me first" in m.rules and m.preferences["notes"].startswith("Keep it simple")
def test_the_ledger_records_that_prep_happened_and_nothing_that_was_said(client, demo, fresh):
    prepare(client, fresh, "bob", never="Never accept the Zorblax clause")
    readback_ok(client, fresh)
    client.post(f"/api/extensyvs/{fresh}/prep/confirm", headers=h("bob"))
    events = client.get(f"/api/extensyvs/{fresh}/ledger", headers=h("alice")).json()
    prepared = next(e for e in events if e["event_type"] == "mandate_prepared")
    assert set(prepared["payload"]) == {"mode", "modes_used", "questions", "answers", "sources", "fields_accepted"}
    assert prepared["payload"]["mode"] == "form" and prepared["payload"]["questions"] >= 6
    assert "Zorblax" not in json.dumps(events) and any(e["event_type"] == "mandate_configured" for e in events)
    assert client.get(f"/api/extensyvs/{fresh}/ledger/verify", headers=h("alice")).json()["ok"] is True
    with session_scope() as s:
        assert not [e for e in s.exec(select(AuditEvent)).all() if "Zorblax" in json.dumps(e.payload)]
def test_once_the_mandate_is_locked_there_is_nothing_left_to_prepare(client, fresh):
    start(client, fresh)
    client.put(f"/api/extensyvs/{fresh}/mandates/me", json={"preferences": {"priorities": ["cost"]}, "rules": []}, headers=h("bob"))
    assert client.post(f"/api/extensyvs/{fresh}/mandates/me/lock", headers=h("bob")).status_code == 200
    assert ans(client, fresh, "never", "x").status_code == 409
    assert client.post(f"/api/extensyvs/{fresh}/prep", json={"mode": "form"}, headers=h("carol")).status_code == 201  # others still can
    assert client.post(f"/api/extensyvs/{fresh}/prep/chat", json={"message": "hi"}, headers=h("bob")).status_code == 409
# ----------------------------------------------------------------------------------------------- structural guards
def test_the_prep_package_has_no_path_to_lock_a_mandate():
    """Promise 2 and the spec: the assistant drafts, the person writes, the person locks. Nothing in `app/prep` or its API
    can call the functions that lock or unlock."""
    forbidden = {"lock_mandate", "lock_all", "_lock_extensyv", "freeze", "unfreeze"}
    for path in [*(APP / "prep").rglob("*.py"), APP / "api" / "prep_api.py"]:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        assert not (names & forbidden), (path.name, names & forbidden)
        assert "locked = True" not in path.read_text(encoding="utf-8-sig")
def test_the_numbers_a_person_types_are_read_the_way_people_write_them():
    assert [stations.parse_number(x) for x in ("250k", "$1.5m", "12 months", "1,200", 7, True, "many")] == [250000, 1_500_000, 12, 1200, 7, None, None]
def test_a_rank_keeps_what_was_said_in_order_and_adds_the_rest():
    q = stations.Question(id="p", type="rank", options=["cost", "speed", "risk"], field="priorities", text="Rank")
    assert stations.normalize(q, "risk, then cost") == ["risk", "cost", "speed"]
    assert stations.normalize(q, ["sp", "cost"]) == ["speed", "cost", "risk"]
