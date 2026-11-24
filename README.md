# Meenoe

An async meeting replacement. A **Meenoe** is created like a meeting (objective, agenda, owner constraints, invitees). Each invitee configures an advocate agent (their **mandate**) and locks it. At the start time the agents deliberate under a fixed protocol while humans watch. A human is pinged with one **card** only when a decision needs them, and every decision is recorded in an append-only **ledger** together with the exact card they saw.

![Card](docs/screenshots/6-card-recommendation.png)

## Run it

Prerequisites: Python 3.11+, Node 20+. SwarmChat is expected at `./swarmchat` (already cloned).

**Windows**

```powershell
.\scripts\setup.ps1          # once: venv, dependencies, backend\.env
.\scripts\dev.ps1 -Demo      # fresh DB, SwarmChat + backend + frontend, seeds the demo, opens the browser
.\scripts\dev.ps1 -Stop
```

**macOS / Linux / WSL**: `make setup`, then `make demo` (or `make dev`).

Without `-Demo`, `dev.ps1` keeps your data. `-NoSwarmChat` runs on SQLite only. Logs are in `.data/logs/`.

| What | Where |
|---|---|
| App | http://localhost:5173 |
| API docs | http://127.0.0.1:8000/docs |
| SwarmChat | http://127.0.0.1:8484 (`swarmchat view --data .data/swarmchat` opens its live viewer) |

## Using a real model

Out of the box `LLM_PROVIDER=mock`: a deterministic offline stand-in, so the whole loop works with no key. The header shows `LLM: mock` when it is in use. To use a real model, edit `backend/.env`:

```ini
LLM_PROVIDER=openai                       # any OpenAI-compatible /chat/completions endpoint
LLM_BASE_URL=https://your-endpoint/v1
LLM_API_KEY=...
LLM_MODEL=your-default-model
LLM_MODEL_CARD=your-best-model            # optional per-station override; the card is worth the best model
# or: LLM_PROVIDER=ollama, OLLAMA_MODEL=llama3.1:8b
```

Each station asks the model for JSON matching a pydantic schema, validates it, and retries once with the error. If the model still cannot produce valid output, that agent **abstains and the room is told**; nothing falls back to the mock silently. The adapters are tested against stubbed HTTP only. They have not been run against a live model, so the first real run is where prompt tuning starts (`backend/app/llm/prompts/`).

## The demo (5 minutes, one browser)

`.\scripts\dev.ps1 -Demo` creates **Q4 Vendor Consolidation**: Alice (owner, decider), Bob (procurement), Carol (legal). Owner constraints: no commitment above $50k without Alice, contracts need legal sign-off, no term over 24 months. Alice's and Carol's mandates are locked; Bob's is filled in but not locked.

1. **Home / Meenoe**: show the constraints. They are enforced by the runtime, not by prompt.
2. **Bob** (switch with *Acting as*): *Set my mandate*, see "never approve >12 month terms", **Lock mandate**.
3. **Alice**: **Start now** (or wait for the start time), open the **Room**. Agents reveal sealed positions together, then evidence, objections, revisions. Bob's agent blocks the 18-month Acme option on his red line.
4. **Alice → Inbox**: the agents split, so she gets a *disagreement card* with both factions and the strongest objection. **Take over**, write "Push for 12 months + exit clause, not 18.", then in the Room **Hand back to agents**.
5. The agents deliberate again. Alice's agent drafts an amended option from her words (the runtime checks it against the owner constraints before admitting it) and the others converge. The new card recommends it, and the strongest objection says what is *not* yet true: the amendment is not a quote. **Approve is disabled: "Waiting for legal sign-off"**.
6. **Carol → Room**: **Sign off as legal**.
7. **Alice → Inbox → Object**: "12 months or walk." The agents deliberate again and a revised card comes back. **Approve.**
8. **Ledger → Decision made**: the card exactly as Alice saw it, her note, the sign-off. **Verify chain** proves nothing was edited.

