"""Guests and trust: representation ratings, outcomes (workstream: people).

Every table carries `org_id` (row-level security in PostgreSQL). Free text a person writes about their agent is
sealed with crypto.seal (crypto-shredded on erasure).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field, optional_dt, required_dt

GUEST_LEVELS = ("consulted", "informed")  # a guest is never a decider


class GuestGrant(SQLModel, table=True):
    """An external person's access to exactly one Extensyv. A guest membership without a live grant sees nothing."""
    __tablename__ = "guest_grants"
    __table_args__ = (UniqueConstraint("extensyv_id", "user_id", name="uq_guest_grant_extensyv_user"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(foreign_key="organizations.id", index=True)
    extensyv_id: str = Field(index=True)
    user_id: str = Field(foreign_key="users.id", index=True)
    invited_by: str
    authority_level: str = "consulted"  # consulted | informed
    created_at: datetime = created_field()
    expires_at: datetime = required_dt()
    revoked_at: datetime | None = optional_dt()
    revoked_by: str | None = None
    last_login_at: datetime | None = optional_dt()


class MagicLinkToken(SQLModel, table=True):
    """A single-use sign-in link for a guest. Only the SHA-256 of the token is stored."""
    __tablename__ = "magic_link_tokens"
    id: str = Field(primary_key=True)  # sha256(token)
    org_id: str = Field(foreign_key="organizations.id", index=True)
    extensyv_id: str
    user_id: str = Field(foreign_key="users.id", index=True)
    created_at: datetime = created_field()
    expires_at: datetime = required_dt()
    used_at: datetime | None = optional_dt()


class RepresentationRating(SQLModel, table=True):
    """"Did your agent represent you?" One row per (decision, person); `score` None while the request is pending."""
    __tablename__ = "representation_ratings"
    __table_args__ = (UniqueConstraint("decision_id", "user_id", name="uq_rating_decision_user"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(foreign_key="organizations.id", index=True)
    extensyv_id: str = Field(index=True)
    decision_id: str = Field(index=True)
    user_id: str = Field(index=True)
    score: int | None = None  # 1..5
    note_sealed: dict | str | None = Field(default=None, sa_column=Column(JSON, nullable=True))  # crypto.seal
    created_at: datetime = created_field()  # when the request was raised
    rated_at: datetime | None = optional_dt()
    follow_up_score: int | None = None  # "was it the right call?" 1..5, asked trust_follow_up_days later
    follow_up_at: datetime | None = optional_dt()


class DecisionOutcome(SQLModel, table=True):
    """How a closed decision compares with the card's recommendation and each agent's final ranking."""
    __tablename__ = "decision_outcomes"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(foreign_key="organizations.id", index=True)
    extensyv_id: str = Field(index=True)
    decision_id: str = Field(index=True, unique=True)
    outcome: str = "decided"  # decided | failed
    recommended_option_id: str | None = None
    chosen_option_id: str | None = None
    matched_recommendation: bool = False
    per_agent: dict = json_field(dict)  # {user_id: {"top_choice": str|None, "rank_of_chosen": int|None}}
    iterations: int = 0
    minutes_to_decision: float = 0.0
    human_interventions: int = 0
    human_actions: int = 0
    minutes_replaced: float = 0.0  # participants x meeting length (shared across the Extensyv's decisions)
    minutes_spent: float = 0.0  # human_actions x trust_minutes_per_action
    minutes_returned: float = 0.0  # max(0, replaced - spent)
    created_at: datetime = created_field()


__all__ = ["GUEST_LEVELS", "DecisionOutcome", "GuestGrant", "MagicLinkToken", "RepresentationRating"]
