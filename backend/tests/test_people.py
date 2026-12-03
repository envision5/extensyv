"""People workstream: external guests (one Extensyv, magic links, lock-out) and trust measurement."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import select

from app.agents import agent_token
from app.config import get_settings
from app.db import session_scope
from app.demo_data import extensyv_payload
from app.models import (
    AuditEvent,
    DecisionOutcome,
    EmailOutbox,
    GuestGrant,
    MagicLinkToken,
    Mandate,
    RepresentationRating,
)
from app.util import utcnow
from tests.conftest import h, lock_everyone_and_start, wait_card, wait_for
from tests.test_agent_tools import call, rpc

GUEST = "erin@vendor.example"


def magic_token(email: str = GUEST) -> str:
    with session_scope() as s:
        rows = s.exec(select(EmailOutbox).where(EmailOutbox.to_email == email).order_by(EmailOutbox.created_at)).all()
    assert rows, f"no e-mail to {email}"
    return re.search(r"/auth/magic\?token=([A-Za-z0-9_\-]+)", rows[-1].body).group(1)


def invite(client, mid: str, email: str = GUEST, **kw) -> dict:
    r = client.post(f"/api/extensyvs/{mid}/guests", headers=h("alice"),
                    json={"email": email, "name": "Erin Vendor", "authority_level": "consulted", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def guest_login(client, token: str) -> dict:
    r = client.get("/auth/magic", params={"token": token}, follow_redirects=False)
    assert r.status_code == 303, r.text
    cookie = r.cookies.get(get_settings().cookie_name)
    client.cookies.clear()
    assert cookie, r.headers.get("location")
    headers = {"Cookie": f"{get_settings().cookie_name}={cookie}"}
    me = client.get("/api/me", headers=headers).json()
    return {**headers, "X-CSRF-Token": me["csrf_token"], "_location": r.headers["location"], "_me": me}


def strip(headers: dict) -> dict:
    return {k: v for k, v in headers.items() if not k.startswith("_")}


def second_extensyv(client) -> str:
    start = datetime.now(timezone.utc) + timedelta(hours=2)
    r = client.post("/api/extensyvs", json={**extensyv_payload(start, with_decisions=False), "title": "Internal only"},
                    headers=h("alice"))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def audit_types() -> list[str]:
    with session_scope() as s:
        return [e.event_type for e in s.exec(select(AuditEvent)).all()]


# ----------------------------------------------------------------------------------------------- guests
def test_guest_magic_link_opens_only_the_granted_extensyv(client, demo):
    mid, other = demo["id"], second_extensyv(client)
    grant = invite(client, mid)
    assert grant["status"] == "active" and grant["authority_level"] == "consulted"
    with session_scope() as s:  # only the hash of the link is stored
        assert s.exec(select(MagicLinkToken)).one().id != magic_token()
        # a stray mandate in another Extensyv must not open it
        s.add(Mandate(extensyv_id=other, user_id=grant["user_id"], authority_level="informed"))
        s.commit()

    g = guest_login(client, magic_token())
    assert g["_location"] == f"/extensyvs/{mid}"
    me = g["_me"]
    assert me["membership"]["role"] == "guest" and me["session"]["method"] == "magic"
    lifetime = datetime.fromisoformat(me["session"]["expires_at"]) - datetime.now(timezone.utc)
    assert lifetime <= timedelta(hours=8, minutes=1)
    gh = strip(g)

    assert client.get(f"/api/extensyvs/{mid}", headers=gh).status_code == 200
    assert client.get(f"/api/extensyvs/{other}", headers=gh).status_code == 404
    assert client.get(f"/api/extensyvs/{other}/ledger", headers=gh).status_code == 404
    assert client.get(f"/api/extensyvs/{mid}/decisions", headers=gh).status_code == 200
    put = client.put(f"/api/extensyvs/{mid}/mandates/me", headers=gh,
                     json={"preferences": {"priorities": ["delivery dates"]}, "rules": [], "escalation_thresholds": {}})
    assert put.status_code == 200, put.text

    directory = client.get("/api/users", headers=gh).json()
    assert {u["id"] for u in directory} == {"alice", "bob", "carol", grant["user_id"]}  # no Dana: not a participant
    assert all(u["email"] is None for u in directory if u["id"] != grant["user_id"])
    for path in ("/api/org/members", "/api/org/audit", "/api/ledger", "/api/library/documents", "/api/integrations",
                 "/api/me/integrations", "/api/org"):
        assert client.get(path, headers=gh).status_code in (403, 404), path
    assert client.post("/api/extensyvs", headers=gh, json=extensyv_payload(datetime.now(timezone.utc))).status_code == 403
    assert client.get(f"/api/extensyvs/{mid}/guests", headers=gh).status_code == 403
    assert client.get("/scim/v2/Users", headers=gh).status_code == 401  # SCIM takes tokens, not sessions

    # members do not see guests in the directory
    assert grant["user_id"] not in {u["id"] for u in client.get("/api/users", headers=h("bob")).json()}
    listed = client.get(f"/api/extensyvs/{mid}/guests", headers=h("bob")).json()
    assert [x["user_id"] for x in listed] == [grant["user_id"]]

    # the link worked once
    again = client.get("/auth/magic", params={"token": magic_token()}, follow_redirects=False)
    assert again.status_code == 303 and again.headers["location"].startswith("/login?error=")
    assert {"guest_invited", "guest_login"} <= set(audit_types())


def test_guest_list_endpoint_scope(client, demo):
    """The Extensyv list relies on mandates (api/extensyvs.py); a guest's stray mandate elsewhere is still not openable."""
    mid = demo["id"]
    invite(client, mid)
    gh = strip(guest_login(client, magic_token()))
    assert [m["id"] for m in client.get("/api/extensyvs", headers=gh).json()] == [mid]


