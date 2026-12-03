"""Prep: the guided preparation before a person sets their mandate. A session belongs to one person and only they can read
it. The owner and the other invitees can see that prep happened (`/prep/overview`), never what was said. Nothing here
locks a mandate."""
from __future__ import annotations
from typing import Any, Literal
from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel, Field
from sqlmodel import Session
from ..db import get_session
from .. import speech
from ..prep import service, voice
from ..runtime import Runtime
from .deps import Auth, auth_context, require_participant, require_reader, runtime
router = APIRouter(prefix="/api/extensyvs/{extensyv_id}/prep", tags=["prep"])
speech_router = APIRouter(prefix="/api/speech", tags=["prep"])
@speech_router.get("/status")
def speech_status(auth: Auth = Depends(auth_context)):
    """Whether voice mode can be used in this organization."""
    return speech.status(org_id=auth.org.id)
def _me(extensyv_id: str, auth: Auth, s: Session) -> str:
    require_participant(s, extensyv_id, auth)
    return auth.org.id
class StartIn(BaseModel):
    mode: Literal["form", "chat", "voice"] = "form"
class PatchIn(BaseModel):
    mode: Literal["form", "chat", "voice"] | None = None
    exclude: list[str] | None = Field(default=None, max_length=200)
    mail: bool | None = None  # let the assistant read mail about this Extensyv (read-only), or stop
class AnswerIn(BaseModel):
    question_id: str = Field(max_length=40)
    value: Any = None
class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    via: Literal["chat", "voice"] = "chat"
class AcceptIn(BaseModel):
    accept: dict[str, bool]
class MarkIn(BaseModel):
    scenario_id: str = Field(max_length=20)
    ok: bool
@router.get("")
def mine(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    org = _me(extensyv_id, auth, s)
    from ..prep.service import get, out
    p = get(s, extensyv_id, auth.user.id)
    return out(s, p) if p else {"status": "none", "extensyv_id": extensyv_id, "org_id": org}
@router.post("", status_code=201)
async def start(extensyv_id: str, body: StartIn, auth: Auth = Depends(auth_context), rt: Runtime = Depends(runtime),
                s: Session = Depends(get_session)):
    return await service.start(rt, _me(extensyv_id, auth, s), extensyv_id, auth.user.id, body.mode)
@router.patch("")
async def patch(extensyv_id: str, body: PatchIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    org = _me(extensyv_id, auth, s)
    result: dict[str, Any] = {}
    if body.mail is not None:
        result = await service.set_mail(org, extensyv_id, auth.user.id, body.mail)
    if body.exclude is not None:
        result = service.set_excluded(org, extensyv_id, auth.user.id, body.exclude)
    if body.mode is not None:
        result = service.switch_mode(org, extensyv_id, auth.user.id, body.mode)
    return result or service.switch_mode(org, extensyv_id, auth.user.id, "form")
@router.post("/answer")
def answer(extensyv_id: str, body: AnswerIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return service.answer(_me(extensyv_id, auth, s), extensyv_id, auth.user.id, body.question_id, body.value)
@router.post("/chat")
async def chat(extensyv_id: str, body: ChatIn, auth: Auth = Depends(auth_context), rt: Runtime = Depends(runtime),
               s: Session = Depends(get_session)):
    return await service.chat(rt, _me(extensyv_id, auth, s), extensyv_id, auth.user.id, body.message, body.via)
@router.post("/voice/notice")
def voice_notice(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """The person has been told how voice works. Spoken answers are refused until this is recorded."""
    return service.voice_notice(_me(extensyv_id, auth, s), extensyv_id, auth.user.id)
@router.post("/voice/ask")
async def voice_ask(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return await voice.ask(_me(extensyv_id, auth, s), extensyv_id, auth.user.id)
@router.post("/voice")
async def voice_turn(extensyv_id: str, audio: UploadFile = File(...), auth: Auth = Depends(auth_context),
                     rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    org = _me(extensyv_id, auth, s)
    data = await audio.read(speech.MAX_AUDIO_BYTES + 1)
    return await voice.turn(rt, org, extensyv_id, auth.user.id, data, audio.content_type or "")
@router.post("/draft")
def draft(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return service.make_draft(_me(extensyv_id, auth, s), extensyv_id, auth.user.id)
@router.patch("/draft")
def accept(extensyv_id: str, body: AcceptIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return service.accept_fields(_me(extensyv_id, auth, s), extensyv_id, auth.user.id, body.accept)
@router.post("/readback")
async def readback(extensyv_id: str, auth: Auth = Depends(auth_context), rt: Runtime = Depends(runtime),
                   s: Session = Depends(get_session)):
    return await service.readback(rt, _me(extensyv_id, auth, s), extensyv_id, auth.user.id)
@router.post("/marks")
def marks(extensyv_id: str, body: MarkIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return service.mark(_me(extensyv_id, auth, s), extensyv_id, auth.user.id, body.scenario_id, body.ok)
@router.post("/confirm")
def confirm(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return service.confirm(_me(extensyv_id, auth, s), extensyv_id, auth.user.id)
@router.delete("")
def discard(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    service.discard(_me(extensyv_id, auth, s), extensyv_id, auth.user.id)
    return {"ok": True}
@router.get("/overview")
def overview(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """Who has prepared, and how. Never what they said."""
    require_reader(s, extensyv_id, auth)
    return service.overview(s, auth.org.id, extensyv_id)
