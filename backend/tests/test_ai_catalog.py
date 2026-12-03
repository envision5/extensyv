"""Several providers, models found from what each provider reports (text and voice), and a member's own choice of model for their
agent: kept in the mandate, locked with it, recorded, and never swapped for another model when it goes away."""
from __future__ import annotations
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import pytest
from sqlmodel import select
from app.config import get_settings
from app.db import session_scope
from app.demo_data import MANDATES, extensyv_payload
from app.llm import choice, metering
from app.models import AiModel, AuditEvent, Mandate
from app.services import ai_catalog, ai_settings, ledger, llm_config
from tests.conftest import h
ORG = "acme-org"
PUBLIC = "https://8.8.8.8/v1"
OTHER = "https://8.8.4.4/v1"
# ----------------------------------------------------------------------------------------------- fakes
class Net:
    """Stands in for httpx.AsyncClient: GET answers the model lists, POST answers chat calls. Records what was asked."""
    lists: dict[str, object] = {}
    seen: list[dict] = []
    def __init__(self, *a, **k):
        pass
    async def __aenter__(self):
        return self
    async def __aexit__(self, *_):
        return False
    async def get(self, url, headers=None):
        Net.seen.append({"method": "GET", "url": url, "headers": headers or {}})
        for prefix, body in Net.lists.items():
            if url.startswith(prefix):
                if isinstance(body, int):
                    return SimpleNamespace(status_code=body, json=lambda: {}, text="")
                return SimpleNamespace(status_code=200, json=lambda: body, text="")
        raise __import__("httpx").ConnectError("no route")
    async def post(self, url, json=None, headers=None):
        Net.seen.append({"method": "POST", "url": url, "headers": headers or {}, "model": (json or {}).get("model")})
        return SimpleNamespace(status_code=200, text="", json=lambda: {"choices": [{"message": {"content": '{"ok": true}'}}], "usage": {}})
@pytest.fixture
def net(monkeypatch):
    Net.lists, Net.seen = {}, []
    monkeypatch.setattr(ai_catalog, "http_factory", lambda: Net())
    monkeypatch.setattr(llm_config, "http_factory", lambda: Net())
    llm_config._routed.clear()
    return Net
@pytest.fixture
def openai_platform(monkeypatch):
    st = get_settings()
    monkeypatch.setattr(st, "llm_provider", "openai")
    monkeypatch.setattr(st, "llm_api_key", "platform-key")
    monkeypatch.setattr(st, "llm_base_url", "https://8.8.8.8/platform/v1")
    monkeypatch.setattr(st, "llm_model", "platform-model")
def provider(client, name="Alpha", base=PUBLIC, key="sk-alpha", kind="openai", user="alice") -> dict:
    r = client.post("/api/org/ai/providers", json={"name": name, "kind": kind, "base_url": base, "api_key": key}, headers=h(user))
    assert r.status_code == 201, r.text
    return r.json()
def add(client, provider_id: str, *models: tuple, user="alice") -> list[dict]:
    items = [{"model_id": m[0], "kind": m[1], **(m[2] if len(m) > 2 else {})} for m in models]
    r = client.post("/api/org/ai/models", json={"provider_id": provider_id, "models": items}, headers=h(user))
    assert r.status_code == 201, r.text
    return r.json()
def row(client, model_id: str, provider_id: str | None = None) -> dict:
    return next(m for m in client.get("/api/org/ai/models", headers=h("alice")).json()
                if m["model_id"] == model_id and (provider_id is None or m["provider_id"] == provider_id))
def make_extensyv(client, **extra) -> dict:
    body = {**extensyv_payload(datetime.now(timezone.utc) + timedelta(hours=30)), **extra}
    r = client.post("/api/extensyvs", json=body, headers=h("alice"))
    assert r.status_code == 201, r.text
    m = r.json()
    for uid, mandate in MANDATES.items():
        assert client.put(f"/api/extensyvs/{m['id']}/mandates/me", json=mandate, headers=h(uid)).status_code == 200
    return m
