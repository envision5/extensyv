"""Governance: decision rules (majority, supermajority, unanimous, approvers, consent), quorum, veto, notice,
deadlines, the extended constraint language with the rule judge, minutes and written resolutions."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.demo_data import MANDATES, extensyv_payload
from tests.conftest import h, lock_everyone_and_start, wait_card, wait_for

OPTIONS = [
    {"id": "a", "label": "Plan A", "detail": "Keep the current vendor for a year.", "amount": 30000, "term_months": 12,
     "exit_clause": True},
    {"id": "b", "label": "Plan B", "detail": "Switch vendors; migration would delay the Q1 launch by six weeks.",
     "amount": 40000, "term_months": 6, "exit_clause": True},
]
VOTERS = ("alice", "bob", "carol")


def make(client, constraints=None, options=None, start=True, **gov):
    when = datetime.now(timezone.utc) + timedelta(hours=1)
    payload = extensyv_payload(when, with_decisions=False)
    payload["constraints"] = constraints or []
    r = client.post("/api/extensyvs", json=payload, headers=h("alice"))
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    for uid, mandate in MANDATES.items():
        assert client.put(f"/api/extensyvs/{mid}/mandates/me", json=mandate, headers=h(uid)).status_code == 200
    body = {"title": "Vendor choice", "decision_type": "vote", "options": options or OPTIONS, **gov}
    r = client.post(f"/api/extensyvs/{mid}/decisions", json=body, headers=h("alice"))
    assert r.status_code == 201, r.text
    d = r.json()
    if start:
        lock_everyone_and_start(client, mid)
    return mid, d["id"]


@pytest.fixture(autouse=True)
def _fresh_rate_limit():
    """These tests poll a lot; keep them from using up the process-wide API rate limit other test files share.
    (The same reset now runs for every test in conftest; kept here so the intent is visible where it matters.)"""
    from app.main import app
    app.state.limiter._mem.clear()
    yield
    app.state.limiter._mem.clear()


def cards_for(client, did, users=VOTERS):
    wait_for(lambda: decision(client, did)["status"] == "voting", interval=0.2, what="voting cards")
    return {u: wait_card(client, u, did) for u in users}


def vote(client, did, user, choice, option_id=None, note=None):
    body = {"choice": choice, **({"option_id": option_id} if option_id else {}), **({"note": note} if note else {})}
    return client.post(f"/api/decisions/{did}/votes", json=body, headers=h(user))


def decision(client, did, user="alice"):
    return client.get(f"/api/decisions/{did}", headers=h(user)).json()


def ledger_types(client, mid):
    return [e["event_type"] for e in client.get(f"/api/extensyvs/{mid}/ledger", headers=h("alice")).json()]


def db_update(did, **values):
    from app.db import session_scope
    from app.models import Decision
    with session_scope() as s:
        d = s.get(Decision, did)
        for k, v in values.items():
            setattr(d, k, v)
        s.add(d)
        s.commit()


def wait_final(client, did):
    def closed():
        d = decision(client, did)
        return d if d["status"] in ("decided", "failed") else None
    return wait_for(closed, interval=0.2, what="decision to close")


# ----------------------------------------------------------------------------------------------- majority
def test_majority_passes_and_every_voter_gets_a_card_with_their_agents_recommendation(client, people):
    mid, did = make(client, rule="majority")
    cards = cards_for(client, did)
    for u, c in cards.items():
        p = c["payload"]
        assert p["vote"] is True and p["rule"] == "majority" and set(p["eligible"]) == set(VOTERS)
        assert {a["id"] for a in p["options"]} == {"approve", "reject", "abstain"}
        rec = p["agent_recommendation"]
        assert rec and rec["source"] == f"agent:{u}" and rec["choice"] in ("approve", "reject")
        assert c["tally"]["status"] == "open" and c["tally"]["voting_open"] is True
    # a card response is not a vote
    r = client.post(f"/api/cards/{cards['alice']['id']}/respond", json={"response": "approve", "option_id": "a"},
                    headers=h("alice"))
    assert r.status_code == 409 and "/votes" in r.json()["detail"]
    t = vote(client, did, "alice", "approve", "a", note="cheaper").json()
    assert t["status"] == "open" and t["cast"] == 1 and t["approve_by_option"]["a"] == 1
    t = vote(client, did, "bob", "approve", "a").json()
    assert t["status"] == "passed" and t["option_id"] == "a"
    d = decision(client, did)
    assert d["status"] == "decided" and d["chosen_option_id"] == "a" and d["rule"] == "majority"
    assert d["tally"]["status"] == "passed" and d["tally"]["eligible"] == 3 and d["tally"]["cast"] == 2
    assert d["commitment"]["committed_by"] == "vote"
    types = ledger_types(client, mid)
    for ev in ("voting_opened", "vote_cast", "vote_tallied", "decision_passed", "decision_made"):
        assert ev in types, ev
    votes = client.get(f"/api/decisions/{did}/votes", headers=h("bob")).json()
    assert {v["name"] for v in votes["votes"]} == {"Alice Chen", "Bob Rivera"}
    assert next(v for v in votes["votes"] if v["user_id"] == "alice")["note"] == "cheaper"
    assert vote(client, did, "carol", "approve", "b").status_code == 409  # closed


def test_majority_fails_when_no_option_can_win(client, people):
    mid, did = make(client, rule="majority")
    cards_for(client, did)
    vote(client, did, "alice", "approve", "a")
    assert vote(client, did, "bob", "approve", "b").json()["status"] == "open"
    t = vote(client, did, "carol", "reject", note="neither").json()
    assert t["status"] == "failed"
    d = decision(client, did)
    assert d["status"] == "failed" and "majority" in d["outcome_reason"]
    assert "decision_failed" in ledger_types(client, mid)


# ----------------------------------------------------------------------------------------------- supermajority
def test_supermajority_passes_only_with_threshold(client, people):
    _, did = make(client, rule="supermajority", threshold=0.67)
    cards_for(client, did)
    vote(client, did, "alice", "approve", "a")
    assert vote(client, did, "bob", "approve", "a").json()["status"] == "open"  # 2/3 < 0.67
    assert vote(client, did, "carol", "approve", "a").json()["status"] == "passed"


def test_supermajority_fails_below_threshold(client, people):
    _, did = make(client, rule="supermajority", threshold=0.67)
    cards_for(client, did)
    vote(client, did, "alice", "approve", "a")
    vote(client, did, "bob", "approve", "a")
    assert vote(client, did, "carol", "reject").json()["status"] == "failed"


# ----------------------------------------------------------------------------------------------- unanimous
def test_unanimous_passes(client, people):
    _, did = make(client, rule="unanimous")
    cards_for(client, did)
    vote(client, did, "alice", "approve", "b")
    vote(client, did, "bob", "abstain")
    assert vote(client, did, "carol", "approve", "b").json()["status"] == "passed"
    assert decision(client, did)["chosen_option_id"] == "b"


def test_unanimous_fails_on_one_rejection(client, people):
    _, did = make(client, rule="unanimous")
    cards_for(client, did)
    vote(client, did, "alice", "approve", "a")
    t = vote(client, did, "bob", "reject", note="too long").json()
    assert t["status"] == "failed" and "Bob" in t["reason"]


# ----------------------------------------------------------------------------------------------- quorum, deadline
def test_quorum_not_met_at_voting_deadline(client, people):
    mid, did = make(client, rule="majority", quorum=1.0)
    cards_for(client, did)
    t = vote(client, did, "alice", "approve", "a").json()
    t = vote(client, did, "bob", "approve", "a").json()
    assert t["status"] == "open" and t["quorum_met"] is False and t["quorum_required"] == 3
    db_update(did, voting_deadline=datetime.now(timezone.utc) - timedelta(seconds=1))
    d = wait_final(client, did)  # the scheduler settles it
    assert d["status"] == "failed" and "quorum not met" in d["outcome_reason"]


def test_consent_passes_by_silence_at_voting_deadline(client, people):
    _, did = make(client, rule="consent")
    cards_for(client, did)
    vote(client, did, "bob", "approve")  # consent to the proposal on the table
    db_update(did, voting_deadline=datetime.now(timezone.utc) - timedelta(seconds=1))
    d = wait_final(client, did)
    assert d["status"] == "decided" and d["chosen_option_id"] == d["proposal_option_id"]
    assert vote(client, did, "carol", "reject", note="late").status_code == 409


# ----------------------------------------------------------------------------------------------- veto, approvers
def test_veto_blocks_and_early_pass_waits_for_veto_holders(client, people):
    mid, did = make(client, rule="majority", veto_ids=["carol"])
    cards_for(client, did)
    vote(client, did, "alice", "approve", "a")
    t = vote(client, did, "bob", "approve", "a").json()
    assert t["status"] == "open"  # a majority, but Carol may still veto
    t = vote(client, did, "carol", "reject", note="no exit path").json()
    assert t["status"] == "failed" and "vetoed by Carol" in t["reason"]


def test_approvers_rule(client, people):
    _, did = make(client, rule="approvers", approver_ids=["alice", "carol"])
    cards_for(client, did)
    vote(client, did, "bob", "reject")  # not a required approver: does not block
    assert vote(client, did, "alice", "approve", "a").json()["status"] == "open"
    assert vote(client, did, "carol", "approve", "a").json()["status"] == "passed"


def test_approvers_rule_fails_when_an_approver_abstains(client, people):
    _, did = make(client, rule="approvers", approver_ids=["alice", "carol"])
    cards_for(client, did)
    vote(client, did, "alice", "approve", "a")
    t = vote(client, did, "carol", "abstain").json()
    assert t["status"] == "failed" and "Carol" in t["reason"]


# ----------------------------------------------------------------------------------------------- consent
def test_consent_objection_needs_reason_and_fails_the_motion(client, people):
    mid, did = make(client, rule="consent")
    cards = cards_for(client, did)
    proposal = cards["alice"]["payload"]["proposal_option_id"]
    assert proposal in ("a", "b")
    other = "b" if proposal == "a" else "a"
    assert vote(client, did, "bob", "approve", other).status_code == 422  # consent is to the proposal only
    assert vote(client, did, "bob", "reject").status_code == 422  # an objection needs a reason
    vote(client, did, "alice", "approve")
    t = vote(client, did, "bob", "reject", note="the term is too long for our Q3 reorg").json()
    assert t["status"] == "failed" and "objected" in t["reason"]
    types = ledger_types(client, mid)
    assert "consent_objection" in types and "decision_failed" in types


def test_consent_passes_when_everyone_consents(client, people):
    _, did = make(client, rule="consent")
    cards_for(client, did)
    for u in VOTERS:
        t = vote(client, did, u, "approve").json()
    assert t["status"] == "passed"


# ----------------------------------------------------------------------------------------------- notice
def test_notice_period_holds_voting_until_it_ends(client, people):
    mid, did = make(client, rule="majority", notice_hours=1)
    cards_for(client, did)
    r = vote(client, did, "alice", "approve", "a")
    assert r.status_code == 409 and "notice" in r.json()["detail"]
    assert decision(client, did)["tally"]["status"] == "waiting_notice"
    assert "voting_opened" not in ledger_types(client, mid)
    db_update(did, created_at=datetime.now(timezone.utc) - timedelta(hours=2))  # time passes
    wait_for(lambda: "voting_opened" in ledger_types(client, mid), interval=0.2, what="voting to open")  # voters notified
    assert vote(client, did, "alice", "approve", "a").json()["status"] == "open"


# ----------------------------------------------------------------------------------------------- who may vote
def test_votes_from_non_voters_are_rejected(client, people):
    mid, did = make(client, rule="majority", voters=["alice", "bob"])
    cards_for(client, did, ("alice", "bob"))
    r = vote(client, did, "carol", "approve", "a")
    assert r.status_code == 403 and "voter roll" in r.json()["detail"]
    assert vote(client, did, "dana", "approve", "a").status_code == 404  # not a participant
    assert vote(client, did, "alice", "approve", "zzz").status_code == 422
    assert "authority_denied" in ledger_types(client, mid)
    assert set(decision(client, did)["voters"]) == {"alice", "bob"}


def test_validation_of_governance_fields(client, people):
    mid, _ = make(client, start=False)
    base = {"title": "X", "options": OPTIONS}
    bad = [
        {"rule": "supermajority", "threshold": 0.5},
        {"rule": "supermajority", "threshold": 1.2},
        {"rule": "majority", "voters": ["mallory"]},
        {"rule": "majority", "veto_ids": ["dana"]},
        {"rule": "approvers"},
        {"rule": "single", "quorum": 0.5},
        {"rule": "majority", "quorum": 7},
        {"rule": "majority", "threshold": 0.7},
        {"rule": "majority", "notice_hours": 2,
         "voting_deadline": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()},
    ]
    for extra in bad:
        r = client.post(f"/api/extensyvs/{mid}/decisions", json={**base, **extra}, headers=h("alice"))
        assert r.status_code == 422, (extra, r.text)


# ----------------------------------------------------------------------------------------------- single rule
def test_single_rule_is_unchanged_and_cannot_be_voted_on(client, people):
    mid, did = make(client)
    card = wait_card(client, "alice", did)
    d = decision(client, did)
    assert d["rule"] == "single" and d["tally"] is None and d["voters"] == []
    assert "vote" not in card["payload"] and "tally" not in card
    assert vote(client, did, "alice", "approve", "a").status_code == 403
    r = client.post(f"/api/decisions/{did}/decide", json={"option_id": "a"}, headers=h("alice"))
    assert r.status_code == 200, r.text
    assert decision(client, did)["status"] == "decided"
    assert "vote_cast" not in ledger_types(client, mid)


def test_collective_decision_cannot_be_closed_by_one_person(client, people):
    _, did = make(client, rule="majority")
    cards_for(client, did)
    r = client.post(f"/api/decisions/{did}/decide", json={"option_id": "a"}, headers=h("alice"))
    assert r.status_code == 403 and "majority vote" in r.json()["detail"]


# ----------------------------------------------------------------------------------------------- constraints
def test_field_constraints_block_at_creation(client, people):
    cons = [{"kind": "field_max", "params": {"field": "seats", "max": 100}},
            {"kind": "field_required", "params": {"field": "exit_clause"}}]
    mid, _ = make(client, constraints=cons, start=False)
    over = [{"id": "x", "label": "Big", "seats": 150, "exit_clause": True}]
    r = client.post(f"/api/extensyvs/{mid}/decisions", json={"title": "Seats", "options": over}, headers=h("alice"))
    assert r.status_code == 409 and "seats 150 exceeds" in r.json()["detail"]
    no_exit = [{"id": "y", "label": "Locked in", "seats": 10}]
    r = client.post(f"/api/extensyvs/{mid}/decisions", json={"title": "Exit", "options": no_exit}, headers=h("alice"))
    assert r.status_code == 409 and "exit_clause is required" in r.json()["detail"]
    ok = [{"id": "z", "label": "Fine", "seats": 50, "exit_clause": True}]
    assert client.post(f"/api/extensyvs/{mid}/decisions", json={"title": "Ok", "options": ok},
                       headers=h("alice")).status_code == 201


def test_constraint_language_units():
    from app.orchestrator import constraints as c
    cons = c.parse([{"kind": "field_min", "params": {"field": "sla", "min": 99}},
                    {"kind": "field_required", "params": {"field": "region", "value": "eu"}},
                    {"kind": "max_amount", "params": {"max": 10}}])
    v = c.check_option(cons, {"id": "o", "label": "O", "sla": 98, "region": "us", "amount": 5})
    assert [x.kind for x in v] == ["field_min", "field_required"]
    assert c.check_option(cons, {"id": "o", "label": "O", "sla": 99.5, "region": "eu"}) == []
    for bad in ({"kind": "field_max", "params": {"field": "id", "max": 1}},
                {"kind": "field_max", "params": {"field": "x"}}, {"kind": "rule", "params": {"text": " "}}):
        with pytest.raises(ValueError):
            c.parse([bad])
    rules = c.parse([{"kind": "rule", "params": {"text": "must not delay the Q1 launch"}},
                     {"kind": "rule", "params": {"text": "Prefer vendors with a SOC 2 report"}}])
    hit = asyncio.run(c.judge_rules(rules, OPTIONS[1], None))
    assert len(hit) == 1 and hit[0].kind == "rule" and "Q1 launch" in hit[0].reason
    assert asyncio.run(c.judge_rules(rules, OPTIONS[0], None)) == []


def test_rule_judge_blocks_at_commit_and_shows_on_card(client, people):
    cons = [{"kind": "rule", "params": {"text": "must not delay the Q1 launch"}}]
    mid, did = make(client, constraints=cons, rule="majority")
    cards = cards_for(client, did)
    blockers = cards["alice"]["blockers"]
    assert blockers["a"] == [] and any("Q1 launch" in b for b in blockers["b"])
    vote(client, did, "alice", "approve", "b")
    t = vote(client, did, "bob", "approve", "b").json()
    assert t["status"] == "failed"
    d = decision(client, did)
    assert d["status"] == "failed" and "Q1 launch" in d["outcome_reason"]
    assert "commit_blocked" in ledger_types(client, mid)


def test_passed_vote_waits_for_signoff_then_commits(client, people):
    cons = [{"kind": "required_signoff", "params": {"role": "legal"}}]
    _, did = make(client, constraints=cons, rule="majority")
    cards_for(client, did)
    vote(client, did, "alice", "approve", "a")
    t = vote(client, did, "bob", "approve", "a").json()
    assert t["status"] == "passed" and any("legal" in b for b in t["blockers"])
    assert decision(client, did)["status"] == "voting"
    r = client.post(f"/api/decisions/{did}/signoffs", json={"role": "legal"}, headers=h("carol"))
    assert r.status_code == 201, r.text
    assert decision(client, did)["status"] == "decided"


# ----------------------------------------------------------------------------------------------- minutes
def test_minutes_and_resolution_exports_are_generated_and_audited(client, people):
    mid, did = make(client, rule="majority")
    cards_for(client, did)
    vote(client, did, "alice", "approve", "a")
    vote(client, did, "carol", "reject", note="I prefer a shorter term")
    vote(client, did, "bob", "approve", "a")
    r = client.get(f"/api/extensyvs/{mid}/minutes", params={"format": "html"}, headers=h("dana"))  # auditor
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    page = r.text
    for text in ("Minutes: Q4 Vendor Consolidation", "Acme Corp", "Alice Chen", "Carol Okafor", "Quorum",
                 "RESOLVED", "Plan A", "I prefer a shorter term", "chain intact", "Notice given"):
        assert text in page, text
    pdf = client.get(f"/api/extensyvs/{mid}/minutes", params={"format": "pdf"}, headers=h("bob"))
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and pdf.headers["content-type"] == "application/pdf"
    res = client.get(f"/api/decisions/{did}/resolution", params={"format": "pdf"}, headers=h("alice"))
    assert res.status_code == 200 and res.content.startswith(b"%PDF")
    res = client.get(f"/api/decisions/{did}/resolution", params={"format": "html"}, headers=h("alice"))
    assert "Written resolution" in res.text and "RESOLVED" in res.text
    assert client.get(f"/api/extensyvs/{mid}/minutes", params={"format": "doc"}, headers=h("alice")).status_code == 422
    from sqlmodel import select
    from app.db import session_scope
    from app.models import AuditEvent
    with session_scope() as s:
        evs = s.exec(select(AuditEvent).where(AuditEvent.event_type == "minutes_exported")).all()
        assert {e.actor_id for e in evs} == {"dana", "bob"} and all(e.target_id == mid for e in evs)
        assert s.exec(select(AuditEvent).where(AuditEvent.event_type == "resolution_exported")).first()


def test_minutes_omit_dissent_of_erased_authors(client, people):
    from app import crypto
    from app.db import session_scope
    from app.models import UserKey
    mid, did = make(client, rule="majority")
    cards_for(client, did)
    vote(client, did, "carol", "reject", note="secret reason")
    vote(client, did, "alice", "approve", "a")
    vote(client, did, "bob", "approve", "a")
    page = client.get(f"/api/extensyvs/{mid}/minutes", params={"format": "html"}, headers=h("alice")).text
    assert "secret reason" in page
    with session_scope() as s:  # crypto-shredding, as erasure does
        s.delete(s.get(UserKey, "carol"))
        s.commit()
    crypto.forget_user("carol")
    page = client.get(f"/api/extensyvs/{mid}/minutes", params={"format": "html"}, headers=h("alice")).text
    assert "secret reason" not in page and "Carol Okafor" in page  # the vote stays, the note is gone


# ------------------------------------------ constraints no participant could ever satisfy: the un-approvable dead end
def _space(client, constraints, invitees=("bob", "carol")):
    """A space in setup: the given owner constraints, everyone's mandate written, one decision, nothing locked."""
    when = datetime.now(timezone.utc) + timedelta(hours=1)
    payload = extensyv_payload(when, with_decisions=False)
    payload["constraints"] = constraints
    payload["invitees"] = [{"user_id": u, "authority_level": "consulted"} for u in invitees]
    r = client.post("/api/extensyvs", json=payload, headers=h("alice"))
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    for uid in ("alice", *invitees):
        assert client.put(f"/api/extensyvs/{mid}/mandates/me", json=MANDATES[uid], headers=h(uid)).status_code == 200
    body = {"title": "Vendor choice", "decision_type": "approval", "options": OPTIONS}
    assert client.post(f"/api/extensyvs/{mid}/decisions", json=body, headers=h("alice")).status_code == 201
    return mid


