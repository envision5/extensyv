"""SCIM 2.0 (RFC 7643/7644) provisioning for Entra ID, Okta and others. One bearer token per organization.

Users map to memberships of the token's organization; `active: false` or DELETE deactivates the membership and
revokes the person's sessions. Groups map to functional roles: a group named "Legal" grants the role `legal`.
"""
from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlmodel import Session, select

from .. import tenancy
from ..config import get_settings
from ..db import get_session
from ..models import Membership, ScimGroup, ScimToken, User
from ..services import audit, orgs
from ..services.errors import ServiceError
from ..util import iso, sha256_hex, to_utc, utcnow
from .deps import ip_of

router = APIRouter(prefix="/scim/v2", tags=["scim"])
SCIM_JSON = "application/scim+json"
USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
GROUP_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Group"
LIST_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
ERROR_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:Error"
PATCH_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
FILTER_RE = re.compile(r'^\s*(\w+(?:\.\w+)?)\s+eq\s+"((?:[^"\\]|\\.)*)"\s*$', re.I)


class ScimError(Exception):
    def __init__(self, status: int, detail: str, scim_type: str | None = None):
        super().__init__(detail)
        self.status, self.detail, self.scim_type = status, detail, scim_type


def scim_error_response(e: ScimError) -> JSONResponse:
    body: dict[str, Any] = {"schemas": [ERROR_SCHEMA], "status": str(e.status), "detail": e.detail}
    if e.scim_type:
        body["scimType"] = e.scim_type
    return JSONResponse(body, status_code=e.status, media_type=SCIM_JSON)


def _json(body: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, media_type=SCIM_JSON)


async def scim_auth(request: Request, s: Session = Depends(get_session)) -> ScimToken:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise ScimError(401, "Bearer token required")
    token = s.exec(select(ScimToken).where(ScimToken.token_hash == sha256_hex(header[7:].strip()))).first()
    if not token or token.revoked_at is not None:
        raise ScimError(401, "Invalid token")
    limiter = getattr(request.app.state, "limiter", None)
    if limiter and not await limiter.hit(f"scim:{token.id}", get_settings().rate_limit_scim_per_minute):
        raise ScimError(429, "Too many requests")
    if token.last_used_at is None or utcnow() - to_utc(token.last_used_at) > timedelta(minutes=1):
        token.last_used_at = utcnow()
        s.add(token)
        s.commit()
    tenancy.bind(s, token.org_id)
    tenancy.current_tenant.set(token.org_id)
    return token


def _base(request: Request) -> str:
    return get_settings().public_url.rstrip("/") + "/scim/v2"


def _truthy(v: Any) -> bool:
    return v if isinstance(v, bool) else str(v).strip().lower() in ("true", "1", "yes")


# ----------------------------------------------------------------------------------------------- users
def _user_res(request: Request, u: User, m: Membership) -> dict[str, Any]:
    parts = (u.name or "").split(" ", 1)
    return {
        "schemas": [USER_SCHEMA], "id": u.id, "externalId": m.scim_external_id, "userName": u.email,
        "displayName": u.name, "title": u.title,
        "name": {"formatted": u.name, "givenName": parts[0], "familyName": parts[1] if len(parts) > 1 else ""},
        "emails": [{"value": u.email, "type": "work", "primary": True}] if u.email else [],
        "active": m.status == "active",
        "meta": {"resourceType": "User", "created": iso(m.created_at), "lastModified": iso(m.updated_at),
                 "location": f"{_base(request)}/Users/{u.id}"},
    }


def _member(s: Session, org_id: str, user_id: str) -> tuple[User, Membership]:
    m = orgs.get_membership(s, org_id, user_id)
    u = s.get(User, user_id) if m else None
    if not m or not u or u.status == "erased":
        raise ScimError(404, "User not found")
    return u, m


def _email_from(body: dict[str, Any]) -> str:
    user_name = str(body.get("userName") or "").strip()
    if "@" in user_name:
        return user_name
    emails = body.get("emails") or []
    primary = next((e for e in emails if e.get("primary")), emails[0] if emails else None)
    if primary and "@" in str(primary.get("value", "")):
        return str(primary["value"])
    raise ScimError(400, "userName or emails must contain an e-mail address", "invalidValue")


