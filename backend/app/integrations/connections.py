"""Connections: the OAuth authorization-code flow (state + PKCE, single use, 10 minutes), encrypted tokens with
refresh, disconnect with revocation, Teams bot installation, and the organization's integration settings.

Tokens never leave this module in plain text except as the return value of `access_token()`, and are never logged.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
from datetime import timedelta
from typing import Any

from sqlmodel import Session, select

from .. import crypto
from ..db import session_scope
from ..models import ORG_OWNER, IntegrationConnection, IntegrationOAuthState, IntegrationSettings
from ..security import safe_return_to
from ..services import audit
from ..services.errors import Invalid, NotFound
from ..util import iso, random_token, to_utc, utcnow
from . import providers
from .http import NotConnected, ProviderError

log = logging.getLogger("extensyv.integrations")
STATE_TTL = timedelta(minutes=10)
REFRESH_MARGIN = timedelta(seconds=90)
_refresh_locks: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Lock]] = {}  # one refresh at a time per connection


def _owner(conn: IntegrationConnection | IntegrationOAuthState) -> str:
    """Encryption owner: the organization for organization-wide connections, otherwise the person."""
    return conn.org_id if conn.owner_key == ORG_OWNER else conn.owner_key


def _purpose(provider: str, what: str) -> str:
    return f"integration:{provider}:{what}"


def _enc(conn: IntegrationConnection, what: str, value: str | None) -> str | None:
    return crypto.encrypt_secret(value, owner=_owner(conn), purpose=_purpose(conn.provider, what)) if value else None


def _dec(conn: IntegrationConnection, what: str, value: str | None) -> str | None:
    return crypto.decrypt_secret(value, owner=_owner(conn), purpose=_purpose(conn.provider, what)) if value else None


def connection_out(conn: IntegrationConnection | None, provider: str) -> dict[str, Any]:
    return {"provider": provider, "label": providers.LABELS[provider], "kinds": providers.KINDS[provider],
            "configured": providers.configured(provider), "connected": bool(conn and conn.status == "active"),
            "status": conn.status if conn else None, "account_label": conn.account_label if conn else None,
            "scopes": conn.scopes if conn else [], "last_error": conn.last_error if conn else None,
            "connected_at": iso(conn.created_at) if conn else None, "connected_by": conn.created_by if conn else None}


def get(s: Session, org_id: str, provider: str, owner_key: str = ORG_OWNER) -> IntegrationConnection | None:
    return s.exec(select(IntegrationConnection).where(IntegrationConnection.org_id == org_id,
                                                      IntegrationConnection.provider == provider,
                                                      IntegrationConnection.owner_key == owner_key)).first()


def active(s: Session, org_id: str, provider: str, owner_key: str = ORG_OWNER) -> IntegrationConnection | None:
    conn = get(s, org_id, provider, owner_key)
    return conn if conn and conn.status == "active" else None


def _check_provider(provider: str, personal: bool) -> None:
    if provider not in providers.PROVIDERS:
        raise NotFound("Unknown integration")
    if personal and provider not in providers.PERSONAL:
        raise Invalid(f"Personal connections are available for {', '.join(providers.PERSONAL)}")


# ----------------------------------------------------------------------------------------------- OAuth flow
def _challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def start(s: Session, *, org_id: str, user_id: str, provider: str, personal: bool, return_to: str | None = None,
          login_hint: str | None = None, mail: bool = False) -> str:
    """Create a single-use authorization request and return the provider URL the browser must open. With `mail`, the
    read-only mail scope is asked for as well, so the prep assistant can read mail the person chose to share."""
    _check_provider(provider, personal)
    if provider == "teams":
        raise Invalid("Teams is connected with the bot's tenant details, not OAuth")
    if not providers.configured(provider):
        raise Invalid(f"{providers.LABELS[provider]} is not configured on this server (client id and secret)")
    extra = providers.mail_scopes(provider) if mail else []
    if mail and not extra:
        raise Invalid(f"{providers.LABELS[provider]} has no mail access to ask for")
    state, verifier = random_token(24), random_token(48)
    s.add(IntegrationOAuthState(state=state, org_id=org_id, user_id=user_id, provider=provider,
                                owner_key=user_id if personal else ORG_OWNER, code_verifier=verifier, extra_scopes=extra,
                                return_to=safe_return_to(return_to or "/settings/integrations")))
    for old in s.exec(select(IntegrationOAuthState).where(
            IntegrationOAuthState.created_at < utcnow() - STATE_TTL)).all():
        s.delete(old)
    s.commit()
    return providers.authorize_url(provider, state=state, challenge=_challenge(verifier), login_hint=login_hint,
                                   extra_scopes=extra)


def take_state(s: Session, provider: str, state: str | None, user_id: str | None) -> IntegrationOAuthState:
    """Consume the state (deleted whatever happens next). It must be fresh, for this provider and this browser's user."""
    pending = s.get(IntegrationOAuthState, state) if state else None
    if pending:
        s.delete(pending)
        s.commit()
    if (not pending or pending.provider != provider or to_utc(pending.created_at) + STATE_TTL < utcnow()
            or not user_id or pending.user_id != user_id):
        raise Invalid("The connection request expired or was started by someone else. Please try again.")
    return pending


