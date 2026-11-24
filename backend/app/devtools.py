"""Helpers for seeding, tests and scripts. They act directly on the database (never exposed over HTTP)."""
from __future__ import annotations

from sqlmodel import Session

from .config import get_settings
from .db import session_scope
from .demo_data import DEMO_ORG, USERS
from .models import Organization, User
from .services import orgs, sessions


def seed_demo_people(s: Session | None = None) -> Organization:
    """The Acme Corp organization with Alice (owner), Bob, Carol (legal) and Dana (auditor). Idempotent."""
    def run(s: Session) -> Organization:
        org = s.get(Organization, DEMO_ORG["id"]) or orgs.create_org(
            s, DEMO_ORG["name"], slug=DEMO_ORG["slug"], external_id=DEMO_ORG["external_id"],
            settings={"jit_provisioning": True}, org_id=DEMO_ORG["id"])
        for u in USERS:
            user = s.get(User, u["id"]) or orgs.ensure_user(s, u["email"], u["name"], u["title"], user_id=u["id"])
            orgs.add_member(s, org.id, user, role=u["org_role"], functional=u["roles"], source="manual")
        return org

    if s is not None:
        return run(s)
    with session_scope() as s2:
        return run(s2)


def session_headers(user_id: str, org_id: str | None = None) -> dict[str, str]:
    """Cookie + CSRF headers for a fresh session of `user_id` (tests and headless scripts)."""
    with session_scope() as s:
        if org_id is None:
            memberships = orgs.active_memberships(s, user_id)
            org_id = memberships[0][0].org_id if memberships else None
        issued = sessions.create(s, user_id, org_id, method="dev")
        return {"Cookie": f"{get_settings().cookie_name}={issued.token}", "X-CSRF-Token": issued.session.csrf_token}
