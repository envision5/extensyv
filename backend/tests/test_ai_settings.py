"""Models and voice per organization: a model for each station, model options, speech to text and text to speech, and the other
numbers an organization can tune. Keys never come back, the platform's key never goes to a host an organization chose, and every
station is on the list."""
from __future__ import annotations
import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
import pytest
from sqlmodel import select
from app import speech
from app.config import get_settings
from app.db import session_scope
from app.llm import stations
from app.models import AuditEvent
from app.services import ai_settings, app_settings, llm_config
from tests.conftest import h
APP = Path(__file__).resolve().parents[1] / "app"
ORG = "acme-org"
PUBLIC = "https://8.8.8.8/v1"  # a literal public address: no DNS needed to pass the outbound check
def put(client, body: dict, user: str = "alice"):
    return client.put("/api/org/ai", json=body, headers=h(user))
def audit_payloads(event: str) -> list[dict]:
    with session_scope() as s:
        return [e.payload for e in s.exec(select(AuditEvent).where(AuditEvent.event_type == event)).all()]
@pytest.fixture
def openai_platform(monkeypatch):
    st = get_settings()
    monkeypatch.setattr(st, "llm_provider", "openai")
    monkeypatch.setattr(st, "llm_api_key", "platform-llm-key")
    monkeypatch.setattr(st, "llm_model", "platform-model")
    return st
# ----------------------------------------------------------------------------------------------- the list of stations
def test_every_station_the_code_calls_can_be_given_a_model():
    called = set()
    for path in APP.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == "station" and isinstance(node.value, ast.Constant):
                called.add(node.value.value)
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "FormatStation" and isinstance(node.args[0], ast.Constant):
                called.add(node.args[0].value)  # the format steps are built from a table
            if isinstance(node, ast.ClassDef):  # a Station class names itself
                for item in node.body:
                    if isinstance(item, ast.Assign) and any(getattr(t, "id", "") == "name" for t in item.targets) and isinstance(item.value, ast.Constant) \
                            and ("Station" in node.name or "station" in path.name):
                        called.add(item.value.value)
    assert called - stations.NAMES == set(), f"stations without a place in llm/stations.py: {called - stations.NAMES}"
    assert {"ideas", "agenda", "prep"} <= called and {"proposal", "card", "judge", "prep_chat"} <= called  # the scan finds them
def test_the_screen_lists_every_station_with_the_model_it_uses(client, people):
    r = client.get("/api/org/ai", headers=h("alice"))
    assert r.status_code == 200
    body = r.json()
    assert [x["name"] for x in body["stations"]] == [x.name for x in stations.STATIONS]
    assert {x["group"] for x in body["stations"]} == set(body["groups"]) == {"agents", "formats", "assistants", "judges"}
    assert all(x["model"] == "" and x["default"] for x in body["stations"])
    assert client.get("/api/org/ai", headers=h("bob")).status_code == 403
    assert client.put("/api/org/ai", json={}, headers=h("bob")).status_code == 403
# ----------------------------------------------------------------------------------------------- a model for each station
def test_models_are_checked_saved_audited_and_cleared(client, people):
    assert put(client, {"station_models": {"not_a_station": "gpt-4o"}}).status_code == 422
    assert put(client, {"station_models": {"card": "gpt 4o; drop table"}}).status_code == 422
    r = put(client, {"station_models": {"card": "gpt-4o", "prep_chat": "llama3.1:8b", "judge": ""}})
    assert r.status_code == 200, r.text
    mine = {x["name"]: x["model"] for x in r.json()["stations"] if x["model"]}
    assert mine == {"card": "gpt-4o", "prep_chat": "llama3.1:8b"}
    assert audit_payloads("ai_settings_changed")[-1]["station_models"] == mine
    assert ai_settings.effective_model(ORG, "card") == "gpt-4o"
    assert ai_settings.effective_model(ORG, "proposal") == get_settings().model_for("proposal")
    r = put(client, {"station_models": {}})  # the whole map: nothing left in it
    assert [x for x in r.json()["stations"] if x["model"]] == []
