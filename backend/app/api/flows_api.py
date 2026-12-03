"""Flows: what follows an Extensyv. Read by the people in it, steered by its owner or decider, worked by whoever a step
waits on. See app/flows."""
from __future__ import annotations
from typing import Any, Literal
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlmodel import Session, select
from ..db import get_session
from ..flows import engine, kinds, stats, templates
from ..models import Flow, FlowStep, FlowTemplate, Extensyv
from ..services import audit
from ..services.errors import Invalid, NotFound
from ..util import utcnow
from .deps import Auth, auth_context, extensyv_in_org, require_admin, require_auditor, require_reader
router = APIRouter(tags=["flows"])
def _flow_for(s: Session, flow_id: str, auth: Auth) -> Flow:
    flow = engine.get_flow(s, flow_id)
    require_reader(s, flow.extensyv_id, auth)
    return flow
def _step_for(s: Session, step_id: str, auth: Auth) -> tuple[FlowStep, Flow]:
    st = s.get(FlowStep, step_id)
    if st is None:
        raise NotFound("Step not found")
    return st, _flow_for(s, st.flow_id, auth)
def _out(s: Session, flow_id: str, auth: Auth) -> dict[str, Any]:
    return engine.flow_out(s, engine.get_flow(s, flow_id), auth.user.id)
