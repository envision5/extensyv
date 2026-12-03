"""An organization's model and voice choices: a model for each station, model options, and the speech to text and text to
speech services voice mode uses. Everything left empty falls back to the platform's setting, and the screen says which one is in
force. API keys are encrypted with the KEK and never leave the server. The platform's own speech key is never sent to a host an
organization chose."""
from __future__ import annotations
import re
from typing import Any
from sqlmodel import Session
from .. import crypto
from ..config import get_settings
from ..llm import stations
from ..models import AiModel, OrgAiSettings, OrgLlmConfig
from ..util import iso, utcnow
from . import ai_catalog, audit, outbound
from .errors import Invalid
KEY_PURPOSE = {"stt": "speech-stt-key", "tts": "speech-tts-key"}
MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/@+-]{0,199}$")
VOICE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")
LANG = re.compile(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")
FIELDS = {"stt": ("base_url", "model", "language"), "tts": ("base_url", "model", "voice")}
def get(s: Session, org_id: str) -> OrgAiSettings | None:
    return s.get(OrgAiSettings, org_id)
# ----------------------------------------------------------------------------------------------- reading
def _platform_default_model(row: OrgLlmConfig | None) -> str:
    st = get_settings()
    return row.model if row else (st.ollama_model if st.llm_provider == "ollama" else st.llm_model)
def effective_model(org_id: str, station: str) -> str:
    """The model a station will use for this organization."""
    from ..db import session_scope
    with session_scope() as s:
        row, ai = s.get(OrgLlmConfig, org_id), get(s, org_id)
        own = (ai.station_models if ai else {}).get(station)
        cid = ai_catalog.parse_ref(own) or (None if own else (ai.default_text_model_id if ai else None))
        if cid:
            m = s.get(AiModel, cid)
            return m.model_id if m else "(model removed)"
        if own:
            return own
        return _platform_default_model(row) if row else get_settings().model_for(station)
def _speech_view(ai: OrgAiSettings | None, which: str) -> dict[str, Any]:
    st = get_settings()
    own = dict((ai.stt if which == "stt" else ai.tts) if ai else {})
    platform = {"base_url": st.speech_base_url, "model": st.speech_stt_model if which == "stt" else st.speech_tts_model,
                ("language" if which == "stt" else "voice"): "" if which == "stt" else st.speech_voice}
    on_platform = st.speech_provider == "openai"
    out: dict[str, Any] = {}
    for f in FIELDS[which]:
        out[f] = own.get(f) or (platform[f] if on_platform else "")
        out[f"{f}_custom"] = bool(own.get(f))
    out["has_api_key"] = bool(own.get("api_key_enc"))
    out["platform_available"] = on_platform and bool(st.speech_api_key)
    return out
def out(s: Session, org_id: str) -> dict[str, Any]:
    """What the administrator sees. Every station is listed, with the model it uses and whether that is the organization's own."""
    st = get_settings()
    row, ai = s.get(OrgLlmConfig, org_id), get(s, org_id)
    mine = ai.station_models if ai else {}
    chosen = s.get(AiModel, ai.default_text_model_id) if ai and ai.default_text_model_id else None
    default = chosen.model_id if chosen else _platform_default_model(row)
    listing = [{"name": x.name, "group": x.group, "model": mine.get(x.name, ""),
                "default": default if (row or chosen) else st.model_for(x.name)} for x in stations.STATIONS]
    return {
        "default_model": default, "provider": row.provider if row else st.llm_provider, "own_provider": row is not None,
        "default_text_model_id": ai.default_text_model_id if ai else None,
        "stations": listing, "groups": [g.id for g in stations.GROUPS],
        "temperature": ai.temperature if ai else None, "timeout_seconds": ai.timeout_seconds if ai else None,
        "platform": {"temperature": st.llm_temperature, "timeout_seconds": st.llm_timeout},
        "speech": {"enabled": ai.speech_enabled if ai else True, "platform_provider": st.speech_provider,
                   "stt_model_id": ai.stt_model_id if ai else None, "tts_model_id": ai.tts_model_id if ai else None,
                   "stt": _speech_view(ai, "stt"), "tts": _speech_view(ai, "tts")},
        "updated_by": ai.updated_by if ai else None, "updated_at": iso(ai.updated_at) if ai else None,
    }
# ----------------------------------------------------------------------------------------------- writing
def _model(value: Any, what: str) -> str:
    v = str(value or "").strip()
    if v and not MODEL.match(v):
        raise Invalid(f"{what}: a model name uses letters, digits and . _ : / @ + - only (up to 200)")
    return v
def _endpoint_changes(which: str, current: dict[str, Any], changes: dict[str, Any], org_id: str) -> dict[str, Any]:
    new = dict(current)
    for f in FIELDS[which]:
        if f not in changes:
            continue
        v = str(changes[f] or "").strip()
        if f == "base_url":
            v = outbound.check_url(v).rstrip("/") if v else ""
        elif f == "model":
            v = _model(v, which)
        elif f == "language" and v and not LANG.match(v):
            raise Invalid("language is a code such as en or es-MX")
        elif f == "voice" and v and not VOICE.match(v):
            raise Invalid("voice is a name such as alloy")
        if v:
            new[f] = v
        else:
            new.pop(f, None)
    if "api_key" in changes and changes["api_key"] is not None:  # None keeps the stored key; "" removes it
        if changes["api_key"]:
            new["api_key_enc"] = crypto.encrypt_secret(str(changes["api_key"]), owner=org_id, purpose=KEY_PURPOSE[which])
        else:
            new.pop("api_key_enc", None)
    return new
def save(s: Session, org_id: str, actor_id: str, changes: dict[str, Any], ip: str | None = None) -> OrgAiSettings:
    """Apply the fields present in `changes`. Present and empty clears; absent keeps."""
    known = {"station_models", "temperature", "timeout_seconds", "speech_enabled", "stt", "tts", "default_text_model_id", "stt_model_id", "tts_model_id"}
    if set(changes) - known:
        raise Invalid(f"Unknown settings: {sorted(set(changes) - known)}")
    row = get(s, org_id) or OrgAiSettings(org_id=org_id)
    summary: dict[str, Any] = {}
    if "station_models" in changes:
        models = {}
        for name, model in (changes["station_models"] or {}).items():
            if name not in stations.NAMES:
                raise Invalid(f"{name} is not a station that can have its own model")
            m = _model(model, name)
            if m and ai_catalog.parse_ref(m):  # a catalog model: it must exist, be on and be a text model
                ai_catalog.check_chosen(s, org_id, ai_catalog.parse_ref(m), "text")
            if m:
                models[name] = m
        row.station_models = models
        summary["station_models"] = models
    for key, low, high in (("temperature", 0.0, 2.0), ("timeout_seconds", 5.0, 600.0)):
        if key in changes:
            v = changes[key]
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high):
                raise Invalid(f"{key} must be between {low:g} and {high:g}, or empty for the platform's value")
            setattr(row, key, None if v is None else float(v))
            summary[key] = v
    for key, kind in (("default_text_model_id", "text"), ("stt_model_id", "stt"), ("tts_model_id", "tts")):
        if key in changes:
            setattr(row, key, ai_catalog.check_chosen(s, org_id, changes[key], kind))
            summary[key] = changes[key] or None
    if "speech_enabled" in changes:
        row.speech_enabled = bool(changes["speech_enabled"])
        summary["speech_enabled"] = row.speech_enabled
    for which in ("stt", "tts"):
        if which in changes:
            c = changes[which] or {}
            setattr(row, which, _endpoint_changes(which, getattr(row, which) or {}, c, org_id))
            summary[which] = {**{f: c[f] for f in FIELDS[which] if f in c}, **({"api_key_changed": True} if c.get("api_key") is not None else {})}
    row.updated_by, row.updated_at = actor_id, utcnow()
    s.add(row)
    s.commit()
    from . import llm_config
    llm_config.forget(org_id)
    audit.record(org_id, "ai_settings_changed", actor_id, target_id=org_id, payload=summary, ip=ip)
    return row
