"""Action items <-> Jira / Linear / Asana.

Outbound: the `action_item_changed` hook queues a `task_sync` job when the organization has a default tracker; the
job creates or updates the issue and records it with actions.set_external (which does not emit, so no loop).
Inbound: signed webhooks change the item's status through actions.update. While that runs, the outbound hook for
the same tracker is suppressed, so a tracker's own change is not echoed back to it.
"""
from __future__ import annotations

import contextvars
import hashlib
import hmac
import json
import logging
import time
from datetime import timedelta
from typing import Any

from sqlmodel import Session, select

from .. import crypto, tenancy
from ..config import get_settings
from ..db import session_scope
from ..models import ActionItem, IntegrationJob, IntegrationSettings, Organization, User
from ..services import actions
from ..util import random_token, same, to_utc, utcnow
from . import connections, jobs, trackers
from .http import ProviderError
from .providers import TRACKERS

log = logging.getLogger("extensyv.integrations")
_inbound: contextvars.ContextVar[str | None] = contextvars.ContextVar("integration_inbound", default=None)
LINEAR_MAX_AGE_MS = 60_000
ASANA_HANDSHAKE_TTL = timedelta(minutes=5)


# ----------------------------------------------------------------------------------------------- outbound
def on_action_item_changed(item_id: str, change: str, **_: Any) -> None:
    if change == "deleted":
        return
    with session_scope() as s:
        item = s.get(ActionItem, item_id)
        if item is None or item.meta.get("proposed"):
            return  # proposals wait for a human before they reach anyone's tracker
        with tenancy.as_tenant(item.org_id):
            row = s.get(IntegrationSettings, item.org_id)
            provider = row.tracker_provider if row else None
            if not provider or connections.active(s, item.org_id, provider) is None:
                return
            if _inbound.get() == provider and item.external_system == provider:
                return
            if item.external_system and item.external_system != provider:
                return  # already mirrored elsewhere (tracker changed later): leave the old link alone
            jobs.enqueue(item.org_id, "task_sync", provider=provider, target_id=item.id, coalesce=True, s=s)
            actions.set_external(s, item.id, system=provider, external_id=item.external_id,
                                 url=item.external_url, status="pending")


def _fields(s: Session, item: ActionItem) -> trackers.TaskFields:
    owner = s.get(User, item.owner_id) if item.owner_id else None
    return trackers.TaskFields(
        title=item.title, detail=item.detail, status=item.status,
        extensyv_url=f"{get_settings().public_url.rstrip('/')}/extensyvs/{item.extensyv_id}",
        assignee_email=(owner.email or "").lower() or None if owner and owner.status == "active" else None,
        due_date=to_utc(item.due_date).date().isoformat() if item.due_date else None)


async def run_task_sync(job: IntegrationJob) -> dict[str, Any]:
    with session_scope() as s:
        item = s.get(ActionItem, job.target_id)
        if item is None:
            raise jobs.Skip("action item no longer exists")
        row = connections.org_settings(s, job.org_id)
        provider = job.provider
        conn = connections.active(s, job.org_id, provider)
        if conn is None or row.tracker_provider != provider:
            actions.set_external(s, item.id, system=item.external_system or provider, external_id=item.external_id,
                                 url=item.external_url, status="failed")
            raise jobs.Skip(f"{provider} is no longer the connected tracker")
        fields, target = _fields(s, item), dict(row.tracker_target)
        existing = item.external_id if item.external_system == provider else None
        conn_id, cloud_id, site = conn.id, conn.account_id, conn.meta.get("site_url")
    try:
        token = await connections.access_token(conn_id)
        if provider == "jira":
            out = await trackers.jira_sync(token, cloud_id, site, target, fields, existing)
        elif provider == "linear":
            out = await trackers.linear_sync(token, target, fields, existing)
        else:
            out = await trackers.asana_sync(token, target, fields, existing)
    except ProviderError as e:
        connections.record_error(conn_id, str(e))
        if not e.retryable or job.attempts >= jobs.MAX_ATTEMPTS:
            with session_scope() as s:
                actions.set_external(s, job.target_id, system=provider, external_id=existing,
                                     url=None, status="failed")
        raise
    with session_scope() as s:
        actions.set_external(s, job.target_id, system=provider, external_id=out.external_id, url=out.url,
                             status="synced")
    connections.record_error(conn_id, None)
    return {"external_id": out.external_id, "url": out.url}


