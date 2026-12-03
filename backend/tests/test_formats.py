"""Meeting formats end to end with the offline (mock) LLM: create -> deliberate -> outcome, promotion to a decision,
action items and reminders, effort derivation, and the live-conversation recommendation."""
from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlmodel import select

from app.db import session_scope
from app.demo_data import ACME, MANDATES, extensyv_payload
from app.services import hooks, webhooks
from tests.conftest import h, lock_everyone_and_start, wait_card, wait_for

INVITEES = [{"user_id": "bob", "authority_level": "consulted"}, {"user_id": "carol", "authority_level": "consulted"}]


def create(client, fmt: str, config: dict | None = None, **extra) -> dict:
    body = {"title": f"{fmt} test", "objective": extra.pop("objective", ""), "format": fmt,
            "format_config": config or {}, "invitees": INVITEES,
            "start_time": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(), **extra}
    r = client.post("/api/extensyvs", json=body, headers=h("alice"))
    assert r.status_code == 201, r.text
    m = r.json()
    for uid, mandate in MANDATES.items():
        assert client.put(f"/api/extensyvs/{m['id']}/mandates/me", json=mandate, headers=h(uid)).status_code == 200
    return m


def start(client, mid: str) -> None:
    r = client.post(f"/api/extensyvs/{mid}/start", headers=h("alice"))
    assert r.status_code == 200, r.text


def outcome(client, mid: str, user: str = "alice") -> dict:
    def ready():
        r = client.get(f"/api/extensyvs/{mid}/outcome", headers=h(user))
        return r.json() if r.status_code == 200 else None
    return wait_for(ready, what=f"the outcome of {mid}")


def ledger_types(client, mid: str) -> list[str]:
    return [e["event_type"] for e in client.get(f"/api/extensyvs/{mid}/ledger", headers=h("alice")).json()]


@pytest.fixture
def captured():
    """Collects domain hook events emitted during the test."""
    seen: list[tuple[str, dict]] = []
    fns = {}
    for name in ("live_meeting_requested", "outcome_ready", "extensyv_created"):
        fns[name] = hooks.subscribe(name, lambda _n=name, **data: seen.append((_n, data)))
    yield seen
    for name, fn in fns.items():
        hooks._handlers[name].remove(fn)


# ----------------------------------------------------------------------------------------------- effort, validation
def test_effort_is_derived_from_stakes_and_can_be_set(client, people):
    from app.services.formats import derive_effort
    opts = lambda *a: [{"options": [{"id": f"o{i}", "label": "x", "amount": v} for i, v in enumerate(a)]}]  # noqa: E731
    assert derive_effort("decision", opts(240_000, 300_000)) == "thorough"
    assert derive_effort("decision", opts(10_000, 24_999)) == "fast"
    assert derive_effort("decision", opts(25_000, 100_000)) == "standard"
    assert derive_effort("decision", []) == "standard"
    assert derive_effort("incident", opts(900_000)) == "fast"
    assert derive_effort("prioritization", None, {"items": [{"cost": 260_000}]}) == "thorough"

    start_time = datetime.now(timezone.utc) + timedelta(hours=1)
    demo = client.post("/api/extensyvs", json=extensyv_payload(start_time), headers=h("alice")).json()
    assert demo["format"] == "decision" and demo["effort"] == "thorough" and demo["effort_auto"] is True
    explicit = client.post("/api/extensyvs", json={**extensyv_payload(start_time), "effort": "fast"}, headers=h("alice"))
    assert explicit.json()["effort"] == "fast" and explicit.json()["effort_auto"] is False
    assert client.get(f"/api/extensyvs/{demo['id']}", headers=h("alice")).json()["format_config"] == {}


