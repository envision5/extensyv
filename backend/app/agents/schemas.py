"""Typed input/output of every station. These are the contract a micro-model must honour."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, float(v)))


Prob = Annotated[float, AfterValidator(_clamp01)]  # out-of-range model output is clamped, not rejected


class Option(BaseModel):
    """A choice a Decision can resolve to. Extra keys are kept (vendor, notes, ...)."""

    model_config = ConfigDict(extra="allow")

    id: str
    label: str
    detail: str = ""
    amount: float | None = None  # per year, in dollars
    term_months: float | None = None
    reversible: bool | None = None
    exit_clause: bool | None = None
    amended: bool = False  # proposed by an agent during deliberation, not an external quote
    parent_id: str | None = None


class BlockedOption(BaseModel):
    option_id: str
    red_line: str


class AmendedOption(BaseModel):
    """A counter-proposal the decider's agent drafts in the synthesis step. Constraint-checked before admission."""

    label: str
    detail: str = ""
    amount: float | None = None
    term_months: float | None = None
    exit_clause: bool | None = None
    reversible: bool | None = None
    parent_id: str | None = None


# ----------------------------------------------------------------------------------------------- proposal
class ProposalInput(BaseModel):
    mode: Literal["position", "revision", "synthesis"]
    user_id: str  # the principal whose agent is speaking


class ProposalOutput(BaseModel):
    position: str = Field(min_length=1)
    ranking: list[str] = Field(min_length=1)  # option ids, best first
    confidence: Prob = 0.5
    red_lines: list[str] = Field(default_factory=list)
    blocked_options: list[BlockedOption] = Field(default_factory=list)  # options that cross one of those lines
    amended_option: AmendedOption | None = None
    # the room needs the humans to talk (interpersonal conflict, not a question of facts); see orchestrator/live.py
    needs_live_conversation: bool = False
    live_conversation_reason: str = ""


# ----------------------------------------------------------------------------------------------- evidence
class EvidenceInput(BaseModel):
    user_id: str


class Fact(BaseModel):
    option_id: str
    fact: str = Field(min_length=1)


class EvidenceOutput(BaseModel):
    support: list[Fact] = Field(default_factory=list)
    oppose: list[Fact] = Field(default_factory=list)


# ----------------------------------------------------------------------------------------------- objection
class ObjectionInput(BaseModel):
    user_id: str  # whose constraints and mandate the objection is computed against
    target_option_id: str
    purpose: Literal["round", "card"] = "round"


class ObjectionOutput(BaseModel):
    objection: str = Field(min_length=1)
    severity: Prob = 0.5
    option_id: str | None = None
    needs_live_conversation: bool = False
    live_conversation_reason: str = ""


# ----------------------------------------------------------------------------------------------- convergence
class PositionSummary(BaseModel):
    user_id: str
    ranking: list[str]
    confidence: float = 0.5
    blocked_option_ids: list[str] = Field(default_factory=list)
    red_lines: list[str] = Field(default_factory=list)


class ConvergenceInput(BaseModel):
    positions: list[PositionSummary]
    option_ids: list[str]


class Faction(BaseModel):
    option_id: str
    user_ids: list[str]


class ConvergenceOutput(BaseModel):
    converged: bool
    score: float
    reason: str
    leading_option_id: str | None = None
    top_choices: dict[str, str] = Field(default_factory=dict)  # user_id -> option_id
    blockers: list[str] = Field(default_factory=list)  # agents (user_ids) that flagged a red line on the leader
    factions: list[Faction] = Field(default_factory=list)


# ----------------------------------------------------------------------------------------------- card
class FactionSummary(BaseModel):
    option_id: str
    summary: str


class CardInput(BaseModel):
    kind: Literal["recommendation", "disagreement"] = "recommendation"
    leading_option_id: str
    objection: ObjectionOutput  # REQUIRED: produced by a separate ObjectionStation call, never by the synthesizer
    convergence: ConvergenceOutput


class CardOutput(BaseModel):
    summary: str = Field(min_length=1)
    recommendation: str = Field(min_length=1)
    confidence: Prob = 0.5
    strongest_objection: str = ""  # always overwritten with the objector's text by the runtime
    stakes: Literal["low", "medium", "high"] = "medium"
    reversible: bool = True
    factions: list[FactionSummary] = Field(default_factory=list)
