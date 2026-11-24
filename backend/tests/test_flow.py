"""End-to-end through the HTTP API with the offline (mock) LLM provider: the core loop."""
from __future__ import annotations

from tests.conftest import h, lock_everyone_and_start, pending_cards, wait_card, wait_for


def room(client, decision_id):
    return client.get(f"/api/decisions/{decision_id}/messages", headers=h("alice")).json()


def ledger_types(client, meenoe_id):
    return [e["event_type"] for e in client.get(f"/api/meenoes/{meenoe_id}/ledger", headers=h("alice")).json()]


def test_mandates_are_private_and_lock_flow(client, demo):
    mid = demo["id"]
    as_bob = client.get(f"/api/meenoes/{mid}", headers=h("bob")).json()
    people = {p["user_id"]: p for p in as_bob["participants"]}
    assert "preferences" in people["bob"] and "preferences" not in people["alice"]  # others' mandates are private

    lock_everyone_and_start(client, mid)
    types = ledger_types(client, mid)
    assert types.count("mandate_locked") == 3 and "meenoe_locked" in types and "meenoe_started" in types

    r = client.put(f"/api/meenoes/{mid}/mandates/me", json={"preferences": {}}, headers=h("bob"))
    assert r.status_code == 409  # locked mandates cannot change


def test_without_intervention_agents_split_and_decider_gets_a_disagreement_card(client, demo):
    mid, acme = demo["id"], demo["decisions"]["Acme renewal"]
    lock_everyone_and_start(client, mid)
    card = wait_card(client, "alice", acme["id"])
    assert card["card_type"] == "disagreement"
    assert card["payload"]["strongest_objection"]  # the red team is always present
    assert {f["option_id"] for f in card["payload"]["factions"]} == {"acme-18", "beta-12"}

    msgs = room(client, acme["id"])
    kinds = [m["kind"] for m in msgs if m["actor_kind"] != "system"]
    assert kinds.index("proposal") < kinds.index("evidence") < kinds.index("objection") < kinds.index("revision")
    assert all(m["kind"] != "position" for m in msgs)  # round-0 positions stay sealed
    seqs = [m["seq"] for m in msgs]
    assert seqs == sorted(seqs)


def wait_card_iteration(client, user, decision_id, iteration):
    def find():
        for c in pending_cards(client, user):
            if c["decision_id"] == decision_id and c["iteration"] == iteration:
                return c
    return wait_for(find, what=f"card for iteration {iteration}")


