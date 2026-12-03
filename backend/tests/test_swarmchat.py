"""Integration with a real SwarmChat server (started from the clone at ../swarmchat). Skipped if it is missing."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from app import db
from app.bus.swarmchat_adapter import SwarmChatBus, bus_user_id
from app.config import Settings
from app.runtime import build_runtime, set_runtime
from tests.conftest import h, lock_everyone_and_start, wait_card

CLONE = Path(__file__).resolve().parents[2] / "swarmchat"
pytestmark = pytest.mark.skipif(not (CLONE / "swarmchat" / "server.py").exists(),
                                reason="SwarmChat clone not found next to backend/")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def swarmchat(tmp_path):
    port, data = free_port(), tmp_path / "swarmdata"
    env = {**os.environ, "PYTHONPATH": str(CLONE), "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen([sys.executable, "-m", "swarmchat", "serve", "--data", str(data), "--port", str(port)],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    try:
        end = time.time() + 20
        while time.time() < end:
            try:
                if httpx.get(f"{url}/v1/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.2)
        else:
            pytest.fail("SwarmChat did not start")
        yield {"url": url, "data": str(data)}
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_bus_user_ids_are_valid_swarmchat_ids():
    assert bus_user_id("alice") == "alice"
    assert bus_user_id("agent:alice") == "agent-alice"
    assert bus_user_id("system") == "extensyv-system"
    assert bus_user_id("Agent:Bob Smith!") == "agent-bob-smith-"


def test_adapter_creates_channel_thread_and_posts(swarmchat, tmp_path):
    db.configure(f"sqlite:///{(tmp_path / 'bus.db').as_posix()}")
    db.init_db()
    s = Settings(bus="swarmchat", swarmchat_url=swarmchat["url"], swarmchat_data_dir=swarmchat["data"],
                 _env_file=None)
    bus = SwarmChatBus(s)

    import asyncio

    async def go():
        channel = await bus.ensure_channel("abc12345678", "Q4", ["system", "alice", "agent:alice", "bob"])
        assert channel
        root = await bus.ensure_thread("abc12345678", channel, "Acme", "DECISION: Acme")
        assert root
        ref = await bus.post(channel_id=channel, thread_ref=root, actor_id="agent:alice", text="[PROPOSAL] hello")
        assert ref and ref != root
        again = await bus.ensure_channel("abc12345678", "Q4", ["system", "alice"])  # restart-safe
        token = await bus._token_for("system")
        thread = await bus._call("read", {"thread": root}, token)
        texts = [(m["from"], m["text"]) for m in thread["messages"]]
        status = await bus.status()
        return again, channel, texts, status

    again, channel, texts, status = asyncio.run(go())
    assert again == channel
    assert ("agent-alice", "[PROPOSAL] hello") in texts
    assert status["connected"] is True


def test_deliberation_is_mirrored_into_swarmchat(swarmchat, tmp_path):
    from fastapi.testclient import TestClient

    from app.demo_data import MANDATES, USERS, extensyv_payload
    from app.main import app
    from datetime import datetime, timedelta, timezone

    s = Settings(db_url=f"sqlite:///{(tmp_path / 'e2e.db').as_posix()}", llm_provider="mock", bus="swarmchat",
                 swarmchat_url=swarmchat["url"], swarmchat_data_dir=swarmchat["data"], step_delay_seconds=0,
                 scheduler_interval_seconds=0.05, _env_file=None)
    db.configure(s.db_url)
    rt = build_runtime(settings=s)
    set_runtime(rt)
    try:
        with TestClient(app) as c:
            from app.devtools import seed_demo_people
            seed_demo_people()
            m = c.post("/api/extensyvs", json=extensyv_payload(datetime.now(timezone.utc) + timedelta(hours=1)),
                       headers=h("alice")).json()
            for uid, mandate in MANDATES.items():
                c.put(f"/api/extensyvs/{m['id']}/mandates/me", json=mandate, headers=h(uid))
            lock_everyone_and_start(c, m["id"])
            did = c.get(f"/api/extensyvs/{m['id']}/decisions", headers=h("alice")).json()[0]["id"]
            wait_card(c, "alice", did)

            extensyv = c.get(f"/api/extensyvs/{m['id']}", headers=h("alice")).json()
            assert extensyv["channel_id"] and not extensyv["channel_id"].startswith("local:")
            msgs = c.get(f"/api/decisions/{did}/messages", headers=h("alice")).json()
            assert all(x["id"] for x in msgs)

            async def read_channel():
                token = await rt.bus._token_for("system")
                return await rt.bus._call("read", {"chat": extensyv["channel_id"], "all": True, "limit": 500}, token)

            channel = c.portal.call(read_channel)["messages"]
            texts = [x["text"] for x in channel]
            assert any(t.startswith("[PROPOSAL]") for t in texts)
            assert any(t.startswith("[EVIDENCE]") for t in texts)
            assert any(t.startswith("[OBJECTION]") for t in texts)
            assert any(t.startswith("DECISION:") for t in texts)  # a thread root per decision
            assert {x["from"] for x in channel} >= {"agent-alice", "agent-bob", "agent-carol", "extensyv-system"}
            threaded = [x for x in channel if x.get("reply_to")]
            assert threaded  # decision messages are replies in the decision's thread
    finally:
        set_runtime(None)
        db.get_engine().dispose()


def test_a_dead_swarmchat_never_blocks_deliberation(tmp_path):
    """SQLite is the system of record: with the bus down, the loop still runs and the adapter degrades quietly."""
    import asyncio
    from datetime import datetime, timedelta, timezone

    from fastapi.testclient import TestClient

    from app.demo_data import MANDATES, USERS, extensyv_payload
    from app.main import app

    s = Settings(db_url=f"sqlite:///{(tmp_path / 'down.db').as_posix()}", llm_provider="mock", bus="swarmchat",
                 swarmchat_url=f"http://127.0.0.1:{free_port()}", swarmchat_admin_token="x", step_delay_seconds=0,
                 scheduler_interval_seconds=0.05, _env_file=None)
    db.configure(s.db_url)
    db.init_db()
    bus = SwarmChatBus(s)
    assert asyncio.run(bus.ensure_channel("m1", "t", ["alice"])) is None
    assert asyncio.run(bus.post(channel_id="c", thread_ref=None, actor_id="alice", text="x")) is None
    assert asyncio.run(bus.status())["connected"] is False

    set_runtime(build_runtime(settings=s))
    try:
        with TestClient(app) as c:
            from app.devtools import seed_demo_people
            seed_demo_people()
            m = c.post("/api/extensyvs", json=extensyv_payload(datetime.now(timezone.utc) + timedelta(hours=1)),
                       headers=h("alice")).json()
            for uid, mandate in MANDATES.items():
                c.put(f"/api/extensyvs/{m['id']}/mandates/me", json=mandate, headers=h(uid))
            lock_everyone_and_start(c, m["id"])
            card = wait_card(c, "alice")
            assert card["payload"]["strongest_objection"]
            assert c.get(f"/api/extensyvs/{m['id']}", headers=h("alice")).json()["channel_id"].startswith("local:")
    finally:
        set_runtime(None)
        db.get_engine().dispose()