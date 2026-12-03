---
inclusion: always
---

# Extensyv: where things live

```
backend/app/
  orchestrator/   runner.py (loop, scheduler), protocol.py (R0-R4), convergence.py, deadlock.py,
                  authority.py, constraints.py, context.py, live.py
  agents/         stations: proposal, evidence, objection, card, convergence; agentic.py (harness engine);
                  mcp_tools.py + tools_*.py (the MCP server agents call); schemas.py (every station's I/O)
  llm/            client.py (mock, OpenAI-compatible, Ollama), prompts/*.md
  services/       lifecycle, message admission, cards, decisions, ledger, audit, chain, privacy, trust, formats/
  api/            REST and /ws routers          models/  SQLModel tables          integrations/  calendar, chat, trackers
backend/migrations/versions/   0001 .. 0004     backend/tests/   one file per area, fixtures in conftest.py
frontend/src/     pages/, components/ (ui/ primitives, shell/, formats/, governance/), api/ (client, queries, live),
                  lib/ (pure helpers with tests), locales/{en,es}/
.kiro/            specs/, steering/, hooks/     docs/   AGENTS.md, SECURITY.md, OPERATIONS.md, KIRO.md
harness/          patches and Dockerfile for the agent runtime     deploy/   production compose files and realm
```

- Swapping a station means replacing a field on `agents.Stations`; nothing in `orchestrator/` or `api/` changes.
- Logic that more than one screen shows (for example hours returned this month) lives once in `frontend/src/lib/`
  with a unit test, so two screens cannot disagree.
- `deepseek-harness/` and `ZCode/` are local checkouts and are git-ignored. `harness/patches` is the source of truth.
