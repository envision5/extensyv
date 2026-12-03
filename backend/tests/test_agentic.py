"""Agentic stations without a model: trace reduction, the harness path with a fake runtime, fallback, wiring."""
from __future__ import annotations

import asyncio
import json

import pytest

from app.agents import agentic
from app.agents.agentic import AgenticStation, HarnessPool, persona
from app.agents.harness import AskResult, HarnessEngine, TraceBuilder, turn_error
from app.agents.schemas import EvidenceInput, ProposalInput
from app.config import Settings
from app.db import session_scope
from app.orchestrator.context import load_context
from app.runtime import build_runtime


def ev(etype: str, data: dict, session: str = "root") -> tuple[str, dict]:
    return "session.event", {"sessionId": session, "event": {"type": etype, "data": data}}


def test_trace_builder_reduces_harness_events():
    tb = TraceBuilder("root")
    steps = [tb.step(*e) for e in [
        ev("tool/call", {"callId": "c1", "name": "web_search", "arguments": '{"queries":["acme pricing"]}'}),
        ev("tool/result", {"message": {"toolCallId": "c1", "content": [{"type": "text", "text": "Sources: ..."}],
                                       "isError": False}}),
        ev("subagent/descriptor", {"label": "Check Beta reviews"}, session="child"),
        ev("tool/call", {"callId": "c2", "name": "web_fetch", "arguments": '{"url":"https://beta.example"}'},
           session="child"),
        ev("tool/call", {"callId": "c3", "name": "wait_agent", "arguments": "{}"}),
        ev("assistant/message", {"message": {"content": [{"type": "text", "text": "{\"position\": \"x\"}"}]}}),
        ev("llm/retry", {"retry": 1, "maxRetries": 10, "failure": {"message": "429: slow down"}}),
        ev("turn/end", {"reason": {"kind": "error", "error": {"code": "RATE_LIMIT", "message": "429"}}}),
        ev("step/start", {"turn": 1}),
        ("session.status", {"status": "idle"}),
    ]]
    kinds = [s and s["kind"] for s in steps]
    assert kinds == ["tool_call", "tool_result", "subagent", "tool_call", "tool_call", "message", "retry", "error",
                     None, None]
    assert steps[1]["tool"] == "web_search" and steps[1]["output"].startswith("Sources")
    assert steps[3]["actor"] == "subagent:Check Beta reviews"
    assert steps[4]["housekeeping"] is True and steps[0]["housekeeping"] is False
    assert turn_error([s for s in steps if s])["code"] == "RATE_LIMIT"


def call(tool: str, inp: str = "{}", actor: str = "agent") -> dict:
    return {"kind": "tool_call", "tool": tool, "input": inp, "actor": actor, "housekeeping": False}


BASE_STEPS = [call("mcp__extensyv__compare_costs"),
              call("web_fetch", '{"url":"https://acme.example/terms"}', "subagent:terms"),
              {"kind": "subagent", "label": "terms", "actor": "agent"}]
RESEARCH = [call("web_search", '{"queries":["saas renewal benchmark"]}'),
            call("mcp__extensyv__search_precedents", '{"query":"renewal"}')]


class FakeRuntime:
    """`turns` lists the tool steps of each turn; the default covers thorough mode's required research."""

    def __init__(self, answers: list[str], turns: list[list[dict]] | None = None):
        self.answers, self.prompts, self.on_raw = list(answers), [], None
        self.turns = list(turns) if turns is not None else None

    def ask(self, prompt: str, *, session_id: str, on_step=None, timeout: float = 0) -> AskResult:  # noqa: ANN001
        self.prompts.append((session_id, prompt))
        steps = (self.turns.pop(0) if self.turns else []) if self.turns is not None else BASE_STEPS + RESEARCH
        if on_step:
            for step in steps:
                on_step(step)
        if self.on_raw:
            self.on_raw("session.event", {"event": {"type": "step/start"}})
        return AskResult(text=self.answers.pop(0), finish_reason="completed", steps=[])

    def close(self) -> None:
        pass


