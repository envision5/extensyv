"""HTTP API of the integrations workstream.

/api/integrations...       admin: connections, settings, sync jobs (owner/admin); members: calendar and files
/api/me/integrations...    personal Google / Microsoft connections
/integrations/...          provider-facing: OAuth callback, tracker webhooks, Slack interactivity, Teams bot
"""
from __future__ import annotations

import json
import logging
from typing import Any, Literal
from urllib.parse import parse_qs, quote

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from sqlmodel import Session

from .. import integrations, tenancy  # noqa: F401  (importing the package subscribes its hook handlers)
from ..config import get_settings
from ..db import get_session, session_scope
from ..integrations import calendar, chat, connections, files, jobs, providers, slack, sync, teams
from ..integrations.http import NotConnected, ProviderError
from ..models import ADMIN_ROLES, ORG_OWNER
from ..runtime import Runtime
from ..services.errors import Conflict, NotFound, ServiceError, Unauthorized
from .deps import Auth, auth_context, ip_of, load_auth, rate_limit, require_admin, require_participant, runtime

router = APIRouter(tags=["integrations"])
log = logging.getLogger("extensyv.integrations")


class Upstream(ServiceError):
    status = 502


def _wrap(e: Exception) -> ServiceError:
    if isinstance(e, NotConnected):
        return Conflict(str(e))
    if isinstance(e, ProviderError):
        return Upstream(f"The provider refused the request ({e})")
    raise e


def _provider(provider: str, allowed: tuple[str, ...] = providers.PROVIDERS) -> str:
    if provider not in allowed:
        raise NotFound("Unknown integration")
    return provider


# ----------------------------------------------------------------------------------------------- admin
class ConnectIn(BaseModel):
    return_to: str | None = Field(default=None, max_length=500)
    tenant_id: str | None = Field(default=None, max_length=100)  # teams
    app_id: str | None = Field(default=None, max_length=100)  # teams: an organization's own bot registration
    app_password: str | None = Field(default=None, max_length=500)


class SettingsIn(BaseModel):
    tracker_provider: Literal["jira", "linear", "asana"] | None = None
    tracker_target: dict[str, Any] | None = None
    calendar_provider: Literal["google", "microsoft"] | None = None
    files_providers: list[Literal["google", "microsoft"]] | None = None
    timezone: str | None = Field(default=None, max_length=64)
    webhook_secret: str | None = Field(default=None, max_length=500)


def _endpoints() -> dict[str, str]:
    base = get_settings().public_url.rstrip("/")
    return {"oauth_redirect_uri": f"{base}/integrations/callback/{{provider}}",
            "slack_interactivity_url": f"{base}/integrations/slack/interactions",
            "teams_messaging_endpoint": f"{base}/integrations/teams/messages",
            "tracker_webhook_url": f"{base}/integrations/webhooks/{{provider}}/{{org_id}}"}


