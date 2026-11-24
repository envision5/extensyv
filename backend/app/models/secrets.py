"""Encrypted per-person data keys, per-organization LLM configuration and outbound webhooks."""
from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field, optional_dt


class UserKey(SQLModel, table=True):
    """A person's data key, wrapped by the KEK. Deleting the row crypto-shreds their sealed ledger text."""
    __tablename__ = "user_keys"

    user_id: str = Field(primary_key=True)
    wrapped_key: str
    created_at: datetime = created_field()


class OrgLlmConfig(SQLModel, table=True):
    """An organization's own model provider. The API key is encrypted and never returned by the API."""
    __tablename__ = "org_llm_configs"

    org_id: str = Field(primary_key=True, foreign_key="organizations.id")
    provider: str  # openai | ollama
    base_url: str
    model: str
    api_key_enc: str | None = None
    updated_by: str
    updated_at: datetime = created_field()


class Webhook(SQLModel, table=True):
    """Where an organization wants notifications: Slack, Microsoft Teams (Workflows) or a signed generic POST."""
    __tablename__ = "webhooks"

    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(foreign_key="organizations.id", index=True)
    kind: str  # slack | teams | generic
    name: str
    url_enc: str  # webhook URLs are bearer secrets: encrypted at rest
    url_hint: str  # scheme://host/… shown in the UI
    secret_enc: str | None = None  # generic: HMAC signing secret
    events: list[str] = json_field(list)
    active: bool = True
    created_by: str
    created_at: datetime = created_field()
    last_status: str | None = None
    last_delivery_at: datetime | None = optional_dt()


class WebhookDelivery(SQLModel, table=True):
    __tablename__ = "webhook_deliveries"

    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    webhook_id: str = Field(index=True)
    event: str
    payload: dict = json_field(dict)
    status: str = Field(default="queued", index=True)  # queued | sending | sent | failed
    attempts: int = 0
    last_error: str | None = None
    created_at: datetime = created_field()
    sent_at: datetime | None = optional_dt()
