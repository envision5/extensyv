"""Ask about this card: the clerk reads the record, answers with citations, and changes nothing."""
from __future__ import annotations

import json

from sqlmodel import select

from app import crypto, tenancy
from app.db import session_scope
from app.inquiry import record
from app.inquiry.record import AskScope
from app.models import CardInquiry
from tests.conftest import h, lock_everyone_and_start, wait_card


def _started_card(client, demo) -> dict:
    lock_everyone_and_start(client, demo["id"])
    return wait_card(client, "alice", demo["decisions"]["Acme renewal"]["id"])


def test_the_clerk_answers_from_the_record_and_cites_it(client, demo):
    card = _started_card(client, demo)
    assert client.get(f"/api/cards/{card['id']}/ask", headers=h("alice")).json()["messages"] == []

    r = client.post(f"/api/cards/{card['id']}/ask", json={"message": "Why do the agents disagree?"},
                    headers=h("alice"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert [m["role"] for m in body["messages"]] == ["you", "clerk"]
    answer = body["messages"][1]
    assert answer["text"].strip()
    assert "card" in answer["citations"], answer["citations"]  # every answer points at the card
    assert answer["read"], "the clerk says what it read"
    assert body["turn_count"] == 1

    # it survives a reload, and the next question sees the first one
    again = client.get(f"/api/cards/{card['id']}/ask", headers=h("alice")).json()
    assert again["turn_count"] == 1 and again["messages"][0]["text"] == "Why do the agents disagree?"
    r2 = client.post(f"/api/cards/{card['id']}/ask", json={"message": "What does the ledger record?"},
                     headers=h("alice"))
    assert r2.status_code == 200, r2.text
    assert [m["role"] for m in r2.json()["messages"]] == ["you", "clerk", "you", "clerk"]


def test_the_conversation_is_sealed_and_only_its_owner_can_read_it(client, demo):
    card = _started_card(client, demo)
    assert client.post(f"/api/cards/{card['id']}/ask", json={"message": "What is the strongest objection?"},
                       headers=h("alice")).status_code == 200
    with tenancy.as_tenant("acme-org"), session_scope() as s:
        row = s.exec(select(CardInquiry).where(CardInquiry.card_id == card["id"])).first()
        assert row is not None and row.user_id == "alice" and row.turn_count == 1
        assert crypto.is_sealed(row.transcript_sealed)  # the question and the answer are not readable at rest
        assert "strongest objection" not in json.dumps(row.transcript_sealed).lower()

    assert client.get(f"/api/cards/{card['id']}/ask", headers=h("bob")).status_code == 404
    assert client.post(f"/api/cards/{card['id']}/ask", json={"message": "and?"}, headers=h("bob")).status_code == 404


def test_clearing_the_conversation_leaves_the_card_alone(client, demo):
    card = _started_card(client, demo)
    client.post(f"/api/cards/{card['id']}/ask", json={"message": "What happens if I approve?"}, headers=h("alice"))
    assert client.delete(f"/api/cards/{card['id']}/ask", headers=h("alice")).status_code == 200
    assert client.get(f"/api/cards/{card['id']}/ask", headers=h("alice")).json()["messages"] == []
    still_there = client.get(f"/api/cards/{card['id']}", headers=h("alice"))
    assert still_there.status_code == 200 and still_there.json()["status"] == "pending"


def test_an_empty_or_oversized_question_is_refused(client, demo):
    card = _started_card(client, demo)
    assert client.post(f"/api/cards/{card['id']}/ask", json={"message": "  "}, headers=h("alice")).status_code == 422
    assert client.post(f"/api/cards/{card['id']}/ask", json={"message": "x" * 2001},
                       headers=h("alice")).status_code == 422


def test_the_record_tools_can_read_but_never_write():
    """The surface is read-only by construction: no tool approves, objects, takes over or posts."""
    names = set(record.TOOLS)
    assert {"card", "decision", "discussion", "ledger", "documents", "read_document", "mandate", "precedents",
            "constraints", "costs", "related"} == names
    for forbidden in ("approve", "object", "takeover", "decide", "post", "vote", "sign"):
        assert forbidden not in names
    # and an unknown tool is an error the model is told about, not an action
    scope = AskScope("acme-org", "m", "d", "c", "alice")
    assert "error" in record.run("approve", scope, {"option_id": "x"})


def test_a_card_from_another_person_is_not_on_this_record(client, demo):
    """The record layer refuses a card that is not the asker's, even with a scope that names it."""
    card = _started_card(client, demo)
    wrong = AskScope("acme-org", card["extensyv_id"], card["decision_id"], card["id"], "bob")
    assert "error" in record.run("card", wrong, {})
    right = AskScope("acme-org", card["extensyv_id"], card["decision_id"], card["id"], "alice")
    assert record.run("card", right, {})["ref"] == "card"


def test_a_conversation_is_exported_with_its_person_and_erased_with_them(client, demo):
    """The questions a person asked are theirs: in their export, and gone when they are."""
    from app.models import CardInquiry
    with tenancy.as_tenant("acme-org"), session_scope() as s:
        s.add(CardInquiry(org_id="acme-org", extensyv_id=demo["id"], card_id="c-x", decision_id="d-x", user_id="bob",
                          turn_count=1,
                          transcript_sealed=crypto.seal("bob", json.dumps([{"role": "you", "text": "What is at stake?"}]))))
        s.commit()

    exported = client.get("/api/me/export", headers=h("bob")).json()
    assert exported["card_inquiries"][0]["turns"][0]["text"] == "What is at stake?"

    assert client.post("/api/org/members/bob/erase", headers=h("alice")).status_code == 200
    with tenancy.as_tenant("acme-org"), session_scope() as s:
        assert s.exec(select(CardInquiry).where(CardInquiry.user_id == "bob")).first() is None


def test_what_the_harness_read_is_named_for_a_person_not_for_the_protocol():
    """A harness turn reports MCP tool names and raw payloads; the panel shows "the ledger (21 events)" instead."""
    from app.inquiry.agent import _harness_reads

    steps = [
        {"kind": "thinking", "text": "look at the ledger"},
        {"kind": "tool_result", "tool": "mcp__extensyv__get_ledger",
         "output": json.dumps({"count": 21, "events": [{"seq": 1}]})},
        {"kind": "tool_result", "tool": "mcp__extensyv__get_card", "output": json.dumps({"ref": "card"})},
        {"kind": "tool_result", "tool": "mcp__extensyv__get_ledger",
         "output": json.dumps({"count": 21, "events": [{"seq": 1}]})},  # read twice, said once
        {"kind": "tool_result", "tool": "mcp__extensyv__search_documents", "output": json.dumps([{"chunk": 1}, {"chunk": 2}]),
         "error": True},
    ]
    reads = _harness_reads(steps)
    assert [(r.tool, r.summary) for r in reads] == [
        ("the ledger", "21 events"), ("the card", "read"), ("the documents", "failed")]
    assert all("mcp__" not in r.tool and "{" not in r.tool + r.summary for r in reads)
