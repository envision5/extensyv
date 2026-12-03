"""Organization administration: members, roles, deactivation, erasure, SCIM tokens, settings, audit log, usage."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..db import get_session
from ..models import LlmUsage, ScimToken, User
from ..services import app_settings, audit, orgs
from ..services.errors import NotFound
from ..util import iso, random_token, sha256_hex, utcnow
from .deps import Auth, auth_context, ip_of, require_admin, require_auditor

router = APIRouter(prefix="/api/org", tags=["organization"])
Role = Literal["owner", "admin", "member", "auditor"]


@router.get("")
def get_org(auth: Auth = Depends(auth_context)):
    out = orgs.org_out(auth.org)
    out["defaults"] = app_settings.member_defaults(auth.org.settings)  # what forms start from
    if not auth.is_admin:
        out.pop("settings")
        out.pop("external_id")
    return out


class SettingsIn(BaseModel):
    retention_days: int | None = Field(default=None, ge=1, le=36500)
    llm_monthly_call_budget: int | None = Field(default=None, ge=1)
    jit_provisioning: bool | None = None
    jit_default_role: Literal["member", "auditor"] | None = None
    # numbers with limits (services/app_settings.py); null puts the platform's value back
    insights_min_evidence: int | None = Field(default=None, ge=1, le=100)
    insights_min_pings: int | None = Field(default=None, ge=1, le=100)
    trust_minutes_per_action: float | None = Field(default=None, ge=0.1, le=120)
    ping_escalation_minutes_max: int | None = Field(default=None, ge=5, le=1440)
    setup_default_duration_minutes: int | None = Field(default=None, ge=5, le=480)
    setup_default_lead_hours: int | None = Field(default=None, ge=1, le=336)


@router.patch("/settings")
def update_settings(body: SettingsIn, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    org = orgs.get_org(s, auth.org.id)
    return orgs.org_out(orgs.update_settings(s, org, auth.user.id, body.model_dump(exclude_unset=True)))


# ----------------------------------------------------------------------------------------------- members
@router.get("/members")
def members(auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    return orgs.list_members(s, auth.org.id)


class InviteMemberIn(BaseModel):
    email: str = Field(max_length=254)
    name: str = Field(default="", max_length=120)
    role: Role = "member"
    functional_roles: list[str] = Field(default_factory=list, max_length=20)


@router.post("/members", status_code=201)
def invite_member(body: InviteMemberIn, request: Request, auth: Auth = Depends(require_admin),
                  s: Session = Depends(get_session)):
    m = orgs.invite_member(s, auth.membership, email=body.email, name=body.name, role=body.role,
                           functional=body.functional_roles, ip=ip_of(request))
    return orgs.member_out(m, s.get(User, m.user_id))


class MemberPatch(BaseModel):
    role: Role | None = None
    functional_roles: list[str] | None = Field(default=None, max_length=20)


@router.patch("/members/{user_id}")
def update_member(user_id: str, body: MemberPatch, request: Request, auth: Auth = Depends(require_admin),
                  s: Session = Depends(get_session)):
    m = orgs.update_member(s, auth.membership, user_id, role=body.role, functional=body.functional_roles,
                           ip=ip_of(request))
    return orgs.member_out(m, s.get(User, user_id))


@router.post("/members/{user_id}/deactivate")
def deactivate(user_id: str, request: Request, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    m = orgs.set_member_status(s, auth.org.id, auth.user.id, user_id, "deactivated", actor=auth.membership,
                               ip=ip_of(request))
    return orgs.member_out(m, s.get(User, user_id))


@router.post("/members/{user_id}/reactivate")
def reactivate(user_id: str, request: Request, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    m = orgs.set_member_status(s, auth.org.id, auth.user.id, user_id, "active", actor=auth.membership,
                               ip=ip_of(request))
    return orgs.member_out(m, s.get(User, user_id))


@router.post("/members/{user_id}/erase")
def erase(user_id: str, request: Request, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    u = orgs.erase_user(s, auth.membership, user_id, ip=ip_of(request))
    return orgs.user_out(u)


# ----------------------------------------------------------------------------------------------- SCIM tokens
def _token_out(t: ScimToken) -> dict[str, Any]:
    return {"id": t.id, "name": t.name, "created_by": t.created_by, "created_at": iso(t.created_at),
            "last_used_at": iso(t.last_used_at), "revoked_at": iso(t.revoked_at)}


@router.get("/scim-tokens")
def scim_tokens(auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    return [_token_out(t) for t in s.exec(select(ScimToken).where(ScimToken.org_id == auth.org.id)
                                          .order_by(ScimToken.created_at.desc())).all()]


class ScimTokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


@router.post("/scim-tokens", status_code=201)
def create_scim_token(body: ScimTokenIn, request: Request, auth: Auth = Depends(require_admin),
                      s: Session = Depends(get_session)):
    token = "mscim_" + random_token(32)
    row = ScimToken(org_id=auth.org.id, name=body.name.strip(), token_hash=sha256_hex(token),
                    created_by=auth.user.id)
    s.add(row)
    s.commit()
    audit.record(auth.org.id, "scim_token_created", auth.user.id, target_id=row.id, payload={"name": row.name},
                 ip=ip_of(request))
    return {**_token_out(row), "token": token, "scim_base_url": "/scim/v2"}


@router.delete("/scim-tokens/{token_id}")
def revoke_scim_token(token_id: str, request: Request, auth: Auth = Depends(require_admin),
                      s: Session = Depends(get_session)):
    row = s.get(ScimToken, token_id)
    if not row or row.org_id != auth.org.id:
        raise NotFound("Token not found")
    if row.revoked_at is None:
        row.revoked_at = utcnow()
        s.add(row)
        s.commit()
        audit.record(auth.org.id, "scim_token_revoked", auth.user.id, target_id=row.id, ip=ip_of(request))
    return _token_out(row)


# ----------------------------------------------------------------------------------------------- audit + usage
def _org_names(s: Session, org_id: str) -> dict[str, str]:
    return {m["user_id"]: m["name"] for m in orgs.list_members(s, org_id)}


@router.get("/audit")
def audit_log(event_type: str | None = Query(None, max_length=60), limit: int = Query(200, ge=1, le=2000),
              auth: Auth = Depends(require_auditor), s: Session = Depends(get_session)):
    names = _org_names(s, auth.org.id)
    return [audit.event_out(e, names) for e in audit.list_events(s, auth.org.id, event_type, limit)]


@router.get("/audit/verify")
def audit_verify(auth: Auth = Depends(require_auditor), s: Session = Depends(get_session)):
    return audit.verify(s, auth.org.id)


@router.get("/usage")
def usage(auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    rows = s.exec(select(LlmUsage).where(LlmUsage.org_id == auth.org.id).order_by(LlmUsage.month.desc())
                  .limit(24)).all()
    return {"budget": auth.org.settings.get("llm_monthly_call_budget"),
            "months": [{"month": r.month, "calls": r.calls, "prompt_tokens": r.prompt_tokens,
                        "completion_tokens": r.completion_tokens, "by_station": r.by_station} for r in rows]}

@router.get("/app-settings")
def app_settings_list(auth: Auth = Depends(require_admin)):
    """The numbers this organization can tune: the value in force, the platform's value and the limits."""
    return app_settings.listing(auth.org.settings)