# ----------------------------------------------------------------------------------------------- reading
@router.get("/api/extensyvs/{extensyv_id}/flows")
def extensyv_flows(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_reader(s, extensyv_id, auth)
    return engine.for_extensyv(s, extensyv_id, auth.user.id)
@router.get("/api/flows/waiting")
def waiting(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """Steps waiting on me, and steps in my Extensyvs waiting on someone else."""
    return engine.waiting(s, auth.org.id, auth.user.id)
@router.get("/api/flows/insights")
def insights(auth: Auth = Depends(require_auditor), s: Session = Depends(get_session)):
    return stats.compute(s, auth.org.id)
@router.get("/api/flows/{flow_id}")
def get_flow(flow_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    _flow_for(s, flow_id, auth)
    return _out(s, flow_id, auth)
# ----------------------------------------------------------------------------------------------- steering
class ProposeIn(BaseModel):
    decision_id: str | None = None
@router.post("/api/extensyvs/{extensyv_id}/flows/propose", status_code=202)
def propose(extensyv_id: str, body: ProposeIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """Ask for a flow for a decided decision or an approved outcome that has none yet. The scheduler builds it."""
    m = extensyv_in_org(s, extensyv_id, auth)
    if auth.user.id != m.owner_id:
        raise Invalid("Only the owner can ask for a flow")
    fid = engine.request_for_decision(body.decision_id) if body.decision_id else engine.request_for_outcome(extensyv_id)
    if fid is None:
        raise Invalid("Nothing to follow up, or a flow already exists")
    return {"flow_id": fid, "status": "proposing"}
@router.post("/api/flows/{flow_id}/accept")
def accept(flow_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    _flow_for(s, flow_id, auth)
    engine.accept(flow_id, auth.user.id)
    s.expire_all()
    return _out(s, flow_id, auth)
@router.post("/api/flows/{flow_id}/reject")
def reject(flow_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    _flow_for(s, flow_id, auth)
    engine.reject(flow_id, auth.user.id)
    s.expire_all()
    return _out(s, flow_id, auth)
@router.post("/api/flows/{flow_id}/cancel")
def cancel(flow_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    _flow_for(s, flow_id, auth)
    engine.cancel(flow_id, auth.user.id)
    s.expire_all()
    return _out(s, flow_id, auth)
class StepPatch(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    owner_id: str | None = Field(default=None, max_length=80)
    due_days: float | None = Field(default=None, ge=0, le=365)
@router.patch("/api/flows/{flow_id}/steps/{step_id}")
def patch_step(flow_id: str, step_id: str, body: StepPatch, auth: Auth = Depends(auth_context),
               s: Session = Depends(get_session)):
    _flow_for(s, flow_id, auth)
    engine.edit_step(flow_id, step_id, auth.user.id, title=body.title, owner_id=body.owner_id, due_days=body.due_days)
    s.expire_all()
    return _out(s, flow_id, auth)
@router.delete("/api/flows/{flow_id}/steps/{step_id}")
def delete_step(flow_id: str, step_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    _flow_for(s, flow_id, auth)
    engine.edit_step(flow_id, step_id, auth.user.id, remove=True)
    s.expire_all()
    return _out(s, flow_id, auth)
# ----------------------------------------------------------------------------------------------- working steps
class AnswerIn(BaseModel):
    answer: Literal["done", "approve", "reject", "yes", "no"]
    note: str | None = Field(default=None, max_length=2000)
class ReleaseIn(BaseModel):
    action: Literal["approve", "did_it", "reject"]
    note: str | None = Field(default=None, max_length=2000)
@router.post("/api/flow-steps/{step_id}/answer")
def answer(step_id: str, body: AnswerIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    _step_for(s, step_id, auth)
    engine.answer_step(step_id, auth.user.id, body.answer, body.note)
    s.expire_all()
    st, flow = _step_for(s, step_id, auth)
    return engine.flow_out(s, flow, auth.user.id)
@router.post("/api/flow-steps/{step_id}/release")
def release(step_id: str, body: ReleaseIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    _step_for(s, step_id, auth)
    engine.release(step_id, auth.user.id, body.action, body.note)
    s.expire_all()
    st, flow = _step_for(s, step_id, auth)
    return engine.flow_out(s, flow, auth.user.id)
@router.post("/api/flow-steps/{step_id}/retry")
def retry(step_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    _step_for(s, step_id, auth)
    engine.retry_step(step_id, auth.user.id)
    s.expire_all()
    st, flow = _step_for(s, step_id, auth)
    return engine.flow_out(s, flow, auth.user.id)
@router.post("/api/flow-steps/{step_id}/skip")
def skip(step_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    _step_for(s, step_id, auth)
    engine.skip_step(step_id, auth.user.id)
    s.expire_all()
    st, flow = _step_for(s, step_id, auth)
    return engine.flow_out(s, flow, auth.user.id)
# ----------------------------------------------------------------------------------------------- templates
class TemplateIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    name: str = Field(min_length=1, max_length=120)
    trigger: dict[str, Any] = Field(default_factory=dict)
    steps: list[dict[str, Any]] = Field(min_length=1, max_length=engine.MAX_STEPS)
    accept_policy: Literal["owner", "auto_safe"] = "owner"
def _template_out(key: str, name: str, trigger: dict, steps: list[dict], policy: str, *, built_in: bool,
                  id_: str | None = None) -> dict[str, Any]:
    return {"id": id_, "key": key, "name": name, "trigger": trigger, "steps": steps, "accept_policy": policy,
            "built_in": built_in}
@router.get("/api/flow-templates")
def list_templates(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    own = s.exec(select(FlowTemplate).where(FlowTemplate.org_id == auth.org.id, FlowTemplate.active == True)  # noqa: E712
                 .order_by(FlowTemplate.created_at)).all()
    return {"kinds": [{"name": k.name, "human": k.human, "summary": k.summary} for k in kinds.KINDS.values()],
            "templates": [_template_out(t.key, t.name, t.trigger, t.steps, t.accept_policy, built_in=True)
                          for t in templates.BUILT_IN]
            + [_template_out(t.key, t.name, t.trigger, t.steps, t.accept_policy, built_in=False, id_=t.id)
               for t in own]}
def _check_template(body: TemplateIn) -> None:
    known = {x.get("key") for x in body.steps}
    try:
        for step in body.steps:
            kinds.validate_step(step, known)
        kinds.check_acyclic(body.steps)
    except (ValueError, KeyError) as e:
        raise Invalid(f"Invalid template: {e}") from e
    if not body.trigger:
        raise Invalid("A template needs a trigger, or it would apply to everything")
    bad = set(body.trigger) - {"format", "decision_type", "outcome_kind", "keywords", "has_amount"}
    if bad:
        raise Invalid(f"Unknown trigger field: {sorted(bad)[0]}")
@router.post("/api/flow-templates", status_code=201)
def create_template(body: TemplateIn, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    _check_template(body)
    for old in s.exec(select(FlowTemplate).where(FlowTemplate.org_id == auth.org.id, FlowTemplate.key == body.key,
                                                 FlowTemplate.active == True)).all():  # noqa: E712
        old.active = False  # a new version replaces the old one
        s.add(old)
    t = FlowTemplate(org_id=auth.org.id, key=body.key, name=body.name, trigger=body.trigger, steps=body.steps,
                     accept_policy=body.accept_policy, created_by=auth.user.id)
    s.add(t)
    s.commit()
    audit.record(auth.org.id, "flow_template_saved", auth.user.id, target_id=t.id, payload={"key": t.key})
    return _template_out(t.key, t.name, t.trigger, t.steps, t.accept_policy, built_in=False, id_=t.id)
@router.delete("/api/flow-templates/{template_id}")
def delete_template(template_id: str, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    t = s.get(FlowTemplate, template_id)
    if t is None or t.org_id != auth.org.id or not t.active:
        raise NotFound("Template not found")
    t.active = False
    s.add(t)
    s.commit()
    audit.record(auth.org.id, "flow_template_removed", auth.user.id, target_id=t.id, payload={"key": t.key})
    return {"ok": True}
class SaveTemplateIn(BaseModel):
    trigger: dict[str, Any]
    accept_policy: Literal["owner", "auto_safe"] = "owner"
@router.post("/api/flows/{flow_id}/save-template", status_code=201)
def save_as_template(flow_id: str, body: SaveTemplateIn, auth: Auth = Depends(require_admin),
                     s: Session = Depends(get_session)):
    """Keep a flow's steps as an organization template for the trigger the admin names."""
    flow = _flow_for(s, flow_id, auth)
    steps = s.exec(select(FlowStep).where(FlowStep.flow_id == flow_id)
                   .order_by(FlowStep.created_at, FlowStep.id)).all()
    specs = [{"key": x.key, "kind": x.kind, "title": x.title, "params": {k: v for k, v in x.params.items()
                                                                       if k != "due_days"},
              "depends_on": x.depends_on, "owner": x.owner_id or "owner", "due_days": x.params.get("due_days", 7),
              "locked": x.locked} for x in steps]
    m = s.get(Extensyv, flow.extensyv_id)
    tpl = TemplateIn(key=f"{flow.template_key or 'flow'}_{utcnow().strftime('%y%m%d%H%M')}"[:40],
                     name=f"{flow.title or 'Flow'} (from {m.title})"[:120], trigger=body.trigger, steps=specs,
                     accept_policy=body.accept_policy)
    _check_template(tpl)
    return create_template(tpl, auth, s)