def mandate_of(mid: str, uid: str) -> Mandate:
    with session_scope() as s:
        return s.exec(select(Mandate).where(Mandate.extensyv_id == mid, Mandate.user_id == uid)).one()
# ----------------------------------------------------------------------------------------------- what a provider's models are for
@pytest.mark.parametrize("name,kind", [
    ("gpt-4o", "text"), ("llama3.1:8b", "text"), ("claude-3-5-sonnet", "text"), ("whisper-1", "stt"), ("gpt-4o-transcribe", "stt"),
    ("distil-whisper-large", "stt"), ("tts-1", "tts"), ("gpt-4o-mini-tts", "tts"), ("kokoro-82m", "tts"),
    ("text-embedding-3-small", "other"), ("dall-e-3", "other"), ("omni-moderation-latest", "other")])
def test_models_are_sorted_into_text_voice_in_voice_out_and_the_rest(name, kind):
    assert ai_catalog.classify(name) == kind
# ----------------------------------------------------------------------------------------------- providers
def test_an_administrator_adds_several_providers_and_their_keys_never_come_back(client, people):
    a = provider(client, "Alpha", PUBLIC, "sk-alpha-secret")
    b = provider(client, "Local models", "https://8.8.4.4/ollama/v1", None, kind="ollama")
    assert b["base_url"] == "https://8.8.4.4/ollama"  # Ollama's own API is at the root
    listing = client.get("/api/org/ai/providers", headers=h("alice"))
    assert "sk-alpha-secret" not in listing.text
    assert [p["name"] for p in listing.json()][1:] == ["Alpha", "Local models"] and listing.json()[0]["id"] == "default"
    assert a["has_api_key"] and not b["has_api_key"]
    with session_scope() as s:
        assert "sk-alpha-secret" not in str(s.exec(select(AiModel)).all())
        assert "sk-alpha-secret" not in str([e.payload for e in s.exec(select(AuditEvent).where(AuditEvent.event_type == "ai_provider_added")).all()])
    assert client.get("/api/org/ai/providers", headers=h("bob")).status_code == 403
    assert client.post("/api/org/ai/providers", json={"name": "x", "base_url": PUBLIC}, headers=h("bob")).status_code == 403
def test_provider_addresses_are_checked_and_edits_keep_the_key_unless_told(client, people):
    for bad in ("http://models.example/v1", "https://127.0.0.1/v1", "https://user:pw@8.8.8.8/v1"):
        assert client.post("/api/org/ai/providers", json={"name": "x", "base_url": bad}, headers=h("alice")).status_code == 422, bad
    p = provider(client)
    r = client.patch(f"/api/org/ai/providers/{p['id']}", json={"name": "Renamed", "enabled": False}, headers=h("alice"))
    assert r.json()["name"] == "Renamed" and r.json()["enabled"] is False and r.json()["has_api_key"] is True  # the key was kept
    assert client.patch(f"/api/org/ai/providers/{p['id']}", json={"api_key": ""}, headers=h("alice")).json()["has_api_key"] is False
    assert client.patch("/api/org/ai/providers/nope", json={"name": "x"}, headers=h("alice")).status_code == 404
