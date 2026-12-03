"""HTTP API of the knowledge workstream: documents, search, check-ins and mid-deliberation mandate amendments."""
from __future__ import annotations
from urllib.parse import quote
from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlmodel import Session, func, select
from ..db import get_session
from ..models import CheckIn, Decision, Membership, User
from ..runtime import Runtime
from ..services import audit
from ..services import knowledge as svc
from ..services import extensyvs as extensyv_svc
from ..services.errors import Forbidden, Invalid
from .deps import Auth, auth_context, ip_of, require_participant, runtime
router = APIRouter(tags=["knowledge"])
class SearchIn(BaseModel):
    q: str = Field(min_length=1, max_length=500)
    extensyv_id: str | None = None
    limit: int = Field(10, ge=1, le=20)
class AnswerIn(BaseModel):
    answer: str = Field(min_length=1, max_length=2000)
class MandateAmendIn(BaseModel):
    notes_append: str | None = Field(None, max_length=2000)
    red_lines_add: list[str] | None = Field(None, max_length=20)
    priorities: list[str] | None = Field(None, max_length=20)
def _names(s: Session, org_id: str) -> dict[str, str]:
    rows = s.exec(select(User).where(Membership.org_id == org_id, Membership.user_id == User.id)).all()
    return {u.id: u.name for u in rows}
def _read_upload(file: UploadFile) -> bytes:
    limit = svc._settings().knowledge_max_bytes
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise Invalid(f"The file is larger than {limit // 1_000_000} MB")
    return data
