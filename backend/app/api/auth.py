"""Sign-in (OIDC authorization code + PKCE, backend-for-frontend), sign-out, the current session."""
from __future__ import annotations

import logging
from datetime import timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from .. import metrics
from ..auth import login as login_svc
from ..auth.oidc import OIDCError, org_aliases
from .. import tenancy
from ..config import get_settings
from ..db import get_session
from ..models import AuthSession, LoginState, Membership, User
from ..runtime import Runtime
from ..security import safe_return_to
from ..services import audit, orgs, privacy, sessions
from ..services.errors import Forbidden, NotFound
from ..util import iso, random_token, same, sha256_hex, to_utc, utcnow
from .deps import Auth, auth_context, ip_of, load_auth, rate_limit, runtime

router = APIRouter(tags=["auth"])
log = logging.getLogger("extensyv.auth")
LOGIN_STATE_TTL = timedelta(minutes=10)
BINDING_COOKIE = "extensyv_login"


def _set_session_cookie(resp: Response, token: str) -> None:
    st = get_settings()
    resp.set_cookie(st.cookie_name, token, httponly=True, secure=st.secure_cookies, samesite="lax", path="/",
                    max_age=st.session_absolute_hours * 3600)


def _clear_session_cookie(resp: Response) -> None:
    st = get_settings()
    resp.delete_cookie(st.cookie_name, path="/", secure=st.secure_cookies, httponly=True, samesite="lax")


def _fail(reason: str) -> RedirectResponse:
    resp = RedirectResponse(f"/login?error={quote(reason[:200])}", status_code=303)
    resp.delete_cookie(BINDING_COOKIE, path="/auth")
    return resp


def _start_session(s: Session, request: Request, result: login_svc.LoginResult, method: str,
                   id_token: str | None = None) -> str:
    issued = sessions.create(s, result.user.id, result.org_id, method=method, ip=ip_of(request),
                             user_agent=request.headers.get("user-agent"), id_token=id_token)
    for org_id in result.activated:
        audit.record(org_id, "invitation_accepted", result.user.id, target_id=result.user.id, ip=ip_of(request))
    for org_id in result.provisioned:
        audit.record(org_id, "member_provisioned_jit", "system", target_id=result.user.id, ip=ip_of(request))
    audit.record(result.org_id, "login_succeeded", result.user.id, target_id=result.user.id,
                 payload={"method": method}, ip=ip_of(request))
    metrics.logins.labels(method, "ok").inc()
    return issued.token


# ----------------------------------------------------------------------------------------------- discovery
@router.get("/auth/config")
async def auth_config(rt: Runtime = Depends(runtime)):
    st = get_settings()
    return {"sso": rt.oidc.enabled, "dev_login": st.dev_login_enabled and st.env != "production"}


# ----------------------------------------------------------------------------------------------- OIDC
@router.get("/auth/login")
async def login(request: Request, return_to: str = Query("/"), login_hint: str | None = Query(None, max_length=254),
                org: str | None = Query(None, max_length=100), rt: Runtime = Depends(runtime),
                s: Session = Depends(get_session)):
    await rate_limit(request, "auth", get_settings().rate_limit_auth_per_minute)
    if not rt.oidc.enabled:
        return _fail("Single sign-on is not configured")
    state, nonce, verifier = random_token(24), random_token(24), random_token(48)
    s.add(LoginState(state=state, nonce=nonce, code_verifier=verifier, return_to=safe_return_to(return_to)))
    # housekeeping: drop abandoned login attempts
    for old in s.exec(select(LoginState).where(LoginState.created_at < utcnow() - LOGIN_STATE_TTL)).all():
        s.delete(old)
    s.commit()
    try:
        url = await rt.oidc.authorization_url(state=state, nonce=nonce, verifier=verifier, login_hint=login_hint,
                                              org_hint=org)
    except Exception as e:  # noqa: BLE001
        log.warning("oidc discovery failed: %s", e)
        return _fail("The identity provider is unreachable, try again shortly")
    resp = RedirectResponse(url, status_code=303)
    # binds the callback to this browser (stops login CSRF: someone else's code pasted into your browser)
    resp.set_cookie(BINDING_COOKIE, sha256_hex(state), httponly=True, secure=get_settings().secure_cookies,
                    samesite="lax", path="/auth", max_age=int(LOGIN_STATE_TTL.total_seconds()))
    return resp