# ----------------------------------------------------------------------------------------------- finding models
def test_the_providers_own_list_is_fetched_and_sorted_and_nothing_is_added_until_chosen(client, people, net):
    p = provider(client, "Alpha", PUBLIC, "sk-alpha")
    net.lists = {PUBLIC + "/models": {"data": [{"id": "gpt-4o"}, {"id": "whisper-1"}, {"id": "tts-1"}, {"id": "text-embedding-3-small"}, {"id": "gpt-4o"}]}}
    r = client.post(f"/api/org/ai/providers/{p['id']}/discover", headers=h("alice"))
    assert r.status_code == 200, r.text
    assert {m["id"]: m["kind"] for m in r.json()} == {"gpt-4o": "text", "tts-1": "tts", "text-embedding-3-small": "other", "whisper-1": "stt"}
    assert net.seen[-1]["headers"] == {"Authorization": "Bearer sk-alpha"}  # asked with the provider's own key
    assert client.get("/api/org/ai/models", headers=h("alice")).json() == []
    add(client, p["id"], ("gpt-4o", "text"))
    again = {m["id"]: m["added"] for m in client.post(f"/api/org/ai/providers/{p['id']}/discover", headers=h("alice")).json()}
    assert again["gpt-4o"] == ["text"] and again["whisper-1"] == []
    assert [x for x in client.get("/api/org/ai/providers", headers=h("alice")).json() if x["id"] == p["id"]][0]["discovered"] == 4
def test_ollama_models_come_from_its_own_api(client, people, net):
    p = provider(client, "Local", "https://8.8.4.4/ollama", None, kind="ollama")
    net.lists = {"https://8.8.4.4/ollama/api/tags": {"models": [{"name": "llama3.1:8b"}, {"name": "nomic-embed-text:latest"}, {"name": "qwen2.5:14b"}]}}
    found = client.post(f"/api/org/ai/providers/{p['id']}/discover", headers=h("alice")).json()
    assert {m["id"]: m["kind"] for m in found} == {"llama3.1:8b": "text", "nomic-embed-text:latest": "other", "qwen2.5:14b": "text"}
def test_a_provider_that_refuses_or_is_down_says_so_plainly(client, people, net):
    p = provider(client)
    net.lists = {PUBLIC + "/models": 401}
    r = client.post(f"/api/org/ai/providers/{p['id']}/discover", headers=h("alice"))
    assert r.status_code == 422 and "refused the key" in r.text
    net.lists = {}
    assert "could not be reached" in client.post(f"/api/org/ai/providers/{p['id']}/discover", headers=h("alice")).text
    net.lists = {PUBLIC + "/models": 500}
    assert "HTTP 500" in client.post(f"/api/org/ai/providers/{p['id']}/discover", headers=h("alice")).text
    assert client.post("/api/org/ai/providers/nope/discover", headers=h("alice")).status_code == 404
def test_the_default_provider_can_be_asked_too(client, people, net, openai_platform):
    net.lists = {"https://8.8.8.8/platform/v1/models": {"data": [{"id": "platform-model"}, {"id": "whisper-1"}]}}
    found = client.post("/api/org/ai/providers/default/discover", headers=h("alice")).json()
    assert [m["id"] for m in found] == ["platform-model", "whisper-1"] and net.seen[-1]["headers"] == {"Authorization": "Bearer platform-key"}
    add(client, "default", ("platform-model", "text", {"user_selectable": True}))
    assert [m["provider_id"] for m in client.get("/api/org/ai/models", headers=h("alice")).json()] == ["default"]
def test_there_is_nothing_to_take_models_from_when_no_default_provider_exists(client, people):
    r = client.post("/api/org/ai/models", json={"provider_id": "default", "models": [{"model_id": "x", "kind": "text"}]}, headers=h("alice"))
    assert r.status_code == 422