async def finish(s: Session, pending: IntegrationOAuthState, code: str, ip: str | None = None) -> IntegrationConnection:
    tokens = await providers.exchange(pending.provider, code, pending.code_verifier)
    acct = await providers.account(pending.provider, tokens)
    conn = get(s, pending.org_id, pending.provider, pending.owner_key)
    if conn is None:
        conn = IntegrationConnection(org_id=pending.org_id, provider=pending.provider, owner_key=pending.owner_key,
                                     user_id=None if pending.owner_key == ORG_OWNER else pending.owner_key,
                                     created_by=pending.user_id)
    conn.status, conn.last_error = "active", None
    conn.account_id, conn.account_label, conn.meta = acct.account_id, acct.label[:200], acct.meta
    conn.scopes = list(dict.fromkeys((tokens.scopes or providers.scopes(pending.provider)) + list(pending.extra_scopes or [])))
    conn.access_token_enc = _enc(conn, "access", tokens.access_token)
    conn.refresh_token_enc = _enc(conn, "refresh", tokens.refresh_token)
    conn.expires_at = utcnow() + timedelta(seconds=tokens.expires_in) if tokens.expires_in else None
    conn.created_by, conn.updated_at = pending.user_id, utcnow()
    s.add(conn)
    s.commit()
    audit.record(pending.org_id, "integration_connected", pending.user_id, target_id=conn.id,
                 payload={"provider": conn.provider, "scope": "org" if conn.owner_key == ORG_OWNER else "user",
                          "account": conn.account_label, "scopes": conn.scopes}, ip=ip)
    return conn


# ----------------------------------------------------------------------------------------------- tokens
def _mark_error(conn_id: str, message: str) -> None:
    with session_scope() as s:
        row = s.get(IntegrationConnection, conn_id)
        if row:
            row.status, row.last_error, row.updated_at = "error", message[:300], utcnow()
            s.add(row)
            s.commit()


def record_error(conn_id: str, message: str | None) -> None:
    """Remember the latest API error (or clear it) for the admin screen; the connection stays usable."""
    with session_scope() as s:
        row = s.get(IntegrationConnection, conn_id)
        if row and row.last_error != (message[:300] if message else None):
            row.last_error = message[:300] if message else None
            s.add(row)
            s.commit()