def test_format_inputs_are_validated(client, people):
    t = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    bad = [
        {"title": "x", "start_time": t, "format": "brainstorm"},  # no problem and no objective
        {"title": "x", "start_time": t, "format": "prioritization", "format_config": {"items": [{"label": "one"}]}},
        {"title": "x", "start_time": t, "format": "prioritization",
         "format_config": {"items": [{"label": "a", "cost": -1}, {"label": "b"}]}},
        {"title": "x", "start_time": t, "format": "alignment", "format_config": {}},
        {"title": "x", "start_time": t, "format": "brainstorm", "format_config": {"problem": "p"},
         "decisions": [ACME]},
        {"title": "x", "start_time": t, "format": "meeting"},
        {"title": "x", "start_time": t, "format": "prioritization",
         "format_config": {"items": [{"label": "a"}, {"label": "b"}], "decider_id": "dana"}},
    ]
    for body in bad:
        assert client.post("/api/extensyvs", json=body, headers=h("alice")).status_code == 422, body
    listed = client.get("/api/formats", headers=h("bob")).json()
    assert {f["name"] for f in listed} >= {"decision", "brainstorm", "status", "prioritization", "alignment", "retro",
                                           "incident", "conversation_prep", "governance"}


# ----------------------------------------------------------------------------------------------- brainstorm
def test_brainstorm_produces_a_deduplicated_shortlist_and_promotes_to_a_decision(client, people, captured):
    m = create(client, "brainstorm", {"problem": "Onboarding new customers takes six weeks"})
    view = client.get(f"/api/extensyvs/{m['id']}/format", headers=h("bob")).json()
    assert view["format"] == "brainstorm" and view["state"] == "waiting" and view["entries"] == []
    start(client, m["id"])
    o = outcome(client, m["id"])
    assert o["kind"] == "shortlist" and o["status"] == "draft"
    options = o["payload"]["options"]
    assert 3 <= len(options) <= 6
    assert len({x["label"] for x in options}) == len(options)  # deduplicated
    pilot = next(x for x in options if x["label"] == "Low-cost pilot")
    assert set(pilot["supporters"]) == {"alice", "bob", "carol"} and len(pilot["idea_ids"]) == 3
    assert all(x["supporters"] for x in options) and any(x["risks"] for x in options)
    entries = client.get(f"/api/extensyvs/{m['id']}/format", headers=h("carol")).json()["entries"]
    ideas = [e for e in entries if e["kind"] == "ideas"]
    assert len(ideas) == 3 and all(e["visibility"] == "public" for e in ideas)  # revealed together
    assert all(2 <= len(e["payload"]["ideas"]) <= 4 for e in ideas)
    assert {e["kind"] for e in entries} >= {"ideas", "critique", "cluster"}
    types = ledger_types(client, m["id"])
    assert "format_started" in types and "outcome_ready" in types
    assert ("outcome_ready", {"extensyv_id": m["id"], "outcome_id": o["id"], "kind": "shortlist"}) in captured

    # only the owner promotes; at least two options are needed
    r = client.post(f"/api/extensyvs/{m['id']}/outcome/promote", headers=h("bob"), json={})
    assert r.status_code == 403
    r = client.post(f"/api/extensyvs/{m['id']}/outcome/promote", headers=h("alice"),
                    json={"option_ids": [options[0]["id"]]})
    assert r.status_code == 422
    r = client.post(f"/api/extensyvs/{m['id']}/outcome/promote", headers=h("alice"),
                    json={"target": "new", "option_ids": [x["id"] for x in options[:3]]})
    assert r.status_code == 201, r.text
    promo = r.json()
    assert promo["extensyv_id"] != m["id"] and [x["label"] for x in promo["decision"]["options"]] == \
        [x["label"] for x in options[:3]]
    new = client.get(f"/api/extensyvs/{promo['extensyv_id']}", headers=h("bob")).json()
    assert new["format"] == "decision" and new["status"] == "running"
    assert {p["user_id"] for p in new["participants"]} == {"alice", "bob", "carol"}
    me = next(p for p in new["participants"] if p["user_id"] == "bob")
    assert me["preferences"] == MANDATES["bob"]["preferences"]  # the same people, the same mandates
    card = wait_card(client, "alice", promo["decision_id"])
    assert card["payload"]["strongest_objection"]
    assert client.get(f"/api/extensyvs/{m['id']}/outcome", headers=h("alice")).json()["payload"]["promotions"][0][
        "decision_id"] == promo["decision_id"]


