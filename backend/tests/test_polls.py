"""Polls: counting, voting, closing, secret ballots, and the promise that only people vote."""
from __future__ import annotations
import ast
import inspect
import re
from datetime import timedelta
from pathlib import Path
import pytest
from sqlmodel import select
from app import crypto
from app.db import session_scope
from app.models import Decision, PollVote
from app.services import ledger, polls
from app.util import utcnow
from tests.conftest import h
from tests.helpers_followups import get, in_hours, ledger_events, post, room, set_status  # noqa: F401
OPTS = [{"id": "opt-1", "label": "Tuesday"}, {"id": "opt-2", "label": "Wednesday"}, {"id": "opt-3", "label": "Friday"}]
def tally(ballots, **kw):
    base = dict(kind="single", options=OPTS, rule="plurality", threshold=None, quorum=0, eligible=len(ballots))
    base.update(kw)
    return polls.tally(ballots=ballots, **base)
# ----------------------------------------------------------------------------------------------- counting
def test_plurality_picks_the_leader_and_reports_a_tie_as_a_tie():
    r = tally([["opt-1"], ["opt-1"], ["opt-2"]])
    assert r["outcome"] == "winner" and r["winner"] == "opt-1" and r["counts"] == {"opt-1": 2, "opt-2": 1, "opt-3": 0}
    tie = tally([["opt-1"], ["opt-2"]])
    assert tie["outcome"] == "tie" and tie["winner"] is None and tie["leaders"] == ["opt-1", "opt-2"]
def test_majority_unanimous_and_threshold_rules():
    assert tally([["opt-1"], ["opt-1"], ["opt-2"], ["opt-3"]], rule="majority")["outcome"] == "no_majority"
    assert tally([["opt-1"], ["opt-1"], ["opt-2"]], rule="majority")["winner"] == "opt-1"
    assert tally([["opt-1"], ["opt-1"]], rule="unanimous")["winner"] == "opt-1"
    assert tally([["opt-1"], ["opt-1"], ["opt-2"]], rule="unanimous")["outcome"] == "not_unanimous"
    assert tally([["opt-1"], ["opt-1"], ["opt-2"]], rule="threshold", threshold=60)["winner"] == "opt-1"
    assert tally([["opt-1"], ["opt-2"], ["opt-2"], ["opt-3"]], rule="threshold", threshold=60)["outcome"] == "tie" \
        or tally([["opt-1"], ["opt-2"], ["opt-2"], ["opt-3"]], rule="threshold", threshold=60)["outcome"] == "below_threshold"
    assert tally([["opt-1"], ["opt-2"], ["opt-2"], ["opt-3"]], rule="threshold", threshold=60)["winner"] is None
def test_abstentions_count_toward_quorum_and_not_toward_the_base():
    r = tally([["opt-1"], [], []], eligible=3, rule="majority")
    assert r["turnout"] == 3 and r["base"] == 1 and r["abstained"] == 2 and r["winner"] == "opt-1"
    assert tally([["opt-1"]], eligible=4, quorum=50)["outcome"] == "no_quorum"
    assert tally([["opt-1"], ["opt-1"]], eligible=4, quorum=50)["quorum_met"] is True
    assert tally([[], []], eligible=2)["outcome"] == "no_votes"
def test_approval_polls_say_passed_or_rejected_and_ignore_abstain_in_the_base():
    opts = polls.APPROVAL_OPTIONS
    yes = polls.tally(kind="approval", options=opts, rule="majority", threshold=None, quorum=0, eligible=5,
                      ballots=[["yes"], ["yes"], ["no"], ["abstain"], ["abstain"]])
    assert yes["outcome"] == "passed" and yes["base"] == 3 and yes["abstained"] == 2
    no = polls.tally(kind="approval", options=opts, rule="plurality", threshold=None, quorum=0, eligible=3,
                     ballots=[["no"], ["no"], ["yes"]])
    assert no["outcome"] == "rejected"