async def access_token(conn_id: str) -> str:
    """A valid access token for the connection, refreshed (and the rotated refresh token stored) when needed."""
    loop = asyncio.get_running_loop()
    held = _refresh_locks.get(conn_id)
    if held is None or held[0] is not loop:
        held = _refresh_locks[conn_id] = (loop, asyncio.Lock())
    async with held[1]:
        with session_scope() as s:
            conn = s.get(IntegrationConnection, conn_id)
            if conn is None or conn.status != "active":
                raise NotConnected("connection is not active")
            if not conn.expires_at or to_utc(conn.expires_at) - REFRESH_MARGIN > utcnow():
                return _dec(conn, "access", conn.access_token_enc) or ""
            refresh_token = _dec(conn, "refresh", conn.refresh_token_enc)
            provider, seen = conn.provider, conn.access_token_enc
        if not refresh_token:
            _mark_error(conn_id, "access expired and no refresh token: reconnect")
            raise NotConnected("access expired: reconnect")
        try:
            tokens = await providers.refresh(provider, refresh_token)
        except ProviderError as e:
            with session_scope() as s:  # another process may have refreshed (rotating refresh tokens)
                conn = s.get(IntegrationConnection, conn_id)
                if conn and conn.access_token_enc != seen and conn.expires_at and to_utc(conn.expires_at) > utcnow():
                    return _dec(conn, "access", conn.access_token_enc) or ""
            if not e.retryable:
                _mark_error(conn_id, f"token refresh failed: {e}")
                raise NotConnected("token refresh failed: reconnect") from e
            raise
        with session_scope() as s:
            conn = s.get(IntegrationConnection, conn_id)
            conn.access_token_enc = _enc(conn, "access", tokens.access_token)
            if tokens.refresh_token:
                conn.refresh_token_enc = _enc(conn, "refresh", tokens.refresh_token)
            conn.expires_at = utcnow() + timedelta(seconds=tokens.expires_in) if tokens.expires_in else None
            conn.updated_at, conn.last_error = utcnow(), None
            s.add(conn)
            s.commit()
        return tokens.access_token


def secret_of(conn: IntegrationConnection, what: str) -> str | None:
    """Decrypt another stored secret of a connection (Teams app password)."""
    return _dec(conn, what, conn.access_token_enc if what == "app-password" else None)


# ----------------------------------------------------------------------------------------------- Teams
def connect_teams(s: Session, *, org_id: str, actor_id: str, tenant_id: str, app_id: str | None,
                  app_password: str | None, ip: str | None = None) -> IntegrationConnection:
    """Teams is a bot: the organization names the Entra tenant it installed the app in. App id and password come
    from the request (an organization's own bot registration) or from TEAMS_APP_ID / TEAMS_APP_PASSWORD."""
    from ..config import get_settings
    st = get_settings()
    tenant_id = (tenant_id or "").strip()
    if not tenant_id or len(tenant_id) > 100:
        raise Invalid("tenant_id is required")
    app_id = (app_id or st.teams_app_id).strip()
    if not app_id:
        raise Invalid("Teams is not configured on this server (TEAMS_APP_ID)")
    if not app_password and not st.teams_app_password:
        raise Invalid("Teams app password is not configured (TEAMS_APP_PASSWORD)")
    conn = get(s, org_id, "teams") or IntegrationConnection(org_id=org_id, provider="teams", owner_key=ORG_OWNER,
                                                            created_by=actor_id)
    conn.status, conn.last_error, conn.account_id, conn.account_label = "active", None, tenant_id, f"Tenant {tenant_id}"
    conn.meta = {"app_id": app_id, "tenant_id": tenant_id, "own_app": bool(app_password)}
    conn.access_token_enc = (crypto.encrypt_secret(app_password, owner=org_id, purpose=_purpose("teams", "app-password"))
                             if app_password else None)
    conn.created_by, conn.updated_at, conn.scopes = actor_id, utcnow(), []
    s.add(conn)
    s.commit()
    audit.record(org_id, "integration_connected", actor_id, target_id=conn.id,
                 payload={"provider": "teams", "scope": "org", "account": tenant_id}, ip=ip)
    return conn


# ----------------------------------------------------------------------------------------------- disconnect
async def disconnect(s: Session, *, org_id: str, actor_id: str, provider: str, owner_key: str = ORG_OWNER,
                     ip: str | None = None) -> bool:
    _check_provider(provider, owner_key != ORG_OWNER)
    conn = get(s, org_id, provider, owner_key)
    if conn is None:
        return False
    revoked = None
    if provider != "teams":
        try:
            await providers.revoke(provider, _dec(conn, "access", conn.access_token_enc),
                                   _dec(conn, "refresh", conn.refresh_token_enc))
            revoked = True
        except Exception as e:  # noqa: BLE001 - deleting our copy matters more than the provider's answer
            log.warning("revoking %s grant failed: %s", provider, type(e).__name__)
            revoked = False
    s.delete(conn)
    s.commit()
    audit.record(org_id, "integration_disconnected", actor_id, target_id=conn.id,
                 payload={"provider": provider, "scope": "org" if owner_key == ORG_OWNER else "user",
                          "account": conn.account_label, "revoked_at_provider": revoked}, ip=ip)
    return True