@router.get("/auth/callback")
async def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None,
                   error_description: str | None = None, rt: Runtime = Depends(runtime),
                   s: Session = Depends(get_session)):
    await rate_limit(request, "auth", get_settings().rate_limit_auth_per_minute)
    if error:
        audit.record(None, "login_failed", "anonymous", payload={"reason": error}, ip=ip_of(request))
        metrics.logins.labels("oidc", "provider_error").inc()
        return _fail(error_description or error)
    if not code or not state:
        return _fail("The sign-in response was incomplete")
    pending = s.get(LoginState, state)
    if pending:
        s.delete(pending)  # single use, whatever happens next
        s.commit()
    if (not pending or to_utc(pending.created_at) + LOGIN_STATE_TTL < utcnow()
            or not same(request.cookies.get(BINDING_COOKIE), sha256_hex(state))):
        audit.record(None, "login_failed", "anonymous", payload={"reason": "invalid_state"}, ip=ip_of(request))
        metrics.logins.labels("oidc", "invalid_state").inc()
        return _fail("The sign-in link expired or was opened in another browser. Please sign in again.")
    try:
        tokens = await rt.oidc.exchange(code, pending.code_verifier)
        claims = await rt.oidc.verify_id_token(tokens["id_token"], pending.nonce)
        if not claims.get("email"):
            claims = {**(await rt.oidc.userinfo(tokens.get("access_token", ""))), **claims}
    except (OIDCError, KeyError, ValueError) as e:
        log.warning("oidc callback rejected: %s", e)
        audit.record(None, "login_failed", "anonymous", payload={"reason": str(e)[:200]}, ip=ip_of(request))
        metrics.logins.labels("oidc", "rejected").inc()
        return _fail("Sign-in could not be verified")
    st = get_settings()
    try:
        result = login_svc.from_oidc(s, rt.oidc.issuer, claims, require_verified_email=st.oidc_require_verified_email,
                                     aliases=org_aliases(claims, st.oidc_org_claim))
    except login_svc.LoginDenied as e:
        audit.record(None, "login_denied", e.user_id or "anonymous",
                     payload={"reason": e.reason, "sub": claims.get("sub")}, ip=ip_of(request))
        metrics.logins.labels("oidc", "denied").inc()
        return _fail(e.reason)
    token = _start_session(s, request, result, "oidc", tokens["id_token"])
    resp = RedirectResponse(pending.return_to or "/", status_code=303)
    resp.delete_cookie(BINDING_COOKIE, path="/auth")
    _set_session_cookie(resp, token)
    return resp


# ----------------------------------------------------------------------------------------------- development
class DevLoginIn(BaseModel):
    email: str = Field(max_length=254)


def _dev_enabled() -> None:
    st = get_settings()
    if not st.dev_login_enabled or st.env == "production":
        raise NotFound("Not found")


@router.get("/auth/dev-users")
def dev_users(s: Session = Depends(get_session)):
    """Development only: the seeded people, so the login page can offer one-click sign-in."""
    _dev_enabled()
    out = []
    for u in s.exec(select(User).where(User.status == "active").order_by(User.name)).all():
        memberships = orgs.active_memberships(s, u.id)
        invited = s.exec(select(Membership).where(Membership.user_id == u.id, Membership.status == "invited")).first()
        if u.email and (memberships or invited):
            out.append({"email": u.email, "name": u.name, "title": u.title,
                        "orgs": [o.name for _, o in memberships]})
    return out


@router.post("/auth/dev-login")
async def dev_login(body: DevLoginIn, request: Request, s: Session = Depends(get_session)):
    _dev_enabled()
    await rate_limit(request, "auth", get_settings().rate_limit_auth_per_minute)
    user = orgs.get_user_by_email(s, body.email)
    if not user:
        raise NotFound("No such user")
    try:
        result = login_svc.finish(s, user)
    except login_svc.LoginDenied as e:
        raise Forbidden(e.reason) from e
    token = _start_session(s, request, result, "dev")
    resp = JSONResponse({"ok": True})
    _set_session_cookie(resp, token)
    return resp


