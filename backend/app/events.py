"""WebSocket fan-out. `publish` is safe to call from the event loop or from worker threads."""
from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket
from sqlmodel import select

log = logging.getLogger("meenoe.events")


@dataclass(eq=False)  # identity hashing: connections live in a set
class Connection:
    ws: WebSocket
    user_id: str
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class Hub:
    def __init__(self) -> None:
        self.connections: set[Connection] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    async def connect(self, ws: WebSocket, user_id: str) -> Connection:
        await ws.accept()
        conn = Connection(ws, user_id)
        self.connections.add(conn)
        return conn

    def disconnect(self, conn: Connection) -> None:
        self.connections.discard(conn)

    def _audience(self, meenoe_id: str) -> set[str]:
        from .db import session_scope
        from .models import Mandate

        with session_scope() as s:
            return set(s.exec(select(Mandate.user_id).where(Mandate.meenoe_id == meenoe_id)).all())

    def publish(self, event: dict[str, Any], meenoe_id: str | None = None, to_users: set[str] | None = None) -> None:
        """Deliver to participants of `meenoe_id` (or only to `to_users`). Never raises."""
        if not self.loop or not self.connections:
            return
        try:
            users = to_users if to_users is not None else (self._audience(meenoe_id) if meenoe_id else set())
            if meenoe_id:
                event = {**event, "meenoe_id": meenoe_id}
            coro = self._send(event, users)
            try:
                running = asyncio.get_running_loop()
            except RuntimeError:
                running = None
            if running is self.loop:
                self.loop.create_task(coro)
            else:
                asyncio.run_coroutine_threadsafe(coro, self.loop)
        except Exception:  # noqa: BLE001 - realtime is best effort, never break the caller
            log.exception("publish failed")

    async def _send(self, event: dict[str, Any], users: set[str]) -> None:
        for conn in list(self.connections):
            if conn.user_id not in users:
                continue
            try:
                async with conn.lock:
                    await conn.ws.send_json(event)
            except Exception:  # noqa: BLE001
                self.disconnect(conn)
                with contextlib.suppress(Exception):
                    await conn.ws.close()


hub = Hub()