# ----------------------------------------------------------------------------------------------- inbound
class Rejected(Exception):
    """Signature or secret check failed (answer 401)."""


def _hex_hmac(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_jira(secret: str | None, body: bytes, header: str | None) -> None:
    """Jira Cloud admin webhooks with a secret send `X-Hub-Signature: sha256=<hex HMAC-SHA256(body)>`."""
    if not secret:
        raise Rejected("no webhook secret configured")
    if not header or not same(header.strip().lower(), "sha256=" + _hex_hmac(secret, body)):
        raise Rejected("bad signature")


def verify_linear(secret: str | None, body: bytes, header: str | None, now_ms: int | None = None) -> dict[str, Any]:
    """`Linear-Signature` is the hex HMAC-SHA256 of the raw body; `webhookTimestamp` must be within a minute."""
    if not secret:
        raise Rejected("no webhook secret configured")
    if not header or not same(header.strip().lower(), _hex_hmac(secret, body)):
        raise Rejected("bad signature")
    payload = json.loads(body)
    ts = int(payload.get("webhookTimestamp") or 0)
    if abs((now_ms or int(time.time() * 1000)) - ts) > LINEAR_MAX_AGE_MS:
        raise Rejected("stale webhook")
    return payload


def verify_asana(secret: str | None, body: bytes, header: str | None) -> None:
    if not secret:
        raise Rejected("no webhook registered")
    if not header or not same(header.strip().lower(), _hex_hmac(secret, body)):
        raise Rejected("bad signature")


def _org_secret(s: Session, org_id: str, provider: str) -> str | None:
    row = s.get(IntegrationSettings, org_id)
    secret = connections.webhook_secret(row) if row and row.tracker_provider == provider else None
    return secret or getattr(get_settings(), f"{provider}_webhook_secret", "") or None


def _apply(s: Session, org_id: str, provider: str, external_id: str, status: str | None) -> str | None:
    if not status:
        return None
    item = s.exec(select(ActionItem).where(ActionItem.org_id == org_id, ActionItem.external_system == provider,
                                           ActionItem.external_id == str(external_id))).first()
    if item is None or item.status == status:
        return None
    token = _inbound.set(provider)
    try:
        actions.update(s, item.id, f"integration:{provider}", status=status)
    finally:
        _inbound.reset(token)
    return item.id


def handle_jira(s: Session, org_id: str, body: bytes, signature: str | None) -> list[str]:
    verify_jira(_org_secret(s, org_id, "jira"), body, signature)
    payload = json.loads(body)
    issue = payload.get("issue") or {}
    if not issue.get("id"):
        return []
    status = trackers.from_jira(((issue.get("fields") or {}).get("status")) or {})
    changed = _apply(s, org_id, "jira", issue["id"], status)
    return [changed] if changed else []


def handle_linear(s: Session, org_id: str, body: bytes, signature: str | None) -> list[str]:
    payload = verify_linear(_org_secret(s, org_id, "linear"), body, signature)
    if payload.get("type") != "Issue" or payload.get("action") not in ("update", "create"):
        return []
    data = payload.get("data") or {}
    status = trackers.from_linear((data.get("state") or {}).get("type"))
    changed = _apply(s, org_id, "linear", data.get("id", ""), status)
    return [changed] if changed else []


def asana_handshake(s: Session, org_id: str, nonce: str | None, hook_secret: str) -> bool:
    """Accept X-Hook-Secret only while we are registering a webhook with this one-time nonce in its URL."""
    row = s.get(IntegrationSettings, org_id)
    pending = (row.meta or {}).get("asana_webhook") if row else None
    if not pending or not nonce or not same(pending.get("nonce"), nonce):
        return False
    if to_utc(_dt(pending.get("pending_until"))) < utcnow():
        return False
    enc = crypto.encrypt_secret(hook_secret, owner=org_id, purpose="integration:asana-hook-secret")
    row.meta = {**row.meta, "asana_webhook": {**pending, "secret_enc": enc, "nonce": None, "pending_until": None}}
    s.add(row)
    s.commit()
    return True


def _dt(v: Any):  # noqa: ANN202
    from datetime import datetime
    return datetime.fromisoformat(v) if v else utcnow() - timedelta(days=1)


async def handle_asana(s: Session, org_id: str, body: bytes, signature: str | None) -> list[str]:
    row = s.get(IntegrationSettings, org_id)
    enc = ((row.meta or {}).get("asana_webhook") or {}).get("secret_enc") if row else None
    secret = crypto.decrypt_secret(enc, owner=org_id, purpose="integration:asana-hook-secret") if enc else None
    verify_asana(secret, body, signature)
    events = json.loads(body).get("events") or []
    gids = {(e.get("resource") or {}).get("gid") for e in events
            if (e.get("resource") or {}).get("resource_type") == "task"} - {None}
    conn = connections.active(s, org_id, "asana")
    if not gids or conn is None:
        return []
    items = {i.external_id: i for i in s.exec(select(ActionItem).where(
        ActionItem.org_id == org_id, ActionItem.external_system == "asana", ActionItem.external_id.in_(gids))).all()}
    if not items:
        return []
    token = await connections.access_token(conn.id)
    changed = []
    for gid, item in items.items():
        task = await trackers.asana_task(token, gid)
        status = trackers.from_asana(bool(task.get("completed")), item.status)
        if _apply(s, org_id, "asana", gid, status):
            changed.append(item.id)
    return changed


# ----------------------------------------------------------------------------------------------- Asana webhook setup
def after_settings_change(s: Session, org_id: str) -> str | None:
    """Asana webhooks are created through the API (Jira and Linear webhooks are added by an admin)."""
    row = connections.org_settings(s, org_id)
    hook = (row.meta or {}).get("asana_webhook") or {}
    if row.tracker_provider != "asana" or hook.get("secret_enc"):
        return None
    if connections.active(s, org_id, "asana") is None:
        return None
    return jobs.enqueue(org_id, "asana_webhook", provider="asana", target_id=org_id, coalesce=True, s=s)


async def run_asana_webhook(job: IntegrationJob) -> dict[str, Any]:
    nonce = random_token(18)
    with session_scope() as s:
        row = connections.org_settings(s, job.org_id)
        conn = connections.active(s, job.org_id, "asana")
        if row.tracker_provider != "asana" or conn is None:
            raise jobs.Skip("Asana is not the connected tracker")
        project = row.tracker_target.get("project_gid")
        row.meta = {**row.meta, "asana_webhook": {"nonce": nonce,
                                                  "pending_until": (utcnow() + ASANA_HANDSHAKE_TTL).isoformat()}}
        s.add(row)
        s.commit()
        conn_id = conn.id
    target = f"{get_settings().public_url.rstrip('/')}/integrations/webhooks/asana/{job.org_id}?n={nonce}"
    token = await connections.access_token(conn_id)
    gid = await trackers.asana_register_webhook(token, project, target)
    with session_scope() as s:
        row = connections.org_settings(s, job.org_id)
        hook = dict((row.meta or {}).get("asana_webhook") or {})
        if not hook.get("secret_enc"):
            raise ProviderError("asana", "the handshake did not reach this server", 0, retryable=True)
        row.meta = {**row.meta, "asana_webhook": {**hook, "gid": gid}}
        s.add(row)
        s.commit()
    return {"webhook_gid": gid}


def org_exists(s: Session, org_id: str) -> bool:
    org = s.get(Organization, org_id)
    return bool(org and org.status == "active")


__all__ = ["TRACKERS", "Rejected", "after_settings_change", "handle_asana", "handle_jira", "handle_linear",
           "on_action_item_changed", "run_asana_webhook", "run_task_sync"]
