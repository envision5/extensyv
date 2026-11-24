"""Per-organization model providers ("bring your own key"). Keys are encrypted with the KEK (crypto.py)."""
from __future__ import annotations

import threading
from typing import Any

import httpx
from sqlmodel import Session

from .. import crypto
from ..config import get_settings
from ..llm.client import LLMClient, build_client
from ..models import OrgLlmConfig
from ..util import iso, utcnow
from . import audit, outbound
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


def endpoint_for(org_id: str) -> dict[str, str] | None:
    """The organization's own endpoint for agent harnesses (base_url, model, api_key), or None for the platform's."""
    from ..db import session_scope
    with session_scope() as s:
        row = s.get(OrgLlmConfig, org_id)
        if row is None:
            return None
        outbound.check_url(row.base_url)
        key = crypto.decrypt_secret(row.api_key_enc, owner=org_id, purpose=PURPOSE) if row.api_key_enc else "none"
        base = row.base_url.rstrip("/") + ("/v1" if row.provider == "ollama" and not row.base_url.rstrip("/").endswith("/v1") else "")
        return {"base_url": base, "model": row.model, "api_key": key}


def client_for(org_id: str) -> LLMClient | None:
    """The organization's own client, or None to use the platform default."""
    from ..db import session_scope
    with session_scope() as s:
        row = s.get(OrgLlmConfig, org_id)
        if row is None:
            return None
        version = f"{row.updated_at.isoformat()}|{row.base_url}|{row.model}"
        with _lock:
            hit = _cache.get(org_id)
            if hit and hit[0] == version:
                return hit[1]
        outbound.check_url(row.base_url)  # DNS may have changed since it was saved
        key = crypto.decrypt_secret(row.api_key_enc, owner=org_id, purpose=PURPOSE) if row.api_key_enc else ""
        base = get_settings()
        overrides = {f"llm_model_{st}": "" for st in ("proposal", "evidence", "objection", "card", "convergence")}
        settings = base.model_copy(update={"llm_provider": row.provider, "llm_base_url": row.base_url,
                                           "llm_api_key": key, "llm_model": row.model, "ollama_host": row.base_url,
                                           "ollama_model": row.model, **overrides})
    http = http_factory() if http_factory else httpx.AsyncClient(timeout=settings.llm_timeout,
                                                                 follow_redirects=False)
    client = build_client(settings, http)
    with _lock:
        _cache[org_id] = (version, client)
    return client