class AvailableEngine(HarnessEngine):
    def problem(self) -> str | None:
        return None


def _station(monkeypatch, settings: Settings, runtime: FakeRuntime, kind: str = "proposal") -> AgenticStation:  # noqa: ANN001
    pool = HarnessPool(AvailableEngine(settings), settings)
    monkeypatch.setattr(pool, "acquire", lambda ctx, org, user: runtime)
    base = build_runtime(settings=settings).stations
    return AgenticStation(getattr(base, kind), pool, settings)


def _ctx(demo: dict):  # noqa: ANN202
    from app.runtime import get_runtime
    with session_scope() as s:
        return load_context(s, demo["decisions"]["Acme renewal"]["id"], get_runtime().llm, get_runtime().settings)


def test_harness_answer_is_validated_normalised_and_traced(client, demo, settings, monkeypatch):
    answer = json.dumps({"position": "Bob backs Beta for optionality.", "ranking": ["beta-12", "bogus"],
                         "confidence": 1.7})
    runtime = FakeRuntime(["Here you go:\n```json\n" + answer + "\n```"])
    station = _station(monkeypatch, settings, runtime)
    ctx = _ctx(demo)
    out = asyncio.run(station.run(ProposalInput(mode="position", user_id="bob"), ctx))
    assert out.ranking == ["beta-12", "acme-18"] and out.confidence == 1.0  # normalised like the classic station
    session, prompt = runtime.prompts[0]
    assert session == f"{ctx.decision_id}-bob"  # one persistent session per decision and principal
    assert "mcp__extensyv__compare_costs" in prompt and '"ranking"' in prompt  # tool guide and JSON schema
    record = ctx.traces[("proposal", "bob")]
    assert record["engine"] == "harness" and record["tool_calls"] == 4 and record["web_fetches"] == 1
    assert record["web_searches"] == 1 and record["research_missing"] == []
    assert record["subagents"] == ["terms"] and record["sources"] == ["https://acme.example/terms"]
    assert record["model_requests"] == 1


def test_invalid_json_gets_one_repair_turn(client, demo, settings, monkeypatch):
    good = json.dumps({"support": [{"option_id": "acme-18", "fact": "Lowest annual cost."}], "oppose": []})
    runtime = FakeRuntime(["not json at all", good])
    station = _station(monkeypatch, settings, runtime, "evidence")
    out = asyncio.run(station.run(EvidenceInput(user_id="carol"), _ctx(demo)))
    assert out.support[0].fact == "Lowest annual cost."
    assert "not valid for the schema" in runtime.prompts[1][1] and runtime.prompts[1][0] == runtime.prompts[0][0]


def test_a_failing_agent_falls_back_to_the_single_call_station_and_says_so(client, demo, settings, monkeypatch):
    runtime = FakeRuntime(["no json", "still no json"])  # invalid twice
    station = _station(monkeypatch, settings, runtime, "evidence")
    ctx = _ctx(demo)
    out = asyncio.run(station.run(EvidenceInput(user_id="carol"), ctx))
    assert out is not None  # the mock single-call station answered
    assert ctx.traces[("evidence", "carol")]["engine"] == "llm"
    strict = Settings(**{**settings.model_dump(), "harness_fallback": False}, _env_file=None)
    station = _station(monkeypatch, strict, FakeRuntime(["no json", "no json"]), "evidence")
    with pytest.raises(Exception):
        asyncio.run(station.run(EvidenceInput(user_id="carol"), _ctx(demo)))


def test_unavailable_harness_uses_the_classic_station(client, demo, settings):
    pool = HarnessPool(HarnessEngine(settings), settings)  # mock LLM provider: harness not available
    assert "real model provider" in pool.engine.problem()
    station = AgenticStation(build_runtime(settings=settings).stations.proposal, pool, settings)
    ctx = _ctx(demo)
    out = asyncio.run(station.run(ProposalInput(mode="position", user_id="alice"), ctx))
    assert out.ranking and ("proposal", "alice") not in ctx.traces


