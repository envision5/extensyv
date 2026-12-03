"""PostgreSQL row-level security, as the restricted application role. Skipped without EXTENSYV_TEST_DB_URL."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlmodel import select

from app import tenancy
from app.db import session_scope
from app.models import (
    ActionItem, AuditEvent, Course, Document, LedgerEvent, Mandate, Extensyv, Poll, ReservedEntry, Signature, SignatureRequest, Vote,
)
from app.services import orgs
from tests.conftest import APP_ROLE, PG_URL, h

pytestmark = pytest.mark.skipif(not PG_URL, reason="set EXTENSYV_TEST_DB_URL to a PostgreSQL URL")
SOON = datetime.now(timezone.utc) + timedelta(hours=1)


@pytest.fixture
def two_tenants(client, demo):
    with session_scope() as s:
        org = orgs.create_org(s, "Globex", slug="globex", org_id="globex-org")
        orgs.add_member(s, org.id, orgs.ensure_user(s, "zed@globex.example", "Zed", user_id="zed"), role="owner")
    r = client.post("/api/extensyvs", headers=h("zed"), json={"title": "Globex secret", "start_time": SOON.isoformat()})
    assert r.status_code == 201
    return demo["id"], r.json()["id"]


def test_a_query_without_an_org_filter_still_sees_one_tenant(two_tenants):
    acme, globex = two_tenants
    with tenancy.as_tenant("acme-org"), session_scope() as s:
        assert {m.id for m in s.exec(select(Extensyv)).all()} == {acme}  # no WHERE clause on purpose
        assert {m.extensyv_id for m in s.exec(select(Mandate)).all()} == {acme}
        assert {e.extensyv_id for e in s.exec(select(LedgerEvent)).all()} == {acme}
    with tenancy.as_tenant("globex-org"), session_scope() as s:
        assert {m.id for m in s.exec(select(Extensyv)).all()} == {globex}
    with session_scope() as s:  # platform code (no tenant) bypasses, e.g. the scheduler
        assert {m.id for m in s.exec(select(Extensyv)).all()} == {acme, globex}


def test_rows_cannot_be_written_into_another_tenant(two_tenants):
    with tenancy.as_tenant("acme-org"), session_scope() as s:
        s.add(Extensyv(org_id="globex-org", owner_id="zed", title="planted", start_time=SOON))
        with pytest.raises(DBAPIError, match="row-level security"):
            s.commit()


def _plant_new_feature_rows(org_id: str, extensyv_id: str, owner: str) -> None:
    with tenancy.as_tenant(org_id), session_scope() as s:
        s.add(Document(org_id=org_id, extensyv_id=extensyv_id, owner_id=owner, filename=f"{org_id}.txt", mime="text/plain",
                       kind="txt", size=1, sha256="0" * 64))
        s.add(ActionItem(org_id=org_id, extensyv_id=extensyv_id, title=f"{org_id} task", created_by=owner))
        s.add(Vote(extensyv_id=extensyv_id, decision_id=f"{extensyv_id}-d", user_id=owner, choice="approve"))
        s.commit()


def test_new_feature_tables_are_isolated_per_tenant(two_tenants):
    """Migration 0003: documents and action items (org_id policy), votes (policy through their Extensyv)."""
    acme, globex = two_tenants
    _plant_new_feature_rows("acme-org", acme, "alice")
    _plant_new_feature_rows("globex-org", globex, "zed")
    for org, mine, other in (("acme-org", acme, globex), ("globex-org", globex, acme)):
        with tenancy.as_tenant(org), session_scope() as s:  # no WHERE clause on purpose
            assert {d.org_id for d in s.exec(select(Document)).all()} == {org}
            assert {a.extensyv_id for a in s.exec(select(ActionItem)).all()} == {mine}
            assert {v.extensyv_id for v in s.exec(select(Vote)).all()} == {mine}
            # another tenant's rows are invisible to UPDATE and DELETE too
            assert s.execute(text("UPDATE votes SET choice = 'reject' WHERE extensyv_id = :m"), {"m": other}).rowcount == 0
            assert s.execute(text("DELETE FROM action_items WHERE extensyv_id = :m"), {"m": other}).rowcount == 0
            s.commit()
    with session_scope() as s:  # platform code (no tenant) sees both
        assert {v.extensyv_id for v in s.exec(select(Vote)).all()} == {acme, globex}
        assert {v.choice for v in s.exec(select(Vote)).all()} == {"approve"}


@pytest.mark.parametrize("make", [
    lambda globex: Document(org_id="globex-org", owner_id="zed", filename="x.txt", mime="text/plain", kind="txt",
                            size=1, sha256="0" * 64),
    lambda globex: ActionItem(org_id="globex-org", extensyv_id=globex, title="planted", created_by="alice"),
    lambda globex: Vote(extensyv_id=globex, decision_id="d", user_id="alice", choice="approve"),
], ids=["documents", "action_items", "votes"])
def test_new_feature_rows_cannot_be_written_into_another_tenant(two_tenants, make):
    _, globex = two_tenants
    with tenancy.as_tenant("acme-org"), session_scope() as s:
        s.add(make(globex))
        with pytest.raises(DBAPIError, match="row-level security"):
            s.commit()


def test_reserved_entries_are_isolated_per_tenant(two_tenants):
    """Migration 0005: a person's "never without me" list is invisible to other tenants, read, write and delete."""
    for org, user in (("acme-org", "alice"), ("globex-org", "zed")):
        with tenancy.as_tenant(org), session_scope() as s:
            s.add(ReservedEntry(org_id=org, tier="personal", user_id=user, class_id="delete_data", created_by=user))
            s.commit()
    with tenancy.as_tenant("acme-org"), session_scope() as s:  # no WHERE clause on purpose
        assert {e.org_id for e in s.exec(select(ReservedEntry)).all()} == {"acme-org"}
        assert s.execute(text("DELETE FROM reserved_entries WHERE org_id = 'globex-org'")).rowcount == 0
        s.add(ReservedEntry(org_id="globex-org", tier="personal", user_id="zed", class_id="delete_data", created_by="x"))
        with pytest.raises(DBAPIError, match="row-level security"):
            s.commit()
