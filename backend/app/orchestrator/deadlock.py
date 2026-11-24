"""Deadlock escalation: when agents do not converge, the decider gets a disagreement card, not a guess."""
from __future__ import annotations

from ..agents.schemas import ConvergenceOutput


def card_kind(conv: ConvergenceOutput) -> str:
    """'recommendation' when converged; otherwise 'disagreement' (factions described in plain language)."""
    return "recommendation" if conv.converged else "disagreement"