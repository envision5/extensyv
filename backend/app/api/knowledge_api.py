"""HTTP API of the knowledge workstream: documents, search, check-ins and mid-deliberation mandate amendments."""
from __future__ import annotations
from urllib.parse import quote
from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlmodel import Session, func, select
from ..db import get_session
from ..events import hub
from ..models import CheckIn, Decision, Membership, User
from ..runtime import Runtime
from ..services import audit, ledger
from ..services import knowledge as svc
from ..services import meenoes as meenoe_svc
from ..services.errors import Conflict, Forbidden, Invalid
from ..util import iso, utcnow
from .deps import Auth, auth_context, ip_of, require_participant, runtime
router = APIRouter(tags=["knowledge"])
class SearchIn(BaseModel):
    q: str = Field(min_length=1, max_length=500)
    meenoe_id: str | None = None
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
@router.post("/api/meenoes/{meenoe_id}/documents", status_code=201)
def upload_to_meenoe(meenoe_id: str, file: UploadFile = File(...), visibility: str = Form("meenoe"),
                     auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_participant(s, meenoe_id, auth)
    if visibility not in ("meenoe", "private"):
        raise Invalid("visibility must be meenoe or private (use /api/library/documents for org-wide files)")
    doc = svc.ingest(s, org_id=auth.org.id, meenoe_id=meenoe_id, owner_id=auth.user.id, filename=file.filename,
                     content=_read_upload(file), mime=file.content_type, visibility=visibility)
    return svc.document_out(doc, _names(s, auth.org.id))
@router.get("/api/meenoes/{meenoe_id}/documents")
def list_meenoe_documents(meenoe_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_participant(s, meenoe_id, auth)
    names = _names(s, auth.org.id)
    return [svc.document_out(d, names) for d in svc.list_documents(s, auth.org.id, auth.user.id, meenoe_id)]
@router.post("/api/library/documents", status_code=201)
def upload_to_library(file: UploadFile = File(...), auth: Auth = Depends(auth_context),
                      s: Session = Depends(get_session)):
    if auth.role == "auditor":
        raise Forbidden("Auditors have read-only access")
    doc = svc.ingest(s, org_id=auth.org.id, meenoe_id=None, owner_id=auth.user.id, filename=file.filename,
                     content=_read_upload(file), mime=file.content_type, visibility="org")
    return svc.document_out(doc, _names(s, auth.org.id))
@router.get("/api/library/documents")
def list_library(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    names = _names(s, auth.org.id)
    return [svc.document_out(d, names) for d in svc.list_documents(s, auth.org.id, auth.user.id, None)]
@router.post("/api/documents/search")
def search_documents(body: SearchIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    if body.meenoe_id:
        require_participant(s, body.meenoe_id, auth)
    return {"results": svc.search(s, org_id=auth.org.id, user_id=auth.user.id, query=body.q, limit=body.limit,
                                  meenoe_id=body.meenoe_id)}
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
                 payload={"meenoe_id": doc.meenoe_id, "sha256": doc.sha256}, ip=ip_of(request))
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
@router.get("/api/meenoes/{meenoe_id}/checkins")
def meenoe_checkins(meenoe_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """Participants see their own check-ins; the owner also sees counts by status (never others' questions or
    answers)."""
    m, _ = require_participant(s, meenoe_id, auth)
    rows = s.exec(select(CheckIn).where(CheckIn.meenoe_id == meenoe_id, CheckIn.user_id == auth.user.id)
                  .order_by(CheckIn.asked_at.desc())).all()
    titles = _titles(s, {c.decision_id for c in rows})
    counts = None
    if auth.user.id == m.owner_id:
        counts = {st: n for st, n in s.exec(select(CheckIn.status, func.count(CheckIn.id))
                                            .where(CheckIn.meenoe_id == meenoe_id).group_by(CheckIn.status)).all()}
    return {"mine": [svc.checkin_out(c, decision_title=titles.get(c.decision_id)) for c in rows], "counts": counts}
# ----------------------------------------------------------------------------------------------- mandate amendments
@router.patch("/api/meenoes/{meenoe_id}/mandates/me/amend")
def amend_mandate(meenoe_id: str, body: MandateAmendIn, auth: Auth = Depends(auth_context),
                  s: Session = Depends(get_session)):
    """Amend my mandate, also while the Meenoe runs (locking only freezes the setup-time configuration). The
    agent re-reads it with get_my_mandate on its next turn. The ledger records that it changed, not how."""
    m, mandate = require_participant(s, meenoe_id, auth)
    if m.status == "closed":
        raise Conflict("The Meenoe is closed")
    notes = (body.notes_append or "").strip()
    red_lines = [r.strip()[:300] for r in body.red_lines_add or [] if r.strip()]
    priorities = [p.strip()[:100] for p in body.priorities or [] if p.strip()] if body.priorities is not None else None
    if not notes and not red_lines and priorities is None:
        raise Invalid("Nothing to amend: give notes_append, red_lines_add or priorities")
    now = utcnow()
    prefs = dict(mandate.preferences or {})
    if notes:
        prefs["notes"] = f"{prefs.get('notes', '')}\n[Amended {iso(now)}] {notes}".strip()
    if red_lines:
        current = list(prefs.get("red_lines") or [])
        prefs["red_lines"] = current + [r for r in red_lines if r not in current]
    if priorities is not None:
        prefs["priorities"] = priorities
    mandate.preferences = prefs  # a new dict, so the JSON column is written
    mandate.configured = True
    s.add(mandate)
    s.commit()
    s.refresh(mandate)
    ledger.record(meenoe_id, "mandate_amended", auth.user.id, {"amended": True})  # content stays private
    hub.publish({"type": "meenoe_updated"}, meenoe_id)
    return meenoe_svc.mandate_out(mandate, full=True)