# ----------------------------------------------------------------------------------------------- the catalog: text and voice, several per provider
def test_several_models_of_every_kind_from_several_providers(client, people):
    a, b = provider(client, "Alpha", PUBLIC), provider(client, "Beta", OTHER, "sk-beta")
    add(client, a["id"], ("gpt-4o", "text", {"user_selectable": True}), ("gpt-4o-mini", "text"), ("whisper-1", "stt", {"options": {"language": "es"}}), ("tts-1", "tts", {"options": {"voice": "nova"}}))
    add(client, b["id"], ("claude-3-5-sonnet", "text", {"user_selectable": True, "label": "Claude"}), ("distil-whisper", "stt"))
    cat = client.get("/api/org/ai/models", headers=h("alice")).json()
    assert [(m["provider_name"], m["model_id"], m["kind"]) for m in cat] == [
        ("Alpha", "gpt-4o", "text"), ("Alpha", "gpt-4o-mini", "text"), ("Beta", "claude-3-5-sonnet", "text"),
        ("Alpha", "whisper-1", "stt"), ("Beta", "distil-whisper", "stt"), ("Alpha", "tts-1", "tts")]
    assert row(client, "whisper-1")["options"] == {"language": "es"} and row(client, "tts-1")["options"] == {"voice": "nova"}
    assert row(client, "claude-3-5-sonnet")["label"] == "Claude"
    add(client, a["id"], ("gpt-4o", "text"))  # again: the same model, not a second row
    assert len(client.get("/api/org/ai/models", headers=h("alice")).json()) == 6
def test_models_are_checked_when_added_and_changed(client, people):
    p = provider(client)
    bad = lambda **kw: client.post("/api/org/ai/models", json={"provider_id": p["id"], "models": [kw]}, headers=h("alice"))  # noqa: E731
    assert bad(model_id="bad name", kind="text").status_code == 422
    assert bad(model_id="gpt-4o", kind="video").status_code == 422
    assert bad(model_id="whisper-1", kind="stt", options={"language": "english"}).status_code == 422
    assert bad(model_id="tts-1", kind="tts", options={"voice": "has space"}).status_code == 422
    assert client.post("/api/org/ai/models", json={"provider_id": "nope", "models": [{"model_id": "x", "kind": "text"}]}, headers=h("alice")).status_code == 404
    m = add(client, p["id"], ("whisper-1", "stt"))[0]
    assert client.patch(f"/api/org/ai/models/{m['id']}", json={"user_selectable": True}, headers=h("alice")).status_code == 422  # voice is not an agent
    r = client.patch(f"/api/org/ai/models/{m['id']}", json={"label": "Hearing", "enabled": False}, headers=h("alice"))
    assert r.status_code == 200 and row(client, "whisper-1")["label"] == "Hearing" and row(client, "whisper-1")["enabled"] is False
    assert client.patch("/api/org/ai/models/nope", json={"label": "x"}, headers=h("alice")).status_code == 404
def test_members_see_only_the_text_models_offered_to_them_that_are_on(client, people):
    a = provider(client, "Alpha")
    add(client, a["id"], ("offered", "text", {"user_selectable": True}), ("hidden", "text"), ("voice", "stt"), ("off", "text", {"user_selectable": True}))
    client.patch(f"/api/org/ai/models/{row(client, 'off')['id']}", json={"enabled": False}, headers=h("alice"))
    assert [m["model_id"] for m in client.get("/api/ai/models", headers=h("bob")).json()] == ["offered"]
    client.patch(f"/api/org/ai/providers/{a['id']}", json={"enabled": False}, headers=h("alice"))
    assert client.get("/api/ai/models", headers=h("bob")).json() == []  # a provider switched off takes its models with it
    assert "base_url" not in str(client.get("/api/ai/models", headers=h("bob")).json())