# ----------------------------------------------------------------------------------------------- status
def test_status_digest_from_posted_updates_and_promoting_a_decision_needed(client, people):
    m = create(client, "status", {"period": "Week 47"})
    r = client.post(f"/api/extensyvs/{m['id']}/updates", headers=h("bob"), json={
        "text": "Finished the vendor shortlist\nblocker: waiting on @carol for the contract review\n"
                "next: send the Q4 forecast\ndecide: hire a contractor or delay the launch",
        "blockers": ["Budget code not approved"]})
    assert r.status_code == 201, r.text
    assert client.post(f"/api/extensyvs/{m['id']}/updates", headers=h("dana"), json={"text": "x"}).status_code == 404
    start(client, m["id"])
    o = outcome(client, m["id"])
    p = o["payload"]
    assert o["kind"] == "digest" and any("vendor shortlist" in x for x in p["highlights"])
    blockers = {b["text"]: b["owner_id"] for b in p["blockers"]}
    assert blockers["waiting on @carol for the contract review"] == "carol"
    assert blockers["Budget code not approved"] == "bob"
    dn = p["decisions_needed"][0]
    assert dn["id"] == "dn-1" and dn["options"] == ["hire a contractor", "delay the launch"] and dn["raised_by"] == "bob"
    proposed = [i for i in o["action_items"] if i["proposed"]]
    assert [i["title"] for i in proposed] == ["send the Q4 forecast"] and proposed[0]["owner_id"] == "bob"
    assert proposed[0]["source"] == "agent" and proposed[0]["due_date"]
    assert {u["user_id"]: u["posted"] for u in p["updates"]} == {"alice": False, "bob": True, "carol": False}

    r = client.post(f"/api/extensyvs/{m['id']}/outcome/promote", headers=h("alice"),
                    json={"target": "same", "item_id": "dn-1"})
    assert r.status_code == 201, r.text
    promo = r.json()
    assert promo["extensyv_id"] == m["id"] and promo["decision"]["title"].startswith("Decide: hire a contractor")
    wait_card(client, "alice", promo["decision_id"])
    assert client.post(f"/api/extensyvs/{m['id']}/outcome/promote", headers=h("alice"),
                       json={"item_id": "dn-9"}).status_code == 422


# ----------------------------------------------------------------------------------------------- prioritization
ITEMS = [
    {"id": "sso", "label": "Single sign-on", "detail": "Reduces security and compliance risk", "cost": 40_000},
    {"id": "speed", "label": "Faster checkout", "detail": "Quick win to deliver this quarter", "cost": 25_000},
    {"id": "flex", "label": "Monthly billing", "detail": "More flexible plans for customers", "cost": 60_000},
    {"id": "cut", "label": "Cheaper hosting", "detail": "Cut the cloud budget", "cost": 10_000},
]


def test_weighted_borda_and_budget_allocation():
    from app.services.formats.prioritization import aggregate
    items = [{"id": "a", "label": "A", "cost": 50}, {"id": "b", "label": "B", "cost": 30},
             {"id": "c", "label": "C", "cost": 40}]
    scores = {"d": {"a": 5, "b": 2, "c": 1}, "x": {"a": 1, "b": 5, "c": 3}, "y": {"a": 2, "b": 5, "c": 4}}
    plain = aggregate(items, scores, decider_id="d", decider_weight=1.0, budget=None)
    assert [r["item_id"] for r in plain["ranked"]] == ["b", "a", "c"] and plain["funded"] == ["b", "a", "c"]
    weighted = aggregate(items, scores, decider_id="d", decider_weight=5.0, budget=80)
    assert [r["item_id"] for r in weighted["ranked"]][0] == "a"  # the decider's weight moves A to the top
    assert weighted["total_cost"] <= 80 and weighted["remaining"] == 80 - weighted["total_cost"]
    assert set(weighted["funded"]) == {"a", "b"}


