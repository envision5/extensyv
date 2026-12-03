"""The demo activities: what the Activities tab of the demo Extensyv shows, and the promises they keep.

The demo content is created through the real services, so the test checks the same things a judge
would: the poll has a result, the course has a pass and a certificate, the signature verifies, and
every line is in the ledger.
"""
from __future__ import annotations

import argparse

import pytest
from sqlmodel import select

from app import demo_activities
from app.db import session_scope
from app.services.errors import Conflict
from tests.conftest import h
from tests.helpers_followups import get, ledger_events, post, room, set_status  # noqa: F401


def test_the_demo_activities_are_real_followups(client, room):
    with session_scope() as s:
        made = demo_activities.add(s, room)
    data = get(client, "alice", f"/api/extensyvs/{room}/followups").json()
    assert len(data["polls"]) == 2 and len(data["courses"]) == 1 and len(data["signatures"]) == 1

    closed = next(p for p in data["polls"] if p["id"] == made["poll_closed"])
    assert closed["status"] == "closed" and closed["closed_reason"] == "all_voted"
    assert closed["result"]["outcome"] == "winner" and closed["result"]["winner"] == "opt-1"
    assert closed["result"]["counts"] == {"opt-1": 2, "opt-2": 1, "opt-3": 0, "opt-4": 0}

    waiting = next(p for p in data["polls"] if p["id"] == made["poll_open"])
    assert waiting["status"] == "open" and waiting["voted"] == 1 and waiting["have_voted"] is False
    assert waiting["result"] is None  # an open poll has no result
    voted = post(client, "alice", f"/api/extensyvs/{room}/polls/{waiting['id']}/vote", {"options": ["opt-2"]}, 200).json()
    assert voted["have_voted"] and voted["voted"] == 2


def test_the_demo_course_has_a_pass_a_certificate_and_a_learner_still_working(client, room):
    with session_scope() as s:
        made = demo_activities.add(s, room)
    course = get(client, "alice", f"/api/extensyvs/{room}/courses/{made['course']}").json()
    assert course["status"] == "published" and course["has_quiz"] and course["max_points"] == 4
    roster = {r["user_id"]: r for r in course["roster"]}
    assert roster["bob"]["status"] == "passed" and roster["bob"]["best_percent"] == 100.0
    assert roster["bob"]["certificate"] and roster["carol"]["status"] == "in_progress"
    assert course["stats"]["passed"] == 1 and course["stats"]["in_progress"] == 1
    assert course["pending_grading"] == []  # Alice graded Bob's answer herself

    bob = get(client, "bob", f"/api/extensyvs/{room}/courses/{made['course']}").json()
    assert bob["mine"]["status"] == "passed" and bob["mine"]["certificate"]
    certificate = get(client, "bob", f"/api/extensyvs/{room}/courses/{made['course']}/certificate").json()
    assert certificate["valid"] is True and certificate["percent"] == 100.0


def test_the_demo_signature_verifies_against_the_ledger(client, room):
    with session_scope() as s:
        made = demo_activities.add(s, room)
    request = get(client, "alice", f"/api/extensyvs/{room}/signatures/{made['signature']}").json()
    assert request["status"] == "open" and request["signed"] == 1
    states = {x["name"]: x["state"] for x in request["signers"]}
    assert states["Bob Rivera"] == "signed" and states["Carol Okafor"] == "pending"
    assert request["signers"][0]["seal"]  # the seal is shown, the key is not
    verified = get(client, "alice", f"/api/extensyvs/{room}/signatures/{made['signature']}/verify").json()
    assert verified["ok"] is True and verified["body_ok"] is True


def test_the_demo_activities_are_in_the_ledger_and_never_close_a_decision(client, room):
    with session_scope() as s:
        demo_activities.add(s, room)
    types = [e.event_type for e in ledger_events(room)]
    for expected in ("poll_created", "poll_vote_cast", "poll_closed", "course_created", "course_published",
                     "course_attempt_submitted", "course_attempt_graded", "course_learner_passed",
                     "signature_requested", "signature_signed"):
        assert expected in types, expected
    assert "decision_made" not in types  # a poll never closes a decision
    assert get(client, "alice", f"/api/extensyvs/{room}/ledger/verify").json()["ok"] is True


def test_follow_ups_need_a_extensyv_that_has_started(client, demo):
    with session_scope() as s:
        with pytest.raises(Conflict):
            demo_activities.add(s, demo["id"])
    set_status(demo["id"], "running")
    with session_scope() as s:
        made = demo_activities.add(s, demo["id"])
    assert made["course"] and made["poll_closed"]


def test_the_seed_command_does_not_fill_a_extensyv_twice(client, room):
    from app.cli import seed_activities
    from app.models import Poll

    with session_scope() as s:
        demo_activities.add(s, room)
        before = len(s.exec(select(Poll).where(Poll.extensyv_id == room)).all())
    seed_activities(argparse.Namespace(extensyv=room, actor="alice"))
    with session_scope() as s:
        after = len(s.exec(select(Poll).where(Poll.extensyv_id == room)).all())
    assert after == before  # the second run adds nothing