def test_lock_refuses_signoff_for_a_role_nobody_holds(client, people):
    """`required_signoff` is only satisfied by a human holding the role, so a role no participant holds blocks every
    commit for good: constraints are immutable after creation and nothing overrides a sign-off, not even a takeover."""
    mid = _space(client, [{"kind": "required_signoff", "params": {"role": "finance"}}])
    r = client.post(f"/api/extensyvs/{mid}/lock", headers=h("alice"))
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert "finance" in detail and "Invite someone who holds the role" in detail
    assert client.get(f"/api/extensyvs/{mid}", headers=h("alice")).json()["status"] == "setup"  # still fixable


def test_lock_refuses_an_approver_who_is_not_a_participant(client, people):
    """`approval_above` only lets the named approver commit, so an approver outside the space is the same dead end."""
    mid = _space(client, [{"kind": "approval_above", "params": {"amount": 50000, "approver_id": "dana"}}])
    r = client.post(f"/api/extensyvs/{mid}/lock", headers=h("alice"))
    assert r.status_code == 409, r.text
    assert "dana" in r.json()["detail"] and "not a participant" in r.json()["detail"]


def test_lock_accepts_a_signoff_whose_role_a_participant_holds(client, people):
    """The guard asks whether the constraint can be met, not whether a sign-off exists: Carol is here and is legal."""
    mid = _space(client, [{"kind": "required_signoff", "params": {"role": "legal"}}])
    r = client.post(f"/api/extensyvs/{mid}/lock", headers=h("alice"))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "locked"