# ----------------------------------------------------------------------------------------------- session
@router.post("/auth/logout")
async def logout(request: Request, rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    auth = load_auth(s, request.cookies.get(get_settings().cookie_name))
    logout_url = None
    if auth:
        from .deps import check_csrf
        check_csrf(request, auth.session)
        sessions.revoke(s, auth.session)
        audit.record(auth.org.id, "logout", auth.user.id, target_id=auth.user.id, ip=ip_of(request))
        if auth.session.auth_method == "oidc" and rt.oidc.enabled:
            logout_url = await rt.oidc.end_session_url(auth.session.id_token)
    resp = JSONResponse({"ok": True, "logout_url": logout_url})
    _clear_session_cookie(resp)
    return resp


def me_out(s: Session, auth: Auth) -> dict:
    return {
        "user": orgs.user_out(auth.user),
        "org": {"id": auth.org.id, "name": auth.org.name, "slug": auth.org.slug},
        "membership": {"role": auth.membership.role, "functional_roles": auth.membership.functional_roles},
        "orgs": [{"id": o.id, "name": o.name, "slug": o.slug, "role": m.role}
                 for m, o in orgs.active_memberships(s, auth.user.id)],
        "csrf_token": auth.session.csrf_token,
        "session": {"method": auth.session.auth_method, "expires_at": iso(auth.session.expires_at),
                    "idle_minutes": get_settings().session_idle_minutes},
    }


@router.get("/api/me")
def me(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return me_out(s, auth)


class SwitchOrgIn(BaseModel):
    org_id: str


@router.post("/api/me/org")
def switch_org(body: SwitchOrgIn, request: Request, auth: Auth = Depends(auth_context),
               s: Session = Depends(get_session)):
    m = orgs.get_membership(s, body.org_id, auth.user.id)
    if not m or m.status != "active":
        raise Forbidden("You are not an active member of that organization")
    row = s.get(AuthSession, auth.session.id)
    row.org_id = body.org_id
    s.add(row)
    s.commit()
    with tenancy.as_tenant(body.org_id):  # the event belongs to the organization being entered
        audit.record(body.org_id, "org_switched", auth.user.id, target_id=auth.user.id, ip=ip_of(request))
    return {"ok": True}


@router.get("/api/me/sessions")
def my_sessions(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    rows = s.exec(select(AuthSession).where(AuthSession.user_id == auth.user.id, AuthSession.revoked_at.is_(None),
                                            AuthSession.expires_at > utcnow())
                  .order_by(AuthSession.last_seen_at.desc())).all()
    return [{"id": r.id[:16], "current": r.id == auth.session.id, "method": r.auth_method, "ip": r.ip,
             "user_agent": r.user_agent, "created_at": iso(r.created_at), "last_seen_at": iso(r.last_seen_at)}
            for r in rows]


@router.post("/api/me/sessions/revoke-others")
def revoke_other_sessions(request: Request, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    rows = s.exec(select(AuthSession).where(AuthSession.user_id == auth.user.id, AuthSession.revoked_at.is_(None),
                                            AuthSession.id != auth.session.id)).all()
    for r in rows:
        sessions.revoke(s, r)
    audit.record(auth.org.id, "sessions_revoked", auth.user.id, target_id=auth.user.id,
                 payload={"count": len(rows)}, ip=ip_of(request))
    return {"revoked": len(rows)}


@router.get("/api/me/export")
def export_me(request: Request, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """Personal data export (GDPR Art. 15/20)."""
    audit.record(auth.org.id, "personal_data_exported", auth.user.id, target_id=auth.user.id, ip=ip_of(request))
    data = privacy.export_user(s, auth.user.id)
    return JSONResponse(data, headers={"Content-Disposition": 'attachment; filename="extensyv-my-data.json"'})