def test_a_station_model_reaches_the_client_and_the_others_keep_the_default(client, people, openai_platform):
    assert llm_config.client_for(ORG) is None  # nothing chosen: the platform's own client
    put(client, {"station_models": {"prep_chat": "big-model"}, "temperature": 0.9, "timeout_seconds": 30})
    c = llm_config.client_for(ORG)
    assert c is not None and c.settings.model_for("prep_chat") == "big-model"
    assert c.settings.model_for("proposal") == "platform-model"
    assert c.settings.llm_temperature == 0.9 and c.settings.llm_timeout == 30
    assert get_settings().model_for("prep_chat") == "platform-model"  # the platform's own settings are not changed
    put(client, {"station_models": {}, "temperature": None, "timeout_seconds": None})
    assert llm_config.client_for(ORG) is None
def test_with_a_provider_of_its_own_the_default_model_is_the_providers_and_stations_still_override(client, people, openai_platform):
    r = client.put("/api/org/llm", json={"provider": "openai", "base_url": PUBLIC, "model": "org-default", "api_key": "k"}, headers=h("alice"))
    assert r.status_code == 200, r.text
    put(client, {"station_models": {"card": "org-card"}})
    c = llm_config.client_for(ORG)
    assert c.settings.model_for("card") == "org-card" and c.settings.model_for("proposal") == "org-default"
    body = client.get("/api/org/ai", headers=h("alice")).json()
    assert body["default_model"] == "org-default" and body["own_provider"] is True
    changed = llm_config.client_for(ORG)
    put(client, {"station_models": {"card": "newer"}})
    assert llm_config.client_for(ORG) is not changed  # a change is picked up at once
def test_full_agents_use_the_agent_model(client, people, openai_platform):
    assert llm_config.endpoint_for(ORG) is None
    put(client, {"station_models": {"agent": "agent-model"}})
    e = llm_config.endpoint_for(ORG)
    assert e["model"] == "agent-model" and e["api_key"] == "platform-llm-key"
def test_temperature_and_timeout_have_limits(client, people):
    assert put(client, {"temperature": 3}).status_code == 422
    assert put(client, {"timeout_seconds": 1}).status_code == 422
    assert put(client, {"temperature": 0, "timeout_seconds": 45}).json()["temperature"] == 0
# ----------------------------------------------------------------------------------------------- voice
class FakeHttp:
    calls: list[dict] = []
    def __init__(self, *a, **k):
        pass
    async def __aenter__(self):
        return self
    async def __aexit__(self, *_):
        return False
    async def post(self, url, headers=None, data=None, files=None, json=None):
        FakeHttp.calls.append({"url": url, "headers": headers or {}, "data": data, "json": json})
        if url.endswith("/audio/speech"):
            return SimpleNamespace(status_code=200, content=b"AUDIO", json=lambda: {})
        return SimpleNamespace(status_code=200, content=b"", json=lambda: {"text": "Extensyv voice check."})
@pytest.fixture
def fake_speech(monkeypatch):
    FakeHttp.calls = []
    monkeypatch.setattr(speech, "http_factory", lambda: FakeHttp())
    return FakeHttp
def test_speech_addresses_must_be_public_https_and_the_key_never_comes_back(client, people):
    assert put(client, {"stt": {"base_url": "http://speech.example.com/v1"}}).status_code == 422
    assert put(client, {"stt": {"base_url": "https://127.0.0.1/v1"}}).status_code == 422
    assert put(client, {"tts": {"voice": "no spaces allowed"}}).status_code == 422
    assert put(client, {"stt": {"language": "english"}}).status_code == 422
    r = put(client, {"stt": {"base_url": PUBLIC, "model": "whisper-large", "language": "es", "api_key": "sk-very-secret"},
                     "tts": {"base_url": PUBLIC, "model": "tts-hd", "voice": "nova", "api_key": "sk-also-secret"}})
    assert r.status_code == 200, r.text
    assert "sk-very-secret" not in r.text and "sk-also-secret" not in r.text
    sp = r.json()["speech"]
    assert sp["stt"]["has_api_key"] and sp["stt"]["model"] == "whisper-large" and sp["stt"]["language"] == "es"
    assert sp["tts"]["voice"] == "nova" and sp["tts"]["model_custom"] is True
    assert "sk-very-secret" not in str(audit_payloads("ai_settings_changed")) and "sk-also-secret" not in str(audit_payloads("ai_settings_changed"))
    with session_scope() as s:
        assert "sk-very-secret" not in str(ai_settings.get(s, ORG).stt)  # sealed at rest
    put(client, {"stt": {"api_key": ""}})  # "" removes the key; a field left out keeps its value
    again = client.get("/api/org/ai", headers=h("alice")).json()["speech"]["stt"]
    assert again["has_api_key"] is False and again["model"] == "whisper-large"
