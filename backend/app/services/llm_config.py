"""Per-organization model providers ("bring your own key"). Keys are encrypted with the KEK (crypto.py)."""
from __future__ import annotations

import threading
from typing import Any

import httpx
from sqlmodel import Session

from .. import crypto
from ..config import get_settings
from ..llm.client import LLMClient, build_client
from ..models import OrgAiSettings, OrgLlmConfig
from ..util import iso, utcnow
from . import ai_catalog, audit, outbound
from .errors import Invalid

PURPOSE = "llm-api-key"
_cache: dict[str, tuple[str, LLMClient]] = {}
_lock = threading.Lock()
http_factory = None  # tests replace this to observe outbound calls


def out(row: OrgLlmConfig | None) -> dict[str, Any]:
    if row is None:
        return {"configured": False, "provider": get_settings().llm_provider, "source": "platform"}
    return {"configured": True, "source": "organization", "provider": row.provider, "base_url": row.base_url,
            "model": row.model, "has_api_key": bool(row.api_key_enc), "updated_by": row.updated_by,
            "updated_at": iso(row.updated_at)}


def save(s: Session, org_id: str, actor_id: str, *, provider: str, base_url: str, model: str,
         api_key: str | None, ip: str | None = None) -> OrgLlmConfig:
    if provider not in ("openai", "ollama"):
        raise Invalid("provider must be openai or ollama")
    if not model.strip():
        raise Invalid("model is required")
    base_url = outbound.check_url(base_url)
    row = s.get(OrgLlmConfig, org_id) or OrgLlmConfig(org_id=org_id, provider=provider, base_url=base_url,
                                                      model=model, updated_by=actor_id)
    row.provider, row.base_url, row.model, row.updated_by, row.updated_at = provider, base_url, model.strip(), \
        actor_id, utcnow()
    if api_key is not None:  # None keeps the stored key; "" removes it
        row.api_key_enc = crypto.encrypt_secret(api_key, owner=org_id, purpose=PURPOSE) if api_key else None
    s.add(row)
    s.commit()
    forget(org_id)
    audit.record(org_id, "llm_provider_changed", actor_id, target_id=org_id,
                 payload={"provider": provider, "base_url": base_url, "model": row.model,
                          "api_key_changed": api_key is not None}, ip=ip)
    return row


def delete(s: Session, org_id: str, actor_id: str, ip: str | None = None) -> None:
    row = s.get(OrgLlmConfig, org_id)
    if row:
        s.delete(row)
        s.commit()
        forget(org_id)
        audit.record(org_id, "llm_provider_reset", actor_id, target_id=org_id, ip=ip)


def forget(org_id: str) -> None:
    with _lock:
        _cache.pop(org_id, None)


def _tuned(ai: OrgAiSettings | None) -> bool:
    return bool(ai and (ai.station_models or ai.temperature is not None or ai.timeout_seconds is not None))
def _adjusted(kind: str, url: str) -> str:
    """The address a chat client or harness calls: Ollama's OpenAI-compatible API lives under /v1."""
    return url.rstrip("/") + ("/v1" if kind == "ollama" and not url.rstrip("/").endswith("/v1") else "")
def _resolved_endpoint(r: ai_catalog.Resolved) -> dict[str, str]:
    return {"base_url": _adjusted(r.kind, r.base_url), "model": r.model, "api_key": r.api_key or "none"}
def endpoint_for(org_id: str, model_row_id: str | None = None) -> dict[str, str] | None:
    """The endpoint for a full agent (base_url, model, api_key), or None for the platform's. `model_row_id` is the model the
    person behind the agent chose; without one, the organization's choice for the "agent" station, then its default model."""
    from ..db import session_scope
    with session_scope() as s:
        row, ai = s.get(OrgLlmConfig, org_id), s.get(OrgAiSettings, org_id)
        station_ref = (ai.station_models if ai else {}).get("agent")
        for candidate in (model_row_id, ai_catalog.parse_ref(station_ref),
                          None if station_ref else (ai.default_text_model_id if ai else None)):
            if candidate:  # a model chosen for this agent is used, or the call fails: never another one in its place
                return _resolved_endpoint(ai_catalog.resolve(s, org_id, candidate))
    agent_model = (ai.station_models if ai else {}).get("agent")
    if row is None and not agent_model:
        return None
    st = get_settings()
    if row is not None:
        outbound.check_url(row.base_url)
        key = crypto.decrypt_secret(row.api_key_enc, owner=org_id, purpose=PURPOSE) if row.api_key_enc else "none"
        url, model, ollama = row.base_url, row.model, row.provider == "ollama"
    else:  # the platform's provider with the organization's own model for agents
        key, url, ollama = st.llm_api_key or "none", (st.ollama_host if st.llm_provider == "ollama" else st.llm_base_url), st.llm_provider == "ollama"
        model = st.ollama_model if ollama else st.llm_model
    return {"base_url": _adjusted("ollama" if ollama else "openai", url), "model": agent_model or model, "api_key": key}