# ----------------------------------------------------------------------------------------------- settings
SETTINGS_FIELDS = ("tracker_provider", "tracker_target", "calendar_provider", "files_providers", "timezone")


def org_settings(s: Session, org_id: str) -> IntegrationSettings:
    return s.get(IntegrationSettings, org_id) or IntegrationSettings(org_id=org_id)


def settings_out(row: IntegrationSettings) -> dict[str, Any]:
    from ..config import get_settings
    base = get_settings().public_url.rstrip("/")
    tracker = row.tracker_provider
    return {"tracker_provider": tracker, "tracker_target": row.tracker_target,
            "calendar_provider": row.calendar_provider, "files_providers": row.files_providers,
            "timezone": row.timezone, "webhook_secret_set": bool(row.webhook_secret_enc),
            "tracker_webhook_url": f"{base}/integrations/webhooks/{tracker}/{row.org_id}" if tracker else None,
            "updated_at": iso(row.updated_at), "updated_by": row.updated_by or None}


def update_settings(s: Session, org_id: str, actor_id: str, changes: dict[str, Any], ip: str | None = None
                    ) -> IntegrationSettings:
    from zoneinfo import ZoneInfo
    row = org_settings(s, org_id)
    if "tracker_provider" in changes and changes["tracker_provider"] not in (None, *providers.TRACKERS):
        raise Invalid(f"tracker_provider must be one of {list(providers.TRACKERS)} or null")
    if "calendar_provider" in changes and changes["calendar_provider"] not in (None, *providers.CALENDARS):
        raise Invalid(f"calendar_provider must be one of {list(providers.CALENDARS)} or null")
    if "files_providers" in changes and set(changes["files_providers"] or []) - set(providers.FILES):
        raise Invalid(f"files_providers must be a subset of {list(providers.FILES)}")
    if "timezone" in changes:
        try:
            ZoneInfo(changes["timezone"])
        except Exception as e:  # noqa: BLE001
            raise Invalid("timezone must be an IANA zone such as Europe/Berlin") from e
    tracker = changes.get("tracker_provider", row.tracker_provider)
    target = changes.get("tracker_target", row.tracker_target) or {}
    if tracker:
        need = {"jira": ("project_key",), "linear": ("team_id",), "asana": ("project_gid",)}[tracker]
        missing = [k for k in need if not str(target.get(k, "")).strip()]
        if missing:
            raise Invalid(f"tracker_target needs {', '.join(missing)} for {tracker}")
        target = {k: str(v).strip()[:200] for k, v in target.items() if isinstance(v, (str, int)) and str(v).strip()}
        changes["tracker_target"] = target
    for key in SETTINGS_FIELDS:
        if key in changes:
            setattr(row, key, changes[key] if key != "files_providers" else sorted(set(changes[key] or [])))
    if "webhook_secret" in changes:
        secret = (changes["webhook_secret"] or "").strip()
        row.webhook_secret_enc = (crypto.encrypt_secret(secret, owner=org_id, purpose="integration:webhook-secret")
                                  if secret else None)
    row.updated_by, row.updated_at = actor_id, utcnow()
    s.add(row)
    s.commit()
    audit.record(org_id, "integration_settings_changed", actor_id, target_id=org_id,
                 payload={k: changes[k] for k in SETTINGS_FIELDS if k in changes}
                 | ({"webhook_secret": "changed"} if "webhook_secret" in changes else {}), ip=ip)
    return row


def webhook_secret(row: IntegrationSettings) -> str | None:
    if not row.webhook_secret_enc:
        return None
    return crypto.decrypt_secret(row.webhook_secret_enc, owner=row.org_id, purpose="integration:webhook-secret")