@router.get("/api/integrations")
def list_integrations(auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    return {"providers": [connections.connection_out(connections.get(s, auth.org.id, p), p)
                          for p in providers.PROVIDERS],
            "settings": connections.settings_out(connections.org_settings(s, auth.org.id)),
            "endpoints": _endpoints()}


@router.put("/api/integrations/settings")
def put_settings(body: SettingsIn, request: Request, auth: Auth = Depends(require_admin),
                 s: Session = Depends(get_session)):
    row = connections.update_settings(s, auth.org.id, auth.user.id, body.model_dump(exclude_unset=True),
                                      ip=ip_of(request))
    sync.after_settings_change(s, auth.org.id)
    return connections.settings_out(row)


@router.get("/api/integrations/jobs")
def list_jobs(status: str | None = Query(None, pattern="^(queued|running|done|failed|skipped)$"),
              limit: int = Query(100, ge=1, le=500), auth: Auth = Depends(require_admin),
              s: Session = Depends(get_session)):
    return [jobs.job_out(j) for j in jobs.recent(s, auth.org.id, status, limit)]


@router.post("/api/integrations/{provider}/connect")
def connect(provider: str, request: Request, body: ConnectIn | None = None, auth: Auth = Depends(require_admin),
            s: Session = Depends(get_session)):
    _provider(provider)
    body = body or ConnectIn()
    if provider == "teams":
        conn = connections.connect_teams(s, org_id=auth.org.id, actor_id=auth.user.id, tenant_id=body.tenant_id or "",
                                         app_id=body.app_id, app_password=body.app_password, ip=ip_of(request))
        return {"authorize_url": None, "connection": connections.connection_out(conn, "teams")}
    return {"authorize_url": connections.start(s, org_id=auth.org.id, user_id=auth.user.id, provider=provider,
                                               personal=False, return_to=body.return_to)}


@router.delete("/api/integrations/{provider}")
async def disconnect(provider: str, request: Request, auth: Auth = Depends(require_admin),
                     s: Session = Depends(get_session)):
    _provider(provider)
    removed = await connections.disconnect(s, org_id=auth.org.id, actor_id=auth.user.id, provider=provider,
                                           ip=ip_of(request))
    return {"ok": True, "removed": removed}


# ----------------------------------------------------------------------------------------------- personal
@router.get("/api/me/integrations")
def my_integrations(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return [connections.connection_out(connections.get(s, auth.org.id, p, auth.user.id), p)
            for p in providers.PERSONAL]


@router.get("/api/me/integrations/{provider}")
def my_integration(provider: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    _provider(provider, providers.PERSONAL)
    return connections.connection_out(connections.get(s, auth.org.id, provider, auth.user.id), provider)


class PersonalConnectIn(BaseModel):
    return_to: str | None = Field(default=None, max_length=500)
    mail: bool = False  # also ask to read mail (read-only), for the prep assistant


@router.post("/api/me/integrations/{provider}")
def my_connect(provider: str, body: PersonalConnectIn | None = None, auth: Auth = Depends(auth_context),
               s: Session = Depends(get_session)):
    _provider(provider, providers.PERSONAL)
    return {"authorize_url": connections.start(s, org_id=auth.org.id, user_id=auth.user.id, provider=provider,
                                               personal=True, return_to=(body.return_to if body else None) or "/settings",
                                               login_hint=auth.user.email, mail=bool(body and body.mail))}


@router.delete("/api/me/integrations/{provider}")
async def my_disconnect(provider: str, request: Request, auth: Auth = Depends(auth_context),
                        s: Session = Depends(get_session)):
    _provider(provider, providers.PERSONAL)
    removed = await connections.disconnect(s, org_id=auth.org.id, actor_id=auth.user.id, provider=provider,
                                           owner_key=auth.user.id, ip=ip_of(request))
    return {"ok": True, "removed": removed}


# ----------------------------------------------------------------------------------------------- calendar
class ConvertIn(BaseModel):
    provider: Literal["google", "microsoft"]
    event_id: str = Field(min_length=1, max_length=400)
    format: str | None = Field(default=None, max_length=60)


@router.get("/api/integrations/calendar/upcoming")
async def calendar_upcoming(provider: Literal["google", "microsoft"] | None = None,
                            auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    try:
        return await calendar.upcoming(s, auth.org.id, auth.user.id, provider)
    except NotConnected:
        return []  # nothing connected is an empty list, not an error: every page that asks would log one otherwise
    except ProviderError as e:
        raise _wrap(e) from e


@router.post("/api/integrations/calendar/convert")
async def calendar_convert(body: ConvertIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    try:
        return await calendar.convert(s, auth.org.id, auth.user.id, body.provider, body.event_id, body.format)
    except (NotConnected, ProviderError) as e:
        raise _wrap(e) from e


# ----------------------------------------------------------------------------------------------- files
class ImportIn(BaseModel):
    provider: Literal["google", "microsoft"]
    file_ids: list[str] = Field(min_length=1, max_length=20)
    extensyv_id: str
    visibility: str = Field(default="extensyv", max_length=40)  # private | extensyv | org (knowledge service)
    export_as: Literal["text/plain", "application/pdf"] = "text/plain"


def _files_allowed(s: Session, auth: Auth, provider: str) -> None:
    allowed = connections.org_settings(s, auth.org.id).files_providers
    if allowed and provider not in allowed:
        raise Conflict(f"Your organization does not use {providers.LABELS[provider]} for files")


def _my_conn(s: Session, auth: Auth, provider: str):  # noqa: ANN202
    conn = connections.active(s, auth.org.id, provider, auth.user.id)
    if conn is None:
        raise Conflict(f"Connect your {providers.LABELS[provider]} account first")
    return conn


@router.get("/api/integrations/files")
async def files_list(provider: Literal["google", "microsoft"], q: str | None = Query(None, max_length=200),
                     site_id: str | None = Query(None, max_length=300), drive_id: str | None = Query(None, max_length=300),
                     auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    _files_allowed(s, auth, provider)
    conn = _my_conn(s, auth, provider)
    try:
        return await files.search(conn.id, provider, q, site_id=site_id, drive_id=drive_id)
    except (NotConnected, ProviderError) as e:
        raise _wrap(e) from e


@router.get("/api/integrations/files/sources")
async def files_sources(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """SharePoint sites and document libraries the person can open (Microsoft only)."""
    conn = _my_conn(s, auth, "microsoft")
    try:
        return await files.sources(conn.id)
    except (NotConnected, ProviderError) as e:
        raise _wrap(e) from e


@router.post("/api/integrations/files/import")
async def files_import(body: ImportIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_participant(s, body.extensyv_id, auth)
    _files_allowed(s, auth, body.provider)
    _my_conn(s, auth, body.provider)
    try:
        results = await files.import_files(s, org_id=auth.org.id, user_id=auth.user.id, provider=body.provider,
                                           file_ids=body.file_ids, extensyv_id=body.extensyv_id,
                                           visibility=body.visibility, export_as=body.export_as)
    except NotConnected as e:
        raise _wrap(e) from e
    return {"results": results, "imported": sum(1 for r in results if r["status"] == "imported")}


# ----------------------------------------------------------------------------------------------- OAuth callback
def _back(return_to: str, provider: str, status: str, message: str | None = None) -> RedirectResponse:
    sep = "&" if "?" in return_to else "?"
    url = f"{return_to}{sep}integration={provider}&status={status}"
    if message:
        url += f"&message={quote(message[:200])}"
    return RedirectResponse(url, status_code=303)


@router.get("/integrations/callback/{provider}")
async def oauth_callback(provider: str, request: Request, code: str | None = None, state: str | None = None,
                         error: str | None = None, error_description: str | None = None,
                         s: Session = Depends(get_session)):
    _provider(provider)
    await rate_limit(request, "auth", get_settings().rate_limit_auth_per_minute)
    auth = load_auth(s, request.cookies.get(get_settings().cookie_name))
    try:
        pending = connections.take_state(s, provider, state, auth.user.id if auth else None)
    except ServiceError as e:
        return _back("/settings/integrations", provider, "error", e.message)
    if error or not code:
        return _back(pending.return_to, provider, "error", error_description or error or "No authorization code")
    from ..services.orgs import get_membership
    m = get_membership(s, pending.org_id, pending.user_id)
    if not m or m.status != "active" or (pending.owner_key == ORG_OWNER and m.role not in ADMIN_ROLES):
        return _back(pending.return_to, provider, "error", "You can no longer connect this integration")
    tenancy.bind(s, pending.org_id)
    with tenancy.as_tenant(pending.org_id):
        try:
            await connections.finish(s, pending, code, ip=ip_of(request))
        except ProviderError as e:
            log.warning("integration %s callback failed: %s", provider, e)
            return _back(pending.return_to, provider, "error", "The provider did not complete the connection")
    return _back(pending.return_to, provider, "connected")


# ----------------------------------------------------------------------------------------------- tracker webhooks
@router.post("/integrations/webhooks/{provider}/{org_id}")
async def tracker_webhook(provider: str, org_id: str, request: Request, n: str | None = None):
    _provider(provider, providers.TRACKERS)
    body = await request.body()
    with tenancy.as_tenant(org_id), session_scope() as s:
        if not sync.org_exists(s, org_id):
            raise NotFound("Not found")
        try:
            if provider == "asana" and request.headers.get("x-hook-secret"):
                if not sync.asana_handshake(s, org_id, n, request.headers["x-hook-secret"]):
                    raise sync.Rejected("unexpected handshake")
                return Response(status_code=200, headers={"X-Hook-Secret": request.headers["x-hook-secret"]})
            if provider == "jira":
                changed = sync.handle_jira(s, org_id, body, request.headers.get("x-hub-signature"))
            elif provider == "linear":
                changed = sync.handle_linear(s, org_id, body, request.headers.get("linear-signature"))
            else:
                changed = await sync.handle_asana(s, org_id, body, request.headers.get("x-hook-signature"))
        except sync.Rejected as e:
            log.warning("%s webhook for %s rejected: %s", provider, org_id, e)
            raise Unauthorized("Invalid webhook signature") from e
        except (ValueError, KeyError) as e:
            raise Upstream("Malformed webhook payload") from e
    return {"ok": True, "updated": len(changed)}


# ----------------------------------------------------------------------------------------------- Slack
@router.post("/integrations/slack/interactions")
async def slack_interactions(request: Request, background: BackgroundTasks, rt: Runtime = Depends(runtime)):
    body = await request.body()
    if not slack.verify_signature(body, request.headers.get("x-slack-request-timestamp"),
                                  request.headers.get("x-slack-signature")):
        raise Unauthorized("Invalid Slack signature")
    try:
        payload = json.loads(parse_qs(body.decode()).get("payload", ["{}"])[0])
    except ValueError as e:
        raise Upstream("Malformed Slack payload") from e
    if payload.get("type") == "view_submission":  # Slack waits for the answer (modal errors)
        out = await chat.handle_slack(rt, payload)
        return JSONResponse(out) if out else Response(status_code=200)
    background.add_task(_slack_background, rt, payload)  # acknowledge within Slack's 3 seconds
    return Response(status_code=200)


async def _slack_background(rt: Runtime, payload: dict) -> None:
    try:
        await chat.handle_slack(rt, payload)
    except Exception:  # noqa: BLE001
        log.exception("slack interaction failed")


# ----------------------------------------------------------------------------------------------- Teams
@router.post("/integrations/teams/messages")
async def teams_messages(request: Request, rt: Runtime = Depends(runtime)):
    try:
        activity = json.loads(await request.body())
    except ValueError as e:
        raise Unauthorized("Malformed activity") from e
    st = get_settings()
    app_ids = {st.teams_app_id} | {c.meta.get("app_id") for c in chat.teams_connections(chat.activity_tenant(activity)
                                                                                         or "")}
    app_ids = {a for a in app_ids if a}
    if not app_ids:
        raise Unauthorized("Teams is not configured")
    try:
        claims = await teams.validator.validate(request.headers.get("authorization"), activity, app_ids)
    except (teams.InvalidToken, ProviderError) as e:
        log.warning("teams activity rejected: %s", e)
        raise Unauthorized("Invalid Bot Framework token") from e
    try:
        out = await chat.handle_teams(rt, activity, claims)
    except ProviderError as e:
        log.warning("teams activity failed: %s", e)
        out = teams.invoke_message("Extensyv could not reach Teams, try again.") if activity.get("type") == "invoke" \
            else None
    return JSONResponse(out) if out else Response(status_code=200)