def test_prioritization_ranks_funds_within_budget_and_the_decider_approves(client, people):
    m = create(client, "prioritization", {"items": ITEMS, "budget": 80_000, "decider_weight": 2})
    assert m["effort"] == "standard"
    start(client, m["id"])
    o = outcome(client, m["id"])
    p = o["payload"]
    assert o["kind"] == "ranking" and o["approver_id"] == "alice" and len(p["ranked"]) == 4
    assert p["total_cost"] <= 80_000 and p["funded"]
    assert all(len(r["reasons"]) == 3 and all(1 <= x["score"] <= 5 for x in r["reasons"]) for r in p["ranked"])
    scores = [e for e in client.get(f"/api/extensyvs/{m['id']}/format", headers=h("bob")).json()["entries"]
              if e["kind"] == "scores"]
    assert len(scores) == 3 and all(len(e["payload"]["scores"]) == 4 for e in scores)
    assert client.post(f"/api/extensyvs/{m['id']}/outcome/approve", headers=h("bob"), json={}).status_code == 403
    r = client.post(f"/api/extensyvs/{m['id']}/outcome/approve", headers=h("alice"), json={"note": "Go"})
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["approved_by"] == "alice"
    assert client.post(f"/api/extensyvs/{m['id']}/outcome/approve", headers=h("alice"), json={}).status_code == 409
    assert client.get(f"/api/extensyvs/{m['id']}", headers=h("alice")).json()["status"] == "closed"
    assert {"outcome_approved", "extensyv_closed"} <= set(ledger_types(client, m["id"]))


# ----------------------------------------------------------------------------------------------- alignment
def test_alignment_questions_answers_and_acknowledgments(client, people):
    m = create(client, "alignment", {"briefing": "We will move all customers to the new platform in an 18-month "
                                                 "programme starting in January."})
    start(client, m["id"])
    o = outcome(client, m["id"])
    qa = o["payload"]["qa"]
    assert o["kind"] == "alignment" and qa and all(q["answer"] is None for q in qa)
    concerns = [q for q in qa if q["type"] == "concern"]
    assert any("18-month" in q["text"] and q["raised_by"] == "bob" for q in concerns)  # bob's 12-month line
    assert set(o["payload"]["pending_acknowledgments"]) == {"alice", "bob", "carol"}
    q = qa[0]
    assert client.post(f"/api/extensyvs/{m['id']}/answers", headers=h("bob"),
                       json={"question_id": q["question_id"], "answer": "x"}).status_code == 403
    assert client.post(f"/api/extensyvs/{m['id']}/answers", headers=h("alice"),
                       json={"question_id": "q-99", "answer": "x"}).status_code == 404
    r = client.post(f"/api/extensyvs/{m['id']}/answers", headers=h("alice"),
                    json={"question_id": q["question_id"], "answer": "Budget is $1.2M, approved by the board."})
    assert r.status_code == 200, r.text
    assert next(x for x in r.json()["payload"]["qa"] if x["question_id"] == q["question_id"])["answer"]
    assert client.post(f"/api/extensyvs/{m['id']}/acknowledge", headers=h("bob"),
                       json={"status": "understood"}).status_code == 200
    assert client.post(f"/api/extensyvs/{m['id']}/acknowledge", headers=h("carol"),
                       json={"status": "disagree"}).status_code == 422  # say why
    r = client.post(f"/api/extensyvs/{m['id']}/acknowledge", headers=h("carol"),
                    json={"status": "disagree", "note": "No exit path is defined."})
    p = r.json()["payload"]
    assert p["pending_acknowledgments"] == ["alice"] and not p["aligned"]
    assert any(c["source"] == "disagreement" and c["user_id"] == "carol" for c in p["open_concerns"])
    assert {"question_answered", "briefing_acknowledged"} <= set(ledger_types(client, m["id"]))


# ----------------------------------------------------------------------------------------------- retro
def test_retro_clusters_themes_and_proposes_action_items(client, people):
    m = create(client, "retro", {"period": "Q3"})
    client.post(f"/api/extensyvs/{m['id']}/updates", headers=h("carol"),
                json={"text": "+ Legal review was fast\n- Contract review started late\n> Start contract review at kickoff"})
    start(client, m["id"])
    o = outcome(client, m["id"])
    themes = o["payload"]["themes"]
    assert o["kind"] == "retro" and themes["went_well"] and themes["went_badly"] and themes["change"]
    review = next(t for t in themes["change"] if t["label"] == "Start contract review at kickoff")
    assert "carol" in review["supporters"]
    proposed = [i for i in o["action_items"] if i["proposed"]]
    assert 1 <= len(proposed) <= 3 and all(i["source"] == "agent" for i in proposed)


