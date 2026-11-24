from __future__ import annotations

import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..db import session_scope
from ..events import hub
from ..models import User
from ..orchestrator.authority import AuthorityError
from ..runtime import get_runtime
from ..services import messages
from ..services.errors import ServiceError

router = APIRouter()
log = logging.getLogger("meenoe.ws")


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket, user_id: str = ""):
    """Push channel. Server -> client: message, decision_updated, card_created, card_updated, meenoe_updated,
    ledger_event. Client -> server: {"type":"post","decision_id","content","kind"} posts as a human."""
    with session_scope() as s:
        user = s.get(User, user_id) if user_id else None
    if not user:
        await ws.close(code=4401)
        return
    conn = await hub.connect(ws, user.id)
    try:
        while True:
            data = await ws.receive_json()
            if data.get("type") == "ping":
                await ws.send_json({"type": "pong"})
            elif data.get("type") == "post":
                try:
                    msg = await messages.post_human(get_runtime(), user_id=user.id, decision_id=data["decision_id"],
                                                    content=str(data.get("content", "")),
                                                    kind=data.get("kind", "directive"))
                    await ws.send_json({"type": "ack", "message_id": msg.id})
                except (AuthorityError, ServiceError, ValueError, KeyError) as e:
                    await ws.send_json({"type": "error", "detail": getattr(e, "reason", None) or str(e)})
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001
        log.exception("ws error")
    finally:
        hub.disconnect(conn)