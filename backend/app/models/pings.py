"""Pings and channels (workstream: pings): one request for a person's attention, how it reached them, and the channels and
preferences they chose. Every table carries `org_id` (row-level security in PostgreSQL). Addresses (phone numbers, push
endpoints) are encrypted for their owner; only a masked hint and a lookup hash sit beside them."""
from __future__ import annotations
from datetime import datetime
from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel
from ..util import new_id
from .base import created_field, json_field, optional_dt
PING_KINDS = ("decision_card", "vote", "checkin", "input_request", "reserved_approval", "flow_step", "flow_proposal",
              "mandate_needed", "live_session", "escalation", "outcome_ready")
PING_STATUSES = ("pending", "acknowledged", "answered", "expired", "escalated_to_owner")
URGENCIES = ("low", "normal", "high")
CHANNEL_KINDS = ("in_app", "email", "slack", "teams", "push", "whatsapp", "sms", "voice")
class Ping(SQLModel, table=True):
    __tablename__ = "pings"
    __table_args__ = (UniqueConstraint("user_id", "kind", "ref_type", "ref_id", name="uq_ping_ref"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    user_id: str = Field(index=True)
    kind: str = Field(index=True)
    ref_type: str  # card | checkin | flow_step | flow | extensyv | ping
    ref_id: str = Field(index=True)
    extensyv_id: str | None = Field(default=None, index=True)
    title: str = ""
    path: str = "/inbox"  # where the app opens it
    urgency: str = "normal"
    respond_by: datetime | None = optional_dt()
    status: str = Field(default="pending", index=True)
    rung: int = 0  # the next rung of the ladder to send
    next_rung_at: datetime | None = optional_dt()
    digest: bool = False  # waiting for the person's daily digest
    content_hash: str = ""
    created_at: datetime = created_field()
    acknowledged_at: datetime | None = optional_dt()
    answered_at: datetime | None = optional_dt()
    escalated_at: datetime | None = optional_dt()
    meta: dict = json_field(dict)
class PingDelivery(SQLModel, table=True):
    __tablename__ = "ping_deliveries"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    ping_id: str = Field(index=True)
    user_id: str = Field(index=True)
    channel_kind: str
    channel_id: str | None = None
    rung: int = 0
    status: str = Field(default="queued", index=True)  # queued | sent | delivered | seen | failed
    provider_ref: str | None = Field(default=None, index=True)  # message sid, integration job id, ...
    rendered_hash: str = ""  # sha256 of exactly the text the person was shown on this channel
    error: str | None = None
    created_at: datetime = created_field()
    sent_at: datetime | None = optional_dt()
    delivered_at: datetime | None = optional_dt()
    seen_at: datetime | None = optional_dt()
    meta: dict = json_field(dict)  # reply: {"code": "K7Q2", "options": {"1": {...}}}
class NotificationChannel(SQLModel, table=True):
    """A way to reach one person beyond the web app and e-mail. Slack and Teams come from the integrations links."""
    __tablename__ = "notification_channels"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    user_id: str = Field(index=True)
    kind: str  # push | whatsapp | sms | voice
    address_enc: str = ""  # crypto.encrypt_secret(owner=user_id, purpose="channel")
    address_hint: str = ""  # +1 ***-***-4567
    address_hash: str = Field(default="", index=True)  # sha256(org|kind|normalized address), for inbound lookups
    status: str = "pending"  # pending | active | revoked
    verified_at: datetime | None = optional_dt()
    code_hash: str | None = None
    code_expires_at: datetime | None = optional_dt()
    code_attempts: int = 0
    privileges: dict = json_field(dict)  # {"notify": true, "reply": false, "authorize": false}
    priority: int = 0
    created_at: datetime = created_field()
    revoked_at: datetime | None = optional_dt()
class NotificationPrefs(SQLModel, table=True):
    __tablename__ = "notification_prefs"
    __table_args__ = (UniqueConstraint("org_id", "user_id", name="uq_notification_prefs"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    user_id: str = Field(index=True)
    timezone: str = "UTC"
    quiet_start: str | None = None  # "22:00"
    quiet_end: str | None = None  # "07:00"
    per_kind: dict = json_field(dict)  # {"*" | kind: {urgency: [{"channels": [...], "wait": minutes}]}}
    digest_at: str = "08:00"
    last_digest_on: str | None = None  # YYYY-MM-DD in the person's time zone
    paused_until: datetime | None = optional_dt()
    muted_extensyvs: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))  # {extensyv id: iso until}
    reply_max_stakes: str = "low"  # the highest stakes of a decision the person will answer inside a message
    updated_at: datetime = created_field()
__all__ = ["CHANNEL_KINDS", "PING_KINDS", "PING_STATUSES", "URGENCIES", "NotificationChannel", "NotificationPrefs", "Ping",
           "PingDelivery"]
