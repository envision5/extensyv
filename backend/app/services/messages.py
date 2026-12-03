"""Message admission. Every action is checked against the actor's rights and the owner's constraints
BEFORE it enters the room. Rejections are ledgered and visible as system messages."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from sqlmodel import Session

from ..agents.schemas import ProposalOutput
from .. import crypto
from ..db import session_scope
from ..events import hub
from ..models import Decision, DeliberationMessage, Mandate, Extensyv
from ..orchestrator import authority, constraints
from ..orchestrator.authority import AuthorityError
from . import ledger

if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime

log = logging.getLogger("extensyv.messages")

KIND_LABEL = {"position": "POSITION", "proposal": "PROPOSAL", "evidence": "EVIDENCE", "objection": "OBJECTION",
              "revision": "REVISION", "directive": "HUMAN", "convergence": "CONVERGENCE", "system": "SYSTEM"}
HUMAN_KINDS = {"directive", "objection", "proposal", "evidence", "revision"}


async def _persist(rt: "Runtime", msg: DeliberationMessage) -> DeliberationMessage:
    with session_scope() as s:
        s.add(msg)
        s.commit()
    if msg.visible:
        await _mirror(rt, msg)
    hub.publish({"type": "message", "decision_id": msg.decision_id, "message_id": msg.id}, msg.extensyv_id)
    return msg


async def _mirror(rt: "Runtime", msg: DeliberationMessage) -> None:
    """Copy to the bus (SwarmChat). Failure is non-fatal: SQLite is the system of record for the room."""
    with session_scope() as s:
        extensyv = s.get(Extensyv, msg.extensyv_id)
        decision = s.get(Decision, msg.decision_id)
        channel_id, thread = (extensyv.channel_id if extensyv else None), (decision.thread_ref if decision else None)
    label = KIND_LABEL.get(msg.kind, msg.kind.upper())
    if msg.actor_kind == "human":
        label = f"HUMAN {label}" if msg.kind != "directive" else "HUMAN"
    ref = await rt.bus.post(channel_id=channel_id, thread_ref=thread, actor_id=msg.actor_id,
                            text=f"[{label}] {msg.content}")
    if ref:
        with session_scope() as s:
            row = s.get(DeliberationMessage, msg.id)
            row.bus_message_id = ref
            s.add(row)
            s.commit()


async def post_system(rt: "Runtime", decision_id: str, text: str, meta: dict[str, Any] | None = None,
                      kind: str = "system", round: int = 0) -> DeliberationMessage:
    with session_scope() as s:
        d = s.get(Decision, decision_id)
        extensyv_id, iteration = d.extensyv_id, d.iteration
    msg = DeliberationMessage(extensyv_id=extensyv_id, decision_id=decision_id, actor_id="system", actor_kind="system",
                              iteration=iteration, round=round, kind=kind, content=text, meta=meta or {})
    return await _persist(rt, msg)


async def store_sealed(rt: "Runtime", decision_id: str, user_id: str, out: ProposalOutput, round: int = 0) -> None:
    """Round-0 positions are stored but hidden until round 1 reveals them (nobody anchors on anyone)."""
    with session_scope() as s:
        d = s.get(Decision, decision_id)
        msg = DeliberationMessage(extensyv_id=d.extensyv_id, decision_id=decision_id, actor_id=f"agent:{user_id}",
                                  actor_kind="agent", iteration=d.iteration, round=round, kind="position",
                                  content=out.position, meta=out.model_dump(), visible=False)
        s.add(msg)
        s.commit()


async def admit_agent(rt: "Runtime", *, decision_id: str, user_id: str, kind: str, round: int, content: str,
                      meta: dict[str, Any]) -> DeliberationMessage | None:
    """The only way an agent speaks. Returns the stored message, or None if it was refused."""
    action = authority.KIND_TO_ACTION["synthesis" if meta.get("synthesis") else kind]
    actor = f"agent:{user_id}"
    with session_scope() as s:
        decision = s.get(Decision, decision_id)
        extensyv = s.get(Extensyv, decision.extensyv_id)
        mandate = s.exec(_mandate_q(decision.extensyv_id, user_id)).first()
        iteration, extensyv_id = decision.iteration, extensyv.id
        cons = constraints.parse(extensyv.constraints)

    # 1. authority
    try:
        authority.check_agent(decision, mandate, action)
    except AuthorityError as e:
        ledger.record(extensyv_id, "authority_denied", actor, {"action": e.action, "reason": e.reason, "kind": kind},
                      decision_id)
        await post_system(rt, decision_id, f"Refused: {e.reason} ({actor} tried to {e.action}).",
                          {"refused": True, "actor": actor})
        return None

    # 2. constraints, pre-admission. Only an amendment can introduce new terms.
    amended = meta.get("amended_option")
    if amended and not meta.get("synthesis"):  # only the decider's agent, in the synthesis step, may amend
        ledger.record(extensyv_id, "authority_denied", actor,
                      {"action": "amend_option", "reason": "only the decider's agent may amend options in synthesis"},
                      decision_id)
        meta = {**meta, "amended_option": None}
        amended = None
    if amended:
        violations = constraints.check_option(cons, amended)
        if violations:
            reasons = "; ".join(v.reason for v in violations)
            ledger.record(extensyv_id, "constraint_rejected", actor,
                          {"kind": kind, "violations": [v.model_dump() for v in violations], "attempted": amended},
                          decision_id)
            await post_system(rt, decision_id,
                              f"Rejected before admission: {actor}'s {kind} breaks an owner constraint ({reasons}).",
                              {"refused": True, "actor": actor, "violations": [v.model_dump() for v in violations]})
            return None
        new_id = _admit_amendment(decision_id, user_id, amended)
        meta = {**meta, "amended_option_id": new_id}
        # the drafter endorses its own amendment: it goes to the top of the drafter's ranking
        ranking = [new_id] + [r for r in meta.get("ranking", []) if r != new_id]
        meta["ranking"] = ranking

    msg = DeliberationMessage(extensyv_id=extensyv_id, decision_id=decision_id, actor_id=actor, actor_kind="agent",
                              iteration=iteration, round=round, kind=kind, content=content, meta=meta)
    return await _persist(rt, msg)


def _mandate_q(extensyv_id: str, user_id: str):
    from sqlmodel import select

    return select(Mandate).where(Mandate.extensyv_id == extensyv_id, Mandate.user_id == user_id)


def _admit_amendment(decision_id: str, drafter: str, amended: dict) -> str:
    with session_scope() as s:
        d = s.get(Decision, decision_id)
        options = list(d.options)
        n = len(options) + 1
        existing = {o["id"] for o in options}
        while f"opt-{n}" in existing:
            n += 1
        new_id = f"opt-{n}"
        option = {"id": new_id, "label": amended["label"], "detail": amended.get("detail", ""), "amended": True}
        for key in ("amount", "term_months", "exit_clause", "reversible", "parent_id"):
            if amended.get(key) is not None:
                option[key] = amended[key]
        d.options = options + [option]
        s.add(d)
        s.commit()
        extensyv_id = d.extensyv_id
    ledger.record(extensyv_id, "option_amended", f"agent:{drafter}", {"option": option}, decision_id)
    return new_id


async def post_human(rt: "Runtime", *, user_id: str, decision_id: str, content: str, kind: str = "directive",
                     meta: dict[str, Any] | None = None, iteration_offset: int = 0) -> DeliberationMessage:
    """A human speaks in the thread. Allowed for the owner and any non-informed participant."""
    if kind not in HUMAN_KINDS:
        raise ValueError(f"kind must be one of {sorted(HUMAN_KINDS)}")
    with session_scope() as s:
        decision = s.get(Decision, decision_id)
        extensyv = s.get(Extensyv, decision.extensyv_id)
        mandate = s.exec(_mandate_q(decision.extensyv_id, user_id)).first()
        authority.check_intervene(user_id, extensyv, mandate)
        msg = DeliberationMessage(extensyv_id=extensyv.id, decision_id=decision_id, actor_id=user_id, actor_kind="human",
                                  iteration=decision.iteration + iteration_offset, round=0, kind=kind,
                                  content=content.strip(), meta=meta or {})
        extensyv_id = extensyv.id
    stored = await _persist(rt, msg)
    ledger.record(extensyv_id, "human_intervention", user_id, {"kind": kind, "content": crypto.seal(user_id, content.strip())}, decision_id)
    return stored


def list_messages(s: Session, decision_id: str, include_sealed: bool = False) -> list[DeliberationMessage]:
    from sqlmodel import select

    q = select(DeliberationMessage).where(DeliberationMessage.decision_id == decision_id)
    if not include_sealed:
        q = q.where(DeliberationMessage.visible == True)  # noqa: E712
    return list(s.exec(q.order_by(DeliberationMessage.seq)).all())
