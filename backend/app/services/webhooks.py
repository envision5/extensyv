"""Outbound notifications to Slack, Microsoft Teams (Workflows webhooks) and signed generic endpoints.

Events are queued in `webhook_deliveries` by the code that changes state and delivered by the scheduler with
retries, so a slow or failing receiver never blocks deliberation. Messages carry titles and a link, never mandate
content or notes. Teams Office 365 connectors were retired in 2026; Teams URLs must be Workflows webhooks, which
accept Adaptive Card attachments.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from typing import Any

import httpx
from sqlalchemy import update
from sqlmodel import Session, select

from .. import crypto
from ..config import get_settings
from ..db import session_scope
from ..models import Webhook, WebhookDelivery
from ..util import iso, random_token, utcnow
from . import audit, outbound
from .errors import Invalid, NotFound

log = logging.getLogger("extensyv.webhooks")
EVENTS = ("card_created", "decision_made", "decision_failed", "extensyv_started", "outcome_ready", "action_item_due",
          "checkin_created", "poll_closed", "signature_completed", "course_completed")
KINDS = {
    "slack": ("hooks.slack.com",),
    "teams": (".logic.azure.com", ".powerplatform.com", ".powerautomate.com"),
    "generic": (),
}
MAX_ATTEMPTS = 6
http_factory = None  # tests replace this


def webhook_out(w: Webhook) -> dict[str, Any]:
    return {"id": w.id, "kind": w.kind, "name": w.name, "url_hint": w.url_hint, "events": w.events,
            "active": w.active, "created_by": w.created_by, "created_at": iso(w.created_at),
            "last_status": w.last_status, "last_delivery_at": iso(w.last_delivery_at)}


def create(s: Session, org_id: str, actor_id: str, *, kind: str, name: str, url: str, events: list[str],
           ip: str | None = None) -> tuple[Webhook, str | None]:
    if kind not in KINDS:
        raise Invalid(f"kind must be one of {sorted(KINDS)}")
    bad = set(events) - set(EVENTS)
    if bad or not events:
        raise Invalid(f"events must be a non-empty subset of {list(EVENTS)}")
    url = outbound.check_url(url, host_suffixes=KINDS[kind])
    secret = random_token(32) if kind == "generic" else None
    w = Webhook(org_id=org_id, kind=kind, name=name.strip()[:80] or kind, url_hint=outbound.hint(url),
                url_enc=crypto.encrypt_secret(url, owner=org_id, purpose="webhook-url"),
                secret_enc=crypto.encrypt_secret(secret, owner=org_id, purpose="webhook-secret") if secret else None,
                events=sorted(set(events)), created_by=actor_id)
    s.add(w)
    s.commit()
    audit.record(org_id, "webhook_created", actor_id, target_id=w.id,
                 payload={"kind": kind, "host": w.url_hint, "events": w.events}, ip=ip)
    return w, secret


def get(s: Session, org_id: str, webhook_id: str) -> Webhook:
    w = s.get(Webhook, webhook_id)
    if not w or w.org_id != org_id:
        raise NotFound("Webhook not found")
    return w


def remove(s: Session, org_id: str, actor_id: str, webhook_id: str, ip: str | None = None) -> None:
    w = get(s, org_id, webhook_id)
    s.delete(w)
    s.commit()
    audit.record(org_id, "webhook_deleted", actor_id, target_id=webhook_id, ip=ip)


def emit(org_id: str | None, event: str, title: str, text: str, path: str, data: dict | None = None,
         only: str | None = None) -> int:
    """Queue `event` for every active webhook of the organization subscribed to it."""
    if not org_id:
        return 0
    link = get_settings().public_url.rstrip("/") + path
    queued = 0
    with session_scope() as s:
        for w in s.exec(select(Webhook).where(Webhook.org_id == org_id, Webhook.active == True)).all():  # noqa: E712
            if (only and w.id != only) or (not only and event not in w.events):
                continue
            s.add(WebhookDelivery(org_id=org_id, webhook_id=w.id, event=event,
                                  payload={"title": title, "text": text, "url": link, "data": data or {}}))
            queued += 1
        s.commit()
    return queued


# ----------------------------------------------------------------------------------------------- formats
def render(w: Webhook, d: WebhookDelivery, secret: str | None) -> tuple[bytes, dict[str, str]]:
    p = d.payload
    if w.kind == "slack":
        body: dict[str, Any] = {"text": f"*{p['title']}*\n{p['text']}\n<{p['url']}|Open in Extensyv>"}
    elif w.kind == "teams":
        body = {"type": "message", "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None,
            "content": {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard",
                        "version": "1.4",
                        "body": [{"type": "TextBlock", "text": p["title"], "weight": "Bolder", "wrap": True},
                                 {"type": "TextBlock", "text": p["text"], "wrap": True}],
                        "actions": [{"type": "Action.OpenUrl", "title": "Open in Extensyv", "url": p["url"]}]}}]}
    else:
        body = {"id": d.id, "event": d.event, "org_id": d.org_id, "created_at": iso(d.created_at), **p}
    raw = json.dumps(body, separators=(",", ":")).encode()
    headers = {"Content-Type": "application/json", "User-Agent": "Extensyv-Webhooks/1.0", "X-Extensyv-Event": d.event,
               "X-Extensyv-Delivery": d.id}
    if secret:
        ts = str(int(time.time()))
        sig = hmac.new(secret.encode(), ts.encode() + b"." + raw, hashlib.sha256).hexdigest()
        headers["X-Extensyv-Signature"] = f"t={ts},v1={sig}"
    return raw, headers


async def deliver_pending(limit: int = 50) -> int:
    with session_scope() as s:
        ids = list(s.exec(select(WebhookDelivery.id).where(WebhookDelivery.status == "queued")
                          .order_by(WebhookDelivery.created_at).limit(limit)).all())
    sent = 0
    for did in ids:
        with session_scope() as s:
            claimed = s.execute(update(WebhookDelivery).where(WebhookDelivery.id == did,
                                                              WebhookDelivery.status == "queued")
                                .values(status="sending", attempts=WebhookDelivery.attempts + 1)).rowcount
            s.commit()
            d = s.get(WebhookDelivery, did) if claimed else None
            w = s.get(Webhook, d.webhook_id) if d else None
        if not d:
            continue
        status, err = "failed", "webhook deleted"
        if w is not None:
            try:
                url = crypto.decrypt_secret(w.url_enc, owner=w.org_id, purpose="webhook-url")
                outbound.check_url(url, host_suffixes=KINDS[w.kind])
                secret = (crypto.decrypt_secret(w.secret_enc, owner=w.org_id, purpose="webhook-secret")
                          if w.secret_enc else None)
                raw, headers = render(w, d, secret)
                async with (http_factory() if http_factory else
                            httpx.AsyncClient(timeout=10, follow_redirects=False)) as http:
                    r = await http.post(url, content=raw, headers=headers)
                if 200 <= r.status_code < 300:
                    status, err = "sent", None
                    sent += 1
                else:
                    status, err = "retry", f"HTTP {r.status_code}"
            except Exception as e:  # noqa: BLE001
                status, err = "retry", f"{type(e).__name__}: {str(e)[:200]}"
        if status == "retry":
            status = "failed" if d.attempts >= MAX_ATTEMPTS else "queued"
        with session_scope() as s:
            row = s.get(WebhookDelivery, did)
            row.status, row.last_error = status, err
            if status == "sent":
                row.sent_at = utcnow()
            s.add(row)
            if w is not None:
                hook = s.get(Webhook, w.id)
                if hook:
                    hook.last_status, hook.last_delivery_at = (status if not err else f"{status}: {err}"), utcnow()
                    s.add(hook)
            s.commit()
        if err:
            log.warning("webhook %s delivery %s: %s", d.webhook_id, did, err)
    return sent
