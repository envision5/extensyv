"""Speech: turning a spoken answer into text and a question into speech, for voice mode in prep.
A `SpeechProvider` does two things: `transcribe(audio) -> text` and `synthesize(text) -> audio`. The audio never leaves memory:
it is not written to disk or to the database. What the person said is kept as text, sealed with their key, like every other
answer. (A setting to retain recordings is not built; with none, nothing can be retained by mistake.)
Providers: `openai` (any OpenAI-compatible /audio/transcriptions and /audio/speech), `mock` (tests: the audio is the text),
`none` (voice mode is off and says so)."""
from __future__ import annotations
from collections.abc import Callable
from typing import NamedTuple, Protocol
import httpx
from ..config import Settings, get_settings
http_factory: Callable[[], httpx.AsyncClient] | None = None  # tests replace this
MAX_AUDIO_BYTES = 900_000  # about a minute of speech; the request limit is 1 MB
ALLOWED_MIME = ("audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav", "audio/x-wav", "audio/mock")
class SpeechError(RuntimeError):
    pass
class SpeechProvider(Protocol):
    name: str
    async def transcribe(self, audio: bytes, mime: str, language: str | None = None) -> str: ...
    async def synthesize(self, text: str, voice: str | None = None) -> tuple[bytes, str]: ...
class MockSpeech:
    """The audio is the text, and the reply 'audio' is the text with a marker, so tests can say what was heard."""
    name = "mock"
    async def transcribe(self, audio: bytes, mime: str, language: str | None = None) -> str:
        return audio.decode("utf-8", errors="ignore").strip()
    async def synthesize(self, text: str, voice: str | None = None) -> tuple[bytes, str]:
        return b"MOCKAUDIO:" + text.encode(), "audio/mock"
class Endpoint(NamedTuple):
    """One OpenAI-compatible speech service: where it is, what to ask for, and the key. `option` is the language for speech to
    text and the voice for text to speech."""
    base_url: str
    model: str
    option: str
    api_key: str
class OpenAISpeech:
    """Speech to text and text to speech are separate services: either can be missing, and they can be different providers."""
    name = "openai"
    def __init__(self, stt: Endpoint | None, tts: Endpoint | None, timeout: float = 60.0):
        self.stt, self.tts, self.timeout = stt, tts, timeout
    def _client(self) -> httpx.AsyncClient:
        return http_factory() if http_factory else httpx.AsyncClient(timeout=self.timeout, follow_redirects=False)
    @staticmethod
    def _headers(e: Endpoint) -> dict[str, str]:
        return {"Authorization": f"Bearer {e.api_key}"} if e.api_key else {}
    async def transcribe(self, audio: bytes, mime: str, language: str | None = None) -> str:
        if self.stt is None:
            raise SpeechError("Speech to text is not set up")
        e = self.stt
        data = {"model": e.model, **({"language": language or e.option} if (language or e.option) else {})}
        ext = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/mpeg": "mp3"}.get(mime.split(";")[0], "wav")
        try:
            async with self._client() as http:
                r = await http.post(f"{e.base_url.rstrip('/')}/audio/transcriptions", headers=self._headers(e),
                                    data=data, files={"file": (f"speech.{ext}", audio, mime)})
        except httpx.HTTPError as err:
            raise SpeechError(f"The speech service could not be reached ({type(err).__name__})") from err
        if r.status_code >= 300:
            raise SpeechError(f"The speech service answered HTTP {r.status_code}")
        try:
            return str(r.json().get("text", "")).strip()
        except ValueError as err:
            raise SpeechError("The speech service sent something unreadable") from err
    async def synthesize(self, text: str, voice: str | None = None) -> tuple[bytes, str]:
        if self.tts is None:
            raise SpeechError("Text to speech is not set up")
        e = self.tts
        body = {"model": e.model, "input": text[:3500], "voice": voice or e.option, "response_format": "mp3"}
        try:
            async with self._client() as http:
                r = await http.post(f"{e.base_url.rstrip('/')}/audio/speech", headers=self._headers(e), json=body)
        except httpx.HTTPError as err:
            raise SpeechError(f"The speech service could not be reached ({type(err).__name__})") from err
        if r.status_code >= 300:
            raise SpeechError(f"The speech service answered HTTP {r.status_code}")
        return r.content, "audio/mpeg"
def _local(url: str) -> bool:
    return "localhost" in url or "127.0.0.1" in url
def _endpoint(which: str, st: Settings, own: dict) -> Endpoint | None:
    """The platform's service for this direction with the organization's own choices laid over it. The platform's key goes only to
    the platform's own address, never to one an organization chose."""
    if own.get("disabled"):  # the model chosen for this direction is gone or switched off: nothing else stands in for it
        return None
    on_platform = st.speech_provider == "openai"
    p_url = st.speech_base_url if on_platform else ""
    p_model = (st.speech_stt_model if which == "stt" else st.speech_tts_model) if on_platform else ""
    p_option = "" if which == "stt" else (st.speech_voice if on_platform else "")
    option_key = "language" if which == "stt" else "voice"
    url = own.get("base_url") or p_url
    model = own.get("model") or p_model
    key = own.get("api_key") or (st.speech_api_key if url == p_url and on_platform else "")
    if not url or not model:
        return None
    if not (key or own.get("base_url") or _local(url)):  # the platform's address with no key to use is not a service
        return None
    return Endpoint(url, model, own.get(option_key) or p_option, key)
def get_provider(st: Settings | None = None, org_id: str | None = None) -> SpeechProvider | None:
    """The speech provider for an organization, or None when voice is off or the organization cannot hear. Voice mode needs
    speech to text; text to speech is optional (the text is always shown)."""
    st = st or get_settings()
    if st.speech_provider == "mock":
        return MockSpeech()
    from ..services import ai_settings
    mine = ai_settings.speech_for(org_id)
    if mine is not None and not mine["enabled"]:
        return None
    stt = _endpoint("stt", st, (mine or {}).get("stt", {}))
    if stt is None:
        return None
    return OpenAISpeech(stt, _endpoint("tts", st, (mine or {}).get("tts", {})), st.speech_timeout)
def status(st: Settings | None = None, org_id: str | None = None) -> dict[str, object]:
    p = get_provider(st, org_id)
    return {"configured": p is not None, "provider": p.name if p else None, "max_bytes": MAX_AUDIO_BYTES,
            "allowed": list(ALLOWED_MIME), "speaks": bool(p is not None and (getattr(p, "tts", True) is not None))}