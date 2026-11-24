"""Rights enforcement (v0.1: linear, one decider per decision).

Agents are advocates, never principals. They may post evidence and objections, but only the decider's own
card response (or a direct decision by the decider) closes a decision.
"""
from __future__ import annotations

from ..models import Decision, Mandate, Meenoe

AGENT_RIGHTS: dict[str, set[str]] = {
    "decider": {"propose", "evidence", "object", "revise", "synthesize"},
    "consulted": {"propose", "evidence", "object", "revise"},
    "informed": set(),  # observes only
}

KIND_TO_ACTION = {
    "position": "propose",
    "proposal": "propose",
    "evidence": "evidence",
    "objection": "object",
    "revision": "revise",
    "synthesis": "synthesize",
}


class AuthorityError(Exception):
    def __init__(self, actor: str, action: str, reason: str):
        super().__init__(reason)
        self.actor, self.action, self.reason = actor, action, reason


def effective_level(decision: Decision, mandate: Mandate) -> str:
    """Authority is per decision: the named decider decides, everyone else is at most consulted."""
    if mandate.user_id == decision.decider_id:
        return "decider"
    if mandate.authority_level == "informed":
        return "informed"
    return "consulted"


def agent_can(decision: Decision, mandate: Mandate, action: str) -> bool:
    if mandate.agent_state != "active":
        return False
    return action in AGENT_RIGHTS[effective_level(decision, mandate)]


def check_agent(decision: Decision, mandate: Mandate, action: str) -> None:
    if mandate.agent_state != "active":
        raise AuthorityError(f"agent:{mandate.user_id}", action, "agent is frozen")
    level = effective_level(decision, mandate)
    if action not in AGENT_RIGHTS[level]:
        raise AuthorityError(f"agent:{mandate.user_id}", action,
                             f"a {level} agent may not {action} on this decision")


def check_close(user_id: str, decision: Decision) -> None:
    """Only the decider closes a decision."""
    if user_id != decision.decider_id:
        raise AuthorityError(user_id, "commit", f"only the decider ({decision.decider_id}) can decide this")


def check_intervene(user_id: str, meenoe: Meenoe, mandate: Mandate | None) -> None:
    if user_id == meenoe.owner_id:
        return
    if mandate is None or mandate.authority_level == "informed":
        raise AuthorityError(user_id, "intervene", "informed participants cannot intervene")


def check_freeze(user_id: str, meenoe: Meenoe, target_user_id: str) -> None:
    """You can freeze your own agent; the owner can freeze anyone's."""
    if user_id not in (target_user_id, meenoe.owner_id):
        raise AuthorityError(user_id, "freeze", "you can only freeze your own agent")


def check_takeover(user_id: str, decision: Decision) -> None:
    if user_id != decision.decider_id:
        raise AuthorityError(user_id, "takeover", "only the decider can take over a decision")


def check_signoff(user_id: str, name: str, roles: list[str], role: str) -> None:
    """Functional roles come from the person's membership in the Meenoe's organization (admin- or SCIM-managed)."""
    if role not in (roles or []):
        raise AuthorityError(user_id, "signoff", f"{name} does not hold the {role} role")