def _name_from(body: dict[str, Any]) -> str:
    name = body.get("name") or {}
    return (body.get("displayName") or name.get("formatted")
            or " ".join(x for x in (name.get("givenName"), name.get("familyName")) if x) or "").strip()


def _set_active(s: Session, token: ScimToken, u: User, m: Membership, active: bool, ip: str) -> None:
    status = "active" if active else "deactivated"
    if m.status != status:
        orgs.set_member_status(s, token.org_id, f"scim:{token.id}", u.id, status, ip=ip, reason="scim")


@router.get("/Users")
def list_users(request: Request, filter: str | None = None, startIndex: int = 1, count: int = 100,  # noqa: A002, N803
               token: ScimToken = Depends(scim_auth), s: Session = Depends(get_session)):
    q = select(User, Membership).where(Membership.org_id == token.org_id, Membership.user_id == User.id,
                                       User.status != "erased")
    if filter:
        f = FILTER_RE.match(filter)
        if not f:
            raise ScimError(400, "Only 'attribute eq \"value\"' filters are supported", "invalidFilter")
        attr, value = f.group(1).lower(), f.group(2)
        if attr == "username":
            q = q.where(User.email == value.lower())
        elif attr == "externalid":
            q = q.where(Membership.scim_external_id == value)
        elif attr == "id":
            q = q.where(User.id == value)
        else:
            raise ScimError(400, f"Filtering on {attr} is not supported", "invalidFilter")
    rows = s.exec(q.order_by(Membership.created_at)).all()
    start, count = max(1, startIndex), max(0, min(count, 500))
    page = rows[start - 1:start - 1 + count]
    return _json({"schemas": [LIST_SCHEMA], "totalResults": len(rows), "startIndex": start,
                  "itemsPerPage": len(page), "Resources": [_user_res(request, u, m) for u, m in page]})


@router.get("/Users/{user_id}")
def get_user(user_id: str, request: Request, token: ScimToken = Depends(scim_auth), s: Session = Depends(get_session)):
    u, m = _member(s, token.org_id, user_id)
    return _json(_user_res(request, u, m))


@router.post("/Users")
async def create_user(request: Request, token: ScimToken = Depends(scim_auth), s: Session = Depends(get_session)):
    body = await request.json()
    email = _email_from(body)
    try:
        user = orgs.ensure_user(s, email, _name_from(body), str(body.get("title") or ""))
    except ServiceError as e:
        raise ScimError(400, e.message, "invalidValue") from e
    if user.status == "erased":
        raise ScimError(409, "That account was erased", "uniqueness")
    existing = orgs.get_membership(s, token.org_id, user.id)
    if existing and existing.source == "scim" and existing.status == "active":
        raise ScimError(409, "User already exists", "uniqueness")
    active = _truthy(body.get("active", True))
    if existing:
        m = existing
        m.source, m.scim_external_id = "scim", body.get("externalId")
        s.add(m)
        s.commit()
        _set_active(s, token, user, m, active, ip_of(request))
    else:
        m = orgs.add_member(s, token.org_id, user, role="member", status="active" if active else "deactivated",
                            source="scim")
        m.scim_external_id = body.get("externalId")
        s.add(m)
        s.commit()
    audit.record(token.org_id, "scim_user_created", f"scim:{token.id}", target_id=user.id,
                 payload={"active": active}, ip=ip_of(request))
    return _json(_user_res(request, user, m), 201)


def _apply_user_attrs(u: User, m: Membership, attrs: dict[str, Any]) -> bool | None:
    """Apply plain attributes. Returns the requested `active` value, if any."""
    active = None
    for key, value in attrs.items():
        k = key.lower()
        if k == "active":
            active = _truthy(value)
        elif k == "displayname" and value:
            u.name = str(value)[:120]
        elif k == "title":
            u.title = str(value or "")[:120]
        elif k == "externalid":
            m.scim_external_id = value
        elif k == "name" and isinstance(value, dict):
            n = _name_from({"name": value})
            if n:
                u.name = n[:120]
        elif k in ("name.givenname", "name.familyname"):
            parts = (u.name or "").split(" ", 1) + [""]
            given, family = (str(value), parts[1]) if k.endswith("givenname") else (parts[0], str(value))
            u.name = f"{given} {family}".strip()[:120]
        elif k == "username" and value and "@" in str(value):
            u.email = str(value).strip().lower()
    return active


