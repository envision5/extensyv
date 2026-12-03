"""WebSocket fan-out. `publish` is safe to call from the event loop or from worker threads.

With REDIS_URL set, events go through Redis pub/sub so every API replica delivers them to its own sockets, and
worker processes (which hold no sockets) can still reach users. Without Redis, delivery is in-process.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket
from sqlmodel import select

log = logging.getLogger("extensyv.events")
CHANNEL = "extensyv:events"


@dataclass(eq=False)  # identity hashing: connections live in a set
class Connection:
    ws: WebSocket
    user_id: str
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class Hub:
    def __init__(self) -> None:
        self.connections: set[Connection] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self._redis = None
        self._listener: asyncio.Task | None = None

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    async def start(self, redis_url: str) -> None:
        if not redis_url or self._redis is not None:
            return
        import redis.asyncio as aioredis
        self._redis = aioredis.from_url(redis_url, decode_responses=True)
        self._listener = asyncio.get_running_loop().create_task(self._listen(), name="extensyv-hub-redis")

    async def stop(self) -> None:
        if self._listener:
            self._listener.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._listener
        if self._redis is not None:
            with contextlib.suppress(Exception):
                await self._redis.aclose()
        self._redis, self._listener = None, None

    async def _listen(self) -> None:
        while True:
            try:
                pubsub = self._redis.pubsub()
                await pubsub.subscribe(CHANNEL)
                async for msg in pubsub.listen():
                    if msg.get("type") != "message":
                        continue
                    data = json.loads(msg["data"])
                    await self._send(data["event"], set(data["users"]))
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - reconnect after a Redis hiccup
                log.exception("redis listener failed, reconnecting")
                await asyncio.sleep(1.0)

    async def connect(self, ws: WebSocket, user_id: str) -> Connection:
        from . import metrics
        await ws.accept()
        conn = Connection(ws, user_id)
        self.connections.add(conn)
        metrics.ws_connections.set(len(self.connections))
        return conn

    def disconnect(self, conn: Connection) -> None:
        from . import metrics
        self.connections.discard(conn)
        metrics.ws_connections.set(len(self.connections))

    def _audience(self, extensyv_id: str) -> set[str]:
        from .db import session_scope
        from .models import Mandate
        with session_scope() as s:
            return set(s.exec(select(Mandate.user_id).where(Mandate.extensyv_id == extensyv_id)).all())

    def _without_lapsed_guests(self, extensyv_id: str, users: set[str]) -> set[str]:
        """Guests receive an Extensyv's events only while their grant for it is live (not revoked, not expired)."""
        from .db import session_scope
        from .models import Extensyv, Membership
        from .services import guests
        with session_scope() as s:
            m = s.get(Extensyv, extensyv_id)
            if m is None:
                return users
            guest_ids = set(s.exec(select(Membership.user_id).where(
                Membership.org_id == m.org_id, Membership.role == "guest", Membership.user_id.in_(users))).all())
            lapsed = {u for u in guest_ids if guests.live_grant(s, extensyv_id, u) is None}
        return users - lapsed

    def publish(self, event: dict[str, Any], extensyv_id: str | None = None, to_users: set[str] | None = None) -> None:
        """Deliver to participants of `extensyv_id` (or only to `to_users`). Never raises."""
        if not self.loop or (self._redis is None and not self.connections):
            return
        try:
            users = to_users if to_users is not None else (self._audience(extensyv_id) if extensyv_id else set())
            if users and extensyv_id:
                users = self._without_lapsed_guests(extensyv_id, set(users))
            if not users:
                return
            if extensyv_id:
                event = {**event, "extensyv_id": extensyv_id}
            coro = self._fanout(event, users)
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

    async def _fanout(self, event: dict[str, Any], users: set[str]) -> None:
        if self._redis is not None:
            try:
                await self._redis.publish(CHANNEL, json.dumps({"event": event, "users": sorted(users)}))
                return
            except Exception:  # noqa: BLE001 - fall back to local delivery
                log.warning("redis publish failed, delivering locally")
        await self._send(event, users)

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
