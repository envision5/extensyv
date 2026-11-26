"""WhatsApp, SMS and voice through Twilio. One provider, three channels: the same account, the same signature check,
the same inbound webhook. Nothing here knows about pings: it sends text, places a call and verifies a request."""
from __future__ import annotations
import base64
import hashlib
import hmac
from collections.abc import Callable
from typing import Any
from xml.sax.saxutils import escape
import httpx
from ..config import Settings
from ..services.errors import Invalid
http_factory: Callable[[], httpx.AsyncClient] | None = None  # tests replace this
class TwilioError(RuntimeError):
    def __init__(self, message: str, status: int = 0, retryable: bool = False):
        super().__init__(message)
        self.status, self.retryable = status, retryable
def _client() -> httpx.AsyncClient:
    return http_factory() if http_factory else httpx.AsyncClient(timeout=20, follow_redirects=False)
def _from(st: Settings, kind: str) -> str:
    number = {"whatsapp": st.twilio_from_whatsapp, "sms": st.twilio_from_sms, "voice": st.twilio_from_voice}[kind]
    if not (st.twilio_account_sid and st.twilio_auth_token and number):
        raise TwilioError(f"{kind} is not configured on this server")
    return f"whatsapp:{number}" if kind == "whatsapp" else number
def _to(kind: str, number: str) -> str:
    return f"whatsapp:{number}" if kind == "whatsapp" else number
async def _post(st: Settings, path: str, data: dict[str, str]) -> dict[str, Any]:
    url = f"{st.twilio_api_url.rstrip('/')}/Accounts/{st.twilio_account_sid}/{path}"
    try:
        async with _client() as http:
            r = await http.post(url, data=data, auth=(st.twilio_account_sid, st.twilio_auth_token))
    except httpx.HTTPError as e:
        raise TwilioError(f"Twilio could not be reached: {type(e).__name__}", retryable=True) from e
    if r.status_code >= 300:
        try:
            msg = r.json().get("message", "")
        except ValueError:
            msg = ""
        raise TwilioError(f"Twilio answered HTTP {r.status_code}: {msg}"[:300], r.status_code, r.status_code >= 500)
    return r.json()
async def send_message(st: Settings, kind: str, to: str, body: str, status_callback: str | None = None) -> str:
    """Send a WhatsApp or SMS message. Returns Twilio's message sid."""
    data = {"From": _from(st, kind), "To": _to(kind, to), "Body": body[:1500]}
    if status_callback:
        data["StatusCallback"] = status_callback
    return str((await _post(st, "Messages.json", data)).get("sid", ""))
async def place_call(st: Settings, to: str, say: str, status_callback: str | None = None) -> str:
    """Call a number and read `say`. The call only informs: it takes no answer."""
    twiml = f"<Response><Say>{escape(say)}</Say><Pause length=\"1\"/><Say>{escape(say)}</Say></Response>"
    data = {"From": _from(st, "voice"), "To": to, "Twiml": twiml}
    if status_callback:
        data["StatusCallback"] = status_callback
    return str((await _post(st, "Calls.json", data)).get("sid", ""))
def signature(auth_token: str, url: str, params: dict[str, str]) -> str:
    """X-Twilio-Signature: base64(HMAC-SHA1(token, url + each POST parameter name and value, sorted by name))."""
    payload = url + "".join(f"{k}{params[k]}" for k in sorted(params))
    return base64.b64encode(hmac.new(auth_token.encode(), payload.encode(), hashlib.sha1).digest()).decode()  # noqa: S324
def verify_signature(st: Settings, url: str, params: dict[str, str], header: str | None) -> bool:
    if not st.twilio_auth_token or not header:
        return False
    return hmac.compare_digest(signature(st.twilio_auth_token, url, params), header)
def parse_inbound(params: dict[str, str]) -> tuple[str, str, str]:
    """(kind, sender number, text) of an inbound message."""
    sender = params.get("From", "")
    kind = "whatsapp" if sender.startswith("whatsapp:") else "sms"
    number = sender.removeprefix("whatsapp:")
    if not number.startswith("+"):
        raise Invalid("Unknown sender")
    return kind, number, (params.get("Body") or "").strip()
def twiml_reply(text: str) -> str:
    return f"<?xml version=\"1.0\" encoding=\"UTF-8\"?><Response><Message>{escape(text)}</Message></Response>"