@router.put("/Users/{user_id}")
async def replace_user(user_id: str, request: Request, token: ScimToken = Depends(scim_auth),
                       s: Session = Depends(get_session)):
    body = await request.json()
    u, m = _member(s, token.org_id, user_id)
    attrs = {k: v for k, v in body.items() if k in ("displayName", "title", "externalId", "userName", "name",
                                                     "active")}
    active = _apply_user_attrs(u, m, attrs)
    m.updated_at = utcnow()
    s.add(u)
    s.add(m)
    s.commit()
    if active is not None:
        _set_active(s, token, u, m, active, ip_of(request))
    audit.record(token.org_id, "scim_user_updated", f"scim:{token.id}", target_id=u.id, ip=ip_of(request))
    return _json(_user_res(request, u, orgs.get_membership(s, token.org_id, u.id)))


@router.patch("/Users/{user_id}")
async def patch_user(user_id: str, request: Request, token: ScimToken = Depends(scim_auth),
                     s: Session = Depends(get_session)):
    body = await request.json()
    u, m = _member(s, token.org_id, user_id)
    active = None
    for op in body.get("Operations", []):
        kind = str(op.get("op", "")).lower()
        path, value = op.get("path"), op.get("value")
        if kind not in ("add", "replace", "remove"):
            raise ScimError(400, f"Unsupported op {kind!r}", "invalidSyntax")
        if kind == "remove":
            if path and path.lower() == "title":
                u.title = ""
            continue
        if path:
            p = path.lower()
            if p.startswith("emails[") and p.endswith("].value"):
                p = "username"
            attrs = {p: value}
        elif isinstance(value, dict):
            attrs = value
        else:
            raise ScimError(400, "A value object is required without a path", "invalidSyntax")
        got = _apply_user_attrs(u, m, attrs)
        active = got if got is not None else active
    m.updated_at = utcnow()
    s.add(u)
    s.add(m)
    s.commit()
    if active is not None:
        _set_active(s, token, u, m, active, ip_of(request))
    audit.record(token.org_id, "scim_user_updated", f"scim:{token.id}", target_id=u.id,
                 payload={"active": active} if active is not None else {}, ip=ip_of(request))
    return _json(_user_res(request, u, orgs.get_membership(s, token.org_id, u.id)))


@router.delete("/Users/{user_id}")
def delete_user(user_id: str, request: Request, token: ScimToken = Depends(scim_auth),
                s: Session = Depends(get_session)):
    u, m = _member(s, token.org_id, user_id)
    _set_active(s, token, u, m, False, ip_of(request))
    for g in s.exec(select(ScimGroup).where(ScimGroup.org_id == token.org_id)).all():
        if u.id in g.member_ids:
            g.member_ids = [x for x in g.member_ids if x != u.id]
            s.add(g)
    s.commit()
    _sync_roles(s, token.org_id, {u.id})
    audit.record(token.org_id, "scim_user_deleted", f"scim:{token.id}", target_id=u.id, ip=ip_of(request))
    return Response(status_code=204)


# ----------------------------------------------------------------------------------------------- groups
def _group_res(request: Request, g: ScimGroup, names: dict[str, str]) -> dict[str, Any]:
    return {"schemas": [GROUP_SCHEMA], "id": g.id, "externalId": g.external_id, "displayName": g.display_name,
            "members": [{"value": uid, "display": names.get(uid, uid)} for uid in g.member_ids],
            "meta": {"resourceType": "Group", "created": iso(g.created_at),
                     "location": f"{_base(request)}/Groups/{g.id}"}}


def _names(s: Session, ids: list[str]) -> dict[str, str]:
    return {u.id: u.name for u in s.exec(select(User).where(User.id.in_(ids))).all()} if ids else {}


def _group(s: Session, org_id: str, group_id: str) -> ScimGroup:
    g = s.get(ScimGroup, group_id)
    if not g or g.org_id != org_id:
        raise ScimError(404, "Group not found")
    return g


