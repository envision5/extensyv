"""Deadlock escalation: when agents do not converge, the decider gets a disagreement card, not a guess."""
from __future__ import annotations

from ..agents.schemas import ConvergenceOutput


def card_kind(conv: ConvergenceOutput) -> str:
    """'recommendation' when converged; otherwise 'disagreement' (factions described in plain language)."""
    return "recommendation" if conv.converged else "disagreement"


def no_consensus_reason(conv: ConvergenceOutput) -> str:
    """Why there is no recommendation, so the card can say something true.

    Not converging is three different situations, and calling all of them "the agents split" is wrong in two of
    them. Everyone can agree on the same first choice and still fail to converge, either because somebody's red
    line vetoes that choice (one faction, no disagreement at all) or because the rankings behind it differ (one
    faction, and the agents are arguing about the order, not the choice). Only the case with more than one faction
    is a split between the options.
    """
    if len(conv.factions) > 1:
        return "split"
    return "red_line" if conv.blockers else "ranking"