# ----------------------------------------------------------------------------------------------- incident
def test_incident_skips_to_the_card_after_the_reveal(client, people):
    m = create(client, "incident", decisions=[ACME])
    assert m["effort"] == "fast"
    decision = client.get(f"/api/extensyvs/{m['id']}/decisions", headers=h("alice")).json()[0]
    deadline = datetime.fromisoformat(decision["deadline"].replace("Z", "+00:00"))
    assert deadline - datetime.fromisoformat(m["start_time"].replace("Z", "+00:00")) == timedelta(minutes=60)
    lock_everyone_and_start(client, m["id"])
    card = wait_card(client, "alice", decision["id"])
    assert card["payload"]["strongest_objection"]
    msgs = client.get(f"/api/decisions/{decision['id']}/messages", headers=h("alice")).json()
    kinds = {x["kind"] for x in msgs if x["actor_kind"] == "agent"}
    assert kinds == {"proposal"}
    assert any("Incident mode" in x["content"] for x in msgs)


# ----------------------------------------------------------------------------------------------- conversation prep
def test_conversation_prep_keeps_talking_points_private_and_requests_a_live_conversation(client, people, captured):
    m = create(client, "conversation_prep", {"kind": "feedback", "topic": "How the vendor review went"})
    start(client, m["id"])
    o = outcome(client, m["id"])
    p = o["payload"]
    assert o["kind"] == "agenda" and 15 <= p["suggested_minutes"] <= 30 and p["ground_rules"]
    shared = repr(p).lower()
    for mandate in MANDATES.values():
        assert mandate["preferences"]["notes"].lower() not in shared
        for line in mandate["preferences"]["red_lines"]:
            assert line.lower() not in shared
    bob_view = client.get(f"/api/extensyvs/{m['id']}/format", headers=h("bob")).json()["entries"]
    points = [e for e in bob_view if e["kind"] == "talking_points"]
    assert [e["user_id"] for e in points] == ["bob"] and points[0]["visibility"] == "private"
    assert "12 months" in points[0]["content"]  # bob's own red line, only for him
    alice_view = client.get(f"/api/extensyvs/{m['id']}/format", headers=h("alice")).json()["entries"]
    assert [e["user_id"] for e in alice_view if e["kind"] == "talking_points"] == ["alice"]
    live = [d for n, d in captured if n == "live_meeting_requested" and d["extensyv_id"] == m["id"]]
    assert live and live[0]["decision_id"] is None and set(live[0]["attendee_ids"]) == {"alice", "bob", "carol"}
    assert live[0]["suggested_minutes"] == p["suggested_minutes"] and live[0]["agenda"]

    assert client.post(f"/api/extensyvs/{m['id']}/notes", headers=h("bob"), json={"notes": "x"}).status_code == 403
    r = client.post(f"/api/extensyvs/{m['id']}/notes", headers=h("alice"), json={
        "notes": "Agreed to share review drafts earlier.",
        "action_items": [{"title": "Share the next review draft by Friday", "owner_id": "bob"}]})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["payload"]["notes"][0]["text"] == "Agreed to share review drafts earlier."
    item = next(i for i in out["action_items"] if i["title"] == "Share the next review draft by Friday")
    assert item["owner_id"] == "bob" and not item["proposed"] and item["source"] == "human"


