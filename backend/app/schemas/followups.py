"""Request bodies of the built-in follow-ups API (polls, courses, signatures)."""
from __future__ import annotations
from datetime import datetime
from typing import Any
from pydantic import BaseModel, Field
class PollIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    detail: str = Field(default="", max_length=4000)
    kind: str = "single"
    options: list[str] = Field(default_factory=list, max_length=12)
    max_choices: int = Field(default=1, ge=1, le=12)
    secret: bool = False
    allow_change: bool = True
    show_progress: bool = False
    auto_close: bool = True
    rule: str = "plurality"
    threshold: float | None = Field(default=None, ge=1, le=100)
    quorum: int = Field(default=0, ge=0, le=100)
    voters: list[str] | None = Field(default=None, max_length=200)
    closes_at: datetime | None = None
class VoteIn(BaseModel):
    options: list[str] = Field(default_factory=list, max_length=12)
class CourseIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="", max_length=4000)
    modules: list[dict[str, Any]] = Field(default_factory=list, max_length=40)
    questions: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    pass_percent: int = 70
    max_attempts: int = 3
    require_modules: bool = True
    reveal: str = "after_pass"
    learners: list[str] | None = Field(default=None, max_length=200)
    graders: list[str] = Field(default_factory=list, max_length=50)
    due_at: datetime | None = None
    publish: bool = False
class CoursePatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    summary: str | None = Field(default=None, max_length=4000)
    modules: list[dict[str, Any]] | None = Field(default=None, max_length=40)
    questions: list[dict[str, Any]] | None = Field(default=None, max_length=100)
    pass_percent: int | None = None
    max_attempts: int | None = None
    require_modules: bool | None = None
    reveal: str | None = None
    learners: list[str] | None = Field(default=None, max_length=200)
    graders: list[str] | None = Field(default=None, max_length=50)
    due_at: datetime | None = None
class SuggestQuestionsIn(BaseModel):
    count: int = Field(default=5, ge=1, le=10)
class QuestionIdsIn(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=100)
class ModuleDoneIn(BaseModel):
    done: bool = True
class AttemptIn(BaseModel):
    answers: dict[str, Any] = Field(default_factory=dict)
class GradeItemIn(BaseModel):
    question_id: str = Field(max_length=40)
    points: float
    feedback: str = Field(default="", max_length=2000)
class GradeIn(BaseModel):
    grades: list[GradeItemIn] = Field(min_length=1, max_length=100)
class SignatureIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    body: str | None = Field(default=None, max_length=200_000)
    source: str = "text"
    signers: list[str | dict[str, Any]] = Field(min_length=1, max_length=50)
    ordered: bool = False
    due_at: datetime | None = None
class SignIn(BaseModel):
    typed_name: str = Field(min_length=1, max_length=200)
    body_hash: str = Field(min_length=64, max_length=64)
    intent: bool = False
class DeclineIn(BaseModel):
    reason: str = Field(default="", max_length=2000)
