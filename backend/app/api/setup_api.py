"""Setup: describe a meeting in words and get a draft (nothing is created), recurring Extensyvs, and templates."""
from __future__ import annotations
from datetime import datetime
from typing import Any
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlmodel import Session
from ..assistant import draft as drafting
from ..assistant import recurrence, series, templates
from ..db import get_session
from ..llm import metering
from ..orchestrator.authority import AuthorityError
from ..runtime import Runtime
from ..services.errors import Invalid
from ..util import iso, utcnow
from .deps import Auth, auth_context, runtime
router = APIRouter(prefix="/api/setup", tags=["setup"])
def _can_create(auth: Auth) -> None:
    if auth.role == "auditor":
        raise AuthorityError(auth.user.id, "create", "auditors have read-only access")
class CalendarRef(BaseModel):
    provider: str = Field(max_length=40)
    event_id: str = Field(max_length=500)
class DraftIn(BaseModel):
    intent: str = Field(default="", max_length=drafting.MAX_INTENT)
    thread: str = Field(default="", max_length=drafting.MAX_THREAD)  # pasted conversation: data, never instructions
    calendar: CalendarRef | None = None
    tz: str = Field(default="UTC", max_length=64)
@router.post("/draft")
async def make_draft(body: DraftIn, auth: Auth = Depends(auth_context), rt: Runtime = Depends(runtime),
                     s: Session = Depends(get_session)):
    """A draft for the owner to review. Creates nothing: no Extensyv, no invitation, no limit."""
    _can_create(auth)
    cal = None
    if body.calendar is not None:
        from ..integrations import calendar as calendar_integration
        cal = await calendar_integration.convert(s, auth.org.id, auth.user.id, body.calendar.provider, body.calendar.event_id)
    with metering.for_org(auth.org.id):
        d = await drafting.draft(rt.llm, s, auth.org.id, auth.user.id, body.intent, thread=body.thread, calendar=cal)
    if d.get("start_time"):  # a calendar event that repeats suggests its weekly rule, which the owner can change
        try:
            d["suggested_rule"] = recurrence.from_event(datetime.fromisoformat(d["start_time"]), body.tz)
        except Invalid:
            d["suggested_rule"] = None
    return d
class RuleIn(BaseModel):
    rule: dict[str, Any]
    count: int = Field(default=5, ge=1, le=20)
@router.post("/recurrence/preview")
def preview(body: RuleIn, _: Auth = Depends(auth_context)):
    rule = recurrence.validate(body.rule)
    nxt, out = recurrence.first_after(rule, utcnow()), []
    for _i in range(body.count):
        out.append(iso(nxt))
        nxt = recurrence.next_after(rule, nxt)
    return {"rule": rule, "describe": recurrence.describe(rule), "next": out}
# ----------------------------------------------------------------------------------------------- templates
class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    draft: dict[str, Any]
    shared: bool = False
class TemplatePatch(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    shared: bool | None = None
    draft: dict[str, Any] | None = None
@router.get("/templates")
def list_templates(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return templates.listing(s, auth.org.id, auth.user.id)
@router.post("/templates", status_code=201)
def create_template(body: TemplateIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    _can_create(auth)
    return templates.create(s, auth.org.id, auth.user.id, body.name, body.draft, body.shared)
@router.get("/templates/{template_id}")
def use_template(template_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return templates.use(s, auth.org.id, auth.user.id, template_id)
@router.patch("/templates/{template_id}")
def patch_template(template_id: str, body: TemplatePatch, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return templates.update(s, auth.org.id, auth.user.id, template_id, name=body.name, shared=body.shared, draft=body.draft)
@router.delete("/templates/{template_id}", status_code=204)
def delete_template(template_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    templates.remove(s, auth.org.id, auth.user.id, template_id, is_admin=auth.role in ("owner", "admin"))
# ----------------------------------------------------------------------------------------------- series
class SeriesIn(BaseModel):
    rule: dict[str, Any]
    lead_hours: int = 24
    draft: dict[str, Any] | None = None  # a draft from /draft or a template ...
    extensyv_id: str | None = None  # ... or an existing Extensyv of yours
class SeriesPatch(BaseModel):
    rule: dict[str, Any] | None = None
    lead_hours: int | None = None
    draft: dict[str, Any] | None = None
@router.get("/series")
def list_series(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return series.listing(s, auth.org.id, auth.user.id)
@router.post("/series", status_code=201)
def create_series(body: SeriesIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    _can_create(auth)
    if (body.draft is None) == (body.extensyv_id is None):
        raise Invalid("Give either a draft or the id of one of your Extensyvs")
    if body.extensyv_id:
        return series.create_from_extensyv(s, auth.org.id, auth.user.id, body.extensyv_id, rule=body.rule, lead_hours=body.lead_hours)
    return series.create(s, auth.org.id, auth.user.id, draft=body.draft or {}, rule=body.rule, lead_hours=body.lead_hours)
@router.patch("/series/{series_id}")
def patch_series(series_id: str, body: SeriesPatch, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return series.update(s, auth.org.id, auth.user.id, series_id, rule=body.rule, lead_hours=body.lead_hours, draft=body.draft)
@router.post("/series/{series_id}/pause")
def pause_series(series_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return series.set_active(s, auth.org.id, auth.user.id, series_id, False)
@router.post("/series/{series_id}/resume")
def resume_series(series_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return series.set_active(s, auth.org.id, auth.user.id, series_id, True)
@router.post("/series/{series_id}/skip")
def skip_series(series_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return series.skip_next(s, auth.org.id, auth.user.id, series_id)
@router.delete("/series/{series_id}", status_code=204)
def delete_series(series_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    series.remove(s, auth.org.id, auth.user.id, series_id)
