"""Built-in follow-up actions (workstream: follow-ups): polls, courses with grading, and signature requests.
Each one is created by the Extensyv owner (or by a flow step the owner accepted), is done by people, and is ledgered. Every
table carries `org_id` (row-level security in PostgreSQL). Free text a person writes (a vote's reasons, grader feedback,
a decline reason) is sealed with their key when it goes into the ledger; the rows here may hold it plainly because the
purge and erasure paths in `services/privacy.py` remove it."""
from __future__ import annotations
from datetime import datetime
from sqlalchemy import UniqueConstraint, event
from sqlmodel import Field, SQLModel
from ..util import new_id
from .base import created_field, json_field, optional_dt
POLL_KINDS = ("single", "multi", "approval")
POLL_RULES = ("plurality", "majority", "unanimous", "threshold")
POLL_STATUSES = ("open", "closed", "cancelled")
QUESTION_TYPES = ("single", "multi", "true_false", "short")
COURSE_STATUSES = ("draft", "published", "closed", "cancelled")
ENROLLMENT_STATUSES = ("assigned", "in_progress", "awaiting_grade", "passed", "failed", "expired")
REVEAL_MODES = ("after_submit", "after_pass", "after_close", "never")
SIGNATURE_STATUSES = ("open", "completed", "declined", "expired", "cancelled")
class Poll(SQLModel, table=True):
    """A question put to named people of one Extensyv. Advisory: it never decides a decision."""
    __tablename__ = "polls"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    flow_step_id: str | None = Field(default=None, index=True)  # set when a flow step created it
    title: str  # the question
    detail: str = ""
    kind: str = "single"  # single | multi | approval (yes / no / abstain)
    options: list[dict] = json_field(list)  # [{"id", "label"}]
    max_choices: int = 1
    secret: bool = False  # nobody but the voter sees who chose what; choices are sealed with the voter's key
    allow_change: bool = True  # a voter may change their vote until the poll closes
    auto_close: bool = True  # close as soon as every voter has voted
    show_progress: bool = False  # an open (not secret) poll may show the running count before it closes
    rule: str = "plurality"  # plurality | majority | unanimous | threshold
    threshold: float | None = None  # percent of the counted ballots, for rule "threshold"
    quorum: int = 0  # percent of the electorate that must vote for the result to count
    electorate: list[str] = json_field(list)  # user ids
    closes_at: datetime | None = optional_dt()
    status: str = Field(default="open", index=True)
    result: dict = json_field(dict)  # written once, when the poll closes
    content_hash: str = ""  # sha256 of the question, options and rules the voters saw
    created_by: str
    created_at: datetime = created_field()
    closed_at: datetime | None = optional_dt()
    closed_reason: str = ""  # all_voted | deadline | owner | cancelled