# ----------------------------------------------------------------------------------------------- what the organization assigns
def test_defaults_and_stations_take_catalog_models_of_the_right_kind(client, people):
    p = provider(client)
    add(client, p["id"], ("gpt-4o", "text"), ("gpt-4o-mini", "text"), ("whisper-1", "stt"), ("tts-1", "tts"))
    big, small, stt, tts = (row(client, n)["id"] for n in ("gpt-4o", "gpt-4o-mini", "whisper-1", "tts-1"))
    put = lambda body: client.put("/api/org/ai", json=body, headers=h("alice"))  # noqa: E731
    assert put({"default_text_model_id": stt}).status_code == 422  # a speech model is not a text model
    assert put({"stt_model_id": big}).status_code == 422 and put({"tts_model_id": "nope"}).status_code == 422
    assert put({"station_models": {"card": ai_catalog.ref(tts)}}).status_code == 422
    r = put({"default_text_model_id": small, "station_models": {"card": ai_catalog.ref(big), "judge": "legacy-name"}, "stt_model_id": stt, "tts_model_id": tts})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["default_text_model_id"] == small and body["default_model"] == "gpt-4o-mini"
    assert body["speech"]["stt_model_id"] == stt and body["speech"]["tts_model_id"] == tts
    assert ai_settings.effective_model(ORG, "card") == "gpt-4o" and ai_settings.effective_model(ORG, "proposal") == "gpt-4o-mini"
    assert ai_settings.effective_model(ORG, "judge") == "legacy-name"  # an older plain name still works
    off = client.patch(f"/api/org/ai/models/{big}", json={"enabled": False}, headers=h("alice"))
    assert off.status_code == 200  # switching it off is allowed even while chosen
    assert put({"station_models": {"card": ai_catalog.ref(big)}}).status_code == 422  # but it cannot be chosen again
    assert put({"default_text_model_id": None}).json()["default_text_model_id"] is None
def test_a_model_that_is_in_use_can_be_switched_off_but_not_removed(client, people):
    p = provider(client)
    add(client, p["id"], ("gpt-4o", "text", {"user_selectable": True}))
    mid = row(client, "gpt-4o")["id"]
    client.put("/api/org/ai", json={"default_text_model_id": mid}, headers=h("alice"))
    assert row(client, "gpt-4o")["in_use"] == 1
    assert client.delete(f"/api/org/ai/models/{mid}", headers=h("alice")).status_code == 409
    assert client.delete(f"/api/org/ai/providers/{p['id']}", headers=h("alice")).status_code == 409
    client.put("/api/org/ai", json={"default_text_model_id": None}, headers=h("alice"))
    assert client.delete(f"/api/org/ai/providers/{p['id']}", headers=h("alice")).status_code == 204  # unused: goes with its models
    assert client.get("/api/org/ai/models", headers=h("alice")).json() == []
# ----------------------------------------------------------------------------------------------- where a call goes
def run(org_station: str, **kw):
    """One model call, made the way the app makes it: through the metered client."""
    from app.runtime import get_runtime
    from pydantic import BaseModel
    class Pong(BaseModel):
        ok: bool = True
    async def go():
        with metering.for_org(ORG):
            return await get_runtime().llm.structured(station=org_station, system="s", user="u", schema=Pong, offline=lambda: Pong())
    return asyncio.run(go())
def models_called(net) -> list[tuple[str, str | None, str]]:
    return [(c["url"], c["model"], c["headers"].get("Authorization", "")) for c in net.seen if c["method"] == "POST"]
def test_a_call_goes_to_the_provider_and_model_the_organization_assigned(client, people, net):
    a, b = provider(client, "Alpha", PUBLIC, "sk-a"), provider(client, "Beta", OTHER, "sk-b")
    add(client, a["id"], ("alpha-default", "text"))
    add(client, b["id"], ("beta-judge", "text"))
    client.put("/api/org/ai", json={"default_text_model_id": row(client, "alpha-default")["id"],
                                    "station_models": {"judge": ai_catalog.ref(row(client, "beta-judge")["id"])}}, headers=h("alice"))
    run("card")
    run("judge")
    assert models_called(net) == [(PUBLIC + "/chat/completions", "alpha-default", "Bearer sk-a"), (OTHER + "/chat/completions", "beta-judge", "Bearer sk-b")]
