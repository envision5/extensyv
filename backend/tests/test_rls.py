"""PostgreSQL row-level security, as the restricted application role. Skipped without MEENOE_TEST_DB_URL."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlmodel import select

from app import tenancy
from app.db import session_scope
from app.models import AuditEvent, LedgerEvent, Mandate, Meenoe
from app.services import orgs
from tests.conftest import PG_URL, h

pytestmark = pytest.mark.skipif(not PG_URL, reason="set MEENOE_TEST_DB_URL to a PostgreSQL URL")
SOON = datetime.now(timezone.utc) + timedelta(hours=1)


@pytest.fixture
def two_tenants(client, demo):
    with session_scope() as s:
        org = orgs.create_org(s, "Globex", slug="globex", org_id="globex-org")
        orgs.add_member(s, org.id, orgs.ensure_user(s, "zed@globex.example", "Zed", user_id="zed"), role="owner")
    r = client.post("/api/meenoes", headers=h("zed"), json={"title": "Globex secret", "start_time": SOON.isoformat()})
    assert r.status_code == 201
    return demo["id"], r.json()["id"]


def test_a_query_without_an_org_filter_still_sees_one_tenant(two_tenants):
    acme, globex = two_tenants
    with tenancy.as_tenant("acme-org"), session_scope() as s:
        assert {m.id for m in s.exec(select(Meenoe)).all()} == {acme}  # no WHERE clause on purpose
        assert {m.meenoe_id for m in s.exec(select(Mandate)).all()} == {acme}
        assert {e.meenoe_id for e in s.exec(select(LedgerEvent)).all()} == {acme}
    with tenancy.as_tenant("globex-org"), session_scope() as s:
        assert {m.id for m in s.exec(select(Meenoe)).all()} == {globex}
    with session_scope() as s:  # platform code (no tenant) bypasses, e.g. the scheduler
        assert {m.id for m in s.exec(select(Meenoe)).all()} == {acme, globex}


def test_rows_cannot_be_written_into_another_tenant(two_tenants):
    with tenancy.as_tenant("acme-org"), session_scope() as s:
        s.add(Meenoe(org_id="globex-org", owner_id="zed", title="planted", start_time=SOON))
        with pytest.raises(DBAPIError, match="row-level security"):
            s.commit()


def test_ledger_and_audit_are_append_only_for_the_app_role(two_tenants):
    with session_scope() as s:
        for stmt in ("UPDATE ledgerevent SET actor_id = 'x'", "UPDATE audit_events SET actor_id = 'x'",
                     "DELETE FROM audit_events"):
            with pytest.raises(DBAPIError, match="permission denied"):
                s.execute(text(stmt))
            s.rollback()
        assert s.exec(select(LedgerEvent)).first() is not None  # reads still work


def test_the_app_role_is_not_privileged(client):
    with session_scope() as s:
        row = s.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")).one()
    assert row == (False, False)