def test_voice_uses_the_organizations_own_services_for_each_direction(client, people, fake_speech):
    put(client, {"stt": {"base_url": "https://8.8.8.8/stt", "model": "whisper-large", "language": "es", "api_key": "stt-key"},
                 "tts": {"base_url": "https://8.8.4.4/tts", "model": "tts-hd", "voice": "nova", "api_key": "tts-key"}})
    p = speech.get_provider(org_id=ORG)
    assert p is not None
    text = asyncio.run(p.transcribe(b"x", "audio/webm"))
    audio, _ = asyncio.run(p.synthesize("hello"))
    stt, tts = fake_speech.calls
    assert stt["url"] == "https://8.8.8.8/stt/audio/transcriptions" and stt["headers"] == {"Authorization": "Bearer stt-key"}
    assert stt["data"] == {"model": "whisper-large", "language": "es"} and text == "Extensyv voice check."
    assert tts["url"] == "https://8.8.4.4/tts/audio/speech" and tts["headers"] == {"Authorization": "Bearer tts-key"}
    assert tts["json"]["model"] == "tts-hd" and tts["json"]["voice"] == "nova" and audio == b"AUDIO"
    assert client.get("/api/speech/status", headers=h("bob")).json()["configured"] is True
def test_the_platforms_key_is_never_sent_to_an_address_an_organization_chose(client, people, monkeypatch):
    st = get_settings()
    for k, v in {"speech_provider": "openai", "speech_api_key": "platform-speech-key", "speech_base_url": "https://speech.platform.example/v1"}.items():
        monkeypatch.setattr(st, k, v)
    assert speech.get_provider(org_id=ORG).stt.api_key == "platform-speech-key"  # nothing chosen: the platform's service and key
    put(client, {"stt": {"base_url": PUBLIC}})
    assert speech.get_provider(org_id=ORG).stt.api_key == ""  # their address, so not the platform's key
    put(client, {"stt": {"base_url": "", "model": "my-whisper"}})  # their model on the platform's address keeps the platform's key
    e = speech.get_provider(org_id=ORG).stt
    assert (e.base_url, e.model, e.api_key) == ("https://speech.platform.example/v1", "my-whisper", "platform-speech-key")
def test_an_organization_can_bring_its_own_speech_when_the_platform_has_none(client, people):
    assert get_settings().speech_provider == "none" and speech.get_provider(org_id=ORG) is None
    assert client.get("/api/speech/status", headers=h("bob")).json()["configured"] is False
    put(client, {"stt": {"base_url": PUBLIC, "model": "whisper-1"}})
    p = speech.get_provider(org_id=ORG)
    assert p is not None and p.tts is None  # hearing is enough for voice mode; speaking is optional
    with pytest.raises(speech.SpeechError, match="Text to speech is not set up"):
        asyncio.run(p.synthesize("hello"))
    assert client.get("/api/speech/status", headers=h("bob")).json()["speaks"] is False
def test_voice_can_be_switched_off_for_the_organization(client, people, monkeypatch):
    put(client, {"stt": {"base_url": PUBLIC, "model": "whisper-1"}})
    assert speech.get_provider(org_id=ORG) is not None
    put(client, {"speech_enabled": False})
    assert speech.get_provider(org_id=ORG) is None
    assert client.get("/api/speech/status", headers=h("bob")).json()["configured"] is False
    put(client, {"speech_enabled": True})
    assert speech.get_provider(org_id=ORG) is not None
