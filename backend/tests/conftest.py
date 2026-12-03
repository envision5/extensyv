from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

# Hermetic settings: the process-wide get_settings() must not pick up the developer's shell or backend/.env
# (environment variables win over .env in pydantic-settings).
os.environ.update({"ENV": "test", "DEV_LOGIN_ENABLED": "false", "PUBLIC_URL": "http://localhost:5173",
                   "REDIS_URL": "", "OIDC_ISSUER": "", "OIDC_CLIENT_ID": "", "OIDC_DISCOVERY_URL": "",
                   "CORS_ORIGINS": "", "COOKIE_SECURE": "", "SESSION_COOKIE_NAME": "", "EMAIL_BACKEND": "console",
                   "LLM_PROVIDER": "mock", "RUN_WORKER": "true", "METRICS_TOKEN": "", "DOCS_ENABLED": "",
                   "DATA_ENCRYPTION_KEYS": "", "OUTBOUND_ALLOW_HOSTS": "llm.internal.test,hooks.internal.test"})
for _k in ("COOKIE_SECURE", "SESSION_COOKIE_NAME", "DOCS_ENABLED"):
    os.environ.pop(_k)

from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402
from app.config import Settings
from app.demo_data import MANDATES, extensyv_payload
from app.devtools import seed_demo_people, session_headers
from app.main import app
from app.runtime import build_runtime, set_runtime

logging.getLogger("httpx").setLevel(logging.WARNING)

_sessions: dict[str, dict[str, str]] = {}


PG_URL = os.environ.get("EXTENSYV_TEST_DB_URL", "")  # e.g. postgresql://postgres:test@localhost:55432/extensyv
APP_ROLE, APP_PASSWORD = "extensyv_app", "app-test-password"


def app_url(url: str) -> str:
    """The same database as the restricted application role (not the owner), so row-level security applies."""
    from urllib.parse import urlparse
    u = urlparse(url)
    return u._replace(netloc=f"{APP_ROLE}:{APP_PASSWORD}@{u.hostname}:{u.port or 5432}").geturl()


def reset_postgres(url: str) -> None:
    """Fresh schema for each test, created by the real migrations."""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    engine = create_engine(db.normalise_url(url))
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
        conn.execute(text(f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN "
                          f"CREATE ROLE {APP_ROLE} LOGIN PASSWORD '{APP_PASSWORD}'; END IF; END $$"))
    engine.dispose()
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    cfg.attributes["db_url"] = url
    command.upgrade(cfg, "head")


@pytest.fixture
def settings(tmp_path) -> Settings:
    url = app_url(PG_URL) if PG_URL else f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    if PG_URL:
        reset_postgres(PG_URL)
    return Settings(db_url=url, llm_provider="mock", bus="local",
                    step_delay_seconds=0, scheduler_interval_seconds=0.05, _env_file=None)


@pytest.fixture(autouse=True)
def _fresh_rate_limit():
    """The API limiter is one process-wide counter (600 requests a minute per IP), and a full run makes far more
    than any real client would. Without this, whichever file runs when the window fills starts seeing 429s — a
    flake that moves around and has nothing to do with the code under test."""
    from app.main import app
    limiter = getattr(app.state, "limiter", None)
    if limiter is not None:
        limiter._mem.clear()  # noqa: SLF001
    yield
    if limiter is not None:
        limiter._mem.clear()  # noqa: SLF001


@pytest.fixture
def client(settings):
    _sessions.clear()
    from app import crypto
    from app.services import llm_config
    crypto.reset()
    llm_config._cache.clear()
    db.configure(settings.db_url)
    set_runtime(build_runtime(settings=settings))
    with TestClient(app) as c:
        yield c
    set_runtime(None)
    db.get_engine().dispose()
    _sessions.clear()


def h(user: str) -> dict:
    """Authenticated headers (session cookie + CSRF token) for `user`, one session per user per test."""
    key = f"{db.get_engine().url}|{user}"
    if key not in _sessions:
        _sessions[key] = session_headers(user)
    return _sessions[key]


def wait_for(fn, timeout: float = 20.0, interval: float = 0.05, what: str = "condition"):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        last = fn()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"timed out waiting for {what} (last={last!r})")


def pending_cards(client: TestClient, user: str) -> list[dict]:
    return client.get("/api/cards", params={"status": "pending"}, headers=h(user)).json()


def wait_card(client: TestClient, user: str, decision_id: str | None = None, count: int = 1) -> dict:
    def find():
        cards = [c for c in pending_cards(client, user) if decision_id in (None, c["decision_id"])]
        return cards[0] if len(cards) >= count else None
    return wait_for(find, what=f"a pending card for {user}")


@pytest.fixture
def people(client):
    """Acme Corp: Alice (owner), Bob, Carol (legal), Dana (auditor)."""
    from app.demo_data import USERS
    org = seed_demo_people()
    return {"org_id": org.id, **{u["id"]: u for u in USERS}}


@pytest.fixture
def demo(client, people):
    """Q4 Vendor Consolidation, created by Alice, everyone's mandate configured but NOT locked."""
    start = datetime.now(timezone.utc) + timedelta(hours=1)
    r = client.post("/api/extensyvs", json=extensyv_payload(start), headers=h("alice"))
    assert r.status_code == 201, r.text
    m = r.json()
    for uid, mandate in MANDATES.items():
        assert client.put(f"/api/extensyvs/{m['id']}/mandates/me", json=mandate, headers=h(uid)).status_code == 200
    decisions = client.get(f"/api/extensyvs/{m['id']}/decisions", headers=h("alice")).json()
    return {"extensyv": m, "id": m["id"], "decisions": {d["title"]: d for d in decisions}}


def lock_everyone_and_start(client: TestClient, extensyv_id: str) -> None:
    for uid in ("alice", "bob", "carol"):
        assert client.post(f"/api/extensyvs/{extensyv_id}/mandates/me/lock", headers=h(uid)).status_code == 200
    assert client.get(f"/api/extensyvs/{extensyv_id}", headers=h("alice")).json()["status"] == "locked"
    r = client.post(f"/api/extensyvs/{extensyv_id}/start", headers=h("alice"))
    assert r.status_code == 200, r.text