class PollVote(SQLModel, table=True):
    """One person's current ballot. `choice` is {"options": [ids]} (empty list: abstain), or a sealed value in a secret poll."""
    __tablename__ = "poll_votes"
    __table_args__ = (UniqueConstraint("poll_id", "user_id", name="uq_poll_voter"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    poll_id: str = Field(index=True)
    user_id: str = Field(index=True)
    choice: dict = json_field(dict)
    receipt: str = ""  # keyed MAC over what was recorded, so the voter can check their ballot was counted as cast
    revision: int = 1
    cast_at: datetime = created_field()
    updated_at: datetime = created_field()
class Course(SQLModel, table=True):
    """Lessons plus an optional quiz, assigned to people of one Extensyv. Content is frozen when it is published, so a grade
    always refers to the exact questions the learner saw (`content_hash`)."""
    __tablename__ = "courses"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    flow_step_id: str | None = Field(default=None, index=True)
    title: str
    summary: str = ""
    modules: list[dict] = json_field(list)  # [{"id", "title", "body", "minutes"}]
    questions: list[dict] = json_field(list)  # see services/courses.py: id, type, prompt, options, correct, points, ...
    suggested_questions: list[dict] = json_field(list)  # drafted by an agent; the owner accepts or discards each one
    pass_percent: int = 70
    max_attempts: int = 3  # 0 = no limit
    require_modules: bool = True  # the quiz opens after every module is marked done
    reveal: str = "after_pass"  # when a learner sees the answer key: after_submit | after_pass | after_close | never
    learners: list[str] = json_field(list)
    graders: list[str] = json_field(list)  # people who may grade free-text answers (the owner always may)
    due_at: datetime | None = optional_dt()
    status: str = Field(default="draft", index=True)
    content_hash: str = ""
    created_by: str
    created_at: datetime = created_field()
    updated_at: datetime = created_field()
    published_at: datetime | None = optional_dt()
    closed_at: datetime | None = optional_dt()
class CourseEnrollment(SQLModel, table=True):
    """One learner's progress through one course."""
    __tablename__ = "course_enrollments"
    __table_args__ = (UniqueConstraint("course_id", "user_id", name="uq_course_learner"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    course_id: str = Field(index=True)
    user_id: str = Field(index=True)
    modules_done: list[str] = json_field(list)
    status: str = Field(default="assigned", index=True)
    attempts_used: int = 0
    best_percent: float | None = None
    best_attempt_id: str | None = None
    started_at: datetime | None = optional_dt()
    finished_at: datetime | None = optional_dt()
    certificate: dict = json_field(dict)  # {"hash", "mac", "issued_at"} once passed
    created_at: datetime = created_field()
    updated_at: datetime = created_field()
class CourseAttempt(SQLModel, table=True):
    """One submitted quiz. Choice questions are graded by code at submission; free-text answers wait for a person."""
    __tablename__ = "course_attempts"
    __table_args__ = (UniqueConstraint("course_id", "user_id", "number", name="uq_course_attempt_number"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    course_id: str = Field(index=True)
    user_id: str = Field(index=True)
    number: int = 1
    answers: dict = json_field(dict)  # question id -> [option ids] or text
    auto: dict = json_field(dict)  # question id -> {"points", "max", "correct"} for choice questions
    manual: dict = json_field(dict)  # question id -> {"points", "max", "feedback", "by"} given by a person
    suggestions: dict = json_field(dict)  # question id -> {"points", "reason"} from an agent; never counted
    status: str = Field(default="submitted", index=True)  # needs_grading | graded
    points: float = 0
    max_points: float = 0
    percent: float | None = None  # None until every question is graded
    passed: bool | None = None
    graded_by: str | None = None
    graded_at: datetime | None = optional_dt()
    content_hash: str = ""
    submitted_at: datetime = created_field()
class SignatureRequest(SQLModel, table=True):
    """A document that named people are asked to sign. The text is frozen at creation and hashed; every signature carries
    that hash. This is a simple electronic signature (identity from the signed-in session, intent, the exact text, a
    tamper-evident seal). It is not a qualified signature."""
    __tablename__ = "signature_requests"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    flow_step_id: str | None = Field(default=None, index=True)
    title: str
    body: str = ""
    body_hash: str = ""
    source: str = "text"  # text | minutes | outcome
    signers: list[dict] = json_field(list)  # [{"user_id", "role"}] in signing order
    ordered: bool = False  # sequential: each signer waits for the one before
    due_at: datetime | None = optional_dt()
    status: str = Field(default="open", index=True)
    evidence_hash: str = ""  # sha256 over the body hash and every seal, once the request is complete
    created_by: str
    created_at: datetime = created_field()
    closed_at: datetime | None = optional_dt()
    closed_reason: str = ""
class Signature(SQLModel, table=True):
    """A signer's answer: signed or declined. Never changed after it is written."""
    __tablename__ = "signatures"
    __table_args__ = (UniqueConstraint("request_id", "user_id", name="uq_signature_signer"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    request_id: str = Field(index=True)
    user_id: str = Field(index=True)
    action: str = "signed"  # signed | declined
    typed_name: str = ""
    reason: str = ""  # why a signer declined
    body_hash: str = ""
    seal: str = ""  # keyed MAC over (request, signer, action, body hash, typed name, time)
    signed_at: datetime = created_field()
@event.listens_for(Signature, "before_update")
def _signature_is_final(*_):  # noqa: ANN002
    raise RuntimeError("A signature is never changed after it is written.")
__all__ = ["COURSE_STATUSES", "ENROLLMENT_STATUSES", "POLL_KINDS", "POLL_RULES", "POLL_STATUSES", "QUESTION_TYPES",
           "REVEAL_MODES", "SIGNATURE_STATUSES", "Course", "CourseAttempt", "CourseEnrollment", "Poll", "PollVote",
           "Signature", "SignatureRequest"]
