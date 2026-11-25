"""The deliberation protocol as a small state machine (v0.1).

    R0 position   sealed; every agent states a ranked position (nobody sees anyone else's)
    R1 proposal   positions are revealed together
    R2 evidence   facts for and against; then a convergence check: converged -> jump to R4
    R3 objection  red-team objections against the leading option
    R4 revision   decider's agent synthesizes (may amend an option), the others revise; final convergence check
    -> card       recommendation card if converged, disagreement card otherwise
The incident format runs R0 + R1, a convergence check, then the card. Before any card, the orchestrator may
recommend a live conversation (orchestrator/live.py). Non-decision formats have their own rounds (services/formats).
"""
from __future__ import annotations

from enum import IntEnum


class Round(IntEnum):
    POSITION = 0
    PROPOSAL = 1
    EVIDENCE = 2
    OBJECTION = 3
    REVISION = 4


class Halted(Exception):
    """The iteration was stopped from outside: a takeover, a decision made directly, or a failure."""


def next_round(current: Round, converged: bool = False) -> Round | None:
    """Round transitions. `converged` is only consulted after the evidence round."""
    if current is Round.EVIDENCE and converged:
        return Round.REVISION
    if current is Round.REVISION:
        return None
    return Round(current + 1)