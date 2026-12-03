"""What a card says about the mandates behind it.

Agents with nothing to defend rank alike, so a room of defaults looks like consensus. The card says how many positions
a person wrote (`basis`), the lock events say what each mandate was when it was locked, and the explanation of the
agreement figure says so when any position was not written. Only the state is exposed, never the content.
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from sqlmodel import select
from app.db import session_scope
from app.demo_data import MANDATES, extensyv_payload
from app.measure import insights
from app.models import LedgerEvent, Mandate
from app.services import mandate_basis
from tests.conftest import h, wait_card


def _m(**kw) -> Mandate:
    return Mandate(extensyv_id="m", user_id="u", **kw)


def test_the_three_states_are_checkable_facts_not_a_judgement_of_quality():
    assert mandate_basis.state(_m()) == "default"
    assert mandate_basis.state(_m(configured=True)) == "empty"
    assert mandate_basis.state(_m(configured=True, preferences={"priorities": ["  "], "red_lines": [""], "notes": " "})) == "empty"
    assert mandate_basis.state(_m(configured=True, preferences={"red_lines": ["no auto-renewal"]})) == "written"
    assert mandate_basis.state(_m(configured=True, rules=["ask me above 50k"])) == "written"
    assert mandate_basis.state(_m(configured=True, preferences={"notes": "optionality matters"})) == "written"


def test_an_agent_that_sat_the_deliberation_out_is_not_reported_as_running_on_defaults(client, people):
    """Bob never wrote a mandate and froze his agent, so it did not run. The card must not say it ran without one."""
    start = datetime.now(timezone.utc) + timedelta(hours=1)
    mid = client.post("/api/extensyvs", json=extensyv_payload(start), headers=h("alice")).json()["id"]
    for uid in ("alice", "carol"):
        assert client.put(f"/api/extensyvs/{mid}/mandates/me", json=MANDATES[uid], headers=h(uid)).status_code == 200
    assert client.post(f"/api/extensyvs/{mid}/lock", headers=h("alice")).status_code == 200
    assert client.post(f"/api/extensyvs/{mid}/agents/bob/freeze", headers=h("bob")).status_code == 200
    assert client.post(f"/api/extensyvs/{mid}/start", headers=h("alice")).status_code == 200
    decision = client.get(f"/api/extensyvs/{mid}/decisions", headers=h("alice")).json()[0]
    payload = wait_card(client, "alice", decision["id"])["payload"]
    assert {p["user_id"] for p in payload["basis"]["people"]} == {"alice", "carol"}
    assert payload["basis"]["all_written"] is True
    assert "Bob" not in payload["convergence"]["reason"] and "without a written mandate" not in payload["convergence"]["reason"]


def _basis(**states: str) -> dict:
    people = [{"user_id": u, "name": u.title(), "state": st} for u, st in states.items()]
    written = sum(1 for p in people if p["state"] == "written")
    return {"people": people, "written": written, "total": len(people), "all_written": written == len(people)}


def test_the_sentence_on_the_explanation_says_the_same_thing_as_the_line_on_the_card():
    """Two surfaces of one card, one fact. A default is "no mandate written"; an empty one is "left empty". Never the other's words."""
    assert mandate_basis.caveat(_basis(alice="written", bob="written")) == ""
    default = mandate_basis.caveat(_basis(alice="written", bob="default"))
    assert default.endswith("Bob's agent ran without a written mandate.") and "empty" not in default
    empty = mandate_basis.caveat(_basis(alice="written", bob="empty"))
    assert empty.endswith("Bob's mandate was left empty.") and "without a written mandate" not in empty
    both = mandate_basis.caveat(_basis(alice="written", bob="default", carol="empty"))
    assert "Bob's agent ran without a written mandate." in both and "Carol's mandate was left empty." in both
    many = mandate_basis.caveat(_basis(alice="empty", bob="empty", carol="default", dana="default", erin="written"))
    assert "The agents of Carol and Dana ran without a written mandate." in many
    assert "The mandates of Alice and Bob were left empty." in many
    three = mandate_basis.caveat(_basis(a="default", b="default", c="default"))
    assert "The agents of A, B and C ran without a written mandate." in three


def test_only_agents_that_argued_are_counted(client, demo):
    """An informed participant is silent and a frozen agent does not run: neither had a position the card rested on."""
    from types import SimpleNamespace as V
    views = {"alice": V(name="Alice", authority="decider", agent_state="active"),
             "bob": V(name="Bob", authority="consulted", agent_state="frozen"),
             "carol": V(name="Carol", authority="informed", agent_state="active")}
    with session_scope() as s:
        basis = mandate_basis.for_decision(s, demo["id"], views)
    assert [p["user_id"] for p in basis["people"]] == ["alice"] and basis["total"] == 1 and basis["all_written"] is True
    assert mandate_basis.caveat(basis) == ""