# ----------------------------------------------------------------------------------------------- speech, resolved for use
def _catalog_speech(s: Session, org_id: str, which: str, model_row_id: str | None) -> dict[str, Any] | None:
    """The endpoint of the speech model the administrator chose, or None when none was chosen. One that was chosen and is gone or switched
    off does not fall back to something else: that direction is off."""
    if not model_row_id:
        return None
    try:
        r = ai_catalog.resolve(s, org_id, model_row_id, kind=which)
    except ai_catalog.ModelUnavailable:
        return {"disabled": True}
    option = r.options.get("language" if which == "stt" else "voice", "")
    return {"base_url": r.base_url, "model": r.model, "api_key": r.api_key, ("language" if which == "stt" else "voice"): option}
def speech_for(org_id: str | None) -> dict[str, Any] | None:
    """Resolved voice settings: {"enabled", "stt": {...}, "tts": {...}} with keys decrypted, or None when the organization has
    set nothing. An organization's own address is checked again here, because DNS can change after it was saved."""
    if not org_id:
        return None
    from ..db import session_scope
    with session_scope() as s:
        ai = get(s, org_id)
        catalog = {w: _catalog_speech(s, org_id, w, getattr(ai, f"{w}_model_id", None)) if ai else None for w in ("stt", "tts")}
    if ai is None:
        return None
    out: dict[str, Any] = {"enabled": ai.speech_enabled}
    for which in ("stt", "tts"):
        if catalog[which] is not None:  # a model chosen from the catalog wins over the older single address
            out[which] = catalog[which]
            continue
        own = dict(getattr(ai, which) or {})
        if own.get("base_url"):
            outbound.check_url(own["base_url"])
        own["api_key"] = crypto.decrypt_secret(own["api_key_enc"], owner=org_id, purpose=KEY_PURPOSE[which]) if own.get("api_key_enc") else ""
        out[which] = own
    return out