def _valid_members(s: Session, org_id: str, values: list[Any]) -> list[str]:
    ids = [str(v.get("value")) for v in values or [] if isinstance(v, dict) and v.get("value")]
    return [i for i in ids if orgs.get_membership(s, org_id, i)]


def _sync_roles(s: Session, org_id: str, user_ids: set[str]) -> None:
    """Functional roles = manually granted roles + roles of the SCIM groups the user is in."""
    groups = s.exec(select(ScimGroup).where(ScimGroup.org_id == org_id)).all()
    group_roles = {g.role for g in groups}
    for uid in user_ids:
        m = orgs.get_membership(s, org_id, uid)
        if not m:
            continue
        manual = set(m.functional_roles) - group_roles
        m.functional_roles = sorted(manual | {g.role for g in groups if uid in g.member_ids})
        m.updated_at = utcnow()
        s.add(m)
    s.commit()


@router.get("/Groups")
def list_groups(request: Request, filter: str | None = None, startIndex: int = 1, count: int = 100,  # noqa: A002, N803
                token: ScimToken = Depends(scim_auth), s: Session = Depends(get_session)):
    q = select(ScimGroup).where(ScimGroup.org_id == token.org_id)
    if filter:
        f = FILTER_RE.match(filter)
        if not f or f.group(1).lower() not in ("displayname", "externalid", "id"):
            raise ScimError(400, "Only displayName, externalId or id eq filters are supported", "invalidFilter")
        col = {"displayname": ScimGroup.display_name, "externalid": ScimGroup.external_id,
               "id": ScimGroup.id}[f.group(1).lower()]
        q = q.where(col == f.group(2))
    rows = s.exec(q.order_by(ScimGroup.created_at)).all()
    start = max(1, startIndex)
    page = rows[start - 1:start - 1 + max(0, min(count, 500))]
    excluded = "members" in (request.query_params.get("excludedAttributes") or "")
    res = []
    for g in page:
        r = _group_res(request, g, _names(s, g.member_ids))
        if excluded:
            r.pop("members")
        res.append(r)
    return _json({"schemas": [LIST_SCHEMA], "totalResults": len(rows), "startIndex": start,
                  "itemsPerPage": len(page), "Resources": res})


@router.get("/Groups/{group_id}")
def get_group(group_id: str, request: Request, token: ScimToken = Depends(scim_auth),
              s: Session = Depends(get_session)):
    g = _group(s, token.org_id, group_id)
    return _json(_group_res(request, g, _names(s, g.member_ids)))


@router.post("/Groups")
async def create_group(request: Request, token: ScimToken = Depends(scim_auth), s: Session = Depends(get_session)):
    body = await request.json()
    name = str(body.get("displayName") or "").strip()
    if not name:
        raise ScimError(400, "displayName is required", "invalidValue")
    if s.exec(select(ScimGroup).where(ScimGroup.org_id == token.org_id, ScimGroup.display_name == name)).first():
        raise ScimError(409, "Group already exists", "uniqueness")
    try:
        role = orgs.norm_role(name)
    except ServiceError as e:
        raise ScimError(400, e.message, "invalidValue") from e
    members = _valid_members(s, token.org_id, body.get("members"))
    g = ScimGroup(org_id=token.org_id, display_name=name, external_id=body.get("externalId"), role=role,
                  member_ids=sorted(set(members)))
    s.add(g)
    s.commit()
    _sync_roles(s, token.org_id, set(members))
    audit.record(token.org_id, "scim_group_created", f"scim:{token.id}", target_id=g.id,
                 payload={"name": name, "role": role, "members": len(members)}, ip=ip_of(request))
    return _json(_group_res(request, g, _names(s, g.member_ids)), 201)


MEMBER_PATH_RE = re.compile(r'^members\[value eq "([^"]+)"\]$', re.I)