def test_every_lock_event_has_the_same_shape_whoever_pressed_the_button(client, demo):
    mid = demo["id"]
    assert client.post(f"/api/extensyvs/{mid}/mandates/me/lock", headers=h("bob")).status_code == 200  # a person locks their own
    assert client.post(f"/api/extensyvs/{mid}/lock", headers=h("alice")).status_code == 200  # the owner locks the rest
    events = _events(mid, "mandate_locked")
    assert len(events) == 3
    for e in events:
        assert {"user_id", "forced", "configured", "has_content"} <= set(e.payload)
    by_user = {e.payload["user_id"]: e.payload for e in events}
    assert by_user["bob"]["forced"] is False  # pressed by Bob
    assert by_user["alice"]["forced"] is False and by_user["carol"]["forced"] is True  # Alice pressed lock-all, Carol did not


def _events(extensyv_id: str, kind: str) -> list[LedgerEvent]:
    with session_scope() as s:
        return list(s.exec(select(LedgerEvent).where(LedgerEvent.extensyv_id == extensyv_id, LedgerEvent.event_type == kind)
                           .order_by(LedgerEvent.seq)).all())


def test_a_card_resting_on_written_mandates_says_all_were_written(client, demo):
    mid = demo["id"]
    for uid in ("alice", "bob", "carol"):
        assert client.post(f"/api/extensyvs/{mid}/mandates/me/lock", headers=h(uid)).status_code == 200
    assert client.post(f"/api/extensyvs/{mid}/start", headers=h("alice")).status_code == 200
    card = wait_card(client, "alice", demo["decisions"]["Acme renewal"]["id"])
    basis = card["payload"]["basis"]
    assert basis["all_written"] is True and basis["written"] == basis["total"] == 3
    assert {p["state"] for p in basis["people"]} == {"written"}
    with session_scope() as s:
        assert insights._mandate_basis(s, [card["decision_id"]]) == {"decisions": 1, "recorded": 1, "all_written": 1, "share": 1.0}
    assert "without a written mandate" not in card["payload"]["convergence"]["reason"]
    # only states and names: nothing from inside a mandate
    assert set(basis["people"][0]) == {"user_id", "name", "state"}
    for text in (m for uid in MANDATES for m in MANDATES[uid]["preferences"].get("red_lines", [])):
        assert text not in str(card["payload"])


def test_a_default_position_is_on_the_card_and_in_the_record_even_when_the_owner_locks_everyone(client, people):
    """Lock all by the owner. Bob never wrote a mandate. Alice and Carol did, and Carol did not press the button."""
    start = datetime.now(timezone.utc) + timedelta(hours=1)
    mid = client.post("/api/extensyvs", json=extensyv_payload(start), headers=h("alice")).json()["id"]
    for uid in ("alice", "carol"):
        assert client.put(f"/api/extensyvs/{mid}/mandates/me", json=MANDATES[uid], headers=h(uid)).status_code == 200
    assert client.post(f"/api/extensyvs/{mid}/lock", headers=h("alice")).status_code == 200
    assert client.post(f"/api/extensyvs/{mid}/start", headers=h("alice")).status_code == 200

    # the record: every lock says what was locked, and "forced" means someone other than the person pressed it
    events = _events(mid, "mandate_locked")
    locks = {e.payload["user_id"]: e.payload for e in events}  # every lock names whose mandate it was: no fallback to the actor
    assert len(locks) == len(events) == 3
    assert locks["bob"]["configured"] is False and locks["bob"]["has_content"] is False and locks["bob"]["forced"] is True
    assert locks["carol"]["configured"] is True and locks["carol"]["has_content"] is True and locks["carol"]["forced"] is True
    assert locks["alice"]["configured"] is True and locks["alice"]["has_content"] is True and locks["alice"]["forced"] is False

    # the card
    decision = client.get(f"/api/extensyvs/{mid}/decisions", headers=h("alice")).json()[0]
    card = wait_card(client, "alice", decision["id"])
    basis = card["payload"]["basis"]
    assert basis["all_written"] is False and basis["written"] == 2 and basis["total"] == 3
    assert {p["user_id"]: p["state"] for p in basis["people"]} == {"alice": "written", "bob": "default", "carol": "written"}
    reason = card["payload"]["convergence"]["reason"]
    bob = next(p for p in basis["people"] if p["user_id"] == "bob")
    assert bob["name"] in reason and "without a written mandate" in reason and "agreement between written positions" in reason
    # the computed score is untouched: the caveat is added to the explanation, never to the number
    assert 0.0 <= card["payload"]["convergence"]["score"] <= 1.0

    # the ledger keeps exactly the basis the decider saw
    shown = [e for e in _events(mid, "card_shown") if e.payload["card"]["decision_id"] == decision["id"]][-1]
    assert shown.payload["card"]["basis"] == basis

    # and Insights can say how often a decision rested on written mandates, apart from cards that never recorded it
    with session_scope() as s:
        share = insights._mandate_basis(s, [decision["id"], "a-decision-from-before-the-basis-existed"])
    assert share == {"decisions": 2, "recorded": 1, "all_written": 0, "share": 0.0}
