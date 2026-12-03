"""Saved drafts. A template holds what an Extensyv is made of (title, agenda, decisions, limits, people, format). It never holds a
mandate: whoever uses it sets and locks their own. The same checks run when a template is saved and when a series is made, so
what is stored is something `create_extensyv` accepts."""
from __future__ import annotations
from typing import Any, Literal
from pydantic import BaseModel, Field
from sqlmodel import Session, or_, select
from ..models import Membership, ExtensyvTemplate
from ..orchestrator import constraints
from ..schemas.api import DecisionCreate, InviteIn
from ..services import audit, formats
from ..services.errors import Conflict, Invalid, NotFound
from ..util import utcnow
MAX_PER_PERSON = 50
class TemplateBody(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    objective: str = Field(default="", max_length=2000)
    agenda: list[str] = Field(default_factory=list, max_length=20)
    format: str = "decision"
    format_config: dict[str, Any] = Field(default_factory=dict)
    duration_minutes: int = Field(default=30, ge=1, le=60 * 24 * 14)
    decisions: list[DecisionCreate] = Field(default_factory=list, max_length=10)
    invitees: list[InviteIn] = Field(default_factory=list, max_length=60)
    constraints: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    effort: Literal["fast", "standard", "thorough"] | None = None
def normalize(s: Session, org_id: str, owner_id: str, raw: dict[str, Any]) -> dict[str, Any]:
    """The stored form of a draft, or `Invalid`. Times, mandates and anything personal are dropped."""
    try:
        body = TemplateBody.model_validate({k: v for k, v in raw.items() if k in TemplateBody.model_fields})
    except ValueError as e:
        raise Invalid(f"The draft is not a valid Extensyv: {str(e)[:300]}") from e
    if body.format not in formats.FORMATS:
        raise Invalid(f"format must be one of {list(formats.FORMATS)}")
    config = formats.validate_config(body.format, body.format_config, objective=body.objective, has_decisions=bool(body.decisions))
    try:
        cons = [c.model_dump() for c in constraints.parse(body.constraints)]
    except ValueError as e:
        raise Invalid(f"Invalid constraint: {e}") from e
    ids = {m.user_id for m in s.exec(select(Membership).where(Membership.org_id == org_id, Membership.status == "active")).all()}
    seen, invitees = set(), []  # the owner may be listed: whoever uses the template is skipped at that point
    for inv in body.invitees:
        if inv.user_id not in ids:
            raise Invalid("Everyone invited must be a member of the organization")
        if inv.user_id not in seen:
            seen.add(inv.user_id)
            invitees.append(inv.model_dump())
    decisions = [d.model_dump(exclude={"deadline", "voting_deadline"}, exclude_none=True) for d in body.decisions]
    return {"title": body.title.strip(), "objective": body.objective.strip(), "agenda": [a.strip() for a in body.agenda if a.strip()],
            "format": body.format, "format_config": config, "duration_minutes": body.duration_minutes, "decisions": decisions,
            "invitees": invitees, "constraints": cons, "effort": body.effort}
def _visible(t: ExtensyvTemplate, org_id: str, user_id: str) -> bool:
    return t.org_id == org_id and t.removed_at is None and (t.owner_id == user_id or t.shared)
def out(t: ExtensyvTemplate, viewer_id: str, with_draft: bool = False) -> dict[str, Any]:
    d = t.draft or {}
    row = {"id": t.id, "name": t.name, "shared": t.shared, "owner_id": t.owner_id, "mine": t.owner_id == viewer_id,
           "title": d.get("title", ""), "format": d.get("format", "decision"), "decisions": len(d.get("decisions", [])),
           "invitees": len(d.get("invitees", [])), "created_at": t.created_at.isoformat() if t.created_at else None}
    if with_draft:
        row["draft"] = d
    return row
def listing(s: Session, org_id: str, user_id: str) -> list[dict[str, Any]]:
    rows = s.exec(select(ExtensyvTemplate).where(ExtensyvTemplate.org_id == org_id, ExtensyvTemplate.removed_at == None,  # noqa: E711
                                               or_(ExtensyvTemplate.owner_id == user_id, ExtensyvTemplate.shared == True))  # noqa: E712
                  .order_by(ExtensyvTemplate.name)).all()
    return [out(t, user_id) for t in rows]
def get(s: Session, org_id: str, user_id: str, template_id: str) -> ExtensyvTemplate:
    t = s.get(ExtensyvTemplate, template_id)
    if t is None or not _visible(t, org_id, user_id):
        raise NotFound("Template not found")
    return t
def create(s: Session, org_id: str, owner_id: str, name: str, draft: dict[str, Any], shared: bool = False) -> dict[str, Any]:
    name = name.strip()
    if not name or len(name) > 120:
        raise Invalid("A template needs a name of up to 120 characters")
    mine = s.exec(select(ExtensyvTemplate).where(ExtensyvTemplate.org_id == org_id, ExtensyvTemplate.owner_id == owner_id,
                                               ExtensyvTemplate.removed_at == None)).all()  # noqa: E711
    if len(mine) >= MAX_PER_PERSON:
        raise Conflict(f"You can keep up to {MAX_PER_PERSON} templates")
    t = ExtensyvTemplate(org_id=org_id, owner_id=owner_id, name=name, shared=shared, draft=normalize(s, org_id, owner_id, draft))
    s.add(t)
    s.commit()
    audit.record(org_id, "template_created", owner_id, target_id=t.id, payload={"shared": shared})
    return out(t, owner_id, with_draft=True)
def update(s: Session, org_id: str, actor_id: str, template_id: str, *, name: str | None = None, shared: bool | None = None,
           draft: dict[str, Any] | None = None) -> dict[str, Any]:
    t = get(s, org_id, actor_id, template_id)
    if t.owner_id != actor_id:
        raise NotFound("Template not found")  # someone else's shared template is for using, not changing
    if name is not None:
        if not name.strip() or len(name.strip()) > 120:
            raise Invalid("A template needs a name of up to 120 characters")
        t.name = name.strip()
    if shared is not None:
        t.shared = shared
    if draft is not None:
        t.draft = normalize(s, org_id, actor_id, draft)
    s.add(t)
    s.commit()
    audit.record(org_id, "template_updated", actor_id, target_id=t.id, payload={"shared": t.shared})
    return out(t, actor_id, with_draft=True)
def remove(s: Session, org_id: str, actor_id: str, template_id: str, is_admin: bool = False) -> None:
    t = get(s, org_id, actor_id, template_id)
    if t.owner_id != actor_id and not (is_admin and t.shared):
        raise NotFound("Template not found")
    t.removed_at = utcnow()
    s.add(t)
    s.commit()
    audit.record(org_id, "template_removed", actor_id, target_id=t.id)
def use(s: Session, org_id: str, user_id: str, template_id: str) -> dict[str, Any]:
    """The template as a draft for the Setup form: people who are no longer members, and the user themselves, are left out."""
    t = get(s, org_id, user_id, template_id)
    d = dict(t.draft or {})
    active = {m.user_id for m in s.exec(select(Membership).where(Membership.org_id == org_id, Membership.status == "active")).all()}
    kept = [i for i in d.get("invitees", []) if i["user_id"] in active and i["user_id"] != user_id]
    dropped = len(d.get("invitees", [])) - len(kept)
    notes = [f"{dropped} invited {'person is' if dropped == 1 else 'people are'} no longer in the organization and were left out."] if dropped else []
    decisions = []
    for spec in d.get("decisions", []):  # whoever uses the template decides, not whoever wrote it; people who left are removed
        spec = dict(spec)
        if spec.get("decider_id") in (None, t.owner_id) or spec["decider_id"] not in active:
            spec.pop("decider_id", None)
        for key in ("approver_ids", "veto_ids", "voters"):
            if key in spec:
                spec[key] = [u for u in spec[key] if u in active]
        decisions.append(spec)
    return {**d, "invitees": kept, "decisions": decisions, "start_time": None, "suggested_constraints": [], "unmatched": [], "live_recommended": False,
            "live_reason": "", "notes": notes, "source": {"template_id": t.id}}
