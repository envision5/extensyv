"""The organization's model catalog: the providers it uses, the models its administrator picked from what each provider reports,
and which of them members may choose for their own agent.

- A provider is any OpenAI-compatible API or an Ollama server. Its key is encrypted and never returned. Its address passes the
  outbound check when saved and again at use.
- Models are not typed in: they come from the provider's own list (`discover`), and the administrator keeps the ones to offer.
  A model is for text, for speech to text or for text to speech.
- "default" stands for the provider the organization already had: its own endpoint (Admin, Model provider) or the platform's.
- A model that is chosen for something can be switched off but not removed, and an agent whose model is gone does not quietly
  use another: the call fails and the agent abstains."""
from __future__ import annotations
import re
from dataclasses import dataclass
from typing import Any
import httpx
from sqlmodel import Session, select
from .. import crypto
from ..config import get_settings
from ..llm.client import LLMError
from ..models import AiModel, AiProvider, Mandate, Extensyv, OrgAiSettings, OrgLlmConfig
from ..util import iso, utcnow
from . import audit, outbound
from .errors import Conflict, Invalid, NotFound
DEFAULT = "default"
KEY_PURPOSE = "ai-provider-key"
KINDS = ("text", "stt", "tts")
PROVIDER_KINDS = ("openai", "ollama")
CATALOG_PREFIX = "catalog:"
MAX_DISCOVERED = 500
http_factory = None  # tests replace this
class ModelUnavailable(LLMError):
    """The model chosen for something is gone or switched off. Nothing else is used in its place."""
@dataclass(frozen=True)
class Resolved:
    model_row_id: str | None
    provider_id: str
    provider_name: str
    kind: str  # openai | ollama
    base_url: str
    api_key: str
    model: str
    label: str
    options: dict
def classify(model_id: str) -> str:
    """What a provider's model is probably for: text, stt, tts or other (embeddings, images and the like). A hint: the
    administrator decides."""
    m = model_id.lower()
    if re.search(r"whisper|transcribe|speech-to-text|(^|[-_/.:])stt([-_/.:]|$)|parakeet|voxtral|(^|[-_/.:])asr([-_/.:]|$)", m):
        return "stt"
    if re.search(r"(^|[-_/.:])tts([-_/.:]|$)|text-to-speech|kokoro|piper|(^|[-_/.:])bark([-_/.:]|$)|elevenlabs|speech(?!-to)", m):
        return "tts"
    if re.search(r"embed|moderation|dall-e|image|rerank|guard|davinci|babbage|clip|sdxl|stable-diffusion|flux", m):
        return "other"
    return "text"
def ref(model_row_id: str) -> str:
    return CATALOG_PREFIX + model_row_id
def parse_ref(value: str | None) -> str | None:
    """The catalog id inside "catalog:<id>", or None for anything else (an older plain model name)."""
    return value[len(CATALOG_PREFIX):] if value and value.startswith(CATALOG_PREFIX) else None
# ----------------------------------------------------------------------------------------------- endpoints
def _normalise_url(kind: str, url: str) -> str:
    url = outbound.check_url(url).rstrip("/")
    if kind == "ollama" and url.endswith("/v1"):
        url = url[:-3]  # Ollama's own API is at the root
    return url
def default_endpoint(s: Session, org_id: str) -> tuple[str, str, str, str] | None:
    """(name, kind, base_url, api_key) of the provider the organization already had, or None when there is none to call."""
    st = get_settings()
    row = s.get(OrgLlmConfig, org_id)
    if row is not None:
        outbound.check_url(row.base_url)
        key = crypto.decrypt_secret(row.api_key_enc, owner=org_id, purpose="llm-api-key") if row.api_key_enc else ""
        return "Organization provider", row.provider, row.base_url, key
    if st.llm_provider == "openai":
        return "Platform provider", "openai", st.llm_base_url, st.llm_api_key
    if st.llm_provider == "ollama":
        return "Platform provider", "ollama", st.ollama_host, ""
    return None
