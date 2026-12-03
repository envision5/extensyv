"""HTTP API of the people workstream: external guests (invite, magic-link sign-in, revoke) and trust measurement."""
from __future__ import annotations

from datetime import timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlmodel import Session

from .. import metrics
from ..config import get_settings
from ..db import get_session
from ..models import User
from ..services import audit, guests, sessions, trust
from ..services.errors import Forbidden
from ..util import to_utc, utcnow
from .deps import Auth, auth_context, ip_of, rate_limit, require_auditor, require_participant, require_reader

router = APIRouter(tags=["people"])


# ----------------------------------------------------------------------------------------------- guests
class GuestInviteIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    name: str = Field(default="", max_length=120)
    authority_level: str = Field(default="consulted", pattern="^(consulted|informed)$")
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


@router.post("/api/extensyvs/{extensyv_id}/guests", status_code=201)
def invite_guest(extensyv_id: str, body: GuestInviteIn, request: Request, auth: Auth = Depends(auth_context),
                 s: Session = Depends(get_session)):
    extensyv, _ = require_participant(s, extensyv_id, auth)
    g = guests.invite_guest(s, auth, extensyv, email=body.email, name=body.name, authority_level=body.authority_level,
                            expires_in_days=body.expires_in_days, ip=ip_of(request))
    return guests.grant_out(g, s.get(User, g.user_id))


@router.get("/api/extensyvs/{extensyv_id}/guests")
def list_guests(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    if auth.is_guest:
        raise Forbidden("Guests cannot list guests")
    require_reader(s, extensyv_id, auth)
    return guests.list_guests(s, extensyv_id)


@router.delete("/api/extensyvs/{extensyv_id}/guests/{user_id}")
def revoke_guest(extensyv_id: str, user_id: str, request: Request, auth: Auth = Depends(auth_context),
                 s: Session = Depends(get_session)):
    from .deps import extensyv_in_org
    extensyv = extensyv_in_org(s, extensyv_id, auth)  # admins may revoke without being a participant
    g = guests.revoke_guest(s, auth, extensyv, user_id, ip=ip_of(request))
    return guests.grant_out(g, s.get(User, g.user_id))


@router.post("/api/extensyvs/{extensyv_id}/guests/{user_id}/link")
def resend_link(extensyv_id: str, user_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    extensyv, _ = require_participant(s, extensyv_id, auth)
    if auth.is_guest or not (auth.user.id == extensyv.owner_id or auth.is_admin):
        raise Forbidden("Only the Extensyv's owner or an organization admin can send guest links")
    g = guests.live_grant(s, extensyv_id, user_id)
    if g is None:
        from ..services.errors import NotFound
        raise NotFound("No active guest grant")
    guests.send_magic_link(s, g, inviter=auth.user, extensyv=extensyv)
    return {"ok": True}


class MagicRequestIn(BaseModel):
    email: str = Field(max_length=254)


@router.post("/auth/magic/request")
async def request_magic(body: MagicRequestIn, request: Request, s: Session = Depends(get_session)):
    """A guest asks for a fresh sign-in link. Always answers ok (no account enumeration)."""
    await rate_limit(request, "auth", get_settings().rate_limit_auth_per_minute)
    guests.request_magic_link(s, body.email.strip().lower())
    return {"ok": True}


@router.get("/auth/magic")
async def magic_login(request: Request, token: str | None = Query(None, max_length=200),
                      s: Session = Depends(get_session)):
    await rate_limit(request, "auth", get_settings().rate_limit_auth_per_minute)
    try:
        grant, user = guests.redeem_magic_link(s, token)
    except guests.MagicLinkInvalid as e:
        audit.record(None, "login_failed", "anonymous", payload={"method": "magic", "reason": str(e)},
                     ip=ip_of(request))
        metrics.logins.labels("magic", str(e)).inc()
        msg = {"used": "This sign-in link was already used. Ask for a new one.",
               "expired": "This sign-in link expired. Ask for a new one.",
               "revoked": "Your guest access has ended."}.get(str(e), "This sign-in link is not valid.")
        return RedirectResponse(f"/login?error={quote(msg)}", status_code=303)
    st = get_settings()
    hours = st.guest_session_hours
    remaining = (to_utc(grant.expires_at) - utcnow()).total_seconds() / 3600
    hours = max(0.05, min(float(hours), remaining))  # never outlive the grant
    issued = sessions.create(s, user.id, grant.org_id, method="magic", ip=ip_of(request),
                             user_agent=request.headers.get("user-agent"), absolute_hours=hours)
    audit.record(grant.org_id, "guest_login", user.id, target_id=user.id,
                 payload={"method": "magic", "extensyv_id": grant.extensyv_id}, ip=ip_of(request))
    metrics.logins.labels("magic", "ok").inc()
    resp = RedirectResponse(f"/extensyvs/{grant.extensyv_id}", status_code=303)
    resp.set_cookie(st.cookie_name, issued.token, httponly=True, secure=st.secure_cookies, samesite="lax", path="/",
                    max_age=int(timedelta(hours=hours).total_seconds()))
    return resp


# ----------------------------------------------------------------------------------------------- trust
class RatingIn(BaseModel):
    decision_id: str = Field(min_length=1, max_length=64)
    score: int = Field(ge=1, le=5)
    note: str | None = Field(default=None, max_length=2000)


class FollowUpIn(BaseModel):
    score: int = Field(ge=1, le=5)


def _allowed(s: Session, auth: Auth) -> set[str] | None:
    return guests.allowed_extensyvs(s, auth)


@router.get("/api/trust/pending")
def trust_pending(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return trust.pending(s, auth.org.id, auth.user.id, _allowed(s, auth))


@router.post("/api/trust/ratings", status_code=201)
def trust_rate(body: RatingIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return trust.rate(s, auth.org.id, auth.user.id, body.decision_id, body.score, body.note, _allowed(s, auth))


@router.post("/api/trust/ratings/{decision_id}/follow-up")
def trust_follow_up(decision_id: str, body: FollowUpIn, auth: Auth = Depends(auth_context),
                    s: Session = Depends(get_session)):
    return trust.follow_up(s, auth.org.id, auth.user.id, decision_id, body.score, _allowed(s, auth))


@router.get("/api/trust/me")
def trust_me(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return trust.my_summary(s, auth.org.id, auth.user.id, _allowed(s, auth))


@router.get("/api/trust/org")
def trust_org(auth: Auth = Depends(require_auditor), s: Session = Depends(get_session)):
    return trust.org_summary(s, auth.org.id)


@router.get("/api/trust/suggestions")
async def trust_suggestions(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return await trust.suggestions(auth.org.id, auth.user.id, _allowed(s, auth))


@router.post("/api/trust/outcomes/{decision_id}")
def trust_recompute(decision_id: str, auth: Auth = Depends(require_auditor), s: Session = Depends(get_session)):
    """Recompute one decision's outcome on demand (admins and auditors)."""
    from ..models import Decision
    d = s.get(Decision, decision_id)
    if d is None:
        from ..services.errors import NotFound
        raise NotFound("Decision not found")
    require_reader(s, d.extensyv_id, auth)
    o = trust.record_outcome(decision_id)
    if o is None:
        return JSONResponse({"detail": "The decision is still open"}, status_code=409)
    return o.model_dump(mode="json")
