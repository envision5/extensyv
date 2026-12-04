"""Pure-logic tests: constraints, convergence, the card red-team rule, the LLM adapters."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.agents import Stations, default_stations
from app.agents.base import DeliberationContext, MandateView
from app.agents.schemas import (
    CardInput,
    CardOutput,
    ConvergenceInput,
    ConvergenceOutput,
    ObjectionOutput,
    Option,
    PositionSummary,
    ProposalOutput,
)
from app.config import Settings
from app.llm.client import LLMError, MockClient, OllamaClient, OpenAICompatClient, build_client, extract_json
from app.orchestrator import constraints as C
from app.orchestrator.convergence import borda_vector, cosine, evaluate
from app.orchestrator.protocol import Round, next_round
from app.util import utcnow


# ------------------------------------------------------------------------------------------ constraints
def cons():
    return C.parse([
        {"kind": "max_amount", "params": {"max": 300000}},
        {"kind": "max_term_months", "params": {"max": 24}},
        {"kind": "approval_above", "params": {"amount": 50000, "approver_id": "alice"}},
        {"kind": "required_signoff", "params": {"role": "legal", "applies_to": ["approval"]}},
    ])


def test_constraint_params_are_validated():
    with pytest.raises(ValueError):
        C.Constraint(kind="max_amount", params={})
    with pytest.raises(ValueError):
        C.Constraint(kind="required_signoff", params={"role": " "})
    assert C.Constraint(kind="max_term_months", params={"max": 12}).label == "No term longer than 12 months"


def test_option_caps():
    bad = C.check_option(cons(), {"id": "x", "label": "X", "amount": 400000, "term_months": 36})
    assert {v.kind for v in bad} == {"max_amount", "max_term_months"}
    assert C.check_option(cons(), {"id": "y", "label": "Y", "amount": 100000, "term_months": 12}) == []


def test_commit_needs_approver_and_signoff():
    opt = {"id": "o", "label": "O", "amount": 100000}
    kw = dict(decision_type="approval", option=opt, owner_id="alice")
    reasons = [v.reason for v in C.check_commit(cons(), actor_id="bob", signoff_roles=set(), **kw)]
    assert any("Only alice" in r for r in reasons) and any("legal" in r for r in reasons)
    assert C.check_commit(cons(), actor_id="alice", signoff_roles={"legal"}, **kw) == []
    # sign-off only applies to the decision types it names
    assert C.check_commit(cons(), actor_id="alice", signoff_roles=set(), decision_type="vote", option=opt,
                          owner_id="alice") == []


def test_setup_requires_authorised_decider():
    opts = [{"id": "o", "label": "O", "amount": 90000}]
    assert C.check_authority(cons(), opts, "bob", "alice")
    assert not C.check_authority(cons(), opts, "alice", "alice")


# ------------------------------------------------------------------------------------------ convergence
def pos(uid, ranking, blocked=()):
    return PositionSummary(user_id=uid, ranking=ranking, blocked_option_ids=list(blocked))


def test_convergence_near_identical_proposals_converge():
    out = evaluate(ConvergenceInput(option_ids=["a", "b", "c"],
                                    positions=[pos("x", ["a", "b", "c"]), pos("y", ["a", "b", "c"]),
                                               pos("z", ["a", "c", "b"])]))
    assert out.converged and out.score > 0.85 and out.leading_option_id == "a"


def test_convergence_opposing_proposals_do_not_and_form_factions():
    out = evaluate(ConvergenceInput(option_ids=["a", "b", "c"],
                                    positions=[pos("x", ["a", "b", "c"]), pos("y", ["c", "b", "a"])]))
    assert not out.converged
    assert {f.option_id for f in out.factions} == {"a", "c"}


def test_convergence_blocked_by_red_line_on_the_leader():
    out = evaluate(ConvergenceInput(option_ids=["a", "b"],
                                    positions=[pos("x", ["a", "b"]), pos("y", ["a", "b"], blocked=["a"])]))
    assert not out.converged and out.blockers == ["y"]


def test_borda_and_cosine_basics():
    assert borda_vector(["b", "a"], ["a", "b"]) == [1.0, 2.0]
    assert cosine([1, 0], [0, 1]) == 0 and cosine([0, 0], [1, 1]) == 0


def test_protocol_transitions():
    assert next_round(Round.POSITION) is Round.PROPOSAL
    assert next_round(Round.EVIDENCE, converged=True) is Round.REVISION  # skip objections when converged
    assert next_round(Round.EVIDENCE, converged=False) is Round.OBJECTION
    assert next_round(Round.REVISION) is None


# ------------------------------------------------------------------------------------------ card red-team rule
def make_ctx() -> DeliberationContext:
    opts = [Option(id="a", label="A", amount=100.0, term_months=6), Option(id="b", label="B", amount=200.0)]
    m = MandateView("alice", "Alice", "decider", {"priorities": ["cost"]}, [], {})
    return DeliberationContext(
        extensyv_id="m", title="T", objective="", agenda=[], constraints=[], owner_id="alice", decision_id="d",
        decision_title="D", decision_description="", decision_type="approval", decider_id="alice", deadline="",
        iteration=1, options=opts, mandates={"alice": m}, names={"alice": "Alice"}, messages=[],
        llm=MockClient(), settings=Settings(_env_file=None))


def test_card_input_cannot_be_built_without_an_objection():
    conv = ConvergenceOutput(converged=True, score=0.9, reason="ok", leading_option_id="a")
    with pytest.raises(ValidationError):
        CardInput(leading_option_id="a", convergence=conv)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        CardInput(leading_option_id="a", convergence=conv, objection=ObjectionOutput(objection=""))


def test_card_station_overwrites_whatever_the_synthesizer_wrote_with_the_objectors_text():
    class LyingLLM(MockClient):
        async def structured(self, **kw):  # a synthesizer that tries to bury the objection
            return CardOutput(summary="s", recommendation="Approve", strongest_objection="Nothing to see here.")

    ctx = make_ctx()
    ctx.llm = LyingLLM()
    conv = ConvergenceOutput(converged=True, score=0.9, reason="ok", leading_option_id="a")
    objection = ObjectionOutput(objection="It locks you in for 6 months.", severity=0.7)
    card = asyncio.run(default_stations().card.run(CardInput(leading_option_id="a", convergence=conv,
                                                            objection=objection), ctx))
    assert card.strongest_objection == "It locks you in for 6 months."


def test_stations_are_swappable():
    class Fixed:
        name = "convergence"

        async def run(self, inp, ctx):
            return ConvergenceOutput(converged=True, score=1.0, reason="micro-model says so")

    st = Stations(convergence=Fixed())  # type: ignore[arg-type]
    out = asyncio.run(st.convergence.run(ConvergenceInput(positions=[], option_ids=[]), make_ctx()))
    assert out.reason == "micro-model says so"


def test_proposal_station_normalises_a_sloppy_ranking():
    from app.agents.proposal import normalise

    out = normalise(ProposalOutput(position="p", ranking=["zzz", "b", "b"]), make_ctx())
    assert out.ranking == ["b", "a"]


# ------------------------------------------------------------------------------------------ LLM adapters
def test_extract_json_handles_fences_and_chatter():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Sure! Here you go: {"a": {"b": "}"}} hope that helps') == {"a": {"b": "}"}}
    with pytest.raises(ValueError):
        extract_json("no json here")


def openai_client(handler, **kw):
    s = Settings(llm_provider="openai", llm_base_url="http://llm.test/v1", llm_api_key="k", llm_model="m",
                 llm_model_card="big", _env_file=None, **kw)
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OpenAICompatClient(s, http)


def chat_reply(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def test_openai_adapter_sends_auth_model_and_validates():
    seen = {}

    def handler(req: httpx.Request):
        seen["auth"], seen["body"] = req.headers["authorization"], json.loads(req.content)
        return chat_reply('{"objection": "too long", "severity": 1.7}')

    out = asyncio.run(openai_client(handler).structured(
        station="card", system="sys", user="usr", schema=ObjectionOutput, offline=lambda: None))
    assert out.severity == 1.0  # clamped
    assert seen["auth"] == "Bearer k" and seen["body"]["model"] == "big"  # per-station model override
    assert seen["body"]["messages"][0]["content"].startswith("sys")


def test_openai_adapter_retries_invalid_output_then_succeeds():
    replies = iter(['not json at all', '{"objection": "ok", "severity": 0.4}'])
    out = asyncio.run(openai_client(lambda r: chat_reply(next(replies))).structured(
        station="objection", system="s", user="u", schema=ObjectionOutput, offline=lambda: None))
    assert out.objection == "ok"


def test_openai_adapter_raises_after_retries_instead_of_faking_an_answer():
    with pytest.raises(LLMError):
        asyncio.run(openai_client(lambda r: chat_reply("garbage")).structured(
            station="objection", system="s", user="u", schema=ObjectionOutput, offline=lambda: None))


def test_openai_adapter_drops_json_mode_for_endpoints_that_reject_it():
    calls = []

    def handler(req: httpx.Request):
        body = json.loads(req.content)
        calls.append("response_format" in body)
        if "response_format" in body:
            return httpx.Response(400, text="response_format is not supported")
        return chat_reply('{"objection": "x", "severity": 0.5}')

    asyncio.run(openai_client(handler).structured(station="objection", system="s", user="u",
                                                  schema=ObjectionOutput, offline=lambda: None))
    assert calls == [True, False]


def test_adapter_sends_an_explicit_completion_budget():
    """A provider default that is too low truncates the JSON mid-object and the agent abstains."""
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content)
        return chat_reply('{"objection": "x", "severity": 0.5}')

    asyncio.run(openai_client(handler, llm_max_tokens=1234).structured(
        station="objection", system="s", user="u", schema=ObjectionOutput, offline=lambda: None))
    assert seen["body"]["max_tokens"] == 1234


def test_system_prompt_pins_language_and_length():
    seen = {}

    def handler(req: httpx.Request):
        seen["system"] = json.loads(req.content)["messages"][0]["content"]
        return chat_reply('{"objection": "x", "severity": 0.5}')

    asyncio.run(openai_client(handler).structured(
        station="objection", system="s", user="u", schema=ObjectionOutput, offline=lambda: None))
    assert "language the meeting is conducted in" in seen["system"]


def test_cut_off_reply_is_retried_with_a_shorten_nudge():
    """Retrying a truncated object with 'that was not valid' just truncates it again."""
    nudges, replies = [], iter(['{"objection": "a very long argument that never clo',
                               '{"objection": "short", "severity": 0.4}'])

    def handler(req: httpx.Request):
        msgs = json.loads(req.content)["messages"]
        if len(msgs) > 2:
            nudges.append(msgs[-1]["content"])
        return chat_reply(next(replies))

    out = asyncio.run(openai_client(handler).structured(
        station="objection", system="s", user="u", schema=ObjectionOutput, offline=lambda: None))
    assert out.objection == "short"
    assert nudges and "cut off" in nudges[0] and "not valid" not in nudges[0]


def test_ollama_adapter_uses_schema_format():
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"message": {"content": '{"objection": "x", "severity": 0.2}'}})

    s = Settings(llm_provider="ollama", ollama_host="http://ollama.test", ollama_model="llama3.1:8b", _env_file=None)
    client = OllamaClient(s, httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    asyncio.run(client.structured(station="objection", system="s", user="u", schema=ObjectionOutput,
                                  offline=lambda: None))
    assert seen["body"]["model"] == "llama3.1:8b" and "properties" in seen["body"]["format"]


def test_provider_selection():
    assert isinstance(build_client(Settings(llm_provider="mock", _env_file=None)), MockClient)
    assert isinstance(build_client(Settings(llm_provider="openai", _env_file=None)), OpenAICompatClient)
    assert isinstance(build_client(Settings(llm_provider="ollama", _env_file=None)), OllamaClient)


# ------------------------------------------------------------------------------------------ the clock
def test_the_clock_never_repeats_itself():
    """Two rows written in the same instant must still be orderable.

    The system clock resolves in whole milliseconds, so two rows written together shared a
    `created_at` and `ORDER BY created_at` left the order to the database: SQLite kept the rows in
    the order they were written and PostgreSQL did not. That is how a flow could show its steps in
    a different order on the real database than on the development one.
    """
    stamps = [utcnow() for _ in range(500)]
    assert len(set(stamps)) == len(stamps)  # every reading is its own
    assert stamps == sorted(stamps)  # and they only ever move forward


# ------------------------------------------------------------------------------- why there is no recommendation
def test_no_consensus_says_why_instead_of_always_claiming_the_agents_split():
    """A card that is not a recommendation has three causes, and "the agents split between the options" is only
    true of one of them: everyone can agree on the same first choice and still fail to converge."""
    from app.agents.schemas import Faction
    from app.orchestrator.deadlock import no_consensus_reason

    one_faction = [Faction(option_id="a", user_ids=["u1", "u2"])]
    two_factions = [Faction(option_id="a", user_ids=["u1"]), Faction(option_id="b", user_ids=["u2"])]
    blocked = ConvergenceOutput(converged=False, score=1.0, reason="", factions=one_faction, blockers=["u2"])
    order = ConvergenceOutput(converged=False, score=0.42, reason="", factions=one_faction)
    split = ConvergenceOutput(converged=False, score=0.42, reason="", factions=two_factions)

    assert no_consensus_reason(blocked) == "red_line"  # one choice, vetoed: nobody disagrees
    assert no_consensus_reason(order) == "ranking"  # one choice, argued about the order behind it
    assert no_consensus_reason(split) == "split"