def test_magic_link_expires(client, demo):
    invite(client, demo["id"])
    with session_scope() as s:
        row = s.exec(select(MagicLinkToken)).one()
        row.expires_at = utcnow() - timedelta(seconds=1)
        s.add(row)
        s.commit()
    r = client.get("/auth/magic", params={"token": magic_token()}, follow_redirects=False)
    assert r.status_code == 303 and "expired" in r.headers["location"]
    assert client.get("/auth/magic", params={"token": "nonsense"}, follow_redirects=False).status_code == 303
    assert client.post("/auth/magic/request", json={"email": "nobody@nowhere.example"}).json() == {"ok": True}
    assert client.post("/auth/magic/request", json={"email": GUEST}).json() == {"ok": True}
    assert guest_login(client, magic_token())["_me"]["membership"]["role"] == "guest"  # the fresh link works


def test_revoked_or_expired_grant_locks_the_guest_out(client, demo):
    mid = demo["id"]
    uid = invite(client, mid)["user_id"]
    gh = strip(guest_login(client, magic_token()))
    assert client.get("/api/me", headers=gh).status_code == 200
    assert client.post(f"/api/extensyvs/{mid}/guests/{uid}/link", headers=h("bob")).status_code == 403
    assert client.delete(f"/api/extensyvs/{mid}/guests/{uid}", headers=h("bob")).status_code == 403
    r = client.delete(f"/api/extensyvs/{mid}/guests/{uid}", headers=h("alice"))
    assert r.status_code == 200 and r.json()["status"] == "revoked"
    assert client.get("/api/me", headers=gh).status_code == 401
    with session_scope() as s:
        assert s.exec(select(Mandate).where(Mandate.user_id == uid)).one().agent_state == "frozen"
    assert "guest_revoked" in audit_types()

    invite(client, mid)  # invited again: a new link, the agent is back
    gh = strip(guest_login(client, magic_token()))
    assert client.get(f"/api/extensyvs/{mid}", headers=gh).status_code == 200
    with session_scope() as s:
        g = s.exec(select(GuestGrant).where(GuestGrant.user_id == uid)).one()
        g.expires_at = utcnow() - timedelta(minutes=1)
        s.add(g)
        s.commit()
    assert client.get(f"/api/extensyvs/{mid}", headers=gh).status_code == 401
    assert client.get("/api/me", headers=gh).status_code == 401
    listed = client.get(f"/api/extensyvs/{mid}/guests", headers=h("alice")).json()
    assert listed[0]["status"] == "expired"


