"""The "never without me" lists: a person's own, and the organization's (admins). See app/reserved."""
from __future__ import annotations
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlmodel import Session
from ..db import get_session
from ..reserved import registry, service
from ..services.errors import Invalid
from .deps import Auth, auth_context, ip_of, require_admin
router = APIRouter(prefix="/api/reserved", tags=["reserved"])
class EntryIn(BaseModel):
    """Exactly one of `class_id` (a class from the registry) and `rule` (a rule in words)."""
    class_id: str | None = Field(default=None, max_length=64)
    rule: str | None = Field(default=None, max_length=service.MAX_RULE_CHARS * 2)
class OrgEntryIn(BaseModel):
    """`relax` switches a shipped class off for everyone; `rule` adds an organization rule in words."""
    relax_class_id: str | None = Field(default=None, max_length=64)
    rule: str | None = Field(default=None, max_length=service.MAX_RULE_CHARS * 2)
@router.get("")
def my_list(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """Every class with its state for me, my own rules and the organization's rules."""
    return service.view(s, auth.org.id, auth.user.id)
@router.get("/classes")
def classes(_: Auth = Depends(auth_context)):
    return [{"id": c.id, "label": c.label, "description": c.description, "modes": list(c.modes), "floor": c.floor}
            for c in registry.REGISTRY.values()]
@router.post("/mine", status_code=201)
def add_mine(body: EntryIn, request: Request, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    ip = ip_of(request)
    if (body.class_id is None) == (body.rule is None):
        raise Invalid("Send either class_id or rule")
    if body.class_id is not None:
        e = service.add_personal_class(s, auth.org.id, auth.user.id, body.class_id, ip)
    else:
        e = service.add_personal_rule(s, auth.org.id, auth.user.id, body.rule or "", ip)
    return service.entry_out(e, with_rule=True)
@router.delete("/mine/{entry_id}")
def remove_mine(entry_id: str, request: Request, auth: Auth = Depends(auth_context),
                s: Session = Depends(get_session)):
    return service.entry_out(service.remove_personal(s, auth.org.id, auth.user.id, entry_id, ip_of(request)),
                             with_rule=False)
@router.post("/org", status_code=201)
def add_org(body: OrgEntryIn, request: Request, auth: Auth = Depends(require_admin),
            s: Session = Depends(get_session)):
    ip = ip_of(request)
    if (body.relax_class_id is None) == (body.rule is None):
        raise Invalid("Send either relax_class_id or rule")
    if body.relax_class_id is not None:
        e = service.relax_class(s, auth.org.id, auth.user.id, body.relax_class_id, ip)
    else:
        if not (body.rule or "").strip():
            raise Invalid("A rule needs text")
        e = service.add_org_rule(s, auth.org.id, auth.user.id, body.rule or "", ip)
    return service.entry_out(e, with_rule=True)
@router.delete("/org/{entry_id}")
def remove_org(entry_id: str, request: Request, auth: Auth = Depends(require_admin),
               s: Session = Depends(get_session)):
    """Remove an organization rule, or reinstate a relaxed class (pass the relax entry's id)."""
    return service.entry_out(service.remove_org_entry(s, auth.org.id, auth.user.id, entry_id, ip_of(request)),
                             with_rule=True)