def test_inviting_the_role_holder_clears_the_refusal(client, people):
    """Lock time, not creation time, is the gate that matters: while the space is in setup the owner can still invite
    the person the constraint names, which is exactly what the error message tells them to do."""
    mid = _space(client, [{"kind": "required_signoff", "params": {"role": "legal"}}], invitees=("bob",))
    r = client.post(f"/api/extensyvs/{mid}/lock", headers=h("alice"))
    assert r.status_code == 409 and "legal" in r.json()["detail"]
    r = client.post(f"/api/extensyvs/{mid}/invite", json={"user_id": "carol", "authority_level": "consulted"},
                    headers=h("alice"))
    assert r.status_code in (200, 201), r.text
    assert client.put(f"/api/extensyvs/{mid}/mandates/me", json=MANDATES["carol"], headers=h("carol")).status_code == 200
    r = client.post(f"/api/extensyvs/{mid}/lock", headers=h("alice"))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "locked"


def test_the_demo_payloads_constraints_are_satisfiable(client, demo):
    """Regression: approval_above -> the owner, and required_signoff -> legal (Carol) must both still lock."""
    r = client.post(f"/api/extensyvs/{demo['id']}/lock", headers=h("alice"))
    assert r.status_code == 200, r.text


def test_a_signoff_blocker_names_the_person_who_can_clear_it(client, demo):
    """'Waiting for legal sign-off' leaves the decider with nothing to do. It has to name Carol."""
    from app.db import session_scope
    from app.models import Decision, Extensyv
    from app.services import decisions as decisions_svc

    lock_everyone_and_start(client, demo["id"])
    did = demo["decisions"]["Acme renewal"]["id"]
    with session_scope() as s:
        d = s.get(Decision, did)
        option = d.options[0]
        violations = decisions_svc.commit_blockers(s, d, option, "alice")
    reasons = [v.reason for v in violations if v.kind == "required_signoff"]
    assert reasons and "legal" in reasons[0] and "Carol Okafor" in reasons[0]


