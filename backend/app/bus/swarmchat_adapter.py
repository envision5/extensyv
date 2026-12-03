"""Message bus. SwarmChat is transport and audit log; the orchestrator owns decision state.

`SwarmChatBus` talks to a running SwarmChat server over its JSON API (POST /v1/<name>). It never imports
SwarmChat, so the server can be swapped or moved. `LocalBus` is the no-op fallback used when SwarmChat is not
running; SQLite already holds every message, so nothing is lost, you only lose the SwarmChat viewer.

Mapping: one private channel per Extensyv, one thread per Decision (a root message, replies via reply_to),
one SwarmChat user per human and per agent (`alice`, `agent-alice`) plus `extensyv-system`.
"""
from __future__ import annotations

import logging
import re
import time
from abc import ABC, abstractmethod
from pathlib import Path

import httpx

from ..config import Settings, get_settings
from ..db import session_scope
from ..models import BusIdentity

log = logging.getLogger("extensyv.bus")
SYSTEM_ACTOR = "system"
_BAD = re.compile(r"[^a-z0-9._-]")


def bus_user_id(actor_id: str) -> str:
    """Extensyv actor id -> SwarmChat user id (`[a-z0-9][a-z0-9._-]{0,39}`)."""
    if actor_id == SYSTEM_ACTOR:
        return "extensyv-system"
    raw = _BAD.sub("-", actor_id.lower().replace("agent:", "agent-"))
    raw = raw.lstrip("-._") or "user"
    return raw[:40]


class Bus(ABC):
    name = "bus"

    @abstractmethod
    async def ensure_channel(self, extensyv_id: str, title: str, actor_ids: list[str]) -> str | None: ...

    @abstractmethod
    async def ensure_thread(self, extensyv_id: str, channel_id: str | None, title: str, text: str) -> str | None: ...

    @abstractmethod
    async def post(self, *, channel_id: str | None, thread_ref: str | None, actor_id: str, text: str) -> str | None: ...

    @abstractmethod
    async def status(self) -> dict: ...


class LocalBus(Bus):
    name = "local"

    async def ensure_channel(self, extensyv_id, title, actor_ids):  # noqa: ANN001
        return f"local:{extensyv_id}"

    async def ensure_thread(self, extensyv_id, channel_id, title, text):  # noqa: ANN001
        return None

    async def post(self, *, channel_id, thread_ref, actor_id, text):  # noqa: ANN001
        return None

    async def status(self) -> dict:
        return {"bus": "local", "connected": True, "detail": "SQLite only (SwarmChat not in use)"}


class SwarmChatBus(Bus):
    name = "swarmchat"

    def __init__(self, settings: Settings | None = None, http: httpx.AsyncClient | None = None):
        self.settings = settings or get_settings()
        self._http = http or httpx.AsyncClient(timeout=10)
        self._admin_token: str | None = None
        self._down_until = 0.0
        self._tokens: dict[str, str] = {}

    # ---- plumbing
    @property
    def base(self) -> str:
        return self.settings.swarmchat_url.rstrip("/")

    def admin_token(self) -> str:
        if self._admin_token:
            return self._admin_token
        token = self.settings.swarmchat_admin_token
        if not token and self.settings.swarmchat_data_dir:
            f = Path(self.settings.swarmchat_data_dir) / "admin.token"
            token = f.read_text().strip() if f.exists() else ""
        if not token:
            raise RuntimeError("SwarmChat admin token not found (set SWARMCHAT_ADMIN_TOKEN or SWARMCHAT_DATA_DIR)")
        self._admin_token = token
        return token

    async def _call(self, name: str, params: dict, token: str) -> dict:
        r = await self._http.post(f"{self.base}/v1/{name}", json=params, headers={"Authorization": f"Bearer {token}"})
        if r.status_code >= 400:
            try:
                msg = r.json().get("error", r.text)
            except Exception:  # noqa: BLE001
                msg = r.text
            raise BusError(r.status_code, msg)
        return r.json()

    async def available(self) -> bool:
        if time.monotonic() < self._down_until:
            return False
        try:
            r = await self._http.get(f"{self.base}/v1/health", timeout=3)
            ok = r.status_code == 200
        except httpx.HTTPError:
            ok = False
        if not ok:
            self._down_until = time.monotonic() + 15  # do not hammer a server that is not there
        return ok

    # ---- identities
    async def _token_for(self, actor_id: str) -> str:
        bus_user = bus_user_id(actor_id)
        if bus_user in self._tokens:
            return self._tokens[bus_user]
        with session_scope() as s:
            row = s.get(BusIdentity, bus_user)
        if row:
            self._tokens[bus_user] = row.token
            return row.token
        admin = self.admin_token()
        try:
            res = await self._call("user_add", {"id": bus_user, "name": actor_id}, admin)
        except BusError as e:
            if "already exists" not in str(e):
                raise
            res = await self._call("token_rotate", {"id": bus_user}, admin)  # we lost the token: issue a new one
        token = res["token"]
        with session_scope() as s:
            s.merge(BusIdentity(bus_user=bus_user, actor_id=actor_id, token=token))
            s.commit()
        self._tokens[bus_user] = token
        return token

    # ---- Bus API
    async def ensure_channel(self, extensyv_id, title, actor_ids):  # noqa: ANN001
        if not await self.available():
            return None
        try:
            creator = SYSTEM_ACTOR
            token = await self._token_for(creator)
            members = []
            for a in actor_ids:
                await self._token_for(a)
                members.append(bus_user_id(a))
            name = f"extensyv-{extensyv_id[:8]}"
            try:
                res = await self._call("channel_create", {
                    "name": name, "members": members, "public": False,
                    "description": f"Extensyv: {title}"[:900]}, token)
                return res["chat"]["id"]
            except BusError as e:
                if e.status == 400 and "already" in str(e).lower():  # channel exists (restart): find it
                    chats = await self._call("chats", {}, token)
                    for c in chats.get("chats", []):
                        if c.get("name") == name:
                            return c["id"]
                raise
        except Exception as e:  # noqa: BLE001 - the bus must never stop a deliberation
            log.warning("SwarmChat ensure_channel failed: %s", e)
            return None

    async def ensure_thread(self, extensyv_id, channel_id, title, text):  # noqa: ANN001
        if not channel_id or channel_id.startswith("local:"):
            return None
        return await self.post(channel_id=channel_id, thread_ref=None, actor_id=SYSTEM_ACTOR, text=text)

    async def post(self, *, channel_id, thread_ref, actor_id, text):  # noqa: ANN001
        if not channel_id or channel_id.startswith("local:") or not await self.available():
            return None
        try:
            token = await self._token_for(actor_id)
            params = {"chat": channel_id, "text": text[:19000]}
            if thread_ref:
                params["reply_to"] = thread_ref
            res = await self._call("send", params, token)
            return res["message"]["id"]
        except Exception as e:  # noqa: BLE001
            log.warning("SwarmChat post failed: %s", e)
            return None

    async def status(self) -> dict:
        ok = await self.available()
        return {"bus": "swarmchat", "connected": ok, "url": self.base,
                "detail": "connected" if ok else "SwarmChat server not reachable; using SQLite only"}


class BusError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def build_bus(settings: Settings | None = None) -> Bus:
    settings = settings or get_settings()
    if settings.bus == "local":
        return LocalBus()
    return SwarmChatBus(settings)  # "auto" and "swarmchat": degrade gracefully when the server is down
