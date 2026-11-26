"""Models and voice for the organization: a model for each station, model options, and the speech services voice mode uses."""
from __future__ import annotations
from typing import Literal
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlmodel import Session
from ..db import get_session
from ..runtime import Runtime
from ..services import ai_catalog, ai_settings
from .deps import Auth, auth_context, ip_of, require_admin, runtime
router = APIRouter(prefix="/api/org/ai", tags=["organization"])
class EndpointIn(BaseModel):
    """Present and empty clears a field; absent keeps it. `api_key` omitted keeps the stored key, "" removes it."""
    base_url: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=200)
    language: str | None = Field(default=None, max_length=12)  # speech to text
    voice: str | None = Field(default=None, max_length=64)  # text to speech
    api_key: str | None = Field(default=None, max_length=500)
class AiSettingsIn(BaseModel):
    station_models: dict[str, str] | None = None  # the whole map: a station left out goes back to the default model
    temperature: float | None = None
    timeout_seconds: float | None = None
    speech_enabled: bool | None = None
    default_text_model_id: str | None = None  # from the catalog; null puts the provider's own default back
    stt_model_id: str | None = None
    tts_model_id: str | None = None
    stt: EndpointIn | None = None
    tts: EndpointIn | None = None
@router.get("")
def get_ai(auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    return ai_settings.out(s, auth.org.id)
@router.put("")
def put_ai(body: AiSettingsIn, request: Request, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    changes = body.model_dump(exclude_unset=True)  # only what the request set, so a field left out is kept
    ai_settings.save(s, auth.org.id, auth.user.id, changes, ip=ip_of(request))
    return ai_settings.out(s, auth.org.id)
class LlmCheckIn(BaseModel):
    station: str = Field(default="proposal", max_length=60)
@router.post("/check/llm")
async def check_llm(body: LlmCheckIn, auth: Auth = Depends(require_admin), rt: Runtime = Depends(runtime)):
    return await ai_settings.check_llm(rt, auth.org.id, body.station)
@router.post("/check/speech/{which}")
async def check_speech(which: Literal["stt", "tts"], auth: Auth = Depends(require_admin)):
    return await ai_settings.check_speech(auth.org.id, which)

# ----------------------------------------------------------------------------------------------- providers and the model catalog
class ProviderIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["openai", "ollama"] = "openai"
    base_url: str = Field(max_length=500)
    api_key: str | None = Field(default=None, max_length=500)
class ProviderPatch(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    base_url: str | None = Field(default=None, max_length=500)
    enabled: bool | None = None
    api_key: str | None = Field(default=None, max_length=500)  # omit to keep the stored key, "" to remove it
class ModelItem(BaseModel):
    model_id: str = Field(min_length=1, max_length=200)
    kind: Literal["text", "stt", "tts"]
    label: str | None = Field(default=None, max_length=80)
    user_selectable: bool = False
    options: dict[str, str] | None = None
class ModelsIn(BaseModel):
    provider_id: str = Field(max_length=100)
    models: list[ModelItem] = Field(min_length=1, max_length=200)
class ModelPatch(BaseModel):
    label: str | None = Field(default=None, max_length=80)
    enabled: bool | None = None
    user_selectable: bool | None = None
    options: dict[str, str] | None = None
@router.get("/providers")
def list_providers(auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    return ai_catalog.providers_out(s, auth.org.id)
@router.post("/providers", status_code=201)
def add_provider(body: ProviderIn, request: Request, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    p = ai_catalog.create_provider(s, auth.org.id, auth.user.id, name=body.name, kind=body.kind, base_url=body.base_url,
                                   api_key=body.api_key, ip=ip_of(request))
    return ai_catalog.provider_out(p)
@router.patch("/providers/{provider_id}")
def change_provider(provider_id: str, body: ProviderPatch, request: Request, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    p = ai_catalog.update_provider(s, auth.org.id, auth.user.id, provider_id, body.model_dump(exclude_unset=True), ip=ip_of(request))
    return ai_catalog.provider_out(p)
@router.delete("/providers/{provider_id}", status_code=204)
def remove_provider(provider_id: str, request: Request, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    ai_catalog.delete_provider(s, auth.org.id, auth.user.id, provider_id, ip=ip_of(request))
@router.post("/providers/{provider_id}/discover")
async def discover_models(provider_id: str, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    """Ask the provider what models it has. Nothing is added: the administrator picks from the list."""
    return await ai_catalog.discover(s, auth.org.id, provider_id)
@router.get("/models")
def list_models(auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    return ai_catalog.catalog_out(s, auth.org.id)
@router.post("/models", status_code=201)
def add_models(body: ModelsIn, request: Request, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    ai_catalog.add_models(s, auth.org.id, auth.user.id, body.provider_id, [m.model_dump() for m in body.models], ip=ip_of(request))
    return ai_catalog.catalog_out(s, auth.org.id)
@router.patch("/models/{model_id}")
def change_model(model_id: str, body: ModelPatch, request: Request, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    ai_catalog.update_model(s, auth.org.id, auth.user.id, model_id, body.model_dump(exclude_unset=True), ip=ip_of(request))
    return ai_catalog.catalog_out(s, auth.org.id)
@router.delete("/models/{model_id}", status_code=204)
def remove_model(model_id: str, request: Request, auth: Auth = Depends(require_admin), s: Session = Depends(get_session)):
    ai_catalog.delete_model(s, auth.org.id, auth.user.id, model_id, ip=ip_of(request))
@router.post("/models/{model_id}/check")
async def check_model(model_id: str, auth: Auth = Depends(require_admin), rt: Runtime = Depends(runtime)):
    return await ai_settings.check_model(rt, auth.org.id, model_id)
# what any member may choose for their own agent
members_router = APIRouter(prefix="/api/ai", tags=["organization"])
@members_router.get("/models")
def selectable_models(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """The models this organization offers members for their agent. Empty when none is offered: the default is used."""
    return ai_catalog.selectable(s, auth.org.id)