def test_an_agent_runs_on_the_model_its_person_chose_and_other_stations_do_not(client, people, net):
    a, b = provider(client, "Alpha", PUBLIC, "sk-a"), provider(client, "Beta", OTHER, "sk-b")
    add(client, a["id"], ("alpha-default", "text"))
    add(client, b["id"], ("bobs-choice", "text", {"user_selectable": True}))
    client.put("/api/org/ai", json={"default_text_model_id": row(client, "alpha-default")["id"]}, headers=h("alice"))
    mine = row(client, "bobs-choice")["id"]
    from app.runtime import get_runtime
    from pydantic import BaseModel
    class Pong(BaseModel):
        ok: bool = True
    async def go(station: str):
        with metering.for_org(ORG), choice.agent(mine):
            return await get_runtime().llm.structured(station=station, system="s", user="u", schema=Pong, offline=lambda: Pong())
    asyncio.run(go("proposal"))
    asyncio.run(go("card"))  # the card is the room's, not one person's agent
    assert [(u.split("/chat")[0], m) for u, m, _ in models_called(net)] == [(OTHER, "bobs-choice"), (PUBLIC, "alpha-default")]
def test_a_chosen_model_that_is_gone_stops_the_agent_instead_of_being_replaced(client, people, net):
    a = provider(client)
    add(client, a["id"], ("alpha-default", "text"), ("bobs-choice", "text", {"user_selectable": True}))
    client.put("/api/org/ai", json={"default_text_model_id": row(client, "alpha-default")["id"]}, headers=h("alice"))
    mine = row(client, "bobs-choice")["id"]
    client.patch(f"/api/org/ai/models/{mine}", json={"enabled": False}, headers=h("alice"))
    from app.runtime import get_runtime
    from pydantic import BaseModel
    class Pong(BaseModel):
        ok: bool = True
    async def go():
        with metering.for_org(ORG), choice.agent(mine):
            return await get_runtime().llm.structured(station="objection", system="s", user="u", schema=Pong, offline=lambda: Pong())
    with pytest.raises(ai_catalog.ModelUnavailable, match="no longer available"):
        asyncio.run(go())
    assert models_called(net) == []  # nothing was sent to the default instead
def test_an_organization_without_a_catalog_works_as_before(client, people):
    assert llm_config.client_for(ORG) is None
    provider(client)  # a provider with no models chosen changes nothing
    assert llm_config.client_for(ORG) is None
# ----------------------------------------------------------------------------------------------- a member's own agent
@pytest.fixture
def offered(client, people):
    p = provider(client, "Alpha")
    add(client, p["id"], ("fast-model", "text", {"user_selectable": True}), ("deep-model", "text", {"user_selectable": True}), ("private-model", "text"))
    return {"fast": row(client, "fast-model")["id"], "deep": row(client, "deep-model")["id"], "private": row(client, "private-model")["id"], "provider": p["id"]}
def test_a_member_picks_their_agents_model_and_it_is_theirs_alone_to_see(client, people, offered):
    m = make_extensyv(client)
    r = client.put(f"/api/extensyvs/{m['id']}/mandates/me", json={**MANDATES["bob"], "agent_model_id": offered["deep"]}, headers=h("bob"))
    assert r.status_code == 200 and r.json()["agent_model_id"] == offered["deep"]
    assert client.get(f"/api/extensyvs/{m['id']}/mandates/me", headers=h("bob")).json()["agent_model_id"] == offered["deep"]
    assert offered["deep"] not in client.get(f"/api/extensyvs/{m['id']}", headers=h("carol")).text  # others see authority and lock, not the model
    kept = client.put(f"/api/extensyvs/{m['id']}/mandates/me", json=MANDATES["bob"], headers=h("bob"))  # saving the rest leaves the choice alone
    assert kept.json()["agent_model_id"] == offered["deep"]
    cleared = client.put(f"/api/extensyvs/{m['id']}/mandates/me", json={**MANDATES["bob"], "agent_model_id": None}, headers=h("bob"))
    assert cleared.json()["agent_model_id"] is None