# ----------------------------------------------------------------------------------------------- action items
def test_action_items_api_permissions_and_mine(client, people):
    m = create(client, "status")
    base = f"/api/extensyvs/{m['id']}/action-items"
    r = client.post(base, headers=h("alice"), json={"title": "Draft the plan", "owner_id": "bob",
                                                    "due_date": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()})
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["owner_id"] == "bob" and item["owner_name"] == "Bob Rivera" and not item["proposed"]
    assert client.post(base, headers=h("alice"), json={"title": "x", "owner_id": "nobody"}).status_code == 422
    assert client.get(base, headers=h("dana")).status_code == 404  # not a participant
    mine = client.get("/api/action-items", params={"mine": "true"}, headers=h("bob")).json()
    assert [i["id"] for i in mine] == [item["id"]] and mine[0]["extensyv_title"] == m["title"]
    assert client.get("/api/action-items", params={"mine": "true"}, headers=h("carol")).json() == []
    assert client.get("/api/action-items", params={"status": "bogus"}, headers=h("bob")).status_code == 422
    url = f"/api/action-items/{item['id']}"
    assert client.patch(url, headers=h("bob"), json={"status": "in_progress"}).json()["status"] == "in_progress"
    assert client.patch(url, headers=h("bob"), json={"title": "Mine now"}).status_code == 403  # assignee: status only
    assert client.patch(url, headers=h("carol"), json={"status": "done"}).status_code == 403
    assert client.patch(url, headers=h("dana"), json={"status": "done"}).status_code == 404
    r = client.patch(url, headers=h("alice"), json={"title": "Draft the Q1 plan", "owner_id": "carol", "due_date": None})
    assert r.status_code == 200 and r.json()["owner_id"] == "carol" and r.json()["due_date"] is None
    assert client.get(f"{base}?status=in_progress", headers=h("alice")).json()[0]["title"] == "Draft the Q1 plan"

    from app.services import actions
    with session_scope() as s:
        proposed = actions.create(s, extensyv_id=m["id"], title="Agent idea", created_by="agent:bob", source="agent",
                                  proposed=True)
        pid = proposed.id
    assert client.patch(f"/api/action-items/{pid}", headers=h("alice"), json={"proposed": False}).json()["proposed"] is False
    assert "action_item_updated" in ledger_types(client, m["id"])


def test_due_and_overdue_reminders_once_per_item_per_day(client, people):
    from app.models import ActionItemReminder, EmailOutbox, WebhookDelivery
    from app.services import actions
    from app.services.formats import reminders
    webhooks.http_factory = lambda: httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(204)))
    try:
        assert client.post("/api/org/webhooks", headers=h("alice"), json={
            "kind": "generic", "url": "https://hooks.internal.test/due", "events": ["action_item_due"]}).status_code == 201
        m = create(client, "status")
        now = datetime.now(timezone.utc)
        with session_scope() as s:
            soon = actions.create(s, extensyv_id=m["id"], title="Due soon", created_by="alice", owner_id="bob",
                                  due_date=now + timedelta(hours=5)).id
            late = actions.create(s, extensyv_id=m["id"], title="Overdue", created_by="alice",
                                  due_date=now - timedelta(days=1)).id
            actions.create(s, extensyv_id=m["id"], title="Later", created_by="alice", owner_id="bob",
                           due_date=now + timedelta(days=5))
            actions.create(s, extensyv_id=m["id"], title="Proposed", created_by="agent:bob", source="agent",
                           proposed=True, due_date=now + timedelta(hours=1))
            done = actions.create(s, extensyv_id=m["id"], title="Done", created_by="alice", owner_id="bob",
                                  due_date=now - timedelta(hours=1))
            actions.update(s, done.id, "alice", status="done")
        assert reminders.run(now) == 2
        assert reminders.run(now) == 0  # once per item per day
        assert reminders.run(now + timedelta(days=1)) == 2  # still due/overdue the next day: reminded again
        with session_scope() as s:
            rows = s.exec(select(ActionItemReminder).where(ActionItemReminder.extensyv_id == m["id"])).all()
            kinds = {(r.action_item_id, r.day): r.kind for r in rows}
            assert kinds[(soon, now.date().isoformat())] == "due_soon"
            assert kinds[(late, now.date().isoformat())] == "overdue"
            mails = [e for e in s.exec(select(EmailOutbox)).all() if e.subject.startswith("Action item")]
            assert {e.to_email for e in mails} == {"bob@acme.example", "alice@acme.example"}  # owner, else Extensyv owner
            deliveries = s.exec(select(WebhookDelivery).where(WebhookDelivery.event == "action_item_due")).all()
            assert len(deliveries) == 4
    finally:
        webhooks.http_factory = None


