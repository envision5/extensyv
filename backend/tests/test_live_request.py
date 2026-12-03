"""A person asking for a live conversation: recorded with them as the actor, sealed, announced without the reason,
refused when it should be, and counted apart from the agents' own recommendation."""
from __future__ import annotations
from sqlmodel import select
from app.db import session_scope
from app.measure import insights
from app.models import LedgerEvent, Extensyv
from app.services import hooks
from tests.conftest import h

REASON = "Carol and I keep talking past each other about the exit clause."


def _requests(extensyv_id: str) -> list[LedgerEvent]:
    with session_scope() as s:
        return list(s.exec(select(LedgerEvent).where(LedgerEvent.extensyv_id == extensyv_id,
                                                      LedgerEvent.event_type == "live_meeting_requested")).all())


def _room(client, decision_id: str) -> list[dict]:
    return client.get(f"/api/decisions/{decision_id}/messages", headers=h("alice")).json()


def test_a_request_is_recorded_with_the_person_as_actor_and_the_reason_sealed(client, demo, monkeypatch):
    mid, acme = demo["id"], demo["decisions"]["Acme renewal"]
    emitted: list[dict] = []
    monkeypatch.setattr(hooks, "emit", lambda name, **kw: emitted.append({"name": name, **kw}) if name == "live_meeting_requested" else None)
    r = client.post(f"/api/extensyvs/{mid}/live", json={"decision_id": acme["id"], "reason": f"  {REASON}  "}, headers=h("bob"))
    assert r.status_code == 201, r.text
    assert r.json()["suggested_minutes"] >= 15 and "bob" in r.json()["attendee_ids"]

    [event] = _requests(mid)
    assert event.actor_id == "bob" and event.decision_id == acme["id"]  # a person, not "system"
    assert REASON not in str(event.payload)  # free text people write is sealed with their key

    # the agents' hook is emitted as for an agents' request, and carries the reason to the people invited and the calendar
    [hook] = emitted
    assert hook["reason"] == REASON and hook["extensyv_id"] == mid and hook["decision_id"] == acme["id"]

    # the room is told that someone asked, without the reason
    told = [m["content"] for m in _room(client, acme["id"]) if m["actor_kind"] == "system" and "live conversation" in m["content"]]
    assert told and all(REASON not in t for t in told) and "Bob" in told[-1]


def test_a_request_needs_a_reason_a_participant_an_open_extensyv_and_is_not_repeated(client, demo):
    mid, acme = demo["id"], demo["decisions"]["Acme renewal"]
    assert client.post(f"/api/extensyvs/{mid}/live", json={"decision_id": acme["id"], "reason": "   "}, headers=h("bob")).status_code in (400, 422)
    assert client.post(f"/api/extensyvs/{mid}/live", json={"decision_id": acme["id"], "reason": "x" * 600}, headers=h("bob")).status_code in (400, 422)
    # Dana is the auditor of the organization, not a participant of this Extensyv
    assert client.post(f"/api/extensyvs/{mid}/live", json={"reason": REASON}, headers=h("dana")).status_code == 404
    assert client.post(f"/api/extensyvs/{mid}/live", json={"decision_id": "not-a-decision", "reason": REASON}, headers=h("bob")).status_code == 404
    assert _requests(mid) == []  # nothing was recorded by the refusals

    assert client.post(f"/api/extensyvs/{mid}/live", json={"decision_id": acme["id"], "reason": REASON}, headers=h("bob")).status_code == 201
    again = client.post(f"/api/extensyvs/{mid}/live", json={"decision_id": acme["id"], "reason": REASON}, headers=h("bob"))
    assert again.status_code == 409 and len(_requests(mid)) == 1
    # someone else may still ask about the same decision, and the Extensyv as a whole is a separate question
    assert client.post(f"/api/extensyvs/{mid}/live", json={"decision_id": acme["id"], "reason": REASON}, headers=h("carol")).status_code == 201
    assert client.post(f"/api/extensyvs/{mid}/live", json={"reason": REASON}, headers=h("bob")).status_code == 201

    with session_scope() as s:
        m = s.get(Extensyv, mid)
        m.status = "closed"
        s.add(m)
        s.commit()
    assert client.post(f"/api/extensyvs/{mid}/live", json={"reason": "one more"}, headers=h("alice")).status_code == 409


def test_insights_count_what_people_asked_and_what_the_agents_recommended_apart():
    events = [("m1", False), ("m1", False), ("m2", True), ("m3", True), ("m3", False), ("other", True)]
    assert insights._live_requests(events, {"m1", "m2", "m3", "m4"}) == {"extensyvs": 4, "by_agents": 2, "by_people": 2}
    assert insights._live_requests([], {"m1"}) == {"extensyvs": 1, "by_agents": 0, "by_people": 0}