def test_takeover_directive_handback_then_object_then_approve(client, demo):
    """The guide's demo: intervene -> agents reflect it -> adversarial card -> object -> revised card -> approve."""
    mid, acme = demo["id"], demo["decisions"]["Acme renewal"]
    did = acme["id"]
    lock_everyone_and_start(client, mid)
    first = wait_card(client, "alice", did)
    assert first["card_type"] == "disagreement"

    # Alice takes over from the card and tells her agent what she wants.
    r = client.post(f"/api/cards/{first['id']}/respond", headers=h("alice"),
                    json={"response": "takeover", "note": "Push for 12 months + exit clause, not 18."})
    assert r.status_code == 200, r.text
    d = client.get(f"/api/decisions/{did}", headers=h("alice")).json()
    assert d["phase"] == "takeover" and d["takeover_by"] == "alice"

    assert client.post(f"/api/decisions/{did}/resume", headers=h("alice")).status_code == 200
    second = wait_card_iteration(client, "alice", did, 2)
    assert second["card_type"] == "recommendation"
    p = second["payload"]
    rec = next(o for o in p["options_shown"] if o["id"] == p["recommended_option_id"])
    assert rec["amended"] is True and rec["term_months"] == 12 and rec["exit_clause"] is True  # reflects the directive
    assert "amendment" in p["strongest_objection"].lower()  # adversarial: names what is NOT yet true
    assert p["escalations"] and p["escalations"][0]["user_id"] == "bob"
    assert [a["id"] for a in p["options"]] == ["approve", "object", "takeover"]

    # Alice cannot approve yet: legal sign-off is a constraint, enforced by the runtime.
    blocked = client.post(f"/api/cards/{second['id']}/respond", headers=h("alice"), json={"response": "approve"})
    assert blocked.status_code == 409 and "legal" in blocked.json()["detail"].lower()
    assert client.get(f"/api/decisions/{did}", headers=h("alice")).json()["status"] != "decided"

    # Object: the decision goes back to the agents with her reason.
    r = client.post(f"/api/cards/{second['id']}/respond", headers=h("alice"),
                    json={"response": "object", "note": "12 months or walk."})
    assert r.status_code == 200
    third = wait_card_iteration(client, "alice", did, 3)
    p3 = third["payload"]
    rec3 = next(o for o in p3["options_shown"] if o["id"] == p3["recommended_option_id"])
    assert "walk away" in rec3["label"]  # the objection was reflected in a revised option

    # Wrong people cannot sign off; the legal role can.
    assert client.post(f"/api/decisions/{did}/signoffs", headers=h("bob"), json={"role": "legal"}).status_code == 403
    assert client.post(f"/api/decisions/{did}/signoffs", headers=h("carol"), json={"role": "legal"}).status_code == 201

    ok = client.post(f"/api/cards/{third['id']}/respond", headers=h("alice"),
                     json={"response": "approve", "note": "Go."})
    assert ok.status_code == 200, ok.text
    done = client.get(f"/api/decisions/{did}", headers=h("alice")).json()
    assert done["status"] == "decided" and done["chosen_option_id"] == p3["recommended_option_id"]
    assert done["commitment"]["committed_by"] == "alice"

    # The ledger holds the exact card Alice saw.
    events = client.get(f"/api/meenoes/{mid}/ledger", params={"decision_id": did}, headers=h("alice")).json()
    made = next(e for e in events if e["event_type"] == "decision_made")
    assert made["payload"]["card_shown"]["card"]["strongest_objection"] == p3["strongest_objection"]
    assert made["payload"]["note"] == "Go." and made["payload"]["signoffs"] == ["legal"]
    types = [e["event_type"] for e in events]
    for needed in ("decision_created", "card_shown", "human_intervention", "takeover_started", "handback",
                   "card_response", "option_amended", "signoff_recorded", "commit_blocked", "decision_made"):
        assert needed in types, needed
    assert client.get(f"/api/meenoes/{mid}/ledger/verify", headers=h("alice")).json()["ok"] is True


def test_non_decider_cannot_close_a_decision(client, demo):
    mid, acme = demo["id"], demo["decisions"]["Acme renewal"]
    lock_everyone_and_start(client, mid)
    card = wait_card(client, "alice", acme["id"])
    r = client.post(f"/api/cards/{card['id']}/respond", headers=h("bob"),
                    json={"response": "approve", "option_id": "beta-12"})
    assert r.status_code == 403
    r = client.post(f"/api/decisions/{acme['id']}/decide", headers=h("bob"), json={"option_id": "beta-12"})
    assert r.status_code == 403
    assert client.get(f"/api/decisions/{acme['id']}", headers=h("alice")).json()["status"] != "decided"
    denied = [e for e in client.get(f"/api/meenoes/{mid}/ledger", headers=h("alice")).json()
              if e["event_type"] == "authority_denied"]
    assert len(denied) >= 2


def test_logistics_vote_runs_in_parallel_and_meenoe_closes_when_all_decided(client, demo):
    mid = demo["id"]
    lock_everyone_and_start(client, mid)
    logi = demo["decisions"]["Logistics consolidation"]
    card = wait_card(client, "alice", logi["id"])
    choice = card["payload"]["options"][0]["option_id"]
    r = client.post(f"/api/cards/{card['id']}/respond", headers=h("alice"),
                    json={"response": "approve", "option_id": choice})
    assert r.status_code == 200, r.text  # a vote needs no legal sign-off
    acme_card = wait_card(client, "alice", demo["decisions"]["Acme renewal"]["id"])
    assert client.get(f"/api/meenoes/{mid}", headers=h("alice")).json()["status"] == "running"
    client.post(f"/api/decisions/{acme_card['decision_id']}/signoffs", headers=h("carol"), json={"role": "legal"})
    opt = acme_card["payload"]["options"][0]["option_id"]
    assert client.post(f"/api/cards/{acme_card['id']}/respond", headers=h("alice"),
                       json={"response": "approve", "option_id": opt}).status_code == 200
    assert wait_for(lambda: client.get(f"/api/meenoes/{mid}", headers=h("alice")).json()["status"] == "closed")
    assert "meenoe_closed" in ledger_types(client, mid)
