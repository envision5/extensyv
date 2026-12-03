"""Tenancy, member administration, SCIM, audit, privacy, retention, LLM budgets, jobs, hardening."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import select

from app.db import session_scope
from app.demo_data import extensyv_payload
from app.models import (
    AuditEvent,
    DeliberationMessage,
    EmailOutbox,
    LedgerEvent,
    Mandate,
    Extensyv,
    Organization,
    User,
)
from app.orchestrator import jobs
from app.security import RateLimiter
from app.services import orgs, privacy
from app.util import utcnow
from tests.conftest import h, lock_everyone_and_start, wait_card, wait_for

SOON = datetime.now(timezone.utc) + timedelta(hours=1)


@pytest.fixture
def globex(client, people):
    """A second tenant with its own owner, Zed, and one Extensyv."""
    with session_scope() as s:
        org = orgs.create_org(s, "Globex", slug="globex", org_id="globex-org")
        zed = orgs.ensure_user(s, "zed@globex.example", "Zed", user_id="zed")
        orgs.add_member(s, org.id, zed, role="owner")
    r = client.post("/api/extensyvs", headers=h("zed"),
                    json={"title": "Globex secret", "start_time": SOON.isoformat()})
    assert r.status_code == 201, r.text
    return {"org_id": org.id, "extensyv_id": r.json()["id"]}


# ----------------------------------------------------------------------------------------------- tenancy
def test_tenants_cannot_see_each_other(client, demo, globex):
    gid, aid = globex["extensyv_id"], demo["id"]
    for path in (f"/api/extensyvs/{gid}", f"/api/extensyvs/{gid}/ledger", f"/api/extensyvs/{gid}/decisions",
                 f"/api/extensyvs/{gid}/mandates/me"):
        assert client.get(path, headers=h("alice")).status_code == 404, path
        assert client.get(path, headers=h("dana")).status_code == 404, path  # Acme's auditor too
    assert all(m["id"] != gid for m in client.get("/api/extensyvs", headers=h("alice")).json())
    assert {u["id"] for u in client.get("/api/users", headers=h("alice")).json()} == {"alice", "bob", "carol", "dana"}
    assert {e["extensyv_id"] for e in client.get("/api/ledger", headers=h("zed")).json()} == {gid}
    # cross-tenant invitations are refused
    r = client.post(f"/api/extensyvs/{aid}/invite", headers=h("alice"), json={"user_id": "zed"})
    assert r.status_code == 422
    r = client.post("/api/extensyvs", headers=h("zed"), json={"title": "x", "start_time": SOON.isoformat(),
                                                            "invitees": [{"user_id": "alice"}]})
    assert r.status_code == 422
    assert client.get(f"/api/decisions/{demo['decisions']['Acme renewal']['id']}", headers=h("zed")).status_code == 404


def test_auditors_read_the_org_ledger_but_cannot_act(client, demo):
    mid = demo["id"]
    assert client.get(f"/api/extensyvs/{mid}/ledger", headers=h("dana")).status_code == 200
    assert client.get(f"/api/extensyvs/{mid}/ledger/verify", headers=h("dana")).json()["ok"]
    assert {e["extensyv_id"] for e in client.get("/api/ledger", headers=h("dana")).json()} == {mid}
    assert client.get(f"/api/extensyvs/{mid}", headers=h("dana")).status_code == 404  # not a participant
    assert client.post("/api/extensyvs", headers=h("dana"),
                       json={"title": "x", "start_time": SOON.isoformat()}).status_code == 403
    assert client.get("/api/org/audit", headers=h("dana")).status_code == 200
    assert client.get("/api/org/members", headers=h("dana")).status_code == 403


def test_users_can_switch_between_their_organizations(client, people, globex):
    with session_scope() as s:
        orgs.add_member(s, globex["org_id"], s.get(User, "bob"))
    headers = h("bob")
    me = client.get("/api/me", headers=headers).json()
    assert {o["slug"] for o in me["orgs"]} == {"acme", "globex"}
    assert client.post("/api/me/org", headers=headers, json={"org_id": "globex-org"}).status_code == 200
    assert client.get("/api/me", headers=headers).json()["org"]["slug"] == "globex"
    assert client.post("/api/me/org", headers=h("alice"), json={"org_id": "globex-org"}).status_code == 403


# ----------------------------------------------------------------------------------------------- administration
def test_member_lifecycle_is_admin_only_and_audited(client, people):
    r = client.post("/api/org/members", headers=h("alice"),
                    json={"email": "Erin@Acme.example", "name": "Erin", "functional_roles": ["Finance"]})
    assert r.status_code == 201, r.text
    erin = r.json()
    assert erin["status"] == "invited" and erin["functional_roles"] == ["finance"] and erin["email"] == "erin@acme.example"
    with session_scope() as s:
        assert s.exec(select(EmailOutbox).where(EmailOutbox.to_email == "erin@acme.example")).first()
    assert client.post("/api/org/members", headers=h("alice"), json={"email": "erin@acme.example"}).status_code == 409
    assert client.post("/api/org/members", headers=h("bob"), json={"email": "x@acme.example"}).status_code == 403
    assert client.get("/api/org/members", headers=h("bob")).status_code == 403

    bob = h("bob")
    assert client.get("/api/me", headers=bob).status_code == 200
    assert client.post("/api/org/members/bob/deactivate", headers=h("alice")).json()["status"] == "deactivated"
    assert client.get("/api/me", headers=bob).status_code == 401  # sessions revoked at once
    assert client.post("/api/org/members/bob/reactivate", headers=h("alice")).json()["status"] == "active"
    from tests.conftest import _sessions
    _sessions.clear()  # Bob signs in again after reactivation

    # the last owner cannot be demoted, and admins cannot touch owners
    assert client.patch("/api/org/members/alice", headers=h("alice"), json={"role": "admin"}).status_code == 409
    assert client.patch("/api/org/members/bob", headers=h("alice"), json={"role": "admin"}).json()["role"] == "admin"
    assert client.patch("/api/org/members/alice", headers=h("bob"), json={"role": "member"}).status_code == 403
    assert client.post("/api/org/members/alice/deactivate", headers=h("alice")).status_code == 409

    events = [e["event_type"] for e in client.get("/api/org/audit", headers=h("alice")).json()]
    for t in ("member_invited", "member_deactivated", "member_reactivated", "member_updated"):
        assert t in events
    assert client.get("/api/org/audit/verify", headers=h("dana")).json()["ok"]


def test_signoff_roles_are_granted_by_the_organization(client, demo):
    did = demo["decisions"]["Acme renewal"]["id"]
    assert client.patch("/api/org/members/carol", headers=h("alice"), json={"functional_roles": []}).status_code == 200
    r = client.post(f"/api/decisions/{did}/signoffs", headers=h("carol"), json={"role": "legal"})
    assert r.status_code == 403
    client.patch("/api/org/members/carol", headers=h("alice"), json={"functional_roles": ["legal"]})
    assert client.post(f"/api/decisions/{did}/signoffs", headers=h("carol"), json={"role": "legal"}).status_code == 201


def test_org_settings_are_validated(client, people):
    r = client.patch("/api/org/settings", headers=h("alice"), json={"retention_days": 365, "llm_monthly_call_budget": 5})
    assert r.status_code == 200 and r.json()["settings"]["retention_days"] == 365
    assert client.patch("/api/org/settings", headers=h("alice"), json={"retention_days": 0}).status_code == 422
    assert client.patch("/api/org/settings", headers=h("bob"), json={"retention_days": 9}).status_code == 403
    assert "settings" not in client.get("/api/org", headers=h("bob")).json()


# ----------------------------------------------------------------------------------------------- SCIM
def scim(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/scim+json"}


def test_scim_provisions_and_deprovisions_users_and_roles(client, people, globex):
    token = client.post("/api/org/scim-tokens", headers=h("alice"), json={"name": "Entra"}).json()["token"]
    assert client.get("/scim/v2/Users", headers=scim("wrong")).status_code == 401

    r = client.post("/scim/v2/Users", headers=scim(token), json={
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"], "userName": "frank@acme.example",
        "externalId": "aad-frank", "name": {"givenName": "Frank", "familyName": "Ng"}, "active": True})
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    assert r.headers["content-type"].startswith("application/scim+json")
    found = client.get("/scim/v2/Users", headers=scim(token), params={"filter": 'userName eq "frank@acme.example"'})
    assert found.json()["totalResults"] == 1 and found.json()["Resources"][0]["externalId"] == "aad-frank"
    assert client.post("/scim/v2/Users", headers=scim(token), json={"userName": "frank@acme.example"}).status_code == 409
    assert client.get("/scim/v2/Users/zed", headers=scim(token)).status_code == 404  # other tenant

    # groups grant functional roles
    g = client.post("/scim/v2/Groups", headers=scim(token), json={"displayName": "Legal", "members": [{"value": fid}]})
    assert g.status_code == 201
    roles = {u["id"]: u["roles"] for u in client.get("/api/users", headers=h("alice")).json()}
    assert roles[fid] == ["legal"]
    client.patch(f"/scim/v2/Groups/{g.json()['id']}", headers=scim(token), json={
        "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
        "Operations": [{"op": "remove", "path": f'members[value eq "{fid}"]'}]})
    roles = {u["id"]: u["roles"] for u in client.get("/api/users", headers=h("alice")).json()}
    assert roles[fid] == []

    # Entra de-provisions with PATCH active "False" (a string)
    frank = h(fid)
    assert client.get("/api/me", headers=frank).status_code == 200
    r = client.patch(f"/scim/v2/Users/{fid}", headers=scim(token), json={
        "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
        "Operations": [{"op": "Replace", "path": "active", "value": "False"}]})
    assert r.status_code == 200 and r.json()["active"] is False
    assert client.get("/api/me", headers=frank).status_code == 401
    assert client.delete(f"/scim/v2/Users/{fid}", headers=scim(token)).status_code == 204

    tid = client.get("/api/org/scim-tokens", headers=h("alice")).json()[0]["id"]
    client.delete(f"/api/org/scim-tokens/{tid}", headers=h("alice"))
    assert client.get("/scim/v2/Users", headers=scim(token)).status_code == 401
    assert "scim_user_created" in [e["event_type"] for e in client.get("/api/org/audit", headers=h("alice")).json()]


# ----------------------------------------------------------------------------------------------- privacy
def test_erasure_anonymises_a_person_but_keeps_the_ledger_valid(client, demo):
    mid, did = demo["id"], demo["decisions"]["Acme renewal"]["id"]
    client.post(f"/api/decisions/{did}/messages", headers=h("bob"), json={"content": "my private opinion"})
    assert client.post("/api/org/members/bob/erase", headers=h("carol")).status_code == 403  # owner only
    r = client.post("/api/org/members/bob/erase", headers=h("alice"))
    assert r.status_code == 200 and r.json()["name"] == "Erased user" and r.json()["email"] is None
    with session_scope() as s:
        assert s.get(User, "bob").status == "erased"
        assert all(m.content != "my private opinion" for m in s.exec(select(DeliberationMessage)).all())
        mandate = s.exec(select(Mandate).where(Mandate.user_id == "bob")).first()
        assert mandate.preferences == {} and mandate.rules == []
    assert client.get(f"/api/extensyvs/{mid}/ledger/verify", headers=h("alice")).json()["ok"]
    assert client.get("/api/me", headers=h("bob")).status_code == 401


def test_personal_and_ledger_exports(client, demo):
    data = client.get("/api/me/export", headers=h("bob")).json()
    assert data["user"]["email"] == "bob@acme.example" and data["mandates"][0]["rules"]
    exported = client.get(f"/api/extensyvs/{demo['id']}/ledger/export", headers=h("dana")).json()
    assert exported["verification"]["ok"] and exported["events"][0]["event_type"] == "extensyv_created"


def test_retention_purges_closed_extensyvs_and_records_proof(client, demo):
    mid = demo["id"]
    with session_scope() as s:
        org = s.get(Organization, "acme-org")
        org.settings = {**org.settings, "retention_days": 30}
        m = s.get(Extensyv, mid)
        m.status, m.created_at = "closed", utcnow() - timedelta(days=31)
        s.add(org)
        s.add(m)
        s.commit()
    assert privacy.run_retention() == 1
    with session_scope() as s:
        assert s.get(Extensyv, mid) is None
        assert not s.exec(select(LedgerEvent).where(LedgerEvent.extensyv_id == mid)).all()
        proof = s.exec(select(AuditEvent).where(AuditEvent.event_type == "extensyv_purged")).one()
        assert proof.payload["ledger_head"] and proof.payload["ledger_ok"]


# ----------------------------------------------------------------------------------------------- LLM budget
def test_llm_budget_makes_agents_abstain_visibly(client, demo):
    client.patch("/api/org/settings", headers=h("alice"), json={"llm_monthly_call_budget": 1})
    lock_everyone_and_start(client, demo["id"])
    did = demo["decisions"]["Acme renewal"]["id"]

    def abstained():
        msgs = client.get(f"/api/decisions/{did}/messages", headers=h("alice")).json()
        return [m for m in msgs if "budget" in m["content"]]
    assert wait_for(abstained, what="a budget abstention")
    usage = client.get("/api/org/usage", headers=h("alice")).json()
    assert usage["budget"] == 1 and usage["months"][0]["calls"] >= 1


def test_usage_is_metered_per_organization(client, demo):
    lock_everyone_and_start(client, demo["id"])
    wait_card(client, "alice", demo["decisions"]["Acme renewal"]["id"])
    months = client.get("/api/org/usage", headers=h("alice")).json()["months"]
    assert months[0]["calls"] > 0 and months[0]["by_station"].get("proposal")


# ----------------------------------------------------------------------------------------------- workers
def test_job_claims_and_leases_are_exclusive(client, people):
    with session_scope() as s:
        s.add(Extensyv(id="m-x", org_id="acme-org", owner_id="alice", title="x", start_time=SOON))
        s.commit()
    assert jobs.enqueue_iteration("d-1") and not jobs.enqueue_iteration("d-1")  # deduplicated
    a = jobs.claim("worker-a", lease_seconds=30)
    assert [j.decision_id for j in a] == ["d-1"]
    assert jobs.claim("worker-b", lease_seconds=30) == []
    assert jobs.reap_expired() == []  # lease still valid
    jobs.renew("worker-a", [a[0].id], lease_seconds=-1)  # simulate a worker that stopped renewing
    assert jobs.reap_expired() == ["d-1"]

    assert jobs.acquire_lease("test-lease", "a", 30) and jobs.acquire_lease("test-lease", "a", 30)
    assert not jobs.acquire_lease("test-lease", "b", 30)
    jobs.release_lease("test-lease", "a")
    assert jobs.acquire_lease("test-lease", "b", 30)


def test_email_outbox_is_delivered_by_the_worker(client, people):
    from app.services import notify
    notify.enqueue("someone@acme.example", "hello", "body", "acme-org")
    asyncio.run(notify.deliver_pending())  # the test app's scheduler (every 0.05 s) may have sent it already

    def status() -> str | None:
        with session_scope() as s:
            row = s.exec(select(EmailOutbox).where(EmailOutbox.to_email == "someone@acme.example")).one()
            return row.status if row.status == "sent" else None
    assert wait_for(status, timeout=5, what="email sent") == "sent"


# ----------------------------------------------------------------------------------------------- hardening
def test_security_headers_request_ids_and_body_limit(client, people):
    r = client.get("/api/me", headers=h("alice"))
    for header in ("x-content-type-options", "x-frame-options", "referrer-policy", "x-request-id"):
        assert header in r.headers
    assert r.headers["cache-control"] == "no-store"
    assert client.get("/health", headers={"X-Request-ID": "trace-12345678"}).headers["x-request-id"] == "trace-12345678"
    big = "x" * 1_100_000
    assert client.post(f"/api/decisions/x/messages", headers=h("alice"), content=big).status_code == 413


def test_rate_limiter_counts_per_window():
    rl = RateLimiter()
    results = [asyncio.run(rl.hit("k", 3)) for _ in range(4)]
    assert results == [True, True, True, False]


def test_health_ready_and_metrics(client):
    assert client.get("/health/ready").json()["checks"]["database"] == "ok"
    assert b"extensyv_http_requests_total" in client.get("/metrics").content


def test_extensyv_invitees_get_an_email(client, people):
    client.post("/api/extensyvs", headers=h("alice"), json=extensyv_payload(SOON, with_decisions=False))
    with session_scope() as s:
        subjects = {(e.to_email, e.subject) for e in s.exec(select(EmailOutbox)).all()}
    assert ("bob@acme.example", "Set your mandate: Q4 Vendor Consolidation") in subjects