def test_agents_propose_action_items_through_the_mcp_tool(client, people):
    from app.agents import tools_formats
    from app.agents.agent_token import AgentScope
    from app.agents.mcp_tools import ToolError, current_scope
    m = create(client, "status")
    token = current_scope.set(AgentScope(people["org_id"], m["id"], f"format-{m['id']}", "bob", 2**31))
    try:
        out = tools_formats.propose_action_item("Book the vendor call", "Before Friday", owner_name="Carol",
                                                due_in_days=3)
        assert out["proposed"] and out["owner_id"] == "carol"
        with pytest.raises(ToolError):
            tools_formats.propose_action_item("x", owner_name="Dana")  # not a participant
        assert tools_formats.format_context()["extensyv"]["format"] == "status"
    finally:
        current_scope.reset(token)
    token = current_scope.set(AgentScope(people["org_id"], m["id"], "d", "dana", 2**31))
    try:
        with pytest.raises(ToolError):
            tools_formats.propose_action_item("Sneaky")  # dana is not a participant
    finally:
        current_scope.reset(token)
    items = client.get(f"/api/extensyvs/{m['id']}/action-items", headers=h("alice")).json()
    assert [(i["title"], i["proposed"], i["source"], i["created_by"]) for i in items] == \
        [("Book the vendor call", True, "agent", "agent:bob")]


# ----------------------------------------------------------------------------------------------- live conversation
def test_interpersonal_conflict_flag_requests_a_live_conversation(client, demo, captured):
    mid, acme = demo["id"], demo["decisions"]["Acme renewal"]
    bob = {**MANDATES["bob"], "preferences": {**MANDATES["bob"]["preferences"],
                                              "notes": "There is real tension between me and Alice about this vendor."}}
    assert client.put(f"/api/extensyvs/{mid}/mandates/me", json=bob, headers=h("bob")).status_code == 200
    lock_everyone_and_start(client, mid)
    wait_card(client, "alice", acme["id"])
    live = [d for n, d in captured if n == "live_meeting_requested" and d["decision_id"] == acme["id"]]
    assert live and "bob" in live[0]["attendee_ids"] and "alice" in live[0]["attendee_ids"]
    assert 15 <= live[0]["suggested_minutes"] <= 30 and live[0]["agenda"][0] == "Decide: Acme renewal"
    msgs = client.get(f"/api/decisions/{acme['id']}/messages", headers=h("bob")).json()
    assert any(x["metadata"].get("live_conversation") for x in msgs if x["actor_kind"] == "system")
    assert "live_meeting_requested" in ledger_types(client, mid)


def test_repeated_objections_after_a_second_iteration_recommend_a_live_conversation(client, demo, captured):
    mid, acme = demo["id"], demo["decisions"]["Acme renewal"]
    lock_everyone_and_start(client, mid)
    card = wait_card(client, "alice", acme["id"])
    assert not [d for n, d in captured if n == "live_meeting_requested"]  # first iteration: no recommendation
    r = client.post(f"/api/cards/{card['id']}/respond", headers=h("alice"),
                    json={"response": "object", "note": "Please look at this again."})
    assert r.status_code == 200
    wait_for(lambda: [d for n, d in captured if n == "live_meeting_requested" and d["decision_id"] == acme["id"]],
             what="a live meeting request")
    live = next(d for n, d in captured if n == "live_meeting_requested")
    assert "objections repeat" in live["reason"]


# --------------------------------------------------------------------------- input that arrives mid-pass
def _posted(client, mid: str) -> dict[str, bool]:
    return {u["user_id"]: u["posted"] for u in outcome(client, mid)["payload"]["updates"]}