def test_guest_is_never_a_decider_and_member_paths_refuse_guests(client, demo):
    mid, other = demo["id"], second_extensyv(client)
    r = client.post(f"/api/extensyvs/{mid}/guests", headers=h("alice"),
                    json={"email": GUEST, "authority_level": "decider"})
    assert r.status_code == 422
    assert client.post(f"/api/extensyvs/{mid}/guests", headers=h("bob"), json={"email": GUEST}).status_code == 403
    assert client.post(f"/api/extensyvs/{mid}/guests", headers=h("alice"),
                       json={"email": "bob@acme.example"}).status_code == 409  # members are invited as members
    uid = invite(client, mid)["user_id"]

    # the member-invite paths: no other Extensyv, never decider/approver
    assert client.post(f"/api/extensyvs/{other}/invite", headers=h("alice"), json={"user_id": uid}).status_code == 422
    assert client.post(f"/api/extensyvs/{mid}/invite", headers=h("alice"),
                       json={"user_id": uid, "authority_level": "decider"}).status_code == 422
    opt = [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}]
    assert client.post(f"/api/extensyvs/{mid}/decisions", headers=h("alice"),
                       json={"title": "X", "options": opt, "decider_id": uid}).status_code == 422
    assert client.post(f"/api/extensyvs/{mid}/decisions", headers=h("alice"),
                       json={"title": "X", "options": opt, "rule": "approvers",
                             "approver_ids": ["alice", uid]}).status_code == 422
    payload = {**extensyv_payload(datetime.now(timezone.utc) + timedelta(hours=1), with_decisions=False),
               "invitees": [{"user_id": uid, "authority_level": "consulted"}]}
    assert client.post("/api/extensyvs", headers=h("alice"), json=payload).status_code == 422
    # an organization admin cannot turn a guest into a member, or invite someone as guest
    assert client.patch(f"/api/org/members/{uid}", headers=h("alice"), json={"role": "member"}).status_code == 409
    assert client.post("/api/org/members", headers=h("alice"),
                       json={"email": GUEST, "role": "member"}).status_code == 409


def test_sso_jit_never_creates_guest_memberships(client, people):
    from app.models import User
    from app.services import orgs
    from app.services.errors import Invalid
    with session_scope() as s:
        u = orgs.ensure_user(s, "zed@acme.example", "Zed")
        with pytest.raises(Invalid):
            orgs.add_member(s, people["org_id"], u, role="guest", source="jit")
        with pytest.raises(Invalid):
            orgs.add_member(s, people["org_id"], s.get(User, u.id), role="member", source="guest")
    r = client.patch("/api/org/settings", headers=h("alice"), json={"jit_default_role": "guest"})
    assert r.status_code == 422


# ----------------------------------------------------------------------------------------------- trust
def decide_logistics(client, demo) -> str:
    mid = demo["id"]
    lock_everyone_and_start(client, mid)
    logi = demo["decisions"]["Logistics consolidation"]
    card = wait_card(client, "alice", logi["id"])
    client.get(f"/api/cards/{card['id']}", headers=h("alice"))  # viewed
    choice = card["payload"]["options"][0]["option_id"]
    r = client.post(f"/api/cards/{card['id']}/respond", headers=h("alice"),
                    json={"response": "approve", "option_id": choice})
    assert r.status_code == 200, r.text
    wait_for(lambda: client.get(f"/api/decisions/{logi['id']}", headers=h("alice")).json()["status"] == "decided")
    return logi["id"]


