"""External connections: OAuth accounts, synced objects (workstream: integrations).

Every table carries `org_id` (row-level security in PostgreSQL). Tokens and secrets are encrypted with
crypto.encrypt_secret, bound to the owner (organization or user) and a per-provider purpose.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field, optional_dt

ORG_OWNER = "org"  # IntegrationConnection.owner_key of organization-wide connections


class IntegrationConnection(SQLModel, table=True):
    """One connected account: organization-wide (owner_key "org", connected by an admin) or personal (a user id)."""
    __tablename__ = "integration_connections"
    __table_args__ = (UniqueConstraint("org_id", "provider", "owner_key", name="uq_integration_connection"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(foreign_key="organizations.id", index=True)
    provider: str = Field(index=True)  # jira | linear | asana | google | microsoft | slack | teams
    owner_key: str  # "org" or the user id
    user_id: str | None = Field(default=None, index=True)  # personal connections
    status: str = "active"  # active | error
    account_id: str | None = Field(default=None, index=True)  # Slack team id, Teams tenant id, Jira cloud id, ...
    account_label: str = ""
    scopes: list[str] = json_field(list)
    access_token_enc: str | None = None
    refresh_token_enc: str | None = None
    expires_at: datetime | None = optional_dt()
    meta: dict = json_field(dict)  # non-secret provider details (site URL, bot user id, app id, ...)
    last_error: str | None = None
    created_by: str
    created_at: datetime = created_field()
    updated_at: datetime = created_field()


class IntegrationOAuthState(SQLModel, table=True):
    """An authorization request in flight (state, PKCE verifier). Single use, 10 minutes."""
    __tablename__ = "integration_oauth_states"
    state: str = Field(primary_key=True)
    org_id: str = Field(index=True)
    user_id: str
    provider: str
    owner_key: str
    code_verifier: str
    extra_scopes: list[str] = json_field(list)  # asked for on top of the provider's usual ones (e.g. read-only mail)
    return_to: str = "/"
    created_at: datetime = created_field()


class IntegrationSettings(SQLModel, table=True):
    """Which connected systems an organization uses for what."""
    __tablename__ = "integration_settings"
    org_id: str = Field(primary_key=True, foreign_key="organizations.id")
    tracker_provider: str | None = None  # jira | linear | asana
    tracker_target: dict = json_field(dict)  # jira {project_key, issue_type}; linear {team_id}; asana {workspace_gid, project_gid}
    calendar_provider: str | None = None  # google | microsoft
    files_providers: list[str] = json_field(list)
    timezone: str = "UTC"  # working hours for meeting booking are 09:00-17:00 Mon-Fri in this zone
    webhook_secret_enc: str | None = None  # Jira / Linear inbound webhook secret (Asana: from the handshake)
    meta: dict = json_field(dict)  # e.g. {"asana_webhook": {"nonce", "gid", "secret_enc"}}
    updated_by: str = ""
    updated_at: datetime = created_field()


class IntegrationJob(SQLModel, table=True):
    """Outbox of calls to external systems, delivered by integrations.jobs.deliver_pending() with retries."""
    __tablename__ = "integration_jobs"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    kind: str = Field(index=True)  # task_sync | book_meeting | chat_card | chat_checkin | asana_webhook
    provider: str | None = None
    target_id: str | None = Field(default=None, index=True)  # action item, card, check-in or Extensyv id
    payload: dict = json_field(dict)
    status: str = Field(default="queued", index=True)  # queued | running | done | failed | skipped
    attempts: int = 0
    last_error: str | None = None
    result: dict = json_field(dict)
    run_after: datetime = created_field()
    created_at: datetime = created_field()
    updated_at: datetime = created_field()


class IntegrationLink(SQLModel, table=True):
    """Mappings to external objects: chat users (kind "user") and sent chat messages (kind "message")."""
    __tablename__ = "integration_links"
    __table_args__ = (UniqueConstraint("org_id", "provider", "kind", "local_id", name="uq_integration_link"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    provider: str  # slack | teams
    kind: str  # user | message
    local_id: str = Field(index=True)  # user id, or "card:<id>" / "checkin:<id>"
    external_id: str = Field(index=True)  # Slack user id / Teams AAD object id / message ts or activity id
    meta: dict = json_field(dict)  # message: channel / conversation reference; user: email
    created_at: datetime = created_field()
    updated_at: datetime = created_field()


__all__ = ["ORG_OWNER", "IntegrationConnection", "IntegrationJob", "IntegrationLink", "IntegrationOAuthState",
           "IntegrationSettings"]
