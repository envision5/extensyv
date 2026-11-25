"""The advocate agents' MCP tool server: token scoping and the tools, over real Streamable HTTP."""
from __future__ import annotations

import json
import time

from app.agents import agent_token
from tests.conftest import h

ACCEPT = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def rpc(client, token: str | None, method: str, params: dict | None = None, rid: int = 1):  # noqa: ANN001, ANN201
    headers = dict(ACCEPT)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    headers["MCP-Protocol-Version"] = "2025-06-18"
    body = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
    return client.post("/mcp/", headers=headers, content=json.dumps(body))


def call(client, token: str, tool: str, args: dict | None = None) -> dict:  # noqa: ANN001
    r = rpc(client, token, "tools/call", {"name": tool, "arguments": args or {}})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    return json.loads(result["content"][0]["text"])


def token_for(demo: dict, user: str, ttl: int = 600) -> str:
    did = demo["decisions"]["Acme renewal"]["id"]
    return agent_token.mint("acme-org", demo["id"], did, user, ttl)


def test_tool_server_requires_a_valid_agent_token(client, demo):
    assert rpc(client, None, "tools/list").status_code == 401
    assert rpc(client, "magt1.dev.e30.forged", "tools/list").status_code == 401
    expired = token_for(demo, "bob", ttl=-5)
    assert rpc(client, expired, "tools/list").status_code == 401
    session_cookie = h("alice")["Cookie"]  # a browser session is not an agent token
    r = client.post("/mcp/", headers={**ACCEPT, "Cookie": session_cookie},
                    content=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}))
    assert r.status_code == 401


def test_tools_are_listed_and_describe_themselves(client, demo):
    init = rpc(client, token_for(demo, "bob"), "initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}})
    assert init.status_code == 200, init.text
    tools = rpc(client, token_for(demo, "bob"), "tools/list").json()["result"]["tools"]
    names = {t["name"] for t in tools}
    # every workstream registers tools on the same server; the original five are always there
    assert {"get_decision_context", "get_my_mandate", "check_terms", "compare_costs", "search_precedents"} <= names
    assert all((t.get("description") or "").strip() for t in tools), [t["name"] for t in tools
                                                                      if not (t.get("description") or "").strip()]


def test_each_agent_reads_only_its_own_principals_mandate(client, demo):
    bob = call(client, token_for(demo, "bob"), "get_my_mandate")
    carol = call(client, token_for(demo, "carol"), "get_my_mandate")
    assert bob["principal"] == "Bob Rivera" and "never approve >12 month terms" in bob["rules"]
    assert carol["principal"] == "Carol Okafor" and carol["rules"] != bob["rules"]
    context = call(client, token_for(demo, "bob"), "get_decision_context")
    assert context["you_represent"] == "Bob Rivera"
    assert "rules" not in json.dumps(context["participants"])  # other people's mandates never appear
    assert {o["id"] for o in context["decision"]["options"]} == {"acme-18", "beta-12"}


def test_constraint_checks_and_cost_arithmetic(client, demo):
    token = token_for(demo, "alice")
    too_long = call(client, token, "check_terms", {"label": "Acme 36 months", "amount": 200000, "term_months": 36})
    assert too_long["allowed"] is False and too_long["violations"][0]["kind"] == "max_term_months"
    assert call(client, token, "check_terms", {"label": "Acme 12 months", "amount": 240000, "term_months": 12})["allowed"]
    costs = {r["option_id"]: r for r in call(client, token, "compare_costs")["options"]}
    assert costs["acme-18"]["total_commitment"] == 360000.0
    assert costs["beta-12"]["vs_cheapest_per_year"] == 52800.0 and costs["beta-12"]["vs_cheapest_pct"] == 22.0


def test_tokens_cannot_be_moved_to_another_decision(client, demo):
    token = agent_token.mint("acme-org", demo["id"], "no-such-decision", "bob", 600)
    assert call(client, token, "get_decision_context") == {"error": "decision not found"}
    other_org = agent_token.mint("globex-org", demo["id"], demo["decisions"]["Acme renewal"]["id"], "bob", 600)
    assert call(client, other_org, "compare_costs") == {"error": "decision not found"}


def test_token_expiry_is_checked(demo):
    token = token_for(demo, "bob", ttl=1)
    assert agent_token.verify(token) is not None
    time.sleep(2.1)
    assert agent_token.verify(token) is None
