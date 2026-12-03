"""Request bodies. Responses are plain dicts built by the services (see services/extensyvs.py)."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class UserCreate(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,39}$")
    name: str = Field(min_length=1, max_length=80)
    title: str = ""
    roles: list[str] = Field(default_factory=list)


class InviteIn(BaseModel):
    user_id: str
    authority_level: Literal["decider", "consulted", "informed"] = "consulted"


class DecisionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    decision_type: Literal["vote", "approval", "prioritization", "resource", "other"] = "approval"
    options: list[dict[str, Any]] = Field(min_length=1)
    decider_id: str | None = None
    deadline: datetime | None = None
    # governance (services/governance.py); the defaults keep the single-decider behaviour
    rule: Literal["single", "majority", "supermajority", "unanimous", "approvers", "consent"] = "single"
    threshold: float | None = Field(default=None, gt=0.5, le=1)
    approver_ids: list[str] = Field(default_factory=list, max_length=200)
    veto_ids: list[str] = Field(default_factory=list, max_length=200)
    quorum: float | None = Field(default=None, gt=0)
    voters: list[str] = Field(default_factory=list, max_length=500)
    notice_hours: float = Field(default=0, ge=0, le=24 * 90)
    voting_deadline: datetime | None = None


class VoteIn(BaseModel):
    choice: Literal["approve", "reject", "abstain"]
    option_id: str | None = None
    note: str | None = Field(default=None, max_length=2000)


class ExtensyvCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    objective: str = ""
    agenda: list[str] = Field(default_factory=list)
    constraints: list[dict[str, Any]] = Field(default_factory=list)
    start_time: datetime
    duration_minutes: int = Field(default=30, ge=1, le=60 * 24 * 14)
    invitees: list[InviteIn] = Field(default_factory=list)
    decisions: list[DecisionCreate] = Field(default_factory=list)
    # meeting format (services/formats); "decision" is the original behaviour
    format: Literal["decision", "brainstorm", "status", "prioritization", "alignment", "retro", "incident",
                    "conversation_prep", "governance", "learning"] = "decision"
    effort: Literal["fast", "standard", "thorough"] | None = None  # None: derived from the stakes
    format_config: dict[str, Any] = Field(default_factory=dict)
    # runs next to a real meeting or a past decision and is compared with what really happened; never acted on
    shadow: bool = False
    agent_model_id: str | None = None  # the model for the owner's own agent, from what the organization offers


# ----------------------------------------------------------------------------------------------- formats
class FormatUpdateIn(BaseModel):
    """A person's own update (status) or retro notes. Lines may start with 'blocker:', 'ask:', 'decide:', 'next:',
    '+' (went well), '-' (went badly) or '>' (change)."""
    text: str = Field(min_length=1, max_length=4000)
    blockers: list[str] = Field(default_factory=list, max_length=20)


class FormatAnswerIn(BaseModel):
    question_id: str = Field(min_length=1, max_length=64)
    answer: str = Field(min_length=1, max_length=4000)


class FormatAckIn(BaseModel):
    status: Literal["understood", "disagree"] = "understood"
    note: str = Field(default="", max_length=2000)


class OutcomeApproveIn(BaseModel):
    note: str = Field(default="", max_length=2000)


class OutcomePromoteIn(BaseModel):
    """Brainstorm: `option_ids` picks shortlist entries (default all). Status: `item_id` names a decisions-needed
    entry."""
    target: Literal["same", "new"] = "new"
    option_ids: list[str] = Field(default_factory=list, max_length=12)
    item_id: str | None = Field(default=None, max_length=64)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    decider_id: str | None = None
    decision_type: Literal["vote", "approval", "prioritization", "resource", "other"] = "other"


class ActionItemIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    detail: str = Field(default="", max_length=4000)
    owner_id: str | None = None
    due_date: datetime | None = None
    decision_id: str | None = None


class ActionItemPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    detail: str | None = Field(default=None, max_length=4000)
    owner_id: str | None = None
    due_date: datetime | None = None
    status: Literal["open", "in_progress", "done", "cancelled"] | None = None
    proposed: Literal[False] | None = None  # false accepts an agent's proposal


class FormatNotesIn(BaseModel):
    notes: str = Field(min_length=1, max_length=10000)
    action_items: list[ActionItemIn] = Field(default_factory=list, max_length=30)


class MandateIn(BaseModel):
    preferences: dict[str, Any] = Field(default_factory=dict)
    rules: list[str] = Field(default_factory=list)
    escalation_thresholds: dict[str, Any] = Field(default_factory=dict)
    agent_model_id: str | None = None  # the model for this person's agent; leave it out to keep the current choice, null for the default


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    kind: Literal["directive", "proposal", "evidence", "objection", "revision"] = "directive"


class CardResponseIn(BaseModel):
    response: Literal["approve", "object", "takeover"]
    option_id: str | None = None
    note: str | None = Field(default=None, max_length=2000)


class SignoffIn(BaseModel):
    role: str = Field(min_length=1)
    note: str = ""


class DecideIn(BaseModel):
    option_id: str
    note: str | None = Field(default=None, max_length=2000)