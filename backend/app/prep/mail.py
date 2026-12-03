"""Mail for prep: read-only, only when the person connected it and opted in for this Extensyv, and only what a search for the
Extensyv's topic returns (sender, subject, date and the provider's short preview). Message bodies are never fetched. What was
found is kept in the person's own sealed session and deleted with it; turning mail off removes it at once."""
from __future__ import annotations
import logging
from typing import Any
from sqlmodel import Session
from ..config import get_settings
from ..integrations import connections, providers
from ..integrations import http as ihttp
from ..models import IntegrationConnection
from ..services.errors import Conflict
log = logging.getLogger("extensyv.prep")
MAX_MESSAGES = 5
PROVIDERS = ("google", "microsoft")
def mail_connection(s: Session, org_id: str, user_id: str) -> IntegrationConnection | None:
    """The person's own connection that has been granted mail access, if any."""
    for p in PROVIDERS:
        conn = connections.active(s, org_id, p, user_id)
        if conn is not None and has_mail_access(conn):
            return conn
    return None
def has_mail_access(conn: IntegrationConnection) -> bool:
    wanted = providers.mail_scopes(conn.provider)
    return bool(wanted) and all(any(w.lower() == have.lower() or have.lower().endswith("/" + w.lower().rsplit("/", 1)[-1])
                                    for have in conn.scopes or []) for w in wanted)
def can_connect() -> list[str]:
    """Providers this server could ask for mail access from."""
    return [p for p in PROVIDERS if providers.configured(p) and providers.mail_scopes(p)]
def search_text(brief: dict[str, Any]) -> str:
    decisions = brief.get("decisions") or []
    return (decisions[0]["title"] if decisions else brief["extensyv"]["title"])[:120]
async def fetch(conn_id: str, provider: str, query: str, limit: int = MAX_MESSAGES) -> list[dict[str, Any]]:
    """Messages about `query`: id, subject, sender, date and a short preview."""
    st = get_settings()
    try:
        token = await connections.access_token(conn_id)
        if provider == "google":
            base = f"{st.google_api_url.rstrip('/')}/gmail/v1/users/me/messages"
            listing = await ihttp.call("google", "GET", base, token=token, params={"q": query, "maxResults": limit})
            out = []
            for m in (listing.get("messages") or [])[:limit]:
                full = await ihttp.call("google", "GET", f"{base}/{m['id']}", token=token, params=[
                    ("format", "metadata"), ("metadataHeaders", "Subject"), ("metadataHeaders", "From"), ("metadataHeaders", "Date")])
                hdr = {h["name"].lower(): h["value"] for h in full.get("payload", {}).get("headers", [])}
                out.append({"id": f"mail:google:{m['id']}", "kind": "mail", "title": hdr.get("subject", "(no subject)")[:160],
                            "from": hdr.get("from", "")[:120], "date": hdr.get("date", ""), "excerpt": str(full.get("snippet", ""))[:300]})
            return out
        data = await ihttp.call("microsoft", "GET", f"{st.microsoft_graph_url.rstrip('/')}/me/messages", token=token,
                                params={"$search": f'"{query}"', "$top": limit, "$select": "id,subject,from,receivedDateTime,bodyPreview"},
                                headers={"ConsistencyLevel": "eventual"})
        return [{"id": f"mail:microsoft:{m['id']}", "kind": "mail", "title": (m.get("subject") or "(no subject)")[:160],
                 "from": ((m.get("from") or {}).get("emailAddress") or {}).get("address", "")[:120],
                 "date": m.get("receivedDateTime", ""), "excerpt": str(m.get("bodyPreview", ""))[:300]}
                for m in (data.get("value") or [])[:limit]]
    except (ihttp.ProviderError, ihttp.NotConnected) as e:
        raise Conflict(f"Your mail could not be read: {e}") from e