# ----------------------------------------------------------------------------------------------- trying it
async def check_llm(rt: Any, org_id: str, station: str) -> dict[str, Any]:  # noqa: ANN401
    """One small call with the model this station would use, so an administrator can see the choice works before a decision
    depends on it. The answer says what happened; it never includes a key."""
    import time
    from pydantic import BaseModel
    from . import llm_config
    if station not in stations.NAMES:
        raise Invalid(f"{station} is not a station")
    class Pong(BaseModel):
        ok: bool = True
    client = llm_config.client_for(org_id, platform=rt.llm) or rt.llm
    model, provider = effective_model(org_id, station), getattr(client, "provider", "mock")
    if provider == "mock":
        return {"ok": True, "provider": "mock", "model": model, "ms": 0, "note": "The platform runs without a model, so nothing was called."}
    started = time.monotonic()
    try:
        await client.structured(station=station, system='Answer with the JSON object {"ok": true} and nothing else.', user="ping",
                                schema=Pong, offline=lambda: Pong())
    except Exception as e:  # noqa: BLE001 - the administrator is shown what went wrong
        return {"ok": False, "provider": provider, "model": model, "ms": round((time.monotonic() - started) * 1000), "error": f"{type(e).__name__}: {str(e)[:300]}"}
    return {"ok": True, "provider": provider, "model": model, "ms": round((time.monotonic() - started) * 1000)}
async def check_speech(org_id: str, which: str) -> dict[str, Any]:
    """Text to speech: say a short phrase. Speech to text: say it, then listen to what was said. Reports what came back."""
    import time
    from .. import speech
    if which not in ("stt", "tts"):
        raise Invalid("which is stt or tts")
    provider = speech.get_provider(org_id=org_id)
    if provider is None:
        return {"ok": False, "error": "Voice is off, or speech to text is not set up."}
    phrase = "Extensyv voice check."
    started = time.monotonic()
    try:
        audio, mime = await provider.synthesize(phrase)
        if which == "tts":
            return {"ok": True, "bytes": len(audio), "mime": mime, "ms": round((time.monotonic() - started) * 1000)}
        heard = await provider.transcribe(audio, mime)
    except speech.SpeechError as e:
        return {"ok": False, "error": str(e)[:300]}
    return {"ok": bool(heard.strip()), "heard": heard[:200], "ms": round((time.monotonic() - started) * 1000)}
async def check_model(rt: Any, org_id: str, model_row_id: str) -> dict[str, Any]:  # noqa: ANN401
    """Try one catalog model on its own provider: a small call for a text model, a spoken phrase for a text to speech model, and a
    spoken phrase heard again for a speech to text model. Says what happened; never shows a key."""
    import time
    from pydantic import BaseModel
    from .. import speech
    from ..db import session_scope
    from . import llm_config
    with session_scope() as s:
        row = s.get(AiModel, model_row_id)
        if row is None or row.org_id != org_id:
            raise Invalid("That model is not in this organization's catalog")
        kind = row.kind
        try:
            r = ai_catalog.resolve(s, org_id, model_row_id, kind=kind)
        except ai_catalog.ModelUnavailable as e:
            return {"ok": False, "error": str(e)}
        ai = get(s, org_id)
    started = time.monotonic()
    def took() -> int:
        return round((time.monotonic() - started) * 1000)
    if kind == "text":
        class Pong(BaseModel):
            ok: bool = True
        try:
            await llm_config._client_for_model(r, ai).structured(  # noqa: SLF001
                station="proposal", system='Answer with the JSON object {"ok": true} and nothing else.', user="ping", schema=Pong, offline=lambda: Pong())
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "provider": r.kind, "model": r.model, "ms": took(), "error": f"{type(e).__name__}: {str(e)[:300]}"}
        return {"ok": True, "provider": r.kind, "model": r.model, "ms": took()}
    phrase = "Extensyv voice check."
    own = speech.Endpoint(r.base_url, r.model, r.options.get("language" if kind == "stt" else "voice", ""), r.api_key)
    try:
        if kind == "tts":
            audio, mime = await speech.OpenAISpeech(None, own).synthesize(phrase)
            return {"ok": True, "model": r.model, "bytes": len(audio), "mime": mime, "ms": took()}
        speaker = speech.get_provider(org_id=org_id)  # a clip to listen to comes from the organization's own voice, if it has one
        if speaker is None or getattr(speaker, "tts", True) is None:
            return {"ok": False, "model": r.model, "error": "Choose a text to speech model first: it makes the clip this test listens to."}
        audio, mime = await speaker.synthesize(phrase)
        heard = await speech.OpenAISpeech(own, None).transcribe(audio, mime)
    except speech.SpeechError as e:
        return {"ok": False, "model": r.model, "error": str(e)[:300]}
    return {"ok": bool(heard.strip()), "model": r.model, "heard": heard[:200], "ms": took()}