def provider_endpoint(s: Session, org_id: str, provider_id: str) -> tuple[str, str, str, str]:
    """(name, kind, base_url, api_key), key decrypted. Raises ModelUnavailable when the provider is gone or switched off."""
    if provider_id == DEFAULT:
        found = default_endpoint(s, org_id)
        if found is None:
            raise ModelUnavailable("There is no default model provider")
        return found
    p = s.get(AiProvider, provider_id)
    if p is None or p.org_id != org_id or not p.enabled:
        raise ModelUnavailable("The provider of this model is gone or switched off")
    outbound.check_url(p.base_url)  # DNS may have changed since it was saved
    key = crypto.decrypt_secret(p.api_key_enc, owner=org_id, purpose=KEY_PURPOSE) if p.api_key_enc else ""
    return p.name, p.kind, p.base_url, key
def resolve(s: Session, org_id: str, model_row_id: str, *, kind: str = "text") -> Resolved:
    """The endpoint, model and key for a catalog model. Raises ModelUnavailable if it is gone, switched off, or not of this kind."""
    row = s.get(AiModel, model_row_id)
    if row is None or row.org_id != org_id or not row.enabled or row.kind != kind:
        raise ModelUnavailable("The model chosen for this is no longer available")
    name, pkind, url, key = provider_endpoint(s, org_id, row.provider_id)
    return Resolved(row.id, row.provider_id, name, pkind, url, key, row.model_id, row.label or row.model_id, dict(row.options or {}))
# ----------------------------------------------------------------------------------------------- reading
def provider_out(p: AiProvider) -> dict[str, Any]:
    return {"id": p.id, "name": p.name, "kind": p.kind, "base_url": p.base_url, "has_api_key": bool(p.api_key_enc), "enabled": p.enabled,
            "editable": True, "models_checked_at": iso(p.models_checked_at), "discovered": len(p.models_cache or [])}
def default_out(s: Session, org_id: str) -> dict[str, Any]:
    found = default_endpoint(s, org_id)
    own = s.get(OrgLlmConfig, org_id) is not None
    name, kind, url, key = found if found else ("No default provider", "openai", "", "")
    return {"id": DEFAULT, "name": name, "kind": kind, "base_url": url, "has_api_key": bool(key), "enabled": found is not None,
            "editable": False, "own": own, "models_checked_at": None, "discovered": 0}
def model_out(m: AiModel, providers: dict[str, str], usage: dict[str, int]) -> dict[str, Any]:
    return {"id": m.id, "provider_id": m.provider_id, "provider_name": providers.get(m.provider_id, "(removed)"), "model_id": m.model_id,
            "kind": m.kind, "label": m.label or m.model_id, "enabled": m.enabled, "user_selectable": m.user_selectable,
            "options": m.options or {}, "in_use": usage.get(m.id, 0)}
def usage(s: Session, org_id: str) -> dict[str, int]:
    """How many things point at each model: members' agents in Extensyvs that are not closed, and the organization's own choices."""
    counts: dict[str, int] = {}
    rows = s.exec(select(Mandate.agent_model_id).join(Extensyv, Extensyv.id == Mandate.extensyv_id)
                  .where(Extensyv.org_id == org_id, Extensyv.status != "closed", Mandate.agent_model_id.is_not(None))).all()
    for mid in rows:
        counts[mid] = counts.get(mid, 0) + 1
    ai = s.get(OrgAiSettings, org_id)
    if ai:
        chosen = [ai.default_text_model_id, ai.stt_model_id, ai.tts_model_id, *[parse_ref(v) for v in (ai.station_models or {}).values()]]
        for mid in filter(None, chosen):
            counts[mid] = counts.get(mid, 0) + 1
    return counts
def providers_out(s: Session, org_id: str) -> list[dict[str, Any]]:
    rows = s.exec(select(AiProvider).where(AiProvider.org_id == org_id).order_by(AiProvider.created_at)).all()
    return [default_out(s, org_id), *[provider_out(p) for p in rows]]
def catalog_out(s: Session, org_id: str) -> list[dict[str, Any]]:
    names = {p.id: p.name for p in s.exec(select(AiProvider).where(AiProvider.org_id == org_id)).all()}
    names[DEFAULT] = (default_endpoint(s, org_id) or ("Default provider",))[0]
    counts = usage(s, org_id)
    rows = list(s.exec(select(AiModel).where(AiModel.org_id == org_id).order_by(AiModel.created_at)).all())
    rows.sort(key=lambda m: KINDS.index(m.kind))  # text, then speech to text, then text to speech; each in the order added
    return [model_out(m, names, counts) for m in rows]
