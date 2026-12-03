"""Voice mode for prep: the person speaks, the assistant answers aloud. Speech is only a different way in and out of the same
conversation (`service.chat`): the answer is text from the moment it is transcribed, it goes through the same checks, and it
is stored the same way (sealed text). The audio itself is held in memory for the length of the request and nothing more.
Voice answers are refused until the person has been told how it works (`service.voice_notice`)."""
from __future__ import annotations
import base64
from typing import Any
from .. import speech
from ..runtime import Runtime
from ..services.errors import Conflict, Invalid
from . import service
def _provider(org_id: str) -> speech.SpeechProvider:
    p = speech.get_provider(org_id=org_id)
    if p is None:
        raise Conflict("Voice is not set up on this server. You can type your answers instead.")
    return p
def _check_audio(audio: bytes, mime: str) -> None:
    base = (mime or "").split(";")[0].strip().lower()
    if base not in speech.ALLOWED_MIME:
        raise Invalid("That is not an audio recording")
    if not audio:
        raise Invalid("The recording is empty")
    if len(audio) > speech.MAX_AUDIO_BYTES:
        raise Invalid("The recording is too long: keep each answer under a minute")
async def _speak(provider: speech.SpeechProvider, text: str) -> dict[str, Any]:
    try:
        data, mime = await provider.synthesize(text)
    except speech.SpeechError as e:  # the text is still shown: voice failing never blocks the conversation
        return {"audio": None, "mime": None, "speech_error": str(e)}
    return {"audio": base64.b64encode(data).decode(), "mime": mime, "speech_error": None}
async def turn(rt: Runtime, org_id: str, extensyv_id: str, user_id: str, audio: bytes, mime: str) -> dict[str, Any]:
    """One spoken answer in, one spoken question out."""
    provider = _provider(org_id)
    if not service.voice_ready(org_id, extensyv_id, user_id):
        raise Conflict("Voice needs your go-ahead first: say that you understand how it works")
    _check_audio(audio, mime)
    try:
        text = await provider.transcribe(audio, mime)
    except speech.SpeechError as e:
        raise Conflict(f"I could not turn that into text: {e}. You can type instead.") from e
    if not text.strip():
        raise Invalid("I could not hear anything. Try again, a little closer to the microphone.")
    result = await service.chat(rt, org_id, extensyv_id, user_id, text, via="voice")
    return {"transcript": text, "reply": result["reply"], "answered": result["answered"], "done": result["done"],
            "session": result["session"], **await _speak(provider, result["reply"])}
async def ask(org_id: str, extensyv_id: str, user_id: str) -> dict[str, Any]:
    """Read the current question aloud (the first thing in a voice session)."""
    provider = _provider(org_id)
    if not service.voice_ready(org_id, extensyv_id, user_id):
        raise Conflict("Voice needs your go-ahead first: say that you understand how it works")
    text = service.current_question_text(org_id, extensyv_id, user_id)
    if text is None:
        return {"text": "", "audio": None, "mime": None, "speech_error": None}
    return {"text": text, **await _speak(provider, text)}
