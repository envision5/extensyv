"""What the built-in follow-ups leave behind: export, erasure, purges, the migration, and the rules that tie them to the product."""
from __future__ import annotations
import re
from pathlib import Path
from sqlmodel import SQLModel, select
from app import crypto
from app.db import session_scope
from app.models import (
    Course, CourseAttempt, CourseEnrollment, Poll, PollVote, Signature, SignatureRequest,
)
from app.services import privacy
from tests.conftest import h
from tests.helpers_followups import get, ledger_events, post, room  # noqa: F401
from tests.test_courses import COURSE, GOOD, base as course_base, learn, make as make_course
from tests.test_signatures import BODY
BUILTIN_TABLES = ["polls", "poll_votes", "courses", "course_enrollments", "course_attempts", "signature_requests", "signatures"]
def test_every_follow_up_table_has_an_org_and_a_policy_in_its_migration():
    """Row-level security is a second line of defence: a tenant table without a policy is a bug (PostgreSQL itself is checked in
    tests/test_rls.py when a database is available)."""
    for name in BUILTIN_TABLES:
        assert "org_id" in SQLModel.metadata.tables[name].columns
    source = (Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0014_followups.py").read_text(encoding="utf-8")
    listed = re.search(r"^TABLES = \[(.*?)\]", source, re.M | re.S).group(1)
    assert sorted(re.findall(r'"(\w+)"', listed)) == sorted(BUILTIN_TABLES)
    assert "CREATE POLICY tenant_isolation" in source and 'NO_UPDATE = ["signatures"]' in source  # a signature is never updated
def populate(client, mid):
    """One poll voted on, one graded course, one signed document, all by Bob."""
    p = post(client, "alice", f"/api/extensyvs/{mid}/polls", {"title": "Day?", "options": ["Tue", "Fri"]}, 201).json()
    post(client, "bob", f"/api/extensyvs/{mid}/polls/{p['id']}/vote", {"options": ["opt-2"]}, 200)
    c = make_course(client, mid, learners=["bob"])
    post(client, "alice", f"{course_base(mid)}/{c['id']}/publish", None, 200)
    learn(client, mid, c["id"], "bob", GOOD)
    aid = get(client, "alice", f"{course_base(mid)}/{c['id']}").json()["pending_grading"][0]["id"]
    post(client, "alice", f"{course_base(mid)}/{c['id']}/attempts/{aid}/grade",
         {"grades": [{"question_id": "q4", "points": 3, "feedback": "Fine work, Bob."}]}, 200)
    r = post(client, "alice", f"/api/extensyvs/{mid}/signatures", {"title": "Policy", "body": BODY, "signers": ["bob", "carol"]}, 201).json()
    post(client, "bob", f"/api/extensyvs/{mid}/signatures/{r['id']}/sign", {"typed_name": "Bob Rivera", "body_hash": r["body_hash"], "intent": True}, 200)
    post(client, "carol", f"/api/extensyvs/{mid}/signatures/{r['id']}/decline", {"reason": "Carol's private reason"}, 200)
    return p, c, r
def test_a_persons_export_lists_their_ballots_answers_and_signatures(client, room):
    populate(client, room)
    with session_scope() as s:
        data = privacy.export_user(s, "bob")["followups"]
    assert data["poll_votes"][0]["options"] == ["opt-2"] and data["poll_votes"][0]["receipt"]
    assert data["course_enrollments"][0]["status"] == "passed" and data["course_attempts"][0]["answers"]["q4"].startswith("Phishing")
    assert data["signatures"][0]["action"] == "signed" and data["signatures"][0]["typed_name"] == "Bob Rivera"
def test_erasing_a_person_removes_what_they_wrote_and_keeps_the_record_others_rely_on(client, room):
    p, c, r = populate(client, room)
    with session_scope() as s:
        privacy.scrub_user_text(s, "bob")
        s.commit()
        assert s.exec(select(PollVote).where(PollVote.user_id == "bob")).all() == []
        attempt = s.exec(select(CourseAttempt).where(CourseAttempt.user_id == "bob")).one()
        assert attempt.answers["q4"] == privacy.ERASED_TEXT and attempt.answers["q1"] == ["b"]  # words go, choices and points stay
        assert attempt.percent is not None and attempt.passed is True
    with session_scope() as s:
        privacy.scrub_user_text(s, "alice")  # the grader's feedback goes with the grader
        s.commit()
        assert s.exec(select(CourseAttempt)).one().manual["q4"]["feedback"] == privacy.ERASED_TEXT
    with session_scope() as s:
        privacy.scrub_user_text(s, "carol")
        s.commit()
        sigs = {x.user_id: x for x in s.exec(select(Signature)).all()}
        assert sigs["carol"].reason == privacy.ERASED_TEXT and sigs["bob"].action == "signed"
    assert get(client, "alice", f"/api/extensyvs/{room}/signatures/{r['id']}/verify").json()["ok"] is True  # the seals still hold
def test_a_secret_ballot_of_an_erased_person_can_no_longer_be_opened(client, room):
    from app.models import UserKey
    from app.services import polls
    p = post(client, "alice", f"/api/extensyvs/{room}/polls", {"title": "Secret?", "options": ["a", "b"], "secret": True, "auto_close": False}, 201).json()
    for u in ("bob", "carol", "alice"):
        post(client, u, f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-1"]}, 200)
    with session_scope() as s:
        assert polls.voted_ids(s, p["id"]) == {"bob", "carol", "alice"}
        s.delete(s.get(UserKey, "bob"))  # what erasing a person does to their key
        s.commit()
    crypto.forget_user("bob")
    with session_scope() as s:
        assert polls.voted_ids(s, p["id"]) == {"carol", "alice"}  # bob's sealed choice is unreadable, so it is not counted
    closed = post(client, "alice", f"/api/extensyvs/{room}/polls/{p['id']}/close", None, 200).json()
    assert closed["result"]["turnout"] == 2 and closed["result"]["counts"]["opt-1"] == 2
def test_purging_a_extensyv_removes_every_follow_up_row(client, room):
    populate(client, room)
    privacy.purge_extensyv(room, "test", "alice")
    with session_scope() as s:
        for model in (Poll, PollVote, Course, CourseEnrollment, CourseAttempt, SignatureRequest, Signature):
            assert s.exec(select(model)).all() == [], model.__name__
def test_the_ledger_of_a_busy_extensyv_still_verifies(client, room):
    populate(client, room)
    assert client.get(f"/api/extensyvs/{room}/ledger/verify", headers=h("alice")).json()["ok"] is True
    kinds = {e.event_type for e in ledger_events(room)}
    assert {"poll_created", "poll_vote_cast", "course_published", "course_attempt_graded", "signature_signed", "signature_declined"} <= kinds
def test_the_product_rule_about_voting_is_still_a_floor_class():
    from app.reserved import registry
    assert registry.is_floor("vote") and registry.is_floor("decide")
    assert not registry.is_floor("sign_document")  # signing is reserved for a person, but a held step may be done by one
