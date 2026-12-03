"""Tenancy and identity: organizations, memberships, external identities, sessions, SCIM, security audit."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field, optional_dt, required_dt

ORG_ROLES = ("owner", "admin", "member", "auditor", "guest")  # guest: an external person, see models/people.py
ADMIN_ROLES = {"owner", "admin"}


class Organization(SQLModel, table=True):
    """A customer (tenant). `external_id` is the organization alias the identity provider puts in tokens."""
    __tablename__ = "organizations"

    id: str = Field(default_factory=new_id, primary_key=True)
    name: str
    slug: str = Field(index=True, unique=True)
    external_id: str | None = Field(default=None, index=True, unique=True)
    status: str = "active"  # active | suspended
    # jit_provisioning: create a membership on first SSO login when the token names this organization
    # retention_days: purge closed Extensyvs after N days (None keeps them)
    # llm_monthly_call_budget: cap on model calls per calendar month (None is unlimited)
    settings: dict = json_field(dict)
    created_at: datetime = created_field()


class Membership(SQLModel, table=True):
    """A user's place in one organization. Functional roles (e.g. "legal") satisfy sign-off constraints."""
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("org_id", "user_id", name="uq_membership_org_user"),)

    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(foreign_key="organizations.id", index=True)
    user_id: str = Field(foreign_key="users.id", index=True)
    role: str = "member"  # owner | admin | member | auditor | guest (external, limited to GuestGrant Extensyvs)
    functional_roles: list[str] = json_field(list)
    status: str = "active"  # invited | active | deactivated
    source: str = "manual"  # manual | invite | jit | scim | guest
    scim_external_id: str | None = None
    invited_by: str | None = None
    created_at: datetime = created_field()
    updated_at: datetime = created_field()


class Identity(SQLModel, table=True):
    """Links an external identity (issuer + subject) to an Extensyv user."""
    __tablename__ = "identities"
    __table_args__ = (UniqueConstraint("issuer", "subject", name="uq_identity_issuer_subject"),)

    id: str = Field(default_factory=new_id, primary_key=True)
    user_id: str = Field(foreign_key="users.id", index=True)
    issuer: str
    subject: str
    created_at: datetime = created_field()
    last_used_at: datetime | None = optional_dt()


class AuthSession(SQLModel, table=True):
    """A browser session. The cookie holds a random token; only its SHA-256 hash is stored here."""
    __tablename__ = "auth_sessions"

    id: str = Field(primary_key=True)  # sha256(token)
    user_id: str = Field(foreign_key="users.id", index=True)
    org_id: str | None = Field(default=None, foreign_key="organizations.id")
    csrf_token: str
    auth_method: str = "oidc"  # oidc | dev | magic (guest sign-in link)
    id_token: str | None = None  # kept server-side for RP-initiated logout (id_token_hint)
    ip: str | None = None
    user_agent: str | None = None
    created_at: datetime = created_field()
    last_seen_at: datetime = created_field()
    expires_at: datetime = required_dt()
    revoked_at: datetime | None = optional_dt()


class LoginState(SQLModel, table=True):
    """One OIDC authorization request in flight (state, nonce, PKCE verifier). Single use, short-lived."""
    __tablename__ = "login_states"

    state: str = Field(primary_key=True)
    nonce: str
    code_verifier: str
    return_to: str = "/"
    created_at: datetime = created_field()


class ScimToken(SQLModel, table=True):
    __tablename__ = "scim_tokens"

    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(foreign_key="organizations.id", index=True)
    name: str
    token_hash: str = Field(index=True, unique=True)
    created_by: str
    created_at: datetime = created_field()
    last_used_at: datetime | None = optional_dt()
    revoked_at: datetime | None = optional_dt()


class ScimGroup(SQLModel, table=True):
    """A provisioned group. Membership grants the functional role `role` (derived from the display name)."""
    __tablename__ = "scim_groups"
    __table_args__ = (UniqueConstraint("org_id", "display_name", name="uq_scim_group_name"),)

    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(foreign_key="organizations.id", index=True)
    display_name: str
    external_id: str | None = None
    role: str
    member_ids: list[str] = json_field(list)
    created_at: datetime = created_field()


class AuditEvent(SQLModel, table=True):
    """Security audit log, append-only and hash-chained per organization (org_id "platform" for pre-auth events)."""
    __tablename__ = "audit_events"

    id: str = Field(default_factory=new_id, primary_key=True)
    seq: int | None = Field(default=None, index=True)
    org_id: str = Field(index=True)
    actor_id: str
    event_type: str = Field(index=True)
    target_id: str | None = None
    payload: dict = json_field(dict)
    ip: str | None = None
    created_at: datetime = created_field()
    prev_hash: str = ""
    hash: str = ""
