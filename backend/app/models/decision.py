from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field, optional_dt, required_dt


class Decision(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    extensyv_id: str = Field(index=True)
    title: str
    description: str = ""
    decision_type: str = "approval"  # vote | approval | prioritization | resource | other
    options: list[dict] = json_field(list)  # [{"id","label","detail", "amount"?, "term_months"?, ...}]
    decider_id: str  # single rule: the human who must decide; the only one who can close it
    deadline: datetime = required_dt()
    status: str = "open"  # open | converging | escalated | voting | decided | failed
    phase: str = "idle"  # idle | running | awaiting_human | takeover
    iteration: int = 0
    takeover_by: str | None = None
    chosen_option_id: str | None = None
    thread_ref: str | None = None  # bus thread root id
    created_at: datetime = created_field()
    # ---- governance (see services/governance.py). rule "single" is the v0.1 behaviour.
    rule: str = "single"  # single | majority | supermajority | unanimous | approvers | consent
    threshold: float | None = None  # supermajority, in (0.5, 1]
    approver_ids: list[str] = json_field(list)  # rule "approvers": all of them must approve
    veto_ids: list[str] = json_field(list)  # any of them rejecting blocks the decision
    quorum: float | None = None  # <= 1: fraction of eligible voters; > 1: head count
    voters: list[str] = json_field(list)  # empty: every participant who is not informed-only
    notice_hours: float = 0
    voting_deadline: datetime | None = optional_dt()
    voting_opened_at: datetime | None = optional_dt()  # first card of a voting round delivered
    voting_notified: bool = False  # "voting is open" e-mails sent
    proposal_option_id: str | None = None  # consent: the option on the table
    outcome_reason: str | None = None  # why it passed/failed (governance rules)
    rule_verdicts: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=True))  # judge cache


class Vote(SQLModel, table=True):
    """One human's vote on a non-single-rule decision, for one voting round (decision iteration)."""
    __tablename__ = "votes"
    id: str = Field(default_factory=new_id, primary_key=True)
    extensyv_id: str = Field(index=True)
    decision_id: str = Field(index=True)
    iteration: int = 1
    user_id: str = Field(index=True)
    choice: str  # approve | reject | abstain
    option_id: str | None = None
    note: dict | str | None = Field(default=None, sa_column=Column(JSON, nullable=True))  # crypto.seal(user, note)
    card_id: str | None = None
    created_at: datetime = created_field()
    updated_at: datetime = created_field()