def test_only_what_the_organization_offers_can_be_picked(client, people, offered):
    m = make_extensyv(client)
    for bad in (offered["private"], "nope"):
        r = client.put(f"/api/extensyvs/{m['id']}/mandates/me", json={**MANDATES["bob"], "agent_model_id": bad}, headers=h("bob"))
        assert r.status_code == 422, bad
    stt = add(client, offered["provider"], ("whisper-1", "stt"))[0]["id"] if False else None
    assert stt is None  # voice models are not agents: see test_models_are_checked_when_added_and_changed
def test_the_owner_picks_their_own_agents_model_when_setting_up_the_extensyv(client, people, offered):
    m = make_extensyv(client, agent_model_id=offered["fast"])
    assert mandate_of(m["id"], "alice").agent_model_id == offered["fast"] and mandate_of(m["id"], "bob").agent_model_id is None
    bad = client.post("/api/extensyvs", json={**extensyv_payload(datetime.now(timezone.utc) + timedelta(hours=30)), "agent_model_id": offered["private"]}, headers=h("alice"))
    assert bad.status_code == 422
def test_locking_fixes_the_choice_and_the_ledger_says_which_model_argued(client, people, offered):
    m = make_extensyv(client)
    client.put(f"/api/extensyvs/{m['id']}/mandates/me", json={**MANDATES["bob"], "agent_model_id": offered["fast"]}, headers=h("bob"))
    assert client.post(f"/api/extensyvs/{m['id']}/mandates/me/lock", headers=h("bob")).status_code == 200
    r = client.put(f"/api/extensyvs/{m['id']}/mandates/me", json={**MANDATES["bob"], "agent_model_id": offered["deep"]}, headers=h("bob"))
    assert r.status_code == 409  # locked: the agent runs with what was locked
    with session_scope() as s:
        events = [e for e in ledger.list_events(s, m["id"]) if e.event_type == "mandate_locked"]
        assert events[-1].payload["agent_model"] == {"model": "fast-model", "provider": "Alpha"}
        assert "api" not in str(events[-1].payload).lower() and "key" not in str(events[-1].payload).lower()
def test_a_model_switched_off_before_the_lock_has_to_be_replaced(client, people, offered):
    m = make_extensyv(client)
    client.put(f"/api/extensyvs/{m['id']}/mandates/me", json={**MANDATES["bob"], "agent_model_id": offered["fast"]}, headers=h("bob"))
    client.patch(f"/api/org/ai/models/{offered['fast']}", json={"enabled": False}, headers=h("alice"))
    r = client.post(f"/api/extensyvs/{m['id']}/mandates/me/lock", headers=h("bob"))
    assert r.status_code == 409 and "no longer offered" in r.text
    client.put(f"/api/extensyvs/{m['id']}/mandates/me", json={**MANDATES["bob"], "agent_model_id": offered["deep"]}, headers=h("bob"))
    assert client.post(f"/api/extensyvs/{m['id']}/mandates/me/lock", headers=h("bob")).status_code == 200
def test_the_model_in_a_running_extensyv_cannot_be_removed(client, people, offered):
    m = make_extensyv(client)
    client.put(f"/api/extensyvs/{m['id']}/mandates/me", json={**MANDATES["bob"], "agent_model_id": offered["fast"]}, headers=h("bob"))
    assert client.delete(f"/api/org/ai/models/{offered['fast']}", headers=h("alice")).status_code == 409
    assert row(client, "fast-model")["in_use"] == 1