@router.patch("/Groups/{group_id}")
async def patch_group(group_id: str, request: Request, token: ScimToken = Depends(scim_auth),
                      s: Session = Depends(get_session)):
    body = await request.json()
    g = _group(s, token.org_id, group_id)
    before = set(g.member_ids)
    members = set(g.member_ids)
    for op in body.get("Operations", []):
        kind = str(op.get("op", "")).lower()
        path = str(op.get("path") or "")
        value = op.get("value")
        sel = MEMBER_PATH_RE.match(path)
        if kind == "add" and path.lower() == "members":
            members |= set(_valid_members(s, token.org_id, value))
        elif kind == "remove" and sel:
            members.discard(sel.group(1))
        elif kind == "remove" and path.lower() == "members":
            if value:
                members -= {str(v.get("value")) for v in value if isinstance(v, dict)}
            else:
                members = set()
        elif kind == "replace" and path.lower() == "members":
            members = set(_valid_members(s, token.org_id, value))
        elif kind == "replace" and (path.lower() == "displayname" or (not path and isinstance(value, dict))):
            new = value if path else value.get("displayName")
            if new:
                g.display_name = str(new)
        elif kind in ("add", "replace") and not path and isinstance(value, dict) and "members" in value:
            members |= set(_valid_members(s, token.org_id, value["members"]))
        else:
            raise ScimError(400, f"Unsupported group operation {kind} {path}", "invalidPath")
    g.member_ids = sorted(members)
    s.add(g)
    s.commit()
    _sync_roles(s, token.org_id, before | members)
    audit.record(token.org_id, "scim_group_updated", f"scim:{token.id}", target_id=g.id,
                 payload={"added": sorted(members - before), "removed": sorted(before - members)}, ip=ip_of(request))
    return Response(status_code=204)


@router.put("/Groups/{group_id}")
async def replace_group(group_id: str, request: Request, token: ScimToken = Depends(scim_auth),
                        s: Session = Depends(get_session)):
    body = await request.json()
    g = _group(s, token.org_id, group_id)
    before = set(g.member_ids)
    if body.get("displayName"):
        g.display_name = str(body["displayName"])
    g.member_ids = sorted(set(_valid_members(s, token.org_id, body.get("members"))))
    s.add(g)
    s.commit()
    _sync_roles(s, token.org_id, before | set(g.member_ids))
    audit.record(token.org_id, "scim_group_updated", f"scim:{token.id}", target_id=g.id, ip=ip_of(request))
    return _json(_group_res(request, g, _names(s, g.member_ids)))


@router.delete("/Groups/{group_id}")
def delete_group(group_id: str, request: Request, token: ScimToken = Depends(scim_auth),
                 s: Session = Depends(get_session)):
    g = _group(s, token.org_id, group_id)
    affected, role = set(g.member_ids), g.role
    s.delete(g)
    s.commit()
    for uid in affected:  # the role came from this group: take it away
        m = orgs.get_membership(s, token.org_id, uid)
        if m and role in m.functional_roles:
            m.functional_roles = [r for r in m.functional_roles if r != role]
            s.add(m)
    s.commit()
    _sync_roles(s, token.org_id, affected)
    audit.record(token.org_id, "scim_group_deleted", f"scim:{token.id}", target_id=group_id, ip=ip_of(request))
    return Response(status_code=204)


# ----------------------------------------------------------------------------------------------- discovery
@router.get("/ServiceProviderConfig")
def service_provider_config():
    return _json({
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
        "patch": {"supported": True}, "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
        "filter": {"supported": True, "maxResults": 500}, "changePassword": {"supported": False},
        "sort": {"supported": False}, "etag": {"supported": False},
        "authenticationSchemes": [{"type": "oauthbearertoken", "name": "Bearer token",
                                   "description": "Per-organization token created in Extensyv admin settings"}],
    })


@router.get("/ResourceTypes")
def resource_types():
    return _json({"schemas": [LIST_SCHEMA], "totalResults": 2, "Resources": [
        {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"], "id": "User", "name": "User",
         "endpoint": "/Users", "schema": USER_SCHEMA},
        {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"], "id": "Group", "name": "Group",
         "endpoint": "/Groups", "schema": GROUP_SCHEMA}]})


@router.get("/Schemas")
def schemas():
    return _json({"schemas": [LIST_SCHEMA], "totalResults": 2, "Resources": [
        {"id": USER_SCHEMA, "name": "User"}, {"id": GROUP_SCHEMA, "name": "Group"}]})