def test_persona_names_the_principal_and_role(client, demo):
    ctx = _ctx(demo)
    assert "Alice Chen's advocate" in persona(ctx, "alice") and "the decider" in persona(ctx, "alice")
    assert "consulted participant" in persona(ctx, "bob")


def test_engine_setting_selects_agentic_stations(settings):
    rt = build_runtime(settings=Settings(**{**settings.model_dump(), "agent_engine": "harness"}, _env_file=None))
    assert isinstance(rt.stations.proposal, AgenticStation) and isinstance(rt.stations.objection, AgenticStation)
    assert not isinstance(rt.stations.card, AgenticStation) and hasattr(rt.stations, "pool")
    assert agentic.TOOL_GUIDE.count("mcp__extensyv__") == 5
    for tool in ("search_documents", "ask_my_person", "my_track_record", "propose_action_item",
                 "get_format_context", "find_meeting_slot"):
        assert tool in agentic.FULL_TOOL_GUIDE


def _thorough(demo):  # noqa: ANN001, ANN202
    ctx = _ctx(demo)
    ctx.effort = "thorough"
    return ctx


def test_thorough_mode_asks_once_for_missing_research_then_accepts(client, demo, settings, monkeypatch):
    good = json.dumps({"support": [{"option_id": "acme-18", "fact": "Lowest annual cost."}], "oppose": []})
    runtime = FakeRuntime([good, good], turns=[BASE_STEPS, []])  # no research, and none after the reminder
    ctx = _thorough(demo)
    out = asyncio.run(_station(monkeypatch, settings, runtime, "evidence").run(EvidenceInput(user_id="carol"), ctx))
    assert out.support[0].fact == "Lowest annual cost."  # accepted after the one enforcement turn
    assert len(runtime.prompts) == 2 and "web_search or search_precedents" in runtime.prompts[1][1]
    assert ctx.traces[("evidence", "carol")]["research_missing"] == ["web_search", "search_precedents"]


def test_thorough_mode_requires_both_web_search_and_precedents(client, demo, settings, monkeypatch):
    good = json.dumps({"support": [{"option_id": "acme-18", "fact": "Lowest annual cost."}], "oppose": []})
    runtime = FakeRuntime([good, good], turns=[[RESEARCH[0]], [RESEARCH[1]]])  # web only; precedents on reminder
    ctx = _thorough(demo)
    asyncio.run(_station(monkeypatch, settings, runtime, "evidence").run(EvidenceInput(user_id="carol"), ctx))
    assert len(runtime.prompts) == 2 and "made search_precedents" in runtime.prompts[1][1]
    assert ctx.traces[("evidence", "carol")]["research_missing"] == []


def test_thorough_mode_with_full_research_takes_one_turn(client, demo, settings, monkeypatch):
    good = json.dumps({"support": [{"option_id": "acme-18", "fact": "Lowest annual cost."}], "oppose": []})
    runtime = FakeRuntime([good], turns=[RESEARCH])
    ctx = _thorough(demo)
    asyncio.run(_station(monkeypatch, settings, runtime, "evidence").run(EvidenceInput(user_id="carol"), ctx))
    assert len(runtime.prompts) == 1


def test_standard_mode_does_not_enforce_research(client, demo, settings, monkeypatch):
    good = json.dumps({"support": [{"option_id": "acme-18", "fact": "Lowest annual cost."}], "oppose": []})
    runtime = FakeRuntime([good], turns=[[]])
    ctx = _ctx(demo)
    ctx.effort = "standard"
    asyncio.run(_station(monkeypatch, settings, runtime, "evidence").run(EvidenceInput(user_id="carol"), ctx))
    assert len(runtime.prompts) == 1 and "research_missing" not in ctx.traces[("evidence", "carol")]
