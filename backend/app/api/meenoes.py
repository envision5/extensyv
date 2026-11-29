from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..db import get_session
from ..models import Mandate, Meenoe, User
from ..orchestrator import live
from ..orchestrator.authority import AuthorityError
from ..schemas.api import InviteIn, MeenoeCreate
from ..services import decisions as decisions_svc
from ..services import guests, ledger, meenoes as svc
from ..runtime import Runtime
from .deps import Auth, auth_context, require_participant, runtime

router = APIRouter(prefix="/api/meenoes", tags=["meenoes"])


def _visible(s: Session, meenoe_id: str, auth: Auth) -> Meenoe:
    return require_participant(s, meenoe_id, auth)[0]


@router.get("")
def list_meenoes(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    ids = s.exec(select(Mandate.meenoe_id).where(Mandate.user_id == auth.user.id)).all()
    allowed = guests.allowed_meenoes(s, auth)  # None: not a guest, no restriction beyond mandates
    if allowed is not None:
        ids = [i for i in ids if i in allowed]
    rows = s.exec(select(Meenoe).where(Meenoe.id.in_(ids), Meenoe.org_id == auth.org.id)
                  .order_by(Meenoe.created_at.desc())).all() if ids else []
    return [svc.meenoe_out(s, m, auth.user.id) for m in rows]


@router.post("", status_code=201)
def create(body: MeenoeCreate, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    user = auth.user
    if auth.role == "auditor":
        raise AuthorityError(user.id, "create", "auditors have read-only access")
    m = svc.create_meenoe(
        s, auth.org.id, user.id, title=body.title, objective=body.objective, agenda=body.agenda,
        constraint_list=body.constraints, start_time=body.start_time, duration_minutes=body.duration_minutes,
        invitees=[i.model_dump() for i in body.invitees],
        decision_specs=[d.model_dump() for d in body.decisions], fmt=body.format, effort=body.effort,
        format_config=body.format_config, shadow=body.shadow, agent_model_id=body.agent_model_id)
    return svc.meenoe_out(s, m, user.id)


@router.get("/{meenoe_id}")
def get(meenoe_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return svc.meenoe_out(s, _visible(s, meenoe_id, auth), auth.user.id)


@router.post("/{meenoe_id}/invite")
def invite(meenoe_id: str, body: InviteIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    m = _visible(s, meenoe_id, auth)
    svc.invite(s, m, auth.user.id, body.user_id, body.authority_level)
    return svc.meenoe_out(s, m, auth.user.id)


@router.post("/{meenoe_id}/lock")
async def lock_all(meenoe_id: str, auth: Auth = Depends(auth_context), rt: Runtime = Depends(runtime),
                   s: Session = Depends(get_session)):
    _visible(s, meenoe_id, auth)
    await svc.lock_all(rt, meenoe_id, auth.user.id)
    s.expire_all()
    return svc.meenoe_out(s, s.get(Meenoe, meenoe_id), auth.user.id)


class LiveRequestIn(BaseModel):
    decision_id: str | None = None
    reason: str = Field(max_length=live.MAX_REASON * 2)  # the service trims and enforces the real limit with a clear message


@router.post("/{meenoe_id}/live", status_code=201)
async def ask_for_live_conversation(meenoe_id: str, body: LiveRequestIn, auth: Auth = Depends(auth_context),
                                    rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    """A participant asks for a live conversation, with a reason. Recorded with the person as the actor."""
    _visible(s, meenoe_id, auth)
    return await live.request_by_person(rt, meenoe_id, body.decision_id, auth.user.id, body.reason)


@router.post("/{meenoe_id}/start")
async def start(meenoe_id: str, auth: Auth = Depends(auth_context), rt: Runtime = Depends(runtime),
                s: Session = Depends(get_session)):
    _visible(s, meenoe_id, auth)
    await svc.start(rt, meenoe_id, auth.user.id)
    s.expire_all()
    return svc.meenoe_out(s, s.get(Meenoe, meenoe_id), auth.user.id)


@router.post("/{meenoe_id}/agents/{target_id}/freeze")
async def freeze(meenoe_id: str, target_id: str, auth: Auth = Depends(auth_context),
                 rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    return await _set_agent_state(rt, s, meenoe_id, target_id, auth, "frozen")


@router.post("/{meenoe_id}/agents/{target_id}/unfreeze")
async def unfreeze(meenoe_id: str, target_id: str, auth: Auth = Depends(auth_context),
                   rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    return await _set_agent_state(rt, s, meenoe_id, target_id, auth, "active")


async def _set_agent_state(rt: Runtime, s: Session, meenoe_id: str, target_id: str, auth: Auth, state: str):
    user = auth.user
    from ..events import hub
    from ..orchestrator import authority
    from ..services import messages

    m = _visible(s, meenoe_id, auth)
    try:
        authority.check_freeze(user.id, m, target_id)
    except AuthorityError as e:
        ledger.record(meenoe_id, "authority_denied", user.id, {"action": e.action, "reason": e.reason})
        raise
    mandate = svc.get_mandate(s, meenoe_id, target_id)
    mandate.agent_state = state
    s.add(mandate)
    s.commit()
    ledger.record(meenoe_id, "agent_frozen" if state == "frozen" else "agent_unfrozen", user.id,
                  {"target": target_id})
    target = s.get(User, target_id)
    for d in s.exec(select(decisions_svc.Decision).where(decisions_svc.Decision.meenoe_id == meenoe_id)).all():
        if d.status not in decisions_svc.FINAL and d.phase == "running":
            await messages.post_system(
                rt, d.id, f"{target.name if target else target_id}'s agent was "
                          f"{'frozen' if state == 'frozen' else 'unfrozen'} by {user.name}.", {"agent_state": state})
    hub.publish({"type": "meenoe_updated"}, meenoe_id)
    return svc.meenoe_out(s, m, user.id)
