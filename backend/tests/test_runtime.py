"""Runtime behaviour: enforcement, intervention, scheduling, expiry, ledger integrity, WebSocket."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from app import db
from app.demo_data import ACME, MANDATES, extensyv_payload
from app.models import LedgerEvent
from app.runtime import get_runtime
from app.services import messages
from tests.conftest import h, lock_everyone_and_start, pending_cards, wait_card, wait_for
from tests.test_flow import ledger_types, room, wait_card_iteration


def event_types(client, mid, decision_id=None):
    params = {"decision_id": decision_id} if decision_id else {}
    return [e["event_type"] for e in client.get(f"/api/extensyvs/{mid}/ledger", params=params, headers=h("alice")).json()]


# ------------------------------------------------------------------------------------------ constraints
def test_decision_creation_enforces_owner_constraints(client, demo):
    mid = demo["id"]
    base = {"title": "T", "options": [{"label": "Big", "amount": 90000, "term_months": 12}]}
    r = client.post(f"/api/extensyvs/{mid}/decisions", headers=h("alice"), json={**base, "decider_id": "bob"})
    assert r.status_code == 409 and r.json()["violations"][0]["kind"] == "approval_above"  # bob lacks the right
    r = client.post(f"/api/extensyvs/{mid}/decisions", headers=h("alice"),
                    json={"title": "T", "options": [{"label": "Long", "amount": 10, "term_months": 36}]})
    assert r.status_code == 409 and r.json()["violations"][0]["kind"] == "max_term_months"
    r = client.post(f"/api/extensyvs/{mid}/decisions", headers=h("alice"), json={**base, "decider_id": "nobody"})
    assert r.status_code == 422
    r = client.post(f"/api/extensyvs/{mid}/decisions", headers=h("bob"), json=base)
    assert r.status_code == 403  # only the owner adds decisions
    assert client.post(f"/api/extensyvs/{mid}/decisions", headers=h("alice"), json=base).status_code == 201


def test_invalid_constraint_is_rejected_at_creation(client, people):
    payload = extensyv_payload(datetime.now(timezone.utc) + timedelta(hours=1), with_decisions=False)
    payload["constraints"] = [{"kind": "max_amount", "params": {}}]
    assert client.post("/api/extensyvs", json=payload, headers=h("alice")).status_code == 422


def test_amendment_that_breaks_a_constraint_is_rejected_before_admission(client, demo):
    mid, did = demo["id"], demo["decisions"]["Acme renewal"]["id"]
    rt = get_runtime()

    async def attempt(user, amended):
        return await messages.admit_agent(rt, decision_id=did, user_id=user, kind="revision", round=4, content="x",
                                          meta={"ranking": ["acme-18"], "synthesis": True, "amended_option": amended})

    bad = {"label": "Acme — 36 months", "amount": 1000.0, "term_months": 36}
    assert client.portal.call(attempt, "alice", bad) is None
    d = client.get(f"/api/decisions/{did}", headers=h("alice")).json()
    assert len(d["options"]) == 2  # nothing was admitted
    assert any("Rejected before admission" in m["content"] for m in room(client, did))
    assert "constraint_rejected" in event_types(client, mid, did)

    good = {"label": "Acme — 12 months", "amount": 1000.0, "term_months": 12}
    assert client.portal.call(attempt, "alice", good) is not None
    assert len(client.get(f"/api/decisions/{did}", headers=h("alice")).json()["options"]) == 3


def test_agents_cannot_exceed_their_principals_rights(client, demo):
    mid, did = demo["id"], demo["decisions"]["Acme renewal"]["id"]
    rt = get_runtime()

    async def sneaky():  # a consulted agent tries to amend options: only the decider's agent may synthesize
        return await messages.admit_agent(rt, decision_id=did, user_id="bob", kind="revision", round=4, content="x",
                                          meta={"ranking": ["acme-18"], "synthesis": True,
                                                "amended_option": {"label": "Bob's option", "term_months": 6}})

    assert client.portal.call(sneaky) is None
    assert len(client.get(f"/api/decisions/{did}", headers=h("alice")).json()["options"]) == 2
    assert "authority_denied" in event_types(client, mid, did)


def test_informed_participants_are_silent_observers(client, demo):
    mid, did = demo["id"], demo["decisions"]["Acme renewal"]["id"]
    assert client.post(f"/api/extensyvs/{mid}/invite", headers=h("alice"),
                       json={"user_id": "carol", "authority_level": "informed"}).status_code == 200
    lock_everyone_and_start(client, mid)
    wait_card(client, "alice", did)
    speakers = {m["actor_name"] for m in room(client, did) if m["actor_kind"] == "agent"}
    assert "Carol Okafor" not in speakers and {"Alice Chen", "Bob Rivera"} <= speakers
    r = client.post(f"/api/decisions/{did}/messages", headers=h("carol"), json={"content": "hello"})
    assert r.status_code == 403  # informed participants cannot intervene


# ------------------------------------------------------------------------------------------ intervention
def test_frozen_agent_sits_out_and_only_principal_or_owner_can_freeze(client, demo):
    mid, did = demo["id"], demo["decisions"]["Acme renewal"]["id"]
    assert client.post(f"/api/extensyvs/{mid}/agents/alice/freeze", headers=h("carol")).status_code == 403
    assert client.post(f"/api/extensyvs/{mid}/agents/bob/freeze", headers=h("bob")).status_code == 200
    lock_everyone_and_start(client, mid)
    wait_card(client, "alice", did)
    msgs = room(client, did)
    assert not [m for m in msgs if m["actor_name"] == "Bob Rivera" and m["actor_kind"] == "agent"]
    assert any("frozen" in m["content"] for m in msgs)
    assert {"agent_frozen", "authority_denied"} <= set(event_types(client, mid))


def test_mid_run_takeover_halts_the_agents_then_handback_continues(client, demo):
    mid, did = demo["id"], demo["decisions"]["Acme renewal"]["id"]
    get_runtime().settings.step_delay_seconds = 0.15  # slow enough to intervene mid-deliberation
    lock_everyone_and_start(client, mid)
    wait_for(lambda: any(m["kind"] == "proposal" for m in room(client, did)), what="first proposal")
    assert client.post(f"/api/decisions/{did}/takeover", headers=h("bob")).status_code == 403
    assert client.post(f"/api/decisions/{did}/takeover", headers=h("alice")).status_code == 200
    time.sleep(0.6)
    frozen = len(room(client, did))
    time.sleep(0.6)
    d = client.get(f"/api/decisions/{did}", headers=h("alice")).json()
    assert d["phase"] == "takeover" and len(room(client, did)) == frozen  # nobody speaks while she has the floor
    assert not [c for c in pending_cards(client, "alice") if c["decision_id"] == did]

    get_runtime().settings.step_delay_seconds = 0
    r = client.post(f"/api/decisions/{did}/messages", headers=h("alice"),
                    json={"content": "Push for 12 months + exit clause, not 18."})
    assert r.status_code == 201
    assert client.post(f"/api/decisions/{did}/resume", headers=h("alice")).status_code == 200
    card = wait_card(client, "alice", did)
    assert card["card_type"] == "recommendation"
    chosen = next(o for o in card["payload"]["options_shown"] if o["id"] == card["payload"]["recommended_option_id"])
    assert chosen["term_months"] == 12  # the agent's next revision reflects her words


def test_takeover_then_decide_directly_is_ledgered(client, demo):
    mid, did = demo["id"], demo["decisions"]["Logistics consolidation"]["id"]
    lock_everyone_and_start(client, mid)
    wait_card(client, "alice", did)
    assert client.post(f"/api/decisions/{did}/takeover", headers=h("alice")).status_code == 200
    r = client.post(f"/api/decisions/{did}/decide", headers=h("alice"),
                    json={"option_id": "two-carriers", "note": "my call"})
    assert r.status_code == 200 and r.json()["status"] == "decided"
    made = [e for e in client.get(f"/api/extensyvs/{mid}/ledger", headers=h("alice")).json()
            if e["event_type"] == "decision_made"][0]
    assert made["payload"]["via"] == "direct" and made["payload"]["card_shown"] is None


def test_repeated_objections_eventually_fail_the_decision(client, demo):
    mid, did = demo["id"], demo["decisions"]["Logistics consolidation"]["id"]
    get_runtime().settings.max_iterations = 2
    lock_everyone_and_start(client, mid)
    c1 = wait_card(client, "alice", did)
    assert client.post(f"/api/cards/{c1['id']}/respond", headers=h("alice"),
                       json={"response": "object", "note": "no"}).status_code == 200
    c2 = wait_card_iteration(client, "alice", did, 2)
    assert client.post(f"/api/cards/{c2['id']}/respond", headers=h("alice"),
                       json={"response": "object", "note": "still no"}).status_code == 200
    assert client.get(f"/api/decisions/{did}", headers=h("alice")).json()["status"] == "failed"
    assert "decision_failed" in event_types(client, mid, did)
    assert client.post(f"/api/cards/{c2['id']}/respond", headers=h("alice"),
                       json={"response": "approve", "option_id": "consolidate"}).status_code == 409  # already answered


def test_object_requires_a_reason(client, demo):
    mid, did = demo["id"], demo["decisions"]["Logistics consolidation"]["id"]
    lock_everyone_and_start(client, mid)
    c = wait_card(client, "alice", did)
    assert client.post(f"/api/cards/{c['id']}/respond", headers=h("alice"), json={"response": "object"}).status_code == 422


# ------------------------------------------------------------------------------------------ scheduling
def test_scheduler_locks_mandates_and_starts_at_start_time(client, people):
    payload = extensyv_payload(datetime.now(timezone.utc) + timedelta(seconds=1.2))
    m = client.post("/api/extensyvs", json=payload, headers=h("alice")).json()
    assert m["status"] == "setup"
    wait_for(lambda: client.get(f"/api/extensyvs/{m['id']}", headers=h("alice")).json()["status"] == "running",
             what="the scheduler to start the Extensyv")
    types = event_types(client, m["id"])
    assert types.count("mandate_locked") == 3 and "extensyv_started" in types  # unconfigured agents run on defaults
    wait_card(client, "alice")


def test_overdue_decisions_fail_and_the_extensyv_closes(client, people):
    payload = extensyv_payload(datetime.now(timezone.utc) + timedelta(hours=1), with_decisions=False)
    payload["decisions"] = [{**ACME, "deadline": (datetime.now(timezone.utc) + timedelta(seconds=1.5)).isoformat()}]
    m = client.post("/api/extensyvs", json=payload, headers=h("alice")).json()
    for uid, mandate in MANDATES.items():
        client.put(f"/api/extensyvs/{m['id']}/mandates/me", json=mandate, headers=h(uid))
    lock_everyone_and_start(client, m["id"])
    wait_for(lambda: client.get(f"/api/extensyvs/{m['id']}", headers=h("alice")).json()["status"] == "closed",
             what="expiry to close the Extensyv")
    did = m["decision_summaries"][0]["id"] if m["decision_summaries"] else \
        client.get(f"/api/extensyvs/{m['id']}/decisions", headers=h("alice")).json()[0]["id"]
    assert client.get(f"/api/decisions/{did}", headers=h("alice")).json()["status"] == "failed"
    assert pending_cards(client, "alice") == []


# ------------------------------------------------------------------------------------------ ledger integrity
def test_ledger_is_append_only_and_tamper_evident(client, demo):
    mid = demo["id"]
    lock_everyone_and_start(client, mid)
    wait_card(client, "alice", demo["decisions"]["Acme renewal"]["id"])
    assert client.get(f"/api/extensyvs/{mid}/ledger/verify", headers=h("alice")).json()["ok"] is True

    with Session(db.get_engine()) as s:  # the ORM refuses edits and deletes
        ev = s.exec(select(LedgerEvent).where(LedgerEvent.extensyv_id == mid)).first()
        ev.actor_id = "mallory"
        s.add(ev)
        with pytest.raises(RuntimeError, match="append-only"):
            s.commit()
        s.rollback()
        s.delete(ev)
        with pytest.raises(RuntimeError, match="append-only"):
            s.commit()

    from tests.conftest import PG_URL
    # A direct SQL edit (by someone with the owner's credentials: on PostgreSQL the app role may not update the
    # ledger at all) is detected by the hash chain.
    from sqlalchemy import create_engine
    tamper = create_engine(db.normalise_url(PG_URL)) if PG_URL else db.get_engine()
    with tamper.begin() as c:
        c.execute(text("UPDATE ledgerevent SET actor_id='mallory' WHERE seq = "
                       "(SELECT min(seq) FROM ledgerevent WHERE extensyv_id = :m)"), {"m": mid})
    v = client.get(f"/api/extensyvs/{mid}/ledger/verify", headers=h("alice")).json()
    assert v["ok"] is False and v["broken_at"]


def test_cards_are_private_to_their_decider_and_viewing_is_audited(client, demo):
    mid, did = demo["id"], demo["decisions"]["Acme renewal"]["id"]
    lock_everyone_and_start(client, mid)
    card = wait_card(client, "alice", did)
    assert client.get(f"/api/cards/{card['id']}", headers=h("bob")).status_code == 404
    assert pending_cards(client, "bob") == []
    assert client.get(f"/api/cards/{card['id']}", headers=h("alice")).json()["viewed_at"]
    client.get(f"/api/cards/{card['id']}", headers=h("alice"))
    assert event_types(client, mid).count("card_viewed") == 1


def people_org(client) -> str:
    from app.demo_data import DEMO_ORG
    return DEMO_ORG["id"]


def test_non_participants_cannot_see_a_extensyv(client, demo):
    from app.db import session_scope
    from app.services import orgs
    with session_scope() as s:  # Eve is in the same organization but not invited to this Extensyv
        orgs.add_member(s, people_org(client), orgs.ensure_user(s, "eve@acme.example", "Eve", user_id="eve"))
    mid, did = demo["id"], demo["decisions"]["Acme renewal"]["id"]
    for path in (f"/api/extensyvs/{mid}", f"/api/decisions/{did}", f"/api/decisions/{did}/messages",
                 f"/api/extensyvs/{mid}/ledger"):
        assert client.get(path, headers=h("eve")).status_code == 404, path
    assert client.get("/api/extensyvs", headers=h("eve")).json() == []
    assert client.get("/api/extensyvs").status_code == 401


# ------------------------------------------------------------------------------------------ websocket
def test_websocket_pushes_cards_and_accepts_human_posts(client, demo):
    mid, did = demo["id"], demo["decisions"]["Acme renewal"]["id"]
    with client.websocket_connect("/ws", headers=h("alice")) as ws:
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}
        lock_everyone_and_start(client, mid)
        seen = set()
        for _ in range(400):
            ev = ws.receive_json()
            seen.add(ev["type"])
            if ev["type"] == "card_created":
                break
        assert {"message", "decision_updated", "card_created"} <= seen
        ws.send_json({"type": "post", "decision_id": did, "content": "from the socket", "kind": "directive"})
        for _ in range(400):
            ev = ws.receive_json()
            if ev["type"] in ("ack", "error"):
                break
        assert ev["type"] == "ack"
    assert any(m["content"] == "from the socket" and m["actor_kind"] == "human" for m in room(client, did))
    with pytest.raises(Exception):
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()


def test_system_endpoint_reports_llm_and_bus(client, people):
    body = client.get("/api/system", headers=h("alice")).json()
    assert body["llm"]["provider"] == "mock" and body["bus"]["bus"] == "local"
    assert client.get("/health").json() == {"status": "ok"}