def test_a_recommendation_lets_the_decider_approve_any_option(client, people):
    """The agents converge on one option; the decider may still disagree. Every option has to be approvable."""
    # Identical mandates, so the room genuinely converges and the card is a recommendation rather than a split.
    same = {"preferences": {"priorities": ["cost", "speed"], "red_lines": [], "notes": "Cheapest that ships."},
            "rules": [], "escalation_thresholds": {}}
    when = datetime.now(timezone.utc) + timedelta(hours=1)
    payload = extensyv_payload(when, with_decisions=False)
    mid = client.post("/api/extensyvs", json=payload, headers=h("alice")).json()["id"]
    for uid in VOTERS:
        assert client.put(f"/api/extensyvs/{mid}/mandates/me", json=same, headers=h(uid)).status_code == 200
    options = OPTIONS + [{"id": "c", "label": "Plan C", "detail": "Renegotiate in place.", "amount": 50000,
                          "term_months": 24, "exit_clause": False}]
    body = {"title": "Vendor choice", "decision_type": "approval", "decider_id": "alice", "options": options}
    did = client.post(f"/api/extensyvs/{mid}/decisions", json=body, headers=h("alice")).json()["id"]
    lock_everyone_and_start(client, mid)
    card = wait_card(client, "alice", did)
    assert card["card_type"] == "recommendation"
    offered = [o["option_id"] for o in card["payload"]["options"] if o["id"] == "approve"]
    assert set(offered) == {"a", "b", "c"}, f"only {offered} approvable"
    # and the room's answer still leads, so the recommendation does not lose its place
    assert offered[0] == card["payload"]["recommended_option_id"]