Also try: *Freeze* an agent in the Room, post guidance in the composer mid-run, or open the SwarmChat viewer to see the same thread there. Set `STEP_DELAY_SECONDS=2` in `backend/.env` for a slower, more watchable run.

## How it maps to the guide

```
backend/app/
  orchestrator/   runner.py (loop + scheduler), protocol.py (R0-R4), convergence.py, deadlock.py,
                  authority.py, constraints.py, context.py
  agents/         the stations: proposal, evidence, objection, card, convergence  (swap-in point for micro-models)
  llm/            client.py (mock / OpenAI-compatible / Ollama), prompts/
  bus/            swarmchat_adapter.py (SwarmChat + local fallback)
  services/       lifecycle, message admission, cards, decisions, ledger
  api/            REST + /ws        models/  SQLModel tables
frontend/         Vite + React + TS + Tailwind, TanStack Query, WebSocket
```

- **The orchestrator is separate from the bus.** It owns decision state in SQLite. SwarmChat gets a private channel per Meenoe and a thread per decision, with one SwarmChat user per human and per agent. If SwarmChat is down, deliberation continues and the adapter retries later.
- **Constraints are code.** `max_amount`, `max_term_months`, `approval_above`, `required_signoff`. They are checked at decision creation, on every agent amendment (before admission), and at commit. Rejections are ledgered and appear in the room.
- **Authority is per decision.** Only the decider's own card response (or direct decision after a takeover) closes it. A consulted agent cannot amend options; an informed participant's agent stays silent.
- **The card's objection cannot be dropped.** `CardInput` requires an `ObjectionOutput` from a separate `ObjectionStation` call, and `CardStation` overwrites `strongest_objection` with the objector's text whatever the synthesizer wrote.
- **Swapping a station** means replacing a field on `agents.Stations`. Nothing in `orchestrator/` or `api/` changes. `tests/test_units.py::test_stations_are_swappable` shows it.
- **Ledger** rows are hash-chained per Meenoe. The ORM refuses updates and deletes; a raw SQL edit is caught by `/ledger/verify`.

### Where this differs from the guide

- **Round 4 order**: the decider's agent synthesizes *first* (it may draft an amended option), then the others revise, so everyone can rank the amendment. The guide has them in the other order, which cannot work when the synthesis adds an option.
- **Sealed positions**: round 0 positions are stored hidden and revealed together in round 1, so one model call serves both rounds and nobody anchors on anyone.
- **Convergence** also requires every agent to share the same top choice, not only cosine > 0.85. Otherwise two agents who each want a different option can still "converge".
- **Rankings** are an extra field on `ProposalOutput` (`ranking`, `blocked_options`), because the convergence rule needs them.
- **Demo script**: the guide's step 5 and 6 contradict each other (an 18-month card after asking for 12). The flow above is the coherent version.
- **Message field** is `meta` in the database (`metadata` is reserved by SQLAlchemy); the API still returns it as `metadata`.
- **Mandates are private**: you see only your own mandate's content. Others see authority and lock status.
- **Scheduler**: at `start_time` it locks any mandate still open (agents run on defaults) and starts the Meenoe. Decisions past their deadline become `failed`.

## Tests

```powershell
cd backend;  .\.venv\Scripts\python.exe -m pytest        # 46 tests, includes a real SwarmChat server
cd frontend; npm run typecheck; npm test                  # 14 unit tests
cd frontend; npx playwright test                          # the full demo, headless, own servers on 8100/5273
```

The Playwright run needs `npx playwright install chromium` once, uses its own database, the mock LLM and no SwarmChat, and writes the screenshots in `docs/screenshots/`.

## Limits of v0.1

Single tenant, a "pick who you are" session instead of auth (anyone can add a person), no Slack/email integrations, a linear authority model, and no calibration or outcome tracking. `docker-compose.yml` is provided but was only syntax-checked, not built.