def selectable(s: Session, org_id: str) -> list[dict[str, Any]]:
    """The text models a member may choose for their agent: switched on, offered to members, and their provider switched on."""
    off = {p.id for p in s.exec(select(AiProvider).where(AiProvider.org_id == org_id, AiProvider.enabled == False)).all()}  # noqa: E712
    names = {p.id: p.name for p in s.exec(select(AiProvider).where(AiProvider.org_id == org_id)).all()}
    names[DEFAULT] = (default_endpoint(s, org_id) or ("Default provider",))[0]
    rows = s.exec(select(AiModel).where(AiModel.org_id == org_id, AiModel.kind == "text", AiModel.enabled == True,  # noqa: E712
                                        AiModel.user_selectable == True).order_by(AiModel.created_at)).all()  # noqa: E712
    return [{"id": m.id, "label": m.label or m.model_id, "model_id": m.model_id, "provider_name": names.get(m.provider_id, "")}
            for m in rows if m.provider_id not in off and (m.provider_id != DEFAULT or default_endpoint(s, org_id) is not None)]
def check_selectable(s: Session, org_id: str, model_row_id: str | None) -> str | None:
    """A member's pick, checked: None for the organization's default, otherwise a model offered to members right now."""
    if not model_row_id:
        return None
    if model_row_id not in {m["id"] for m in selectable(s, org_id)}:
        raise Invalid("That model is not offered to members. Pick one from the list, or the organization's default.")
    return model_row_id
def has_catalog(s: Session, org_id: str) -> bool:
    ai = s.get(OrgAiSettings, org_id)
    if ai and (ai.default_text_model_id or any(parse_ref(v) for v in (ai.station_models or {}).values())):
        return True
    return s.exec(select(AiModel.id).where(AiModel.org_id == org_id, AiModel.kind == "text").limit(1)).first() is not None
# ----------------------------------------------------------------------------------------------- finding what a provider has
async def fetch_models(kind: str, base_url: str, api_key: str) -> list[dict[str, str]]:
    """Ask a provider what models it has. The answer is the provider's own; nothing is invented or assumed."""
    url = _normalise_url(kind, base_url)
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        async with (http_factory() if http_factory else httpx.AsyncClient(timeout=15.0, follow_redirects=False)) as http:
            if kind == "ollama":
                r = await http.get(url + "/api/tags", headers=headers)
                names = [str(m.get("name") or m.get("model") or "") for m in (r.json().get("models") or [])] if r.status_code < 300 else []
            else:
                r = await http.get(url.rstrip("/") + "/models", headers=headers)
                body = r.json() if r.status_code < 300 else {}
                data = body.get("data", body.get("models", [])) if isinstance(body, dict) else body
                names = [str(m.get("id") or m.get("name") or "") if isinstance(m, dict) else str(m) for m in (data or [])]
    except (httpx.HTTPError, ValueError) as e:
        raise Invalid(f"The provider could not be reached or sent something unreadable ({type(e).__name__})") from e
    if r.status_code in (401, 403):
        raise Invalid("The provider refused the key (HTTP " + str(r.status_code) + ")")
    if r.status_code >= 300:
        raise Invalid(f"The provider answered HTTP {r.status_code} when asked for its models")
    seen: list[str] = []
    for n in names:
        n = n.strip().removeprefix("models/")
        if n and n not in seen:
            seen.append(n)
    return [{"id": n, "kind": classify(n)} for n in sorted(seen)[:MAX_DISCOVERED]]
async def discover(s: Session, org_id: str, provider_id: str) -> list[dict[str, Any]]:
    """The provider's models, each with the kind it probably is and whether it is already in the catalog."""
    if provider_id == DEFAULT:
        _, kind, url, key = provider_endpoint(s, org_id, DEFAULT)
        found = await fetch_models(kind, url, key)
    else:
        p = _own_provider(s, org_id, provider_id)
        _, kind, url, key = provider_endpoint(s, org_id, provider_id)
        found = await fetch_models(kind, url, key)
        p.models_cache, p.models_checked_at = found, utcnow()
        s.add(p)
        s.commit()
    have = {(m.model_id, m.kind) for m in s.exec(select(AiModel).where(AiModel.org_id == org_id, AiModel.provider_id == provider_id)).all()}
    return [{**m, "added": [k for k in KINDS if (m["id"], k) in have]} for m in found]