def test_an_update_that_lands_during_a_pass_is_folded_into_a_second_pass(client, people, monkeypatch):
    """A pass reads its input at the start and writes the digest minutes later. A post in between is invisible to
    it, and used to stay invisible: the digest said "nobody has posted" while the post sat in the feed."""
    from app.services.formats import engine as fmt_engine
    m = create(client, "status", {"period": "Week 48"})
    start(client, m["id"])
    assert _posted(client, m["id"])["bob"] is False  # the first digest, from before anyone posted

    real = fmt_engine.run
    passes = {"n": 0}

    async def run_then_someone_posts(rt, extensyv_id):  # noqa: ANN001
        passes["n"] += 1
        await real(rt, extensyv_id)  # this pass read its input before the post below existed
        if passes["n"] == 1:
            fmt_engine.add_entry(extensyv_id, "bob", "update", "Shipped the billing export.",
                                 {"text": "Shipped the billing export.", "blockers": []}, actor_kind="human")

    monkeypatch.setattr(fmt_engine, "run", run_then_someone_posts)
    assert client.post(f"/api/extensyvs/{m['id']}/format/run", headers=h("alice")).status_code == 200
    wait_for(lambda: passes["n"] >= 2, what="the pass to run a second time")
    assert _posted(client, m["id"])["bob"] is True  # the second pass folded the post in
    assert passes["n"] == 2  # and only one extra pass: the check does not loop


def test_a_post_during_a_pass_says_it_is_queued_instead_of_claiming_it_is_in_the_digest(client, people, monkeypatch):
    from app.services.formats import engine as fmt_engine
    m = create(client, "status", {"period": "Week 48"})
    start(client, m["id"])
    outcome(client, m["id"])

    gate, real, passes = threading.Event(), fmt_engine.run, {"n": 0}

    async def slow_run(rt, extensyv_id):  # noqa: ANN001
        passes["n"] += 1
        if passes["n"] == 1:
            await asyncio.to_thread(gate.wait, 10)
        await real(rt, extensyv_id)

    monkeypatch.setattr(fmt_engine, "run", slow_run)
    assert client.post(f"/api/extensyvs/{m['id']}/format/run", headers=h("alice")).status_code == 200
    wait_for(lambda: passes["n"] >= 1, what="the pass to start")
    try:
        r = client.post(f"/api/extensyvs/{m['id']}/updates", headers=h("bob"), json={"text": "Shipped the export."})
        assert r.status_code == 201 and r.json()["queued"] is True
    finally:
        gate.set()
    wait_for(lambda: passes["n"] >= 2, what="the queued pass to run")
    assert _posted(client, m["id"])["bob"] is True
    # with nothing running, the same post is reported as folded in, not queued
    r = client.post(f"/api/extensyvs/{m['id']}/updates", headers=h("carol"), json={"text": "Review queue is clear."})
    assert r.status_code == 201 and r.json()["queued"] is False


def test_a_running_job_row_does_not_hide_a_finished_digest(client, people):
    """The state chip said "running" whenever a job row existed, and the page only offers the outcome on
    outcome_ready, so a worker that died mid-pass left a finished digest with no way to open it."""
    from app.models import Job
    from app.util import utcnow

    m = create(client, "status", {"period": "Week 48"})
    start(client, m["id"])
    outcome(client, m["id"])
    with session_scope() as s:  # a pass claimed by a worker that then stopped: the lease is still valid
        s.add(Job(kind="format", decision_id=m["id"], status="running", lease_owner="gone",
                  lease_expires_at=utcnow() + timedelta(hours=1)))
        s.commit()
    v = client.get(f"/api/extensyvs/{m['id']}/format", headers=h("alice")).json()
    assert v["state"] == "outcome_ready" and v["outcome"] is not None


def test_an_agent_that_returns_nothing_says_so_instead_of_going_silent(client, people, monkeypatch):
    """Three critique calls, no entries, no note: the room cannot tell "nothing to add" from "the agent is broken"."""
    from app.agents.format_schemas import CritiqueOutput
    from app.runtime import get_runtime

    station = get_runtime().stations.formats["critique"]

    async def empty(task, ctx):  # noqa: ANN001
        return CritiqueOutput()

    monkeypatch.setattr(station, "run", empty)
    m = create(client, "brainstorm", {"problem": "Cut onboarding time"})
    start(client, m["id"])
    outcome(client, m["id"])
    entries = client.get(f"/api/extensyvs/{m['id']}/format", headers=h("alice")).json()["entries"]
    notes = [e for e in entries if e["actor_kind"] == "system" and e["payload"].get("empty")]
    assert notes and all("had nothing to add" in e["content"] for e in notes)
