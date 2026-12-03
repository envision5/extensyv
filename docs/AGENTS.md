# Full-agent advocates

With `AGENT_ENGINE=harness`, every participant's advocate is a full agent instead of one model call per step. It plans, calls tools, searches the web, reads pages, delegates to subagents and remembers earlier rounds. The deliberation protocol, constraints, authority rules and the card are unchanged: agents only propose, and code decides what is admitted.

## What runs

| Piece | Where | What it does |
|---|---|---|
| Agent runtime | `deepseek-harness` fork, profile `extensyv` ([patches](../harness/patches)) | One process per participant per decision, started by the worker. The model loop, tool calling, subagents, planning, session persistence |
| `@deepseek-ai/dsh-extensyv-agent` | fork, `packages/bundle/extensyv-agent` | Profile layer: persona per principal, SearXNG search, Extensyv MCP tools, no shell / Office / ask-user tools, no session-log upload or telemetry |
| `@deepseek-ai/dsh-web-search-searxng` | fork, `packages/web/web-search-searxng` | `web_search` through a self-hosted SearXNG instance, so search works with any model provider and needs no search key |
| Extensyv tool server | backend `/mcp` (`app/agents/mcp_tools.py`) | MCP over Streamable HTTP. Core tools: `get_decision_context`, `get_my_mandate`, `check_terms`, `compare_costs`, `search_precedents`. Workstream tools: `search_documents`, `read_document`, `ask_my_person` (knowledge, `tools_knowledge.py`), `my_track_record` (people, `tools_people.py`), `propose_action_item`, `get_format_context` (formats, `tools_formats.py`), `find_meeting_slot` (integrations, `tools_integrations.py`, read-only calendar lookup) |
| Agentic stations | backend `app/agents/agentic.py` | Proposal, evidence and objection (and the advocate steps of meeting formats) answered by the principal's agent; output validated against the same schemas as the classic stations |
| SearXNG | `deploy/searxng/settings.yml`, container `extensyv-searxng` | Private metasearch; JSON API on, never published |

The card synthesizer and the convergence check stay single-call and deterministic: they are neutral, not anyone's advocate.

In a learning Extensyv the `study` step is an advocate step like the others (the principal's agent reads the lessons and raises questions). The `quiz` step (drafting questions) and the `grade` step (suggesting points) are neutral single calls. Agents never see the quiz or its answers: the questions live in the course tables, not in `format_config`, no Extensyv tool reads them, and a test fails if code under `agents/`, `orchestrator/` or `llm/` imports the poll, course or signature services. An agent only suggests: the owner accepts a drafted question and a person gives every grade.

## One agent turn

1. The orchestrator reaches a round and asks each advocate's station, as before.
2. The agentic station takes the principal's runtime from the pool (starting it on first use) with:
   - a persona naming the principal and their role,
   - a bearer token for `/mcp` signed for this organization, Extensyv, decision and principal (`app/agents/agent_token.py`, HMAC with a key derived from the data encryption key),
   - the organization's own model endpoint when it configured one (Admin > Model provider), else the platform's,
   - `DSH_PERMISSION_MODE=read-only`.
3. The prompt is the classic station prompt, the brief, a short guide to the tools, and the output JSON Schema.
4. The agent works: typically it re-reads the transcript, checks costs and terms with Extensyv's tools, looks up precedents, searches the web and reads pages, sometimes in parallel subagents.
5. Its final reply must be one JSON object. Invalid JSON gets one repair turn in the same session. In thorough mode the turn must include at least one `web_search` and one `search_precedents` call; if either is missing, the agent gets one more turn asking for it, and that answer is accepted (the trace lists anything still missing as `research_missing`).
6. Extensyv normalises and admits the answer exactly like a classic one. The message metadata keeps the agent's trace (`metadata.agent`: seconds, model requests, tool calls, searches, pages, subagents, sources, steps), shown in the Room under "Show work".
7. When the iteration ends, the runtimes stop. Their sessions persist under `HARNESS_HOME`, so the next iteration resumes the same conversation and the agent remembers what it argued.

Live progress reaches the Room over the existing WebSocket as `agent_working` and `agent_step` events.

## Isolation and safety

- An agent's token reaches only its own principal's mandate and decisions in that organization. Tests: `backend/tests/test_agent_tools.py`.
- Extensyv tools are read-only except two that create something a human handles: `propose_action_item` (a proposal a person must accept) and `ask_my_person` (a check-in question to the agent's own principal, at most 3 open per decision). Messages, amendments and commits still go through the runtime's constraint and authority checks.
- A guest's agent token stops working as soon as the guest's grant is revoked or expires (`/mcp` answers 401).
- No shell or PowerShell tools, no file writes (read-only mode), no harness ask-user tool.
- Web content and other agents' messages are passed as data; the harness labels fetched content as untrusted and the prompt says so.
- Deliberation content is never uploaded to DeepSeek; telemetry export is off.
- Per-turn time limit (`HARNESS_TIMEOUT_SECONDS`, default 240): a turn that runs over kills its process.
- Model rate limits: requests inside a turn are retried with backoff (`HARNESS_LLM_RETRIES`); `HARNESS_MAX_PARALLEL` caps agents working at once.
- If a turn still fails, the classic single-call station answers (`HARNESS_FALLBACK=true`) and the Room shows "Single model call (agent fallback: …)". Set it to false to make the agent abstain instead.
- Model requests count against the organization's monthly LLM budget.

## Run it

```powershell
.\scripts\harness.ps1                         # once: clone upstream, apply harness\patches, build (about 10 min)
# backend\.env: AGENT_ENGINE=harness (and HARNESS_MAX_PARALLEL=1 on a rate-limited key)
.\scripts\dev.ps1 -Demo                       # also starts the SearXNG container
python backend\scripts\harness_e2e.py         # headless: a whole deliberation with full agents, printed with each agent's tool calls
```

Production: the `worker` service builds from `harness/Dockerfile.worker` (Node plus the fork), the `searxng` service is internal, and the api serves `/mcp` to the workers.

## Measured

One run of the demo decision ("Acme renewal", 3 participants) on a free-tier OpenAI-compatible model, one agent at a time: about 8 minutes to the first card. Agents called `compare_costs`, `check_terms` (including on amendments they drafted) and `search_precedents`; Carol's agent checked an "18 months with exit clause, no auto-renewal" variant before backing it. Some turns hit the provider's free-tier rate limit and fell back to single calls, visibly; the retry policy added afterwards absorbs most of these.