# ----------------------------------------------------------------------------------------------- providers
def _own_provider(s: Session, org_id: str, provider_id: str) -> AiProvider:
    p = s.get(AiProvider, provider_id)
    if p is None or p.org_id != org_id:
        raise NotFound("Provider not found")
    return p
def _name(value: str) -> str:
    v = (value or "").strip()
    if not v or len(v) > 80:
        raise Invalid("A provider needs a name of up to 80 characters")
    return v
def create_provider(s: Session, org_id: str, actor_id: str, *, name: str, kind: str, base_url: str, api_key: str | None,
                    ip: str | None = None) -> AiProvider:
    if kind not in PROVIDER_KINDS:
        raise Invalid(f"kind must be one of {list(PROVIDER_KINDS)}")
    if len(s.exec(select(AiProvider.id).where(AiProvider.org_id == org_id)).all()) >= 20:
        raise Conflict("An organization can have up to 20 providers")
    p = AiProvider(org_id=org_id, name=_name(name), kind=kind, base_url=_normalise_url(kind, base_url), updated_by=actor_id,
                   api_key_enc=crypto.encrypt_secret(api_key, owner=org_id, purpose=KEY_PURPOSE) if api_key else None)
    s.add(p)
    s.commit()
    audit.record(org_id, "ai_provider_added", actor_id, target_id=p.id, payload={"name": p.name, "kind": kind, "base_url": p.base_url,
                                                                               "has_api_key": bool(api_key)}, ip=ip)
    return p
def update_provider(s: Session, org_id: str, actor_id: str, provider_id: str, changes: dict[str, Any], ip: str | None = None) -> AiProvider:
    p = _own_provider(s, org_id, provider_id)
    summary: dict[str, Any] = {}
    if "name" in changes:
        p.name = summary["name"] = _name(changes["name"])
    if "base_url" in changes:
        p.base_url = summary["base_url"] = _normalise_url(p.kind, changes["base_url"])
        p.models_cache, p.models_checked_at = [], None  # a different address is a different list
    if "enabled" in changes:
        p.enabled = summary["enabled"] = bool(changes["enabled"])
    if changes.get("api_key") is not None:  # None keeps the stored key; "" removes it
        p.api_key_enc = crypto.encrypt_secret(changes["api_key"], owner=org_id, purpose=KEY_PURPOSE) if changes["api_key"] else None
        summary["api_key_changed"] = True
    p.updated_by, p.updated_at = actor_id, utcnow()
    s.add(p)
    s.commit()
    audit.record(org_id, "ai_provider_changed", actor_id, target_id=p.id, payload=summary, ip=ip)
    return p
def delete_provider(s: Session, org_id: str, actor_id: str, provider_id: str, ip: str | None = None) -> None:
    p = _own_provider(s, org_id, provider_id)
    counts = usage(s, org_id)
    models = s.exec(select(AiModel).where(AiModel.org_id == org_id, AiModel.provider_id == provider_id)).all()
    busy = [m for m in models if counts.get(m.id)]
    if busy:
        raise Conflict(f"{len(busy)} of this provider's models are in use. Switch the provider off, or move what uses them first.")
    for m in models:
        s.delete(m)
    s.delete(p)
    s.commit()
    audit.record(org_id, "ai_provider_removed", actor_id, target_id=provider_id, payload={"name": p.name, "models_removed": len(models)}, ip=ip)