def _legacy_client(org_id: str) -> LLMClient | None:
    """The client for an organization that has one provider of its own, or only chose models by name, or tuned the options."""
    from ..db import session_scope
    with session_scope() as s:
        row, ai = s.get(OrgLlmConfig, org_id), s.get(OrgAiSettings, org_id)
        if row is None and not _tuned(ai):
            return None
        own = [row.updated_at.isoformat(), row.base_url, row.model] if row else ["platform"]
        version = "|".join(own + [ai.updated_at.isoformat() if ai else "-"])
        with _lock:
            hit = _cache.get(org_id)
            if hit and hit[0] == version:
                return hit[1]
        base = get_settings()
        updates: dict[str, Any] = {}
        if row is not None:
            outbound.check_url(row.base_url)  # DNS may have changed since it was saved
            key = crypto.decrypt_secret(row.api_key_enc, owner=org_id, purpose=PURPOSE) if row.api_key_enc else ""
            blank = {f"llm_model_{st}": "" for st in ("proposal", "evidence", "objection", "card", "convergence")}
            updates = {"llm_provider": row.provider, "llm_base_url": row.base_url, "llm_api_key": key, "llm_model": row.model,
                       "ollama_host": row.base_url, "ollama_model": row.model, "station_models": {}, **blank}
        if ai is not None:
            updates["station_models"] = {**updates.get("station_models", {}),
                                         **{k: v for k, v in ai.station_models.items() if not ai_catalog.parse_ref(v)}}
            if ai.temperature is not None:
                updates["llm_temperature"] = ai.temperature
            if ai.timeout_seconds is not None:
                updates["llm_timeout"] = ai.timeout_seconds
        settings = base.model_copy(update=updates)
    http = http_factory() if http_factory else httpx.AsyncClient(timeout=settings.llm_timeout, follow_redirects=False)
    client = build_client(settings, http)
    with _lock:
        _cache[org_id] = (version, client)
    return client
_routed: dict[tuple, LLMClient] = {}
def _client_for_model(r: ai_catalog.Resolved, ai: OrgAiSettings | None) -> LLMClient:
    """A client for one catalog model on its provider, with the organization's options."""
    import hashlib
    base = get_settings()
    temperature = ai.temperature if ai and ai.temperature is not None else base.llm_temperature
    timeout = ai.timeout_seconds if ai and ai.timeout_seconds is not None else base.llm_timeout
    key = (r.provider_id, r.kind, r.base_url, hashlib.sha256(r.api_key.encode()).hexdigest()[:16], r.model, temperature, timeout)
    with _lock:
        hit = _routed.get(key)
    if hit is not None:
        return hit
    blank = {f"llm_model_{st}": "" for st in ("proposal", "evidence", "objection", "card", "convergence")}
    settings = base.model_copy(update={"llm_provider": r.kind, "llm_base_url": r.base_url, "llm_api_key": r.api_key, "llm_model": r.model,
                                       "ollama_host": r.base_url, "ollama_model": r.model, "station_models": {}, "llm_temperature": temperature,
                                       "llm_timeout": timeout, **blank})
    http = http_factory() if http_factory else httpx.AsyncClient(timeout=timeout, follow_redirects=False)
    client = build_client(settings, http)
    with _lock:
        if len(_routed) > 64:
            _routed.clear()
        _routed[key] = client
    return client
class RoutingClient(LLMClient):
    """Sends each call to the model it is meant for: the model a person chose for their agent (for an advocate station), else the
    organization's model for the station, else its default, else the provider the organization already had. A model that was
    chosen and is gone makes the call fail (`ModelUnavailable`), so the agent abstains and the room is told. Nothing else is used
    in its place."""
    provider = "routed"
    def __init__(self, org_id: str, platform: LLMClient | None):
        self.org_id, self.platform = org_id, platform
    def describe(self) -> dict:
        return {"provider": "routed", "org_id": self.org_id}
    def target(self, station: str) -> LLMClient:
        from ..db import session_scope
        from ..llm import choice, stations
        with session_scope() as s:
            ai = s.get(OrgAiSettings, self.org_id)
            wanted = choice.agent_model.get() if station in stations.ADVOCATES else None
            if wanted:
                return _client_for_model(ai_catalog.resolve(s, self.org_id, wanted), ai)
            own = (ai.station_models if ai else {}).get(station)
            if own and ai_catalog.parse_ref(own):
                return _client_for_model(ai_catalog.resolve(s, self.org_id, ai_catalog.parse_ref(own)), ai)
            if not own and ai and ai.default_text_model_id:
                return _client_for_model(ai_catalog.resolve(s, self.org_id, ai.default_text_model_id), ai)
        legacy = _legacy_client(self.org_id) or self.platform
        if legacy is None:
            raise ai_catalog.ModelUnavailable("No model provider is set up")
        return legacy
    async def structured(self, *, station, system, user, schema, offline):  # noqa: ANN001
        return await self.target(station).structured(station=station, system=system, user=user, schema=schema, offline=offline)
def client_for(org_id: str, platform: LLMClient | None = None) -> LLMClient | None:
    """The organization's own client, or None to use the platform default. With a model catalog in use, calls are routed (see
    `RoutingClient`); otherwise the organization's single provider and options, as before."""
    from ..db import session_scope
    with session_scope() as s:
        routed = ai_catalog.has_catalog(s, org_id)
    return RoutingClient(org_id, platform) if routed else _legacy_client(org_id)