def test_outcome_ratings_dashboard_and_suggestions(client, demo):
    did = decide_logistics(client, demo)
    from app.services import trust
    with session_scope() as s:
        o = s.exec(select(DecisionOutcome).where(DecisionOutcome.decision_id == did)).first()
    assert o is not None, "the decision_closed hook records the outcome"
    o = trust.record_outcome(did)  # callable on demand too (idempotent)
    with session_scope() as s:
        assert len(s.exec(select(DecisionOutcome).where(DecisionOutcome.decision_id == did)).all()) == 1
    assert o.outcome == "decided" and o.chosen_option_id
    assert set(o.per_agent) == {"alice", "bob", "carol"}
    assert all(a["top_choice"] and a["rank_of_chosen"] for a in o.per_agent.values())
    assert o.iterations >= 1 and o.human_actions >= 2  # viewed + answered
    assert o.minutes_replaced == 3 * 30 / 2  # three people, a 30-minute meeting, two decisions
    assert o.minutes_returned == max(0, o.minutes_replaced - o.human_actions * 3)
    assert isinstance(o.matched_recommendation, bool)

    pend = client.get("/api/trust/pending", headers=h("bob")).json()
    assert [p["decision_id"] for p in pend["ratings"]] == [did] and pend["ratings"][0]["chosen_option_label"]
    acme = demo["decisions"]["Acme renewal"]["id"]
    assert client.post("/api/trust/ratings", headers=h("bob"), json={"decision_id": acme, "score": 3}).status_code == 409
    assert client.post("/api/trust/ratings", headers=h("dana"), json={"decision_id": did, "score": 3}).status_code == 404
    assert client.post("/api/trust/ratings", headers=h("bob"), json={"decision_id": did, "score": 9}).status_code == 422
    note = "It ignored that I need a 12-month exit"
    r = client.post("/api/trust/ratings", headers=h("bob"), json={"decision_id": did, "score": 2, "note": note})
    assert r.status_code == 201 and r.json()["note"] == note
    with session_scope() as s:  # sealed at rest
        row = s.exec(select(RepresentationRating).where(RepresentationRating.user_id == "bob")).one()
        assert note not in json.dumps(row.note_sealed)
    assert client.get("/api/trust/pending", headers=h("bob")).json()["ratings"] == []
    client.post("/api/trust/ratings", headers=h("alice"), json={"decision_id": did, "score": 5})

    mine = client.get("/api/trust/me", headers=h("bob")).json()
    assert mine["average_score"] == 2 and mine["ratings_count"] == 1 and mine["history"][0]["note"] == note
    assert note not in json.dumps(client.get("/api/trust/me", headers=h("alice")).json())

    assert client.get("/api/trust/org", headers=h("bob")).status_code == 403
    org = client.get("/api/trust/org", headers=h("dana"))
    assert org.status_code == 200
    body = org.json()
    assert note not in json.dumps(body) and body["decisions"] >= 1 and body["ratings_count"] == 2
    assert {u["user_id"]: u["average_score"] for u in body["users"]}["bob"] == 2
    assert body["trend"] and body["hours_returned"] >= 0
    assert client.get("/api/trust/org", headers=h("alice")).status_code == 200  # owners too

    sug = client.get("/api/trust/suggestions", headers=h("bob")).json()
    assert sug["source"] == "heuristic" and sug["based_on"]["low_ratings"] == 1
    assert any(x["kind"] == "add_rule" and "12-month exit" in x["text"] for x in sug["suggestions"])
    assert client.get("/api/trust/suggestions", headers=h("alice")).json()["based_on"]["low_ratings"] == 0

    # follow-up opens 30 days after the rating
    r = client.post(f"/api/trust/ratings/{did}/follow-up", headers=h("bob"), json={"score": 4})
    assert r.status_code == 409
    with session_scope() as s:
        row = s.exec(select(RepresentationRating).where(RepresentationRating.user_id == "bob")).one()
        row.rated_at = utcnow() - timedelta(days=31)
        s.add(row)
        s.commit()
    assert [f["decision_id"] for f in client.get("/api/trust/pending", headers=h("bob")).json()["follow_ups"]] == [did]
    r = client.post(f"/api/trust/ratings/{did}/follow-up", headers=h("bob"), json={"score": 4})
    assert r.status_code == 200 and r.json()["follow_up_score"] == 4