def test_multi_choice_selects_the_top_options_and_flags_a_tie_at_the_cut():
    ballots = [["opt-1", "opt-2"], ["opt-1", "opt-3"], ["opt-1"]]
    r = tally(ballots, kind="multi", max_choices=2)
    assert r["outcome"] == "tie" and r["selected"] == ["opt-1"] and r["leaders"] == ["opt-2", "opt-3"]
    clear = tally([["opt-1", "opt-2"], ["opt-1", "opt-2"], ["opt-3"]], kind="multi", max_choices=2)
    assert clear["outcome"] == "selected" and clear["selected"] == ["opt-1", "opt-2"]
    cut = tally([["opt-1", "opt-2"], ["opt-1"], ["opt-3"]], kind="multi", rule="threshold", threshold=60, max_choices=3)
    assert cut["selected"] == ["opt-1"]
# ----------------------------------------------------------------------------------------------- the API
def new_poll(client, mid, **over):
    body = {"title": "Which day for the review?", "options": ["Tuesday", "Wednesday", "Friday"], **over}
    return post(client, "alice", f"/api/extensyvs/{mid}/polls", body, 201).json()
def test_a_poll_runs_from_creation_to_a_ledgered_result(client, room):
    p = new_poll(client, room)
    assert p["status"] == "open" and p["voters"] == 3 and p["voted"] == 0 and p["result"] is None
    assert [o["id"] for o in p["options"]] == ["opt-1", "opt-2", "opt-3"]
    first = post(client, "bob", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-2"]}, 200).json()
    assert first["have_voted"] and first["my_vote"]["options"] == ["opt-2"] and first["voted"] == 1
    assert first["result"] is None and first["votes"] is None  # nothing is shown while it runs
    changed = post(client, "bob", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-1"]}, 200).json()
    assert changed["my_vote"]["revision"] == 2 and changed["voted"] == 1
    post(client, "carol", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": []}, 200)  # abstains
    done = post(client, "alice", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-1"]}, 200).json()
    assert done["status"] == "closed" and done["closed_reason"] == "all_voted"
    assert done["result"]["outcome"] == "winner" and done["result"]["winner"] == "opt-1"
    assert done["result"]["counts"]["opt-1"] == 2 and done["result"]["abstained"] == 1
    assert {v["name"]: v["options"] for v in done["votes"]}["Bob Rivera"] == ["opt-1"]  # an open ballot shows who chose what
    types = [e.event_type for e in ledger_events(room)]
    assert types.count("poll_created") == 1 and types.count("poll_vote_cast") == 4 and types.count("poll_closed") == 1
    closed = ledger_events(room, "poll_closed")[0].payload
    assert closed["result"]["winner"] == "opt-1" and closed["content_hash"] == p["content_hash"]
    assert client.get(f"/api/extensyvs/{room}/ledger/verify", headers=h("alice")).json()["ok"] is True
    late = post(client, "bob", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-2"]})
    assert late.status_code == 409
def test_only_the_owner_creates_and_only_voters_vote(client, room):
    denied = post(client, "bob", f"/api/extensyvs/{room}/polls", {"title": "x", "options": ["a", "b"]})
    assert denied.status_code == 403
    p = new_poll(client, room, voters=["bob", "carol"])
    out = post(client, "alice", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-1"]})
    assert out.status_code == 403  # the owner was not asked to vote
    assert post(client, "dana", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-1"]}).status_code == 404
    bad = post(client, "bob", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-9"]})
    assert bad.status_code == 422
    two = post(client, "bob", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-1", "opt-2"]})
    assert two.status_code == 422
    assert post(client, "bob", f"/api/extensyvs/{room}/polls", {"title": "x", "options": ["a"]}).status_code in (403, 422)
    nobody = post(client, "alice", f"/api/extensyvs/{room}/polls", {"title": "x", "options": ["a", "b"], "voters": ["dana"]})
    assert nobody.status_code == 422  # dana does not take part in this Extensyv
def test_a_poll_can_wait_for_the_owner_or_the_deadline_and_can_be_withdrawn(client, room):
    p = new_poll(client, room, auto_close=False)
    for u in ("alice", "bob", "carol"):
        post(client, u, f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-3"]}, 200)
    assert get(client, "bob", f"/api/extensyvs/{room}/polls/{p['id']}").json()["status"] == "open"
    assert post(client, "bob", f"/api/extensyvs/{room}/polls/{p['id']}/close").status_code == 403
    closed = post(client, "alice", f"/api/extensyvs/{room}/polls/{p['id']}/close", None, 200).json()
    assert closed["closed_reason"] == "owner" and closed["result"]["winner"] == "opt-3"
    q = new_poll(client, room, closes_at=in_hours(1))
    # the deadline is an hour away, so only this call can close it: the scheduler sweeps every few hundred
    # milliseconds and would close a poll that is already overdue before the test could count it
    assert polls.close_due(utcnow() + timedelta(hours=2)) == 1
    assert get(client, "alice", f"/api/extensyvs/{room}/polls/{q['id']}").json()["result"]["outcome"] == "no_votes"
    w = new_poll(client, room)
    assert post(client, "alice", f"/api/extensyvs/{room}/polls/{w['id']}/cancel", None, 200).json()["status"] == "cancelled"
    assert post(client, "bob", f"/api/extensyvs/{room}/polls/{w['id']}/vote", {"options": ["opt-1"]}).status_code == 409
def test_no_change_polls_refuse_a_second_vote_and_a_poll_needs_a_started_extensyv(client, demo, people):
    mid = demo["id"]
    early = post(client, "alice", f"/api/extensyvs/{mid}/polls", {"title": "x", "options": ["a", "b"]})
    assert early.status_code == 409  # the Extensyv has not started
    set_status(mid, "running")
    p = new_poll(client, mid, allow_change=False)
    post(client, "bob", f"/api/extensyvs/{mid}/polls/{p['id']}/vote", {"options": ["opt-1"]}, 200)
    assert post(client, "bob", f"/api/extensyvs/{mid}/polls/{p['id']}/vote", {"options": ["opt-2"]}).status_code == 409
def test_a_shadow_extensyv_takes_no_polls(client, demo, people):
    from app.models import Extensyv
    with session_scope() as s:
        m = s.get(Extensyv, demo["id"])
        m.status, m.shadow = "running", True
        s.add(m)
        s.commit()
    r = post(client, "alice", f"/api/extensyvs/{demo['id']}/polls", {"title": "x", "options": ["a", "b"]})
    assert r.status_code == 409
def test_poll_settings_are_validated(client, room):
    for bad in ({"kind": "ranked"}, {"rule": "dictator"}, {"rule": "threshold"}, {"rule": "threshold", "threshold": 0},
                {"quorum": 120}, {"kind": "multi", "max_choices": 9}, {"kind": "multi", "rule": "unanimous"},
                {"secret": True, "show_progress": True}, {"options": ["a", "A"]}, {"closes_at": "2001-01-01T00:00:00Z"}):
        r = post(client, "alice", f"/api/extensyvs/{room}/polls", {"title": "x", "options": ["a", "b", "c"], **bad})
        assert r.status_code == 422, bad
    ok = post(client, "alice", f"/api/extensyvs/{room}/polls", {"title": "Approve?", "kind": "approval", "rule": "majority"}, 201)
    assert [o["id"] for o in ok.json()["options"]] == ["yes", "no", "abstain"]
# ----------------------------------------------------------------------------------------------- secrecy
def test_a_secret_ballot_keeps_choices_out_of_the_ledger_the_result_and_other_eyes(client, room):
    p = new_poll(client, room, secret=True)
    post(client, "bob", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-3"]}, 200)
    mine = get(client, "bob", f"/api/extensyvs/{room}/polls/{p['id']}").json()
    assert mine["my_vote"]["options"] == ["opt-3"]
    other = get(client, "carol", f"/api/extensyvs/{room}/polls/{p['id']}").json()
    assert other["my_vote"] is None and other["votes"] is None and "running" not in other
    with session_scope() as s:
        row = s.exec(select(PollVote).where(PollVote.poll_id == p["id"])).one()
        assert crypto.is_sealed(row.choice) and "opt-3" not in str(row.choice)  # sealed with the voter's key
    cast = ledger_events(room, "poll_vote_cast")[0]
    assert cast.actor_id == "bob" and "options" not in cast.payload and cast.payload["receipt"]
    post(client, "carol", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-3"]}, 200)
    done = post(client, "alice", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-1"]}, 200).json()
    assert done["result"]["counts"]["opt-3"] == 2 and done["votes"] is None
    assert "opt-3" not in str([e.payload for e in ledger_events(room, "poll_vote_cast")])
def test_a_running_count_is_shown_only_when_the_owner_allows_it_and_never_for_a_secret_poll(client, room):
    quiet = new_poll(client, room)
    post(client, "bob", f"/api/extensyvs/{room}/polls/{quiet['id']}/vote", {"options": ["opt-1"]}, 200)
    assert "running" not in get(client, "carol", f"/api/extensyvs/{room}/polls/{quiet['id']}").json()
    live = new_poll(client, room, show_progress=True)
    post(client, "bob", f"/api/extensyvs/{room}/polls/{live['id']}/vote", {"options": ["opt-1"]}, 200)
    view = get(client, "carol", f"/api/extensyvs/{room}/polls/{live['id']}").json()
    assert view["running"]["counts"]["opt-1"] == 1 and view["votes"][0]["name"] == "Bob Rivera"
def test_the_receipt_changes_with_each_revision_and_only_the_voter_sees_the_pending_list(client, room):
    p = new_poll(client, room)
    a = post(client, "bob", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-1"]}, 200).json()
    b = post(client, "bob", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-2"]}, 200).json()
    assert a["my_vote"]["receipt"] != b["my_vote"]["receipt"]
    assert {x["name"] for x in get(client, "alice", f"/api/extensyvs/{room}/polls/{p['id']}").json()["pending"]} \
        == {"Alice Chen", "Carol Okafor"}
    assert get(client, "bob", f"/api/extensyvs/{room}/polls/{p['id']}").json()["pending"] is None
# ----------------------------------------------------------------------------------------------- only people vote
def test_a_vote_names_only_the_caller_and_no_agent_code_can_reach_the_polls():
    params = list(inspect.signature(polls.cast).parameters)
    assert params == ["s", "poll_id", "user_id", "options"]  # there is no "on behalf of"
    root = Path(__file__).resolve().parents[1] / "app"
    offenders = []
    for folder in ("agents", "orchestrator", "llm"):
        for path in (root / folder).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
                if isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    seen = [mod] + [f"{mod}.{a.name}" for a in node.names]
                elif isinstance(node, ast.Import):
                    seen = [a.name for a in node.names]
                else:
                    continue
                if any(re.search(r"(^|\.)services\.(polls|courses|signatures)(\.|$)", n) for n in seen):
                    offenders.append(f"{folder}/{path.name}")
    assert not offenders, f"agents and the orchestrator must not reach people's follow-ups: {offenders}"
def test_a_poll_never_decides_a_decision(client, room):
    with session_scope() as s:
        before = {d.id: d.status for d in s.exec(select(Decision)).all()}
    p = new_poll(client, room)
    for u in ("alice", "bob", "carol"):
        post(client, u, f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-1"]}, 200)
    with session_scope() as s:
        assert {d.id: d.status for d in s.exec(select(Decision)).all()} == before
    assert "decision_made" not in [e.event_type for e in ledger_events(room)]
def test_followup_summary_lists_what_waits_on_me(client, room):
    p = new_poll(client, room)
    mine = get(client, "bob", "/api/me/followups").json()
    assert [x["id"] for x in mine["polls"]] == [p["id"]] and mine["count"] == 1
    post(client, "bob", f"/api/extensyvs/{room}/polls/{p['id']}/vote", {"options": ["opt-1"]}, 200)
    assert get(client, "bob", "/api/me/followups").json()["count"] == 0
    both = get(client, "alice", f"/api/extensyvs/{room}/followups").json()
    assert both["can_create"] is True and [x["id"] for x in both["polls"]] == [p["id"]]
