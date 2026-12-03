"""Documents, chunks and agent check-ins (workstream: knowledge)."""
from __future__ import annotations
from datetime import datetime
from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel
from ..util import new_id
from .base import created_field, json_field, optional_dt, required_dt
DOCUMENT_SOURCES = ("upload", "google_drive", "sharepoint", "onedrive")
DOCUMENT_VISIBILITY = ("private", "extensyv", "org")  # owner only | participants of the Extensyv | active members
CHECKIN_STATUSES = ("pending", "answered", "expired", "defaulted")
class Document(SQLModel, table=True):
    """A company document. `extensyv_id` None means the organization library. The original file lives encrypted
    under KNOWLEDGE_STORAGE_DIR (per-document AES-GCM key, wrapped by the keyring); its text lives in chunks."""
    __tablename__ = "documents"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str | None = Field(default=None, index=True)
    owner_id: str = Field(index=True)
    filename: str
    mime: str
    kind: str  # txt | md | csv | json | html | pdf | docx | xlsx
    size: int
    sha256: str = Field(index=True)
    source: str = "upload"
    source_ref: str | None = None
    visibility: str = "extensyv"
    status: str = "ready"  # ready | no_text (nothing extractable, e.g. a scanned PDF)
    chunk_count: int = 0
    wrapped_key: str = ""  # the file's data key, encrypted with the active KEK (aad document-key:<id>)
    created_at: datetime = created_field()
class DocumentChunk(SQLModel, table=True):
    __tablename__ = "document_chunks"
    id: str = Field(default_factory=new_id, primary_key=True)
    document_id: str = Field(index=True)
    org_id: str = Field(index=True)
    ordinal: int
    text: str
    tokens: int = 0
class CheckIn(SQLModel, table=True):
    """An advocate agent asking its own principal something the mandate does not cover."""
    __tablename__ = "checkins"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    decision_id: str = Field(index=True)
    user_id: str = Field(index=True)  # the principal
    question: str
    options: list[str] = json_field(list)
    default_answer: str = ""
    status: str = Field(default="pending", index=True)  # pending | answered | expired | defaulted
    answer: dict | None = Field(default=None, sa_column=Column(JSON, nullable=True))  # crypto.seal(user_id, ...)
    asked_at: datetime = created_field()
    wait_until: datetime = required_dt()  # the agent waits for an answer until then, then uses its default
    answered_at: datetime | None = optional_dt()
    expires_at: datetime = required_dt()
    delivered_at: datetime | None = optional_dt()  # the answer reached the agent (in the wait or as a directive)
    delivery: str | None = None  # in_wait | directive | undeliverable
__all__ = ["CHECKIN_STATUSES", "DOCUMENT_SOURCES", "DOCUMENT_VISIBILITY", "CheckIn", "Document", "DocumentChunk"]