# ----------------------------------------------------------------------------------------------- own LLM provider
class LlmConfigIn(BaseModel):
    provider: Literal["openai", "ollama"] = "openai"
    base_url: str = Field(max_length=500)
    model: str = Field(min_length=1, max_length=200)
    api_key: str | None = Field(default=None, max_length=500)  # omit to keep the stored key, "" to remove it


@router.get("/llm")
def get_llm(auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    from ..models import OrgLlmConfig
    from ..services import llm_config
    return llm_config.out(s.get(OrgLlmConfig, auth.org.id))


@router.put("/llm")
def put_llm(body: LlmConfigIn, request: Request, auth: Auth = Depends(require_admin),
            s: Session = Depends(get_session)):
    from ..services import llm_config
    row = llm_config.save(s, auth.org.id, auth.user.id, provider=body.provider, base_url=body.base_url,
                          model=body.model, api_key=body.api_key, ip=ip_of(request))
    return llm_config.out(row)


@router.delete("/llm")
def delete_llm(request: Request, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    from ..services import llm_config
    llm_config.delete(s, auth.org.id, auth.user.id, ip=ip_of(request))
    return llm_config.out(None)


# ----------------------------------------------------------------------------------------------- webhooks
class WebhookIn(BaseModel):
    kind: Literal["slack", "teams", "generic"]
    name: str = Field(default="", max_length=80)
    url: str = Field(max_length=2000)
    events: list[str] = Field(default_factory=lambda: ["card_created", "decision_made"], max_length=10)


@router.get("/webhooks")
def list_webhooks(auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    from ..models import Webhook
    from ..services import webhooks
    rows = s.exec(select(Webhook).where(Webhook.org_id == auth.org.id).order_by(Webhook.created_at)).all()
    return {"events": list(webhooks.EVENTS), "webhooks": [webhooks.webhook_out(w) for w in rows]}


@router.post("/webhooks", status_code=201)
def create_webhook(body: WebhookIn, request: Request, auth: Auth = Depends(require_admin),
                   s: Session = Depends(get_session)):
    from ..services import webhooks
    w, secret = webhooks.create(s, auth.org.id, auth.user.id, kind=body.kind, name=body.name, url=body.url,
                                events=body.events, ip=ip_of(request))
    out = webhooks.webhook_out(w)
    if secret:
        out["signing_secret"] = secret  # shown once; verify X-Extensyv-Signature with it
    return out


@router.delete("/webhooks/{webhook_id}")
def delete_webhook(webhook_id: str, request: Request, auth: Auth = Depends(require_admin),
                   s: Session = Depends(get_session)):
    from ..services import webhooks
    webhooks.remove(s, auth.org.id, auth.user.id, webhook_id, ip=ip_of(request))
    return {"ok": True}


@router.post("/webhooks/{webhook_id}/test")
def test_webhook(webhook_id: str, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    from ..services import webhooks
    w = webhooks.get(s, auth.org.id, webhook_id)
    queued = webhooks.emit(auth.org.id, "test", "Extensyv test notification",
                           f"{auth.user.name} sent a test from {auth.org.name}.", "/", only=w.id)
    return {"queued": queued}


@router.get("/webhooks/{webhook_id}/deliveries")
def webhook_deliveries(webhook_id: str, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    from ..models import WebhookDelivery
    from ..services import webhooks
    webhooks.get(s, auth.org.id, webhook_id)
    rows = s.exec(select(WebhookDelivery).where(WebhookDelivery.webhook_id == webhook_id)
                  .order_by(WebhookDelivery.created_at.desc()).limit(50)).all()
    return [{"id": d.id, "event": d.event, "status": d.status, "attempts": d.attempts, "last_error": d.last_error,
             "created_at": iso(d.created_at), "sent_at": iso(d.sent_at)} for d in rows]