# ----------------------------------------------------------------------------------------------- documents
@router.post("/api/extensyvs/{extensyv_id}/documents", status_code=201)
def upload_to_extensyv(extensyv_id: str, file: UploadFile = File(...), visibility: str = Form("extensyv"),
                     auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    if visibility not in ("extensyv", "private"):
        raise Invalid("visibility must be extensyv or private (use /api/library/documents for org-wide files)")
    doc = svc.ingest(s, org_id=auth.org.id, extensyv_id=extensyv_id, owner_id=auth.user.id, filename=file.filename,
                     content=_read_upload(file), mime=file.content_type, visibility=visibility)
    return svc.document_out(doc, _names(s, auth.org.id))
@router.get("/api/extensyvs/{extensyv_id}/documents")
def list_extensyv_documents(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    names = _names(s, auth.org.id)
    return [svc.document_out(d, names) for d in svc.list_documents(s, auth.org.id, auth.user.id, extensyv_id)]
@router.post("/api/library/documents", status_code=201)
def upload_to_library(file: UploadFile = File(...), auth: Auth = Depends(auth_context),
                      s: Session = Depends(get_session)):
    if auth.role == "auditor":
        raise Forbidden("Auditors have read-only access")
    doc = svc.ingest(s, org_id=auth.org.id, extensyv_id=None, owner_id=auth.user.id, filename=file.filename,
                     content=_read_upload(file), mime=file.content_type, visibility="org")
    return svc.document_out(doc, _names(s, auth.org.id))
@router.get("/api/library/documents")
def list_library(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    names = _names(s, auth.org.id)
    return [svc.document_out(d, names) for d in svc.list_documents(s, auth.org.id, auth.user.id, None)]
@router.post("/api/documents/search")
def search_documents(body: SearchIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    if body.extensyv_id:
        require_participant(s, body.extensyv_id, auth)
    return {"results": svc.search(s, org_id=auth.org.id, user_id=auth.user.id, query=body.q, limit=body.limit,
                                  extensyv_id=body.extensyv_id)}
@router.get("/api/documents/{document_id}")
def get_document(document_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    doc = svc.get_visible(s, auth.org.id, document_id, auth.user.id)
    return {**svc.document_out(doc, _names(s, auth.org.id)), "preview": svc.preview(s, doc)}
@router.get("/api/documents/{document_id}/download")
def download_document(document_id: str, request: Request, auth: Auth = Depends(auth_context),
                      s: Session = Depends(get_session)):
    doc = svc.get_visible(s, auth.org.id, document_id, auth.user.id)
    data = svc.read_original(doc)
    audit.record(auth.org.id, "document_downloaded", auth.user.id, target_id=doc.id,
                 payload={"extensyv_id": doc.extensyv_id, "sha256": doc.sha256}, ip=ip_of(request))
    mime = "application/octet-stream" if doc.kind == "html" else doc.mime  # never render uploaded HTML
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(doc.filename)}",
        "Cache-Control": "no-store"})
@router.delete("/api/documents/{document_id}", status_code=204)
def delete_document(document_id: str, request: Request, auth: Auth = Depends(auth_context),
                    s: Session = Depends(get_session)):
    svc.delete_document(s, org_id=auth.org.id, document_id=document_id, actor_id=auth.user.id,
                        is_admin=auth.is_admin, ip=ip_of(request))
    return Response(status_code=204)
# ----------------------------------------------------------------------------------------------- check-ins
def _titles(s: Session, ids: set[str]) -> dict[str, str]:
    return {d.id: d.title for d in s.exec(select(Decision).where(Decision.id.in_(ids))).all()} if ids else {}
@router.get("/api/checkins")
def my_checkins(status: str | None = Query(None, pattern="^(pending|answered|expired|defaulted)$"),
                auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """My agents' questions in this organization. `pending` means waiting for my answer (pending or defaulted)."""
    q = select(CheckIn).where(CheckIn.user_id == auth.user.id, CheckIn.org_id == auth.org.id)
    if status == "pending":
        q = q.where(CheckIn.status.in_(svc.OPEN_STATUSES))
    elif status:
        q = q.where(CheckIn.status == status)
    rows = s.exec(q.order_by(CheckIn.asked_at.desc()).limit(200)).all()
    titles = _titles(s, {c.decision_id for c in rows})
    return [svc.checkin_out(c, decision_title=titles.get(c.decision_id)) for c in rows]
@router.post("/api/checkins/{checkin_id}/answer")
async def answer_checkin(checkin_id: str, body: AnswerIn, auth: Auth = Depends(auth_context),
                         rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    c = s.get(CheckIn, checkin_id)
    if c is not None and c.org_id != auth.org.id:
        c = None
    c = svc.answer_checkin(s, c.id if c else "-", auth.user.id, body.answer)
    if c.delivered_at is None and c.status == "answered":
        await svc.deliver_late_answers(rt, c.id)  # a no-op while the agent is still waiting for it
        s.refresh(c)
    return svc.checkin_out(c, decision_title=_titles(s, {c.decision_id}).get(c.decision_id))
@router.get("/api/extensyvs/{extensyv_id}/checkins")
def extensyv_checkins(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """Participants see their own check-ins; the owner also sees counts by status (never others' questions or
    answers)."""
    m, _ = require_participant(s, extensyv_id, auth)
    rows = s.exec(select(CheckIn).where(CheckIn.extensyv_id == extensyv_id, CheckIn.user_id == auth.user.id)
                  .order_by(CheckIn.asked_at.desc())).all()
    titles = _titles(s, {c.decision_id for c in rows})
    counts = None
    if auth.user.id == m.owner_id:
        counts = {st: n for st, n in s.exec(select(CheckIn.status, func.count(CheckIn.id))
                                            .where(CheckIn.extensyv_id == extensyv_id).group_by(CheckIn.status)).all()}
    return {"mine": [svc.checkin_out(c, decision_title=titles.get(c.decision_id)) for c in rows], "counts": counts}
# ----------------------------------------------------------------------------------------------- mandate amendments
@router.patch("/api/extensyvs/{extensyv_id}/mandates/me/amend")
def amend_mandate(extensyv_id: str, body: MandateAmendIn, auth: Auth = Depends(auth_context),
                  s: Session = Depends(get_session)):
    """Amend my mandate, also while the Extensyv runs (locking only freezes the setup-time configuration). The
    agent re-reads it with get_my_mandate on its next turn. The ledger records that it changed, not how."""
    m, mandate = require_participant(s, extensyv_id, auth)
    mandate = extensyv_svc.amend_mandate(s, m, mandate, auth.user.id, notes_append=body.notes_append,
                                       red_lines_add=body.red_lines_add, priorities=body.priorities)
    return extensyv_svc.mandate_out(mandate, full=True)
