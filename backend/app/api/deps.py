"""Request dependencies: the authenticated session, the active organization, role checks, tenant checks."""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

from fastapi import Depends, Request
from sqlmodel import Session

from .. import tenancy
from ..config import get_settings
from ..db import get_session
from ..models import ADMIN_ROLES, AuthSession, Mandate, Extensyv, Membership, Organization, User
from ..runtime import Runtime, get_runtime
from ..security import org_id_var, user_id_var
from ..services import extensyvs as extensyv_svc
from ..services import sessions
from ..services.errors import Forbidden, NotFound, TooMany, Unauthorized
from ..util import same

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass
class Auth:
    user: User
    session: AuthSession
    org: Organization
    membership: Membership
    guest_extensyvs: frozenset[str] | None = None  # a guest's live GuestGrant Extensyvs; None for members

    @property
    def is_guest(self) -> bool:
        return self.membership.role == "guest"

    @property
    def role(self) -> str:
        return self.membership.role

    @property
    def is_admin(self) -> bool:
        return self.membership.role in ADMIN_ROLES

    @property
    def can_audit(self) -> bool:
        return self.membership.role in ADMIN_ROLES | {"auditor"}


def origin_allowed(origin: str | None) -> bool:
    """Requests that carry an Origin (all modern browsers on POST and WebSocket) must come from our own site."""
    if not origin:
        return True
    u = urlparse(origin)
    return f"{u.scheme}://{u.netloc}" in get_settings().allowed_origins


def check_csrf(request: Request, row: AuthSession) -> None:
    if not same(request.headers.get("x-csrf-token"), row.csrf_token):
        raise Forbidden("Missing or invalid CSRF token")
    origin = request.headers.get("origin")
    if origin is None and request.headers.get("referer"):
        origin = request.headers["referer"]
    if not origin_allowed(origin):
        raise Forbidden("Cross-origin request refused")


def load_auth(s: Session, token: str | None) -> Auth | None:
    row = sessions.resolve(s, token)
    if row is None:
        return None
    user = s.get(User, row.user_id)
    if not user or user.status != "active":
        sessions.revoke(s, row)
        return None
    org = s.get(Organization, row.org_id) if row.org_id else None
    membership = None
    if org:
        from ..services.orgs import get_membership
        membership = get_membership(s, org.id, user.id)
    if not org or org.status != "active" or not membership or membership.status != "active":
        sessions.revoke(s, row)
        return None
    if membership.role == "guest":  # guests live only as long as a grant: expiry and revocation lock them out
        from ..services import guests
        live = frozenset(g.extensyv_id for g in guests.live_grants(s, org.id, user.id))
        if not live:
            sessions.revoke(s, row)
            return None
        return Auth(user, row, org, membership, live)
    return Auth(user, row, org, membership)


def _auth_sync(request: Request, s: Session = Depends(get_session)) -> Auth:
    auth = load_auth(s, request.cookies.get(get_settings().cookie_name))
    if auth is None:
        raise Unauthorized("Sign in required")
    if request.method not in SAFE_METHODS:
        check_csrf(request, auth.session)
    tenancy.bind(s, auth.org.id)  # the request session is RLS-scoped to the active organization from here on
    if auth.is_guest:
        from ..services import guests
        guests.enforce_request(s, auth, request.method, request.url.path)
    request.state.auth = auth
    return auth


async def _guard_guest_targets(request: Request, auth: Auth) -> None:
    """Member-invite and decision-creation bodies must not make a guest a participant of an Extensyv they hold no
    grant for, or a decider/approver/veto holder (see services/guests.enforce_body)."""
    if request.method != "POST" or "json" not in request.headers.get("content-type", ""):
        return
    path = request.url.path.rstrip("/")
    if not (path == "/api/extensyvs" or path.endswith("/invite") or path.endswith("/decisions")):
        return
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001 - malformed bodies are the endpoint's validation problem
        return
    from ..db import session_scope
    from ..services import guests
    with tenancy.as_tenant(auth.org.id), session_scope() as s:
        guests.enforce_body(s, auth, request.method, path, body)


async def auth_context(request: Request, auth: Auth = Depends(_auth_sync)) -> Auth:
    """The authenticated request. Async so that the context variables it sets reach the endpoint and the
    services it calls (sync dependencies run in a copied context)."""
    await _guard_guest_targets(request, auth)
    tenancy.current_tenant.set(auth.org.id)
    user_id_var.set(auth.user.id)
    org_id_var.set(auth.org.id)
    return auth


def current_user(auth: Auth = Depends(auth_context)) -> User:
    return auth.user


def require_admin(auth: Auth = Depends(auth_context)) -> Auth:
    if not auth.is_admin:
        raise Forbidden("Organization admin role required")
    return auth


def require_auditor(auth: Auth = Depends(auth_context)) -> Auth:
    if not auth.can_audit:
        raise Forbidden("Admin or auditor role required")
    return auth


def runtime() -> Runtime:
    return get_runtime()


def ip_of(request: Request) -> str:
    return request.client.host if request.client else "unknown"


async def rate_limit(request: Request, bucket: str, limit: int) -> None:
    limiter = getattr(request.app.state, "limiter", None)
    if limiter and not await limiter.hit(f"{bucket}:{ip_of(request)}", limit):
        raise TooMany("Too many requests, slow down")


# ----------------------------------------------------------------------------------------------- tenant checks
def extensyv_in_org(s: Session, extensyv_id: str, auth: Auth) -> Extensyv:
    m = s.get(Extensyv, extensyv_id)
    if not m or m.org_id != auth.org.id:
        raise NotFound("Extensyv not found")
    if auth.guest_extensyvs is not None and extensyv_id not in auth.guest_extensyvs:  # a guest: only granted Extensyvs
        raise NotFound("Extensyv not found")
    return m


def require_participant(s: Session, extensyv_id: str, auth: Auth) -> tuple[Extensyv, Mandate]:
    """The one choke point for Extensyv access: same organization AND a participant."""
    m = extensyv_in_org(s, extensyv_id, auth)
    mandate = extensyv_svc.get_mandate_or_none(s, extensyv_id, auth.user.id)
    if mandate is None:
        raise NotFound("Extensyv not found")
    return m, mandate


def require_reader(s: Session, extensyv_id: str, auth: Auth) -> Extensyv:
    """Participants, plus admins and auditors of the same organization (for audit), may read records."""
    m = extensyv_in_org(s, extensyv_id, auth)
    if auth.can_audit or extensyv_svc.get_mandate_or_none(s, extensyv_id, auth.user.id) is not None:
        return m
    raise NotFound("Extensyv not found")
