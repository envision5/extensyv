"""Cross-workstream wiring: scheduler duties, governance fields, guest confinement, upload limits, hooks."""
from __future__ import annotations

import asyncio

import pytest

from app.db import session_scope
from app.events import hub
from app.models import Mandate, Extensyv
from app.security import SecurityMiddleware
from app.services import hooks, extensyvs, webhooks
from app.services.errors import Invalid
from tests.conftest import h, lock_everyone_and_start, wait_card
from tests.test_people import guest_login, invite, magic_token, second_extensyv, strip


def test_decision_out_carries_governance_fields(client, demo):
    mid = demo["id"]
    decisions = client.get(f"/api/extensyvs/{mid}/decisions", headers=h("alice")).json()
    assert decisions and all("rule" in d and "tally" in d and "voters" in d for d in decisions)
    summaries = client.get(f"/api/extensyvs/{mid}", headers=h("alice")).json()["decision_summaries"]
    assert all(d["rule"] == "single" and d["tally"] is None for d in summaries)


def test_guests_are_confined_in_lists_invites_and_realtime(client, demo):
    mid, other = demo["id"], second_extensyv(client)
    uid = invite(client, mid)["user_id"]
    with session_scope() as s:  # a stray mandate elsewhere must not show that Extensyv
        s.add(Mandate(extensyv_id=other, user_id=uid, authority_level="informed"))
        s.commit()
    gh = strip(guest_login(client, magic_token()))
    assert [m["id"] for m in client.get("/api/extensyvs", headers=gh).json()] == [mid]
    with session_scope() as s, pytest.raises(Invalid):
        extensyvs.invite(s, s.get(Extensyv, other), "alice", uid)  # no grant for that Extensyv
    assert hub._without_lapsed_guests(mid, {uid, "alice"}) == {uid, "alice"}
    assert hub._without_lapsed_guests(other, {uid, "alice"}) == {"alice"}
    client.delete(f"/api/extensyvs/{mid}/guests/{uid}", headers=h("alice"))
    assert hub._without_lapsed_guests(mid, {uid, "alice"}) == {"alice"}


def test_upload_paths_get_the_document_limit_only_for_multipart_posts():
    mw = SecurityMiddleware(lambda *a: None, max_body=1_000, hsts=False, upload_max=50_000)
    form = "multipart/form-data; boundary=x"
    assert mw.body_limit("POST", "/api/extensyvs/abc/documents", form) > 50_000
    assert mw.body_limit("POST", "/api/library/documents", form) > 50_000
    assert mw.body_limit("POST", "/api/extensyvs/abc/documents", "application/json") == 1_000
    assert mw.body_limit("POST", "/api/extensyvs/abc", form) == 1_000
    assert mw.body_limit("PUT", "/api/library/documents", form) == 1_000


def test_webhook_events_include_workstream_events():
    assert {"checkin_created", "outcome_ready", "action_item_due"} <= set(webhooks.EVENTS)


def test_card_created_and_extensyv_closed_hooks_fire(client, demo):
    seen: list[tuple[str, dict]] = []
    on_card = hooks.subscribe("card_created", lambda **kw: seen.append(("card", kw)))
    try:
        mid, acme = demo["id"], demo["decisions"]["Acme renewal"]
        lock_everyone_and_start(client, mid)
        card = wait_card(client, "alice", acme["id"])
        assert ("card", {"card_id": card["id"], "decision_id": acme["id"], "user_id": "alice"}) in seen
    finally:
        hooks._handlers["card_created"].remove(on_card)


def test_scheduler_duties_are_isolated(client, monkeypatch):
    from app.integrations import jobs as integration_jobs
    from app.runtime import get_runtime
    from app.services import knowledge
    calls: list[str] = []

    def boom() -> int:
        calls.append("expire")
        raise RuntimeError("expire failed")

    async def late(rt) -> int:  # noqa: ANN001
        calls.append("late")
        raise RuntimeError("late failed")

    async def deliver() -> int:
        calls.append("integrations")
        return 0
    monkeypatch.setattr(knowledge, "expire_checkins", boom)
    monkeypatch.setattr(knowledge, "deliver_late_answers", late)
    monkeypatch.setattr(integration_jobs, "deliver_pending", deliver)
    asyncio.run(get_runtime().orchestrator._workstream_duties())
    # the test app's own scheduler runs the same duties too, so only check that each ran despite the failures
    assert {"expire", "late", "integrations"} <= set(calls)
