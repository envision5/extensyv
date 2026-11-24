"""Tenant context for PostgreSQL row-level security.

Every transaction gets two transaction-local settings (`set_config(..., true)`, safe with connection pools):
- `app.org_id`: the organization a request or a deliberation task works for. RLS policies (migration 0002) only
  show and accept rows of that organization.
- `app.bypass_rls = on`: only when no tenant is set, i.e. identity work before an organization is known (sign-in,
  SCIM token lookup) and cross-tenant platform duties (scheduler, retention, e-mail and webhook delivery, CLI).

The tenant comes from the session's `info["tenant"]` (set by the auth dependency on the request session) or from the
`current_tenant` context variable (set for the rest of the request and for each deliberation task), so sessions
opened by services inside a request are scoped too. RLS is a second line of defence behind the application's own
checks: it catches a query that forgot its organization filter. It is not a defence against an attacker who can
run arbitrary SQL as the application role.
"""
from __future__ import annotations

import contextlib
import contextvars
from collections.abc import Iterator

from sqlalchemy import event, text
from sqlmodel import Session

current_tenant: contextvars.ContextVar[str | None] = contextvars.ContextVar("tenant", default=None)
_UNSET = object()


@contextlib.contextmanager
def as_tenant(org_id: str | None) -> Iterator[None]:
    """Run a block for another organization (or, with None, as platform code that bypasses RLS)."""
    token = current_tenant.set(org_id)
    try:
        yield
    finally:
        current_tenant.reset(token)


def bind(session: Session, org_id: str) -> None:
    """Scope an existing session to `org_id` from its next transaction on."""
    session.info["tenant"] = org_id
    if session.in_transaction():
        session.commit()  # the current transaction started unscoped; begin a scoped one


@event.listens_for(Session, "after_begin")
def _apply(session, transaction, connection) -> None:  # noqa: ANN001, ARG001
    if connection.dialect.name != "postgresql":
        return
    org = session.info.get("tenant") or current_tenant.get()
    connection.execute(text("SELECT set_config('app.org_id', :o, true), set_config('app.bypass_rls', :b, true)"),
                       {"o": org or "", "b": "off" if org else "on"})