def test_series_and_templates_are_isolated_per_tenant(two_tenants):
    """Migration 0010: recurring Extensyvs, their runs and saved drafts belong to one tenant."""
    from datetime import datetime, timezone
    from app.models import ExtensyvSeries, ExtensyvTemplate, SeriesRun
    when = datetime(2030, 1, 1, tzinfo=timezone.utc)
    for org, user in (("acme-org", "alice"), ("globex-org", "zed")):
        with tenancy.as_tenant(org), session_scope() as s:
            row = ExtensyvSeries(org_id=org, owner_id=user, title="Weekly", next_start=when)
            s.add(row)
            s.add(SeriesRun(org_id=org, series_id=row.id, starts_at=when))
            s.add(ExtensyvTemplate(org_id=org, owner_id=user, name="T"))
            s.commit()
    with tenancy.as_tenant("acme-org"), session_scope() as s:  # no WHERE clause on purpose
        for model in (ExtensyvSeries, SeriesRun, ExtensyvTemplate):
            assert {r.org_id for r in s.exec(select(model)).all()} == {"acme-org"}
        for table in ("extensyv_series", "extensyv_series_runs", "extensyv_templates"):
            assert s.execute(text(f"DELETE FROM {table} WHERE org_id = 'globex-org'")).rowcount == 0
        s.add(ExtensyvTemplate(org_id="globex-org", owner_id="zed", name="Sneaky"))
        with pytest.raises(DBAPIError, match="row-level security"):
            s.commit()
def test_shadow_comparisons_are_isolated_and_cannot_be_edited(two_tenants):
    """Migration 0011: what the real meeting decided is per tenant, and the app role cannot UPDATE it."""
    from app.models import ShadowComparison
    for org, user in (("acme-org", "alice"), ("globex-org", "zed")):
        with tenancy.as_tenant(org), session_scope() as s:
            s.add(ShadowComparison(org_id=org, extensyv_id=f"m-{org}", decision_id=f"d-{org}", recorded_by=user))
            s.commit()
    with tenancy.as_tenant("acme-org"), session_scope() as s:
        assert {r.org_id for r in s.exec(select(ShadowComparison)).all()} == {"acme-org"}
        assert s.execute(text("DELETE FROM shadow_comparisons WHERE org_id = 'globex-org'")).rowcount == 0
        with pytest.raises(DBAPIError, match="permission denied"):
            s.execute(text("UPDATE shadow_comparisons SET real_option_id = 'x' WHERE org_id = 'acme-org'"))
