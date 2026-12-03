"""Builds the read-only DeliberationContext a station sees, from the database."""
from __future__ import annotations

from sqlmodel import Session, select

from ..agents.base import DeliberationContext, MandateView, MessageView
from ..agents.schemas import Option
from ..config import Settings
from ..llm.client import LLMClient
from ..models import Decision, DeliberationMessage, Mandate, Extensyv, Signoff, User
from ..util import iso
from . import authority
from .constraints import parse


def load_context(s: Session, decision_id: str, llm: LLMClient | None = None,
                 settings: Settings | None = None) -> DeliberationContext:
    decision = s.get(Decision, decision_id)
    extensyv = s.get(Extensyv, decision.extensyv_id)
    mandates = s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv.id).order_by(Mandate.created_at)).all()
    users = {u.id: u for u in s.exec(select(User).where(User.id.in_([m.user_id for m in mandates]))).all()}
    names = {uid: u.name for uid, u in users.items()}
    views = {
        m.user_id: MandateView(
            user_id=m.user_id, name=names.get(m.user_id, m.user_id),
            authority=authority.effective_level(decision, m),
            preferences=m.preferences or {}, rules=list(m.rules or []),
            escalation_thresholds=m.escalation_thresholds or {}, agent_state=m.agent_state, agent_model=m.agent_model_id,
        )
        for m in mandates
    }
    msgs = s.exec(
        select(DeliberationMessage).where(DeliberationMessage.decision_id == decision_id,
                                          DeliberationMessage.visible == True)  # noqa: E712
        .order_by(DeliberationMessage.seq)
    ).all()
    signoffs = s.exec(select(Signoff).where(Signoff.decision_id == decision_id)).all()
    return DeliberationContext(
        extensyv_id=extensyv.id, title=extensyv.title, objective=extensyv.objective, agenda=list(extensyv.agenda or []),
        constraints=parse(extensyv.constraints), owner_id=extensyv.owner_id,
        decision_id=decision.id, decision_title=decision.title, decision_description=decision.description,
        decision_type=decision.decision_type, decider_id=decision.decider_id, deadline=iso(decision.deadline) or "",
        iteration=decision.iteration,
        options=[Option.model_validate(o) for o in decision.options],
        mandates=views, names=names,
        messages=[MessageView(id=m.id, seq=m.seq, actor_id=m.actor_id, actor_kind=m.actor_kind,
                              iteration=m.iteration, round=m.round, kind=m.kind, content=m.content,
                              meta=m.meta or {}, visible=m.visible) for m in msgs],
        signoff_roles={x.role for x in signoffs},
        llm=llm, settings=settings, format=extensyv.format, effort=extensyv.effort,
    )


def advocates(ctx: DeliberationContext) -> list[str]:
    """User ids whose agents may take part: not informed-only, not frozen. Creation order; decider's agent last."""
    ids = [uid for uid, m in ctx.mandates.items() if m.authority != "informed" and m.agent_state == "active"]
    return sorted(ids, key=lambda u: u == ctx.decider_id)  # stable: decider's agent speaks last