def test_checks_say_what_happened_and_never_show_a_key(client, people, fake_speech, monkeypatch):
    r = client.post("/api/org/ai/check/llm", json={"station": "card"}, headers=h("alice"))
    assert r.status_code == 200 and r.json()["ok"] and r.json()["provider"] == "mock"
    assert client.post("/api/org/ai/check/llm", json={"station": "nope"}, headers=h("alice")).status_code == 422
    assert client.post("/api/org/ai/check/speech/tts", headers=h("alice")).json()["ok"] is False  # nothing set up yet
    put(client, {"stt": {"base_url": PUBLIC, "model": "w", "api_key": "sk-secret"}, "tts": {"base_url": PUBLIC, "model": "t", "voice": "nova"}})
    tts = client.post("/api/org/ai/check/speech/tts", headers=h("alice")).json()
    stt = client.post("/api/org/ai/check/speech/stt", headers=h("alice")).json()
    assert tts["ok"] and tts["bytes"] == 5 and stt["ok"] and stt["heard"] == "Extensyv voice check."
    class Boom:
        provider = "openai"
        async def structured(self, **_):
            raise RuntimeError("HTTP 401 from the model")
    monkeypatch.setattr(llm_config, "client_for", lambda org, platform=None: Boom())
    bad = client.post("/api/org/ai/check/llm", json={"station": "card"}, headers=h("alice")).json()
    assert bad["ok"] is False and "401" in bad["error"] and "sk-secret" not in str(bad)
    assert client.post("/api/org/ai/check/llm", json={}, headers=h("bob")).status_code == 403
# ----------------------------------------------------------------------------------------------- the other numbers
def test_numbers_are_checked_against_their_limits_and_clear_back_to_the_platforms(client, people):
    r = client.patch("/api/org/settings", json={"insights_min_evidence": 9, "setup_default_duration_minutes": 45, "trust_minutes_per_action": 2.5}, headers=h("alice"))
    assert r.status_code == 200, r.text
    assert (app_settings.for_org(ORG, "insights_min_evidence"), app_settings.for_org(ORG, "setup_default_duration_minutes"),
            app_settings.for_org(ORG, "trust_minutes_per_action")) == (9, 45, 2.5)
    assert app_settings.for_org(ORG, "insights_min_pings") == get_settings().insights_min_pings  # untouched: the platform's
    for bad in ({"insights_min_evidence": 0}, {"insights_min_evidence": 101}, {"setup_default_lead_hours": 400}, {"ping_escalation_minutes_max": 1},
                {"trust_minutes_per_action": 0}, {"insights_min_pings": "five"}):
        assert client.patch("/api/org/settings", json=bad, headers=h("alice")).status_code == 422, bad
    listing = {x["key"]: x for x in client.get("/api/org/app-settings", headers=h("alice")).json()}
    assert set(listing) == app_settings.KEYS
    assert listing["insights_min_evidence"] == {"key": "insights_min_evidence", "group": "measurement", "kind": "int", "min": 1, "max": 100,
                                               "default": get_settings().insights_min_evidence, "value": 9, "custom": True}
    assert listing["insights_min_pings"]["custom"] is False
    client.patch("/api/org/settings", json={"insights_min_evidence": None}, headers=h("alice"))  # null: back to the platform's
    assert app_settings.for_org(ORG, "insights_min_evidence") == get_settings().insights_min_evidence
    assert "insights_min_evidence" not in client.get("/api/org", headers=h("alice")).json()["settings"]
    assert client.get("/api/org/app-settings", headers=h("bob")).status_code == 403
    assert client.patch("/api/org/settings", json={"insights_min_evidence": 3}, headers=h("bob")).status_code == 403
def test_members_get_the_defaults_their_forms_start_from_and_nothing_else(client, people):
    client.patch("/api/org/settings", json={"setup_default_duration_minutes": 50, "insights_min_evidence": 8}, headers=h("alice"))
    org = client.get("/api/org", headers=h("bob")).json()
    assert org["defaults"] == {"setup_default_duration_minutes": 50, "setup_default_lead_hours": 24}
    assert "settings" not in org
def test_insights_use_the_organizations_evidence_threshold(client, demo):
    client.patch("/api/org/settings", json={"insights_min_evidence": 7}, headers=h("alice"))
    row = {t["format"]: t for t in client.get("/api/insights/types", headers=h("alice")).json()["types"]}["decision"]
    assert row["needed"] == 7 and row["measured"] is False
def test_numbers_that_are_not_in_the_list_are_refused(client, people):
    assert client.patch("/api/org/settings", json={"agent_engine": "harness"}, headers=h("alice")).status_code in (200, 422)
    from app.services import orgs
    from app.services.errors import Invalid
    with session_scope() as s, pytest.raises(Invalid):
        orgs.update_settings(s, orgs.get_org(s, ORG), "alice", {"agent_engine": "harness"})
