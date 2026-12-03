from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..db import get_session
from ..models import Mandate, Extensyv, User
from ..orchestrator import live
from ..orchestrator.authority import AuthorityError
from ..schemas.api import InviteIn, ExtensyvCreate
from ..services import decisions as decisions_svc
from ..services import guests, ledger, extensyvs as svc
from ..runtime import Runtime
from .deps import Auth, auth_context, require_participant, runtime

router = APIRouter(prefix="/api/extensyvs", tags=["extensyvs"])


def _visible(s: Session, extensyv_id: str, auth: Auth) -> Extensyv:
    return require_participant(s, extensyv_id, auth)[0]


@router.get("")
def list_extensyvs(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    ids = s.exec(select(Mandate.extensyv_id).where(Mandate.user_id == auth.user.id)).all()
    allowed = guests.allowed_extensyvs(s, auth)  # None: not a guest, no restriction beyond mandates
    if allowed is not None:
        ids = [i for i in ids if i in allowed]
    rows = s.exec(select(Extensyv).where(Extensyv.id.in_(ids), Extensyv.org_id == auth.org.id)
                  .order_by(Extensyv.created_at.desc())).all() if ids else []
    return [svc.extensyv_out(s, m, auth.user.id) for m in rows]


@router.post("", status_code=201)
def create(body: ExtensyvCreate, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    user = auth.user
    if auth.role == "auditor":
        raise AuthorityError(user.id, "create", "auditors have read-only access")
    m = svc.create_extensyv(
        s, auth.org.id, user.id, title=body.title, objective=body.objective, agenda=body.agenda,
        constraint_list=body.constraints, start_time=body.start_time, duration_minutes=body.duration_minutes,
        invitees=[i.model_dump() for i in body.invitees],
        decision_specs=[d.model_dump() for d in body.decisions], fmt=body.format, effort=body.effort,
        format_config=body.format_config, shadow=body.shadow, agent_model_id=body.agent_model_id)
    return svc.extensyv_out(s, m, user.id)


@router.get("/{extensyv_id}")
def get(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return svc.extensyv_out(s, _visible(s, extensyv_id, auth), auth.user.id)


@router.post("/{extensyv_id}/invite")
def invite(extensyv_id: str, body: InviteIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    m = _visible(s, extensyv_id, auth)
    svc.invite(s, m, auth.user.id, body.user_id, body.authority_level)
    return svc.extensyv_out(s, m, auth.user.id)


@router.post("/{extensyv_id}/lock")
async def lock_all(extensyv_id: str, auth: Auth = Depends(auth_context), rt: Runtime = Depends(runtime),
                   s: Session = Depends(get_session)):
    _visible(s, extensyv_id, auth)
    await svc.lock_all(rt, extensyv_id, auth.user.id)
    s.expire_all()
    return svc.extensyv_out(s, s.get(Extensyv, extensyv_id), auth.user.id)


class LiveRequestIn(BaseModel):
    decision_id: str | None = None
    reason: str = Field(max_length=live.MAX_REASON * 2)  # the service trims and enforces the real limit with a clear message


@router.post("/{extensyv_id}/live", status_code=201)
async def ask_for_live_conversation(extensyv_id: str, body: LiveRequestIn, auth: Auth = Depends(auth_context),
                                    rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    """A participant asks for a live conversation, with a reason. Recorded with the person as the actor."""
    _visible(s, extensyv_id, auth)
    return await live.request_by_person(rt, extensyv_id, body.decision_id, auth.user.id, body.reason)


@router.post("/{extensyv_id}/start")
async def start(extensyv_id: str, auth: Auth = Depends(auth_context), rt: Runtime = Depends(runtime),
                s: Session = Depends(get_session)):
    _visible(s, extensyv_id, auth)
    await svc.start(rt, extensyv_id, auth.user.id)
    s.expire_all()
    return svc.extensyv_out(s, s.get(Extensyv, extensyv_id), auth.user.id)


@router.post("/{extensyv_id}/agents/{target_id}/freeze")
async def freeze(extensyv_id: str, target_id: str, auth: Auth = Depends(auth_context),
                 rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    return await _set_agent_state(rt, s, extensyv_id, target_id, auth, "frozen")


@router.post("/{extensyv_id}/agents/{target_id}/unfreeze")
async def unfreeze(extensyv_id: str, target_id: str, auth: Auth = Depends(auth_context),
                   rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    return await _set_agent_state(rt, s, extensyv_id, target_id, auth, "active")


async def _set_agent_state(rt: Runtime, s: Session, extensyv_id: str, target_id: str, auth: Auth, state: str):
    user = auth.user
    from ..events import hub
    from ..orchestrator import authority
    from ..services import messages

    m = _visible(s, extensyv_id, auth)
    try:
        authority.check_freeze(user.id, m, target_id)
    except AuthorityError as e:
        ledger.record(extensyv_id, "authority_denied", user.id, {"action": e.action, "reason": e.reason})
        raise
    mandate = svc.get_mandate(s, extensyv_id, target_id)
    mandate.agent_state = state
    s.add(mandate)
    s.commit()
    ledger.record(extensyv_id, "agent_frozen" if state == "frozen" else "agent_unfrozen", user.id,
                  {"target": target_id})
    target = s.get(User, target_id)
    for d in s.exec(select(decisions_svc.Decision).where(decisions_svc.Decision.extensyv_id == extensyv_id)).all():
        if d.status not in decisions_svc.FINAL and d.phase == "running":
            await messages.post_system(
                rt, d.id, f"{target.name if target else target_id}'s agent was "
                          f"{'frozen' if state == 'frozen' else 'unfrozen'} by {user.name}.", {"agent_state": state})
    hub.publish({"type": "extensyv_updated"}, extensyv_id)
    return svc.extensyv_out(s, m, user.id)
