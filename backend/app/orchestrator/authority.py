"""Rights enforcement. Rule "single" (default): one decider per decision. Other rules (majority, supermajority,
unanimous, approvers, consent) close only on the humans' vote tally (services/governance.py).

Agents are advocates, never principals. They may post evidence and objections, but only the decider's own
card response (or a direct decision by the decider) closes a decision.
"""
from __future__ import annotations

from ..models import Decision, Mandate, Extensyv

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


def is_collective(decision: Decision) -> bool:
    """Decisions governed by a voting rule close on the tally, not on one person's word."""
    return (getattr(decision, "rule", None) or "single") != "single"


def check_close(user_id: str, decision: Decision, via: str | None = None) -> None:
    """Single rule: only the decider closes a decision. Other rules: only the vote tally (via="vote") does."""
    if is_collective(decision):
        if via != "vote":
            raise AuthorityError(user_id, "commit",
                                 f"this decision closes by {decision.rule} vote, not by one person")
        return
    if via == "vote":
        raise AuthorityError(user_id, "commit", "this decision has a single decider and is not put to a vote")
    if user_id != decision.decider_id:
        raise AuthorityError(user_id, "commit", f"only the decider ({decision.decider_id}) can decide this")


def check_intervene(user_id: str, extensyv: Extensyv, mandate: Mandate | None) -> None:
    if user_id == extensyv.owner_id:
        return
    if mandate is None or mandate.authority_level == "informed":
        raise AuthorityError(user_id, "intervene", "informed participants cannot intervene")


def check_freeze(user_id: str, extensyv: Extensyv, target_user_id: str) -> None:
    """You can freeze your own agent; the owner can freeze anyone's."""
    if user_id not in (target_user_id, extensyv.owner_id):
        raise AuthorityError(user_id, "freeze", "you can only freeze your own agent")


def check_vote(user_id: str, decision: Decision, eligible: set[str]) -> None:
    """Only humans on the voter roll vote. Agents (actor ids "agent:...") may only recommend."""
    if user_id.startswith("agent:") or user_id == "system":
        raise AuthorityError(user_id, "vote", "only humans vote; agents may only recommend")
    if not is_collective(decision):
        raise AuthorityError(user_id, "vote", "this decision has a single decider and is not put to a vote")
    if user_id not in eligible:
        raise AuthorityError(user_id, "vote", "you are not on the voter roll for this decision")


def check_takeover(user_id: str, decision: Decision) -> None:
    if user_id != decision.decider_id:
        raise AuthorityError(user_id, "takeover", "only the decider can take over a decision")


def check_signoff(user_id: str, name: str, roles: list[str], role: str) -> None:
    """Functional roles come from the person's membership in the Extensyv's organization (admin- or SCIM-managed)."""
    if role not in (roles or []):
        raise AuthorityError(user_id, "signoff", f"{name} does not hold the {role} role")
