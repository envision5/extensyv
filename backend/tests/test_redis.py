"""Cross-replica WebSocket fan-out and shared rate limits. Skipped unless EXTENSYV_TEST_REDIS_URL is set."""
from __future__ import annotations

import asyncio
import os

import pytest

from app.events import Hub
from app.security import RateLimiter

REDIS = os.environ.get("EXTENSYV_TEST_REDIS_URL", "")
pytestmark = pytest.mark.skipif(not REDIS, reason="set EXTENSYV_TEST_REDIS_URL")


class FakeSocket:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def accept(self) -> None:
        pass

    async def send_json(self, data: dict) -> None:
        self.sent.append(data)


def test_an_event_published_on_one_replica_reaches_a_socket_on_another():
    async def run() -> list[dict]:
        api_replica, worker = Hub(), Hub()
        for hub in (api_replica, worker):
            hub.bind(asyncio.get_running_loop())
            await hub.start(REDIS)
        sock = FakeSocket()
        await api_replica.connect(sock, "alice")  # type: ignore[arg-type]
        await asyncio.sleep(0.3)  # let the subscriber attach
        worker.publish({"type": "card_created"}, to_users={"alice"})
        worker.publish({"type": "not_for_alice"}, to_users={"bob"})
        for _ in range(50):
            if sock.sent:
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.2)
        for hub in (api_replica, worker):
            await hub.stop()
        return sock.sent

    assert asyncio.run(run()) == [{"type": "card_created"}]


def test_rate_limits_are_shared_between_replicas():
    async def run() -> list[bool]:
        a, b = RateLimiter(REDIS), RateLimiter(REDIS)
        key = f"shared-{os.getpid()}-{asyncio.get_running_loop().time()}"
        out = [await a.hit(key, 3), await b.hit(key, 3), await a.hit(key, 3), await b.hit(key, 3)]
        await a.close()
        await b.close()
        return out

    assert asyncio.run(run()) == [True, True, True, False]