def test_providers_and_models_are_isolated_per_tenant(two_tenants):
    """Migration 0013: an organization's model providers and the models it chose are invisible to other tenants."""
    from app.models import AiModel, AiProvider
    for org in ("acme-org", "globex-org"):
        with tenancy.as_tenant(org), session_scope() as s:
            p = AiProvider(org_id=org, name="P", kind="openai", base_url="https://8.8.8.8/v1")
            s.add(p)
            s.add(AiModel(org_id=org, provider_id=p.id, model_id="m", kind="text"))
            s.commit()
    with tenancy.as_tenant("acme-org"), session_scope() as s:  # no WHERE clause on purpose
        for model in (AiProvider, AiModel):
            assert {r.org_id for r in s.exec(select(model)).all()} == {"acme-org"}
        for table in ("ai_providers", "ai_models"):
            assert s.execute(text(f"DELETE FROM {table} WHERE org_id = 'globex-org'")).rowcount == 0
        s.add(AiProvider(org_id="globex-org", name="Sneaky", kind="openai", base_url="https://8.8.8.8/v1"))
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
def test_follow_up_tables_are_isolated_per_tenant_and_a_signature_cannot_be_updated(two_tenants):
    """Migration 0014: polls, courses and signature requests follow the org_id policy; the application role may not UPDATE a signature."""
    acme, globex = two_tenants
    for org, mid, owner in (("acme-org", acme, "alice"), ("globex-org", globex, "zed")):
        with tenancy.as_tenant(org), session_scope() as s:
            s.add(Poll(org_id=org, extensyv_id=mid, title=f"{org} poll", created_by=owner))
            s.add(Course(org_id=org, extensyv_id=mid, title=f"{org} course", created_by=owner))
            s.add(SignatureRequest(org_id=org, extensyv_id=mid, title=f"{org} request", created_by=owner))
            s.add(Signature(org_id=org, extensyv_id=mid, request_id=f"{org}-r", user_id=owner, typed_name="x", seal="s"))
            s.commit()
    for org, mine in (("acme-org", acme), ("globex-org", globex)):
        with tenancy.as_tenant(org), session_scope() as s:  # no WHERE clause on purpose
            assert {p.extensyv_id for p in s.exec(select(Poll)).all()} == {mine}
            assert {c.extensyv_id for c in s.exec(select(Course)).all()} == {mine}
            assert {r.extensyv_id for r in s.exec(select(SignatureRequest)).all()} == {mine}
            assert {x.extensyv_id for x in s.exec(select(Signature)).all()} == {mine}
    with tenancy.as_tenant("acme-org"), session_scope() as s:
        with pytest.raises(DBAPIError, match="permission denied"):
            s.execute(text("UPDATE signatures SET typed_name = 'changed'"))


# Tables that carry org_id but are deliberately not tenant-scoped by row-level security: they are the
# identity and session layer itself (migration 0001), which the application authorizes in code.
GLOBAL_TABLES = {"auth_sessions", "email_outbox", "memberships", "scim_tokens"}
# Tables whose rows must never change once written. Migration 0002 sets ALTER DEFAULT PRIVILEGES so every
# table created afterwards inherits UPDATE from the application role; a GRANT only adds privileges, so each
# of these needs an explicit REVOKE.
NEVER_UPDATED = ("ledgerevent", "audit_events", "shadow_comparisons", "signatures")


def test_every_tenant_table_has_row_level_security(client):
    """A table with an org_id that no policy covers is readable by every tenant.

    This is the guard that catches a migration that creates a table and forgets to call `_rls_up()`.
    """
    with session_scope() as s:
        rows = s.execute(text("""
            SELECT c.relname,
                   c.relrowsecurity,
                   (SELECT count(*) FROM pg_policies p WHERE p.tablename = c.relname) AS policies
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'org_id'
                                 AND a.attnum > 0 AND NOT a.attisdropped
            WHERE n.nspname = 'public' AND c.relkind = 'r'
            ORDER BY c.relname
        """)).all()
    assert rows, "no tables found: the schema was not migrated"
    unprotected = [name for name, rls, policies in rows
                   if name not in GLOBAL_TABLES and (not rls or not policies)]
    assert not unprotected, f"tenant tables without row-level security: {unprotected}"


def test_the_app_role_cannot_update_a_row_that_must_not_change(client):
    """Migration 0002's default privileges give the application role UPDATE on every table created later.

    A GRANT only adds privileges, so a table that must never change needs an explicit REVOKE.
    """
    with session_scope() as s:
        for table in NEVER_UPDATED:
            may_update = s.execute(
                text("SELECT has_table_privilege(:role, :table, 'UPDATE')"),
                {"role": APP_ROLE, "table": table}).scalar()
            assert not may_update, f"the application role may UPDATE {table}"
