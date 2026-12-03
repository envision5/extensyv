from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from .. import tenancy
from ..config import get_settings
from ..db import session_scope
from ..events import hub
from ..orchestrator.authority import AuthorityError
from ..runtime import get_runtime
from ..services import messages
from ..services.errors import ServiceError
from .deps import load_auth, origin_allowed

router = APIRouter()
log = logging.getLogger("extensyv.ws")
REVALIDATE_SECONDS = 30.0


def _auth(token: str | None):  # noqa: ANN202
    with session_scope() as s:
        return load_auth(s, token)


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    """Push channel, authenticated by the session cookie. Server -> client: message, decision_updated,
    card_created, card_updated, extensyv_updated, ledger_event. Client -> server: {"type":"post","decision_id",
    "content","kind"} posts as a human. The session is re-checked periodically and on every post."""
    token = ws.cookies.get(get_settings().cookie_name)
    auth = _auth(token)
    if auth is None or not origin_allowed(ws.headers.get("origin")):
        await ws.close(code=4401)
        return
    user_id, org_id = auth.user.id, auth.org.id
    tenancy.current_tenant.set(org_id)
    conn = await hub.connect(ws, user_id)
    try:
        while True:
            try:
                data = await asyncio.wait_for(ws.receive_json(), timeout=REVALIDATE_SECONDS)
            except asyncio.TimeoutError:
                data = None
            current = _auth(token)
            if current is None or current.org.id != org_id:
                await ws.close(code=4401)
                return
            if data is None:
                continue
            if data.get("type") == "ping":
                await ws.send_json({"type": "pong"})
            elif data.get("type") == "post":
                try:
                    decision_id = str(data["decision_id"])
                    with session_scope() as s:
                        from .deps import require_participant
                        from ..models import Decision
                        d = s.get(Decision, decision_id)
                        if not d:
                            raise KeyError("decision_id")
                        require_participant(s, d.extensyv_id, current)
                    msg = await messages.post_human(get_runtime(), user_id=user_id, decision_id=decision_id,
                                                    content=str(data.get("content", ""))[:4000],
                                                    kind=data.get("kind", "directive"))
                    await ws.send_json({"type": "ack", "message_id": msg.id})
                except (AuthorityError, ServiceError, ValueError, KeyError) as e:
                    await ws.send_json({"type": "error", "detail": getattr(e, "reason", None)
                                        or getattr(e, "message", None) or str(e)})
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001
        log.exception("ws error")
    finally:
        hub.disconnect(conn)