def test_pending_is_computed_lazily_without_the_hook(client, demo):
    did = decide_logistics(client, demo)
    with session_scope() as s:  # as if the hook never ran
        for row in s.exec(select(DecisionOutcome)).all() + s.exec(select(RepresentationRating)).all():
            s.delete(row)
        s.commit()
    pend = client.get("/api/trust/pending", headers=h("carol")).json()
    assert did in [p["decision_id"] for p in pend["ratings"]]
    with session_scope() as s:
        assert s.exec(select(DecisionOutcome).where(DecisionOutcome.decision_id == did)).first() is not None


def test_mismatch_suggestions(client, demo):
    """Bob's agent ranked one option first, Bob voted for another: a mandate edit is suggested."""
    did = decide_logistics(client, demo)
    from app.models import Decision, Vote
    from app.services import trust
    with session_scope() as s:
        o = s.exec(select(DecisionOutcome).where(DecisionOutcome.decision_id == did)).one()
        d = s.get(Decision, did)
        top = o.per_agent["bob"]["top_choice"]
        other = next(x["id"] for x in d.options if x["id"] != top)
        s.add(Vote(extensyv_id=d.extensyv_id, decision_id=did, user_id="bob", choice="approve", option_id=other))
        s.commit()
    sug = client.get("/api/trust/suggestions", headers=h("bob")).json()
    assert sug["based_on"]["mismatches"] == 1 and sug["suggestions"]
    assert all(did in x["decision_ids"] for x in sug["suggestions"])
    assert trust.heuristic_suggestions({"low": [], "mismatches": [], "ratings": 0, "average": None}) == []


def test_my_track_record_tool_is_scoped_to_the_principal(client, demo):
    did = decide_logistics(client, demo)
    client.post("/api/trust/ratings", headers=h("bob"), json={"decision_id": did, "score": 1,
                                                              "note": "You conceded the term length"})
    client.post("/api/trust/ratings", headers=h("carol"), json={"decision_id": did, "score": 4,
                                                                "note": "Carol private note"})
    acme = demo["decisions"]["Acme renewal"]["id"]
    bob = call(client, agent_token.mint("acme-org", demo["id"], acme, "bob", 600), "my_track_record")
    assert bob["ratings_count"] == 1 and bob["average_score"] == 1
    assert [n["what_you_got_wrong"] for n in bob["principal_notes"]] == ["You conceded the term length"]
    carol = call(client, agent_token.mint("acme-org", demo["id"], acme, "carol", 600), "my_track_record")
    assert "You conceded" not in json.dumps(carol) and carol["principal_notes"][0]["what_you_got_wrong"] == \
        "Carol private note"
    assert call(client, agent_token.mint("globex-org", demo["id"], acme, "bob", 600),
                "my_track_record") == {"error": "decision not found"}


def test_guest_agent_token_works_only_with_a_live_grant(client, demo):
    mid = demo["id"]
    uid = invite(client, mid)["user_id"]
    acme = demo["decisions"]["Acme renewal"]["id"]
    token = agent_token.mint("acme-org", mid, acme, uid, 600)
    assert call(client, token, "my_track_record")["ratings_count"] == 0
    client.delete(f"/api/extensyvs/{mid}/guests/{uid}", headers=h("alice"))
    # the tool server itself (AgentAuth) refuses the revoked guest's agent token, for every tool
    assert rpc(client, token, "tools/call", {"name": "my_track_record", "arguments": {}}).status_code == 401
    assert rpc(client, token, "tools/list").status_code == 401
