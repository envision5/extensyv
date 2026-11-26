"""Typed input/output of the meeting-format stations (services/formats). Same contract for the offline heuristics,
the single-call LLM stations and the full-agent harness (AgenticStation)."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field


def _score(v: int | float) -> int:
    return max(1, min(5, int(round(float(v)))))


Score = Annotated[int, AfterValidator(_score)]  # out-of-range model output is clamped to 1..5, not rejected


class FormatTask(BaseModel):
    """Input of every advocate format station: whose agent speaks, in which round."""
    user_id: str
    round: int = 0


# ----------------------------------------------------------------------------------------------- brainstorm
class Idea(BaseModel):
    label: str = Field(min_length=1, max_length=160)
    detail: str = ""
    rationale: str = ""
    topic: str | None = None  # optional tag (cost, optionality, risk, speed, ...) used for clustering


class IdeasOutput(BaseModel):
    ideas: list[Idea] = Field(min_length=1, max_length=8)  # normalised to 2-4


class Critique(BaseModel):
    idea_id: str
    kind: Literal["build", "risk", "support"]
    text: str = ""


class CritiqueOutput(BaseModel):
    items: list[Critique] = Field(default_factory=list)
    needs_live_conversation: bool = False
    live_conversation_reason: str = ""


class ClusterInput(BaseModel):
    ideas: list[dict]  # {"id", "label", "detail", "rationale", "user_id", "topic"?}
    critiques: list[dict]  # {"idea_id", "kind", "text", "user_id"}
    min_options: int = 3
    max_options: int = 6


class ShortlistOption(BaseModel):
    id: str = ""
    label: str = Field(min_length=1, max_length=200)
    detail: str = ""
    idea_ids: list[str] = Field(default_factory=list)
    supporters: list[str] = Field(default_factory=list)  # user ids
    risks: list[str] = Field(default_factory=list)


class ClusterOutput(BaseModel):
    options: list[ShortlistOption] = Field(min_length=1)
    summary: str = ""


# ----------------------------------------------------------------------------------------------- status
class Blocker(BaseModel):
    text: str = Field(min_length=1)
    owner_id: str | None = None  # who can unblock it (a participant), when known


class DecisionNeeded(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    options: list[str] = Field(default_factory=list)


class ProposedAction(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    detail: str = ""
    owner_id: str | None = None
    due_in_days: int | None = Field(default=None, ge=0, le=365)


class StatusOutput(BaseModel):
    summary: str = Field(min_length=1)
    done: list[str] = Field(default_factory=list)
    next: list[str] = Field(default_factory=list)
    blockers: list[Blocker] = Field(default_factory=list)
    asks: list[str] = Field(default_factory=list)
    decisions_needed: list[DecisionNeeded] = Field(default_factory=list)
    proposed_actions: list[ProposedAction] = Field(default_factory=list)


class DigestInput(BaseModel):
    updates: list[dict]  # {"user_id", "name", **StatusOutput}


class DigestDecision(DecisionNeeded):
    id: str = ""
    raised_by: str | None = None


class DigestOutput(BaseModel):
    summary: str = ""
    highlights: list[str] = Field(default_factory=list)
    blockers: list[Blocker] = Field(default_factory=list)
    decisions_needed: list[DigestDecision] = Field(default_factory=list)
    action_items: list[ProposedAction] = Field(default_factory=list)


# ----------------------------------------------------------------------------------------------- prioritization
class ItemScore(BaseModel):
    item_id: str
    score: Score = 3
    reason: str = ""


class ScoreOutput(BaseModel):
    scores: list[ItemScore] = Field(min_length=1)


# ----------------------------------------------------------------------------------------------- alignment
class BriefingReviewOutput(BaseModel):
    understanding: str = Field(min_length=1)
    questions: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)
    needs_live_conversation: bool = False
    live_conversation_reason: str = ""


# ----------------------------------------------------------------------------------------------- retro
class RetroOutput(BaseModel):
    went_well: list[str] = Field(default_factory=list)
    went_badly: list[str] = Field(default_factory=list)
    change: list[str] = Field(default_factory=list)


class ThemeInput(BaseModel):
    column: str
    items: list[dict]  # {"user_id", "text"}


class Theme(BaseModel):
    label: str = Field(min_length=1)
    items: list[str] = Field(default_factory=list)
    supporters: list[str] = Field(default_factory=list)


class ThemeOutput(BaseModel):
    themes: list[Theme] = Field(default_factory=list)


# ----------------------------------------------------------------------------------------------- conversation prep
class PrepOutput(BaseModel):
    talking_points: list[str] = Field(default_factory=list)  # PRIVATE to the principal
    desired_outcome: str = ""  # PRIVATE to the principal
    shared_topics: list[str] = Field(default_factory=list)  # neutral topic names, safe for the shared agenda
    needs_live_conversation: bool = True
    live_conversation_reason: str = ""


class AgendaInput(BaseModel):
    kind: str
    topic: str
    topics: list[str]  # the agents' neutral shared_topics only, never talking points
    participants: list[str]  # names


class AgendaItem(BaseModel):
    topic: str = Field(min_length=1)
    minutes: int = Field(default=5, ge=1, le=30)


class AgendaOutput(BaseModel):
    agenda: list[AgendaItem] = Field(min_length=1)
    suggested_minutes: int = Field(default=20, ge=5, le=60)  # clamped to 15-30 by the format
    ground_rules: list[str] = Field(default_factory=list)

# ----------------------------------------------------------------------------------------------- learning
# The study step reuses BriefingReviewOutput. Quiz drafting and grading suggestions are neutral steps: they see the lessons or
# one answer at a time and nothing from anyone's mandate. Both only *suggest*: a person accepts questions and a person grades.
class QuizInput(BaseModel):
    modules: list[dict]  # {"id", "title", "body"}
    count: int = 5
    existing: list[str] = Field(default_factory=list)  # prompts already in the course
class DraftQuestion(BaseModel):
    type: Literal["single", "multi", "true_false", "short"] = "single"
    prompt: str = Field(min_length=1, max_length=2000)
    options: list[str] = Field(default_factory=list)  # choice questions: 2 to 6 short options
    correct: list[str] = Field(default_factory=list)  # the labels of the correct options
    answer: bool | None = None  # true/false questions
    explanation: str = ""
    rubric: str = ""  # free-text questions: what a good answer contains
    model_answer: str = ""
    module_id: str | None = None  # the module the question comes from
class QuizOutput(BaseModel):
    questions: list[DraftQuestion] = Field(min_length=1, max_length=10)
class GradeInput(BaseModel):
    items: list[dict]  # {"question_id", "prompt", "rubric", "model_answer", "max_points", "answer"}
class GradeSuggestion(BaseModel):
    question_id: str
    points: float = Field(ge=0)
    reason: str = ""
class GradeOutput(BaseModel):
    suggestions: list[GradeSuggestion] = Field(default_factory=list)