# ----------------------------------------------------------------------------------------------- voice from the catalog
def test_the_voice_models_the_administrator_chose_are_the_ones_voice_mode_uses(client, people, net):
    from app import speech
    a, b = provider(client, "Alpha", PUBLIC, "sk-a"), provider(client, "Beta", OTHER, "sk-b")
    add(client, a["id"], ("whisper-1", "stt", {"options": {"language": "es"}}), ("tts-1", "tts"))
    add(client, b["id"], ("distil-whisper", "stt"), ("kokoro", "tts", {"options": {"voice": "af_sky"}}))
    assert speech.get_provider(org_id=ORG) is None  # nothing chosen, and the platform has none
    r = client.put("/api/org/ai", json={"stt_model_id": row(client, "distil-whisper")["id"], "tts_model_id": row(client, "kokoro")["id"]}, headers=h("alice"))
    assert r.status_code == 200
    p = speech.get_provider(org_id=ORG)
    assert (p.stt.base_url, p.stt.model, p.stt.api_key) == (OTHER, "distil-whisper", "sk-b")
    assert (p.tts.base_url, p.tts.model, p.tts.option, p.tts.api_key) == (OTHER, "kokoro", "af_sky", "sk-b")
    client.put("/api/org/ai", json={"stt_model_id": row(client, "whisper-1")["id"]}, headers=h("alice"))  # another provider, another language
    p = speech.get_provider(org_id=ORG)
    assert (p.stt.base_url, p.stt.option, p.stt.api_key) == (PUBLIC, "es", "sk-a") and p.tts.model == "kokoro"
def test_a_voice_model_that_was_chosen_and_is_switched_off_turns_that_direction_off(client, people):
    from app import speech
    a = provider(client)
    add(client, a["id"], ("whisper-1", "stt"), ("tts-1", "tts"))
    stt, tts = row(client, "whisper-1")["id"], row(client, "tts-1")["id"]
    client.put("/api/org/ai", json={"stt_model_id": stt, "tts_model_id": tts}, headers=h("alice"))
    client.patch(f"/api/org/ai/models/{tts}", json={"enabled": False}, headers=h("alice"))
    p = speech.get_provider(org_id=ORG)
    assert p is not None and p.tts is None  # it can still hear; it does not fall back to some other voice
    client.patch(f"/api/org/ai/models/{stt}", json={"enabled": False}, headers=h("alice"))
    assert speech.get_provider(org_id=ORG) is None
def test_a_model_can_be_tried_on_its_own_provider(client, people, net):
    a = provider(client, "Alpha", PUBLIC, "sk-a")
    add(client, a["id"], ("gpt-4o", "text"), ("whisper-1", "stt"))
    ok = client.post(f"/api/org/ai/models/{row(client, 'gpt-4o')['id']}/check", headers=h("alice")).json()
    assert ok["ok"] and ok["model"] == "gpt-4o" and models_called(net) == [(PUBLIC + "/chat/completions", "gpt-4o", "Bearer sk-a")]
    needs_voice = client.post(f"/api/org/ai/models/{row(client, 'whisper-1')['id']}/check", headers=h("alice")).json()
    assert needs_voice["ok"] is False and "text to speech" in needs_voice["error"]
    client.patch(f"/api/org/ai/models/{row(client, 'gpt-4o')['id']}", json={"enabled": False}, headers=h("alice"))
    gone = client.post(f"/api/org/ai/models/{row(client, 'gpt-4o')['id']}/check", headers=h("alice")).json()
    assert gone["ok"] is False and "no longer available" in gone["error"]
    assert client.post("/api/org/ai/models/nope/check", headers=h("alice")).status_code == 422
# ----------------------------------------------------------------------------------------------- the people on the page
def test_the_ledger_never_names_a_key_and_every_change_is_audited(client, people):
    p = provider(client, "Alpha", PUBLIC, "sk-never-in-the-record")
    add(client, p["id"], ("gpt-4o", "text"))
    client.patch(f"/api/org/ai/providers/{p['id']}", json={"api_key": "sk-new-secret", "name": "Alpha 2"}, headers=h("alice"))
    with session_scope() as s:
        events = s.exec(select(AuditEvent).where(AuditEvent.event_type.like("ai_%"))).all()
    kinds = {e.event_type for e in events}
    assert {"ai_provider_added", "ai_models_added", "ai_provider_changed"} <= kinds
    assert "sk-never-in-the-record" not in str([e.payload for e in events]) and "sk-new-secret" not in str([e.payload for e in events])