# ----------------------------------------------------------------------------------------------- models
MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/@+-]{0,199}$")
LANG = re.compile(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")
VOICE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")
def _options(kind: str, options: dict[str, Any] | None) -> dict[str, Any]:
    o = options or {}
    if kind == "stt" and o.get("language"):
        if not LANG.match(str(o["language"])):
            raise Invalid("language is a code such as en or es-MX")
        return {"language": str(o["language"])}
    if kind == "tts" and o.get("voice"):
        if not VOICE.match(str(o["voice"])):
            raise Invalid("voice is a name such as alloy, without spaces")
        return {"voice": str(o["voice"])}
    return {}
def add_models(s: Session, org_id: str, actor_id: str, provider_id: str, items: list[dict[str, Any]], ip: str | None = None) -> list[AiModel]:
    """Keep models from a provider's list. Each item: model_id, kind, and optionally label, user_selectable, options."""
    if provider_id != DEFAULT:
        _own_provider(s, org_id, provider_id)
    elif default_endpoint(s, org_id) is None:
        raise Invalid("There is no default provider to take models from")
    if not items or len(items) > 200:
        raise Invalid("Give between 1 and 200 models")
    made: list[AiModel] = []
    for it in items:
        mid, kind = str(it.get("model_id", "")).strip(), it.get("kind")
        if not MODEL_NAME.match(mid):
            raise Invalid(f"{mid or '(empty)'}: a model name uses letters, digits and . _ : / @ + - only")
        if kind not in KINDS:
            raise Invalid(f"kind must be one of {list(KINDS)}")
        existing = s.exec(select(AiModel).where(AiModel.org_id == org_id, AiModel.provider_id == provider_id,
                                                AiModel.model_id == mid, AiModel.kind == kind)).first()
        if existing is not None:
            made.append(existing)
            continue
        m = AiModel(org_id=org_id, provider_id=provider_id, model_id=mid, kind=kind, label=str(it.get("label") or "").strip()[:80],
                    user_selectable=bool(it.get("user_selectable", False)) and kind == "text", options=_options(kind, it.get("options")))
        s.add(m)
        made.append(m)
    s.commit()
    audit.record(org_id, "ai_models_added", actor_id, target_id=provider_id,
                 payload={"models": [{"model": m.model_id, "kind": m.kind} for m in made][:50]}, ip=ip)
    return made
def _model(s: Session, org_id: str, model_row_id: str) -> AiModel:
    m = s.get(AiModel, model_row_id)
    if m is None or m.org_id != org_id:
        raise NotFound("Model not found")
    return m
def update_model(s: Session, org_id: str, actor_id: str, model_row_id: str, changes: dict[str, Any], ip: str | None = None) -> AiModel:
    m = _model(s, org_id, model_row_id)
    summary: dict[str, Any] = {"model": m.model_id}
    if "label" in changes:
        m.label = summary["label"] = str(changes["label"] or "").strip()[:80]
    if "enabled" in changes:
        m.enabled = summary["enabled"] = bool(changes["enabled"])
    if "user_selectable" in changes:
        if changes["user_selectable"] and m.kind != "text":
            raise Invalid("Only text models can be offered to members as their agent")
        m.user_selectable = summary["user_selectable"] = bool(changes["user_selectable"])
    if "options" in changes:
        m.options = summary["options"] = _options(m.kind, changes["options"])
    s.add(m)
    s.commit()
    audit.record(org_id, "ai_model_changed", actor_id, target_id=m.id, payload=summary, ip=ip)
    return m
def delete_model(s: Session, org_id: str, actor_id: str, model_row_id: str, ip: str | None = None) -> None:
    m = _model(s, org_id, model_row_id)
    n = usage(s, org_id).get(m.id, 0)
    if n:
        raise Conflict(f"{n} agent(s) or settings use this model. Switch it off instead, or move them first.")
    s.delete(m)
    s.commit()
    audit.record(org_id, "ai_model_removed", actor_id, target_id=model_row_id, payload={"model": m.model_id, "kind": m.kind}, ip=ip)
def check_chosen(s: Session, org_id: str, model_row_id: str | None, kind: str) -> str | None:
    """A model an administrator assigns (a default, a station, speech): it must exist, be on and be of the right kind."""
    if not model_row_id:
        return None
    m = s.get(AiModel, model_row_id)
    if m is None or m.org_id != org_id or m.kind != kind:
        raise Invalid(f"That is not a {kind} model in this organization's catalog")
    if not m.enabled:
        raise Invalid("That model is switched off")
    return model_row_id
