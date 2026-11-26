"""An organization's model and voice choices, on top of its provider (`OrgLlmConfig`). Every field is optional: what is left
empty falls back to the platform's setting. API keys are encrypted and never returned by the API."""
from __future__ import annotations
from datetime import datetime
from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel
from ..util import new_id
from .base import created_field, json_field, optional_dt
class OrgAiSettings(SQLModel, table=True):
    __tablename__ = "org_ai_settings"
    org_id: str = Field(primary_key=True, foreign_key="organizations.id")
    station_models: dict = json_field(dict)  # {station name: model}; llm/stations.py lists the names
    temperature: float | None = None
    timeout_seconds: float | None = None
    # chosen from the catalog below (AiModel ids); empty: the provider's own default model, or the platform's
    default_text_model_id: str | None = None
    stt_model_id: str | None = None
    tts_model_id: str | None = None
    speech_enabled: bool = True  # an administrator can switch voice mode off for the whole organization
    stt: dict = json_field(dict)  # {"base_url", "model", "language", "api_key_enc"}
    tts: dict = json_field(dict)  # {"base_url", "model", "voice", "api_key_enc"}
    updated_by: str = ""
    updated_at: datetime = created_field()
class AiProvider(SQLModel, table=True):
    """A model service the organization uses: any OpenAI-compatible API or an Ollama server. One provider can serve text,
    speech to text and text to speech models. The key is encrypted and never returned."""
    __tablename__ = "ai_providers"
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    name: str
    kind: str  # openai | ollama
    base_url: str
    api_key_enc: str | None = None
    enabled: bool = True
    models_cache: list = json_field(list)  # what the provider said it has, the last time it was asked: [{"id", "kind"}]
    models_checked_at: datetime | None = optional_dt()
    updated_by: str = ""
    created_at: datetime = created_field()
    updated_at: datetime = created_field()
class AiModel(SQLModel, table=True):
    """A model the administrator chose to offer, picked from what a provider reported. `provider_id` is a provider row, or
    "default" for the provider the organization already had (its own endpoint, or the platform's)."""
    __tablename__ = "ai_models"
    __table_args__ = (UniqueConstraint("org_id", "provider_id", "model_id", "kind", name="uq_ai_model"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    provider_id: str = Field(index=True)
    model_id: str  # the name the provider knows it by
    kind: str  # text | stt | tts
    label: str = ""
    enabled: bool = True
    user_selectable: bool = False  # text models only: members may pick it as their agent
    options: dict = json_field(dict)  # stt: {"language"}, tts: {"voice"}
    created_at: datetime = created_field()
__all__ = ["AiModel", "AiProvider", "OrgAiSettings"]
