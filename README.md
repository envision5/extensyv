# Meenoe

**A next-generation meeting engine.** Meenoe builds a digital replica of each person — an **advocate agent** carrying that person's preferences, constraints and red lines — and sends the replicas to meet in their place. They deliberate, disagree, and argue from the **mandate** they were given. When something genuinely needs a human, you get **one card**. Nothing else.

You stop attending meetings to get work done. The work gets done anyway — more clearly, with a record of who decided what and why — and you get the hours back.

## You only need to

- **Write your mandate.** A few sentences on what you want, what you will not accept, and what you would trade. This is the only part that needs you, because it is the only part that is actually you.
- **Set up the Meenoe** like the meeting it replaces: objective, agenda, owner constraints, invitees.

## Meenoe returns

- **One card**, only when a decision needs a person. Not a transcript, not a summary, not a chat log — the smallest thing you have to look at.
- **A verified record**: who decided, on which card, against which objection, and what each agent's position rested on. Append-only, chain-verifiable, tamper-evident.
- **The hours back**, measured rather than claimed: minutes returned, how often the decider followed the recommendation, how often decisions rested on written mandates — per meeting type, and only once there is enough evidence to report it.

## Why the replicas are not yes-men

An agent with nothing to defend agrees with everything, and that agreement is worth nothing. Every card says how many of the positions behind it came from a mandate a person actually wrote, so a room of defaults never reads as consensus.

## What it replaces

The meeting that exists to decide, or to move information along: approvals, sign-offs, status, ranking, briefings, retros. It is a decision record with agents attached, not a simulation of the room. It is for the teams that keep having the same meeting — procurement, legal review, policy sign-off, incident review — and for the ones that keep teaching the same thing: a Meenoe can also **teach** (lessons, a quiz, grading by people, a certificate), **ask** (a poll that informs and never decides), or **collect a signature** on a document.

## What it will not pretend to do

A conversation where people need to change each other's minds in real time is better held live. Meenoe says so — "Better held live" — instead of faking it.

![Card](docs/screenshots/6-card-recommendation.png)

## Built with Kiro

Built in **Kiro IDE** for Kiroween 2026. The Kiro features this project used, and where to see them:

| Kiro feature | Where it is | What it did here |
|---|---|---|
| **Steering** (`.kiro/steering/`) | `product.md`, `tech.md`, `structure.md`, `invariants.md` | The rules the product depends on, each tied to the test that enforces it |
| **Spec-driven development** (`.kiro/specs/`) | `ledger-head-anchoring`, `meeting-replacement`, `mandate-basis` | Acceptance criteria written before the code, for the ledger's head anchoring and for the whole "replace a meeting" programme |
| **Agent hooks** (`.kiro/hooks/`) | `chain-guard`, `prompt-guard`, `frontend-typecheck` | Three `PostFileSave` hooks that run the fastest test guarding the file that was just saved |
| **Property-based testing** | `backend/tests/test_chain_heads.py` | Hypothesis: for any chain length and any number of removed events, tampering must be detected |

[docs/KIRO.md](docs/KIRO.md) says what was done with Kiro, session by session, and what was **not** used. Third-party code: SwarmChat (MIT, submodule), a fork of DeepSeek Harness (MIT, patches in `harness/`), SearXNG; optional Twilio, a speech provider and read-only Gmail or Microsoft Graph mail, all called over their APIs and off until configured. License: [MIT](LICENSE).

## Run it

Prerequisites: Python 3.11+, Node 20+, Git. SwarmChat is a git submodule at `./swarmchat`, so clone with it:

```sh
git clone --recurse-submodules <this repo>      # or, after a plain clone: git submodule update --init
```

Without the submodule the app still runs on SQLite only (`dev.ps1 -NoSwarmChat`).

**Windows**

```powershell
.\scripts\setup.ps1          # once: venv, dependencies, backend\.env
.\scripts\dev.ps1 -Demo      # fresh DB, SwarmChat + backend + frontend, seeds the demo, opens the browser
.\scripts\dev.ps1 -Stop
.\scripts\dev.ps1 -Demo -Engine stations   # no Docker needed, one model call per step (much faster than the full agents)
```
Docker is optional: without it the script warns and the full-agent engine runs without web search.

**macOS / Linux / WSL**: `make setup`, then `make demo` (or `make dev`).

Without `-Demo`, `dev.ps1` keeps your data. `-NoSwarmChat` runs on SQLite only. Logs are in `.data/logs/`.

Development databases (SQLite) are created directly from the models at start-up, not by Alembic, so `alembic upgrade head` is for PostgreSQL and will fail on a dev SQLite file. `dev.ps1` does not use `--reload`: restart it (`-Stop`, then run it again) after changing backend code.

Local runs use **development sign-in**: the login page lists the seeded people of *Acme Corp* (Alice, owner; Bob; Carol, legal; Dana, auditor) and signs you in with one click. It is switched on by `DEV_LOGIN_ENABLED=true` and refused in production, where sign-in is single sign-on only (see [Enterprise deployment](#enterprise-deployment)). A database created by v0.1 has no accounts: start once with `-Demo` (or delete `backend/meenoe.db`).

| What | Where |
|---|---|
| App | http://localhost:5173 |
| API docs | http://127.0.0.1:8000/docs |
| SwarmChat | http://127.0.0.1:8484 (`swarmchat view --data .data/swarmchat` opens its live viewer) |

## Full-agent advocates

Set `AGENT_ENGINE=harness` and each participant's advocate becomes a full agent: Meenoe's own tools over MCP (decision context, the principal's mandate, constraint checks, exact cost arithmetic, precedents), web search through a private SearXNG instance, page reading, subagents and memory across rounds. It runs on a fork of DeepSeek Harness built by `.\scripts\harness.ps1`. The Room shows what each agent did under "Show work", live while it works. Details: [docs/AGENTS.md](docs/AGENTS.md).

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

Each station asks the model for JSON matching a pydantic schema, validates it, and retries once with the error. If the model still cannot produce valid output, that agent **abstains and the room is told**; nothing falls back to the mock silently. The unit tests use stubbed HTTP. Full deliberations, including the full-agent engine, have also been run against an OpenAI-compatible gateway (see "Measured" in [docs/AGENTS.md](docs/AGENTS.md)). Prompts live in `backend/app/llm/prompts/`, and a test fails if one contains a stray control character or stops naming a field its schema requires.

## The demo (5 minutes, one browser)

`.\scripts\dev.ps1 -Demo` creates **Q4 Vendor Consolidation**: Alice (owner, decider), Bob (procurement), Carol (legal). Owner constraints: no commitment above $50k without Alice, contracts need legal sign-off, no term over 24 months. Alice's and Carol's mandates are locked; Bob's is filled in but not locked. The scheduled start is 10 hours away, so the scheduler does not lock Bob's mandate or start the run while you set up or film: the run begins when Alice presses **Start now**. (`python -m app.cli seed-demo --start-in-minutes N` changes this.)

1. **Home / Meenoe**: show the constraints. They are enforced by the runtime, not by prompt.
2. **Bob** (sign out from the user menu and sign in as Bob): *Set my mandate*, see "never approve >12 month terms", **Lock mandate**.
3. **Alice**: **Start now** (or wait for the start time), open the **Room**. Agents reveal sealed positions together, then evidence, objections, revisions. Bob's agent blocks the 18-month Acme option on his red line.
4. **Alice → Inbox**: the agents split, so she gets a *disagreement card* with both factions and the strongest objection. **Take over**, write "Push for 12 months + exit clause, not 18.", then in the Room **Hand back to agents**.
5. The agents deliberate again. Alice's agent drafts an amended option from her words (the runtime checks it against the owner constraints before admitting it) and the others converge. The new card recommends it, and the strongest objection says what is *not* yet true: the amendment is not a quote. **Approve is disabled: "Waiting for legal sign-off"**.
6. **Carol → Room**: **Sign off as legal**.
7. **Alice → Inbox → Object**: "12 months or walk." The agents deliberate again and a revised card comes back. **Approve.**
8. **Ledger → Decision made**: the card exactly as Alice saw it, her note, the sign-off. **Verify chain** proves nothing was edited.
9. **Activities**: the polls, the course and the document to sign. `python -m app.cli seed-activities` (in `backend/`, once the Meenoe has started) fills the tab with a closed poll — *Price won · 66.7%* — a poll still waiting for a vote, a course Bob has passed with a certificate, and a redline summary Bob has signed and Carol has not. A poll never closes the decision: it tells the room what people believe before the agents write the card.

Also try: *Freeze* an agent in the Room, post guidance in the composer mid-run, or open the SwarmChat viewer to see the same thread there. Set `STEP_DELAY_SECONDS=2` in `backend/.env` for a slower, more watchable run.

The **three-minute video** for the submission is a different cut of the same thing: the state is prepared first and then filmed, so nothing waits on screen. Shot list, on-screen text and the preparation steps are in [docs/VIDEO_SCRIPT.md](docs/VIDEO_SCRIPT.md). The **blog post** for the submission is drafted in [docs/BLOG_POST.md](docs/BLOG_POST.md): title, body and tags, ready to paste. The **paste-ready submission text** and the pre-submit checklist are in [docs/SUBMISSION.md](docs/SUBMISSION.md).

## The ghost
Meenoe has one ghost and it speaks in short, dry lines where nothing is wrong or something small went wrong. It never replaces the useful part: an error still shows the real message and a *Try again* button, and an empty state still names the next step.

| Where | What you see |
|---|---|
| Home, Inbox, "Needs me" with nothing due | A ghost bobbing in the icon slot and a line such as *All quiet. Suspiciously quiet.* (the bob stops under `prefers-reduced-motion`) |
| An address that does not exist | A 404 inside the app, with the sidebar: *Nothing here but a ghost*, the path you asked for, and links to Home and Meenoes |
| The server cannot be reached | *Meenoe could not reach the server. It may have wandered off.* plus a hint chosen by the kind of failure: no network, not allowed (403), gone (404), server fault (5xx) |
| A screen crashes | *Something went bump*: a full-page fallback that keeps the technical message in a collapsible block, with Reload and Go to Home. Recorded decisions and the ledger live on the server and are untouched |

The strings are in `frontend/src/locales/{en,es}/common.json`; the classification of failures is `frontend/src/lib/errors.ts`, with tests in `lib/errors.test.ts` and `components/Ghosts.test.tsx`.

## Ask about this card

A card is a decision, and a decision needs context. Every pending card in the Inbox carries **Ask about this card**: a conversation with Meenoe's clerk, an agent that reads the same record the card was written from and answers questions about it — the card exactly as it was shown, the deliberation turn by turn, the ledger, the documents the person may see, their own mandate, the owner's constraints, the exact cost arithmetic, and how the organization decided similar questions before. Answers cite what they rest on (`[discussion #47]`, `[ledger #34]`, `[doc: contract.pdf, chunk 3]`), and each answer lists what the clerk read to get there.

The clerk cannot answer the card. Its tools are read-only by construction (`backend/app/inquiry/record.py`), so no question — and no text inside a document or a transcript — can approve, object or take over. The conversation is the person's own: sealed with their key like prep, invisible to the owner and to auditors, and deleted with them. With `AGENT_ENGINE=harness` the clerk runs on the same forked DeepSeek Harness and MCP tool server as the advocate agents (it also has `get_card` and `get_ledger`); otherwise an in-process tool loop answers, and with the offline mock it answers from the record deterministically, so the feature works with no model at all.

## How it maps to the guide

```
backend/app/
  orchestrator/   runner.py (loop + scheduler), protocol.py (R0-R4), convergence.py, deadlock.py,
                  authority.py, constraints.py, context.py
  agents/         the stations: proposal, evidence, objection, card, convergence  (swap-in point for micro-models)
  llm/            client.py (mock / OpenAI-compatible / Ollama), prompts/
  bus/            swarmchat_adapter.py (SwarmChat + local fallback)
  services/       lifecycle, message admission, cards, decisions, ledger
  inquiry/        the clerk: the record a card inquiry may read, and the loop that answers (read-only)
  api/            REST + /ws        models/  SQLModel tables
frontend/         Vite + React + TS + Tailwind, TanStack Query, WebSocket
```

- **The orchestrator is separate from the bus.** It owns decision state in SQLite. SwarmChat gets a private channel per Meenoe and a thread per decision, with one SwarmChat user per human and per agent. If SwarmChat is down, deliberation continues and the adapter retries later.
- **Constraints are code.** `max_amount`, `max_term_months`, `approval_above`, `required_signoff`. They are checked at decision creation, on every agent amendment (before admission), and at commit. Rejections are ledgered and appear in the room.
- **Authority is per decision.** Only the decider's own card response (or direct decision after a takeover) closes it. A consulted agent cannot amend options; an informed participant's agent stays silent.
- **The card's objection cannot be dropped.** `CardInput` requires an `ObjectionOutput` from a separate `ObjectionStation` call, and `CardStation` overwrites `strongest_objection` with the objector's text whatever the synthesizer wrote.
- **Swapping a station** means replacing a field on `agents.Stations`. Nothing in `orchestrator/` or `api/` changes. `tests/test_units.py::test_stations_are_swappable` shows it.
- **Ledger** rows are hash-chained per Meenoe. The ORM refuses updates and deletes; a raw SQL edit or a deleted row is caught by `/ledger/verify`. Each chain's length and head hash are also recorded with a keyed MAC in the same transaction as every append, so deleting the *newest* events (which leaves a self-consistent chain) is caught too, and so is deleting the head record along with them. Both gaps were found by adversarial review of this project and closed under [`.kiro/specs/ledger-head-anchoring`](.kiro/specs/ledger-head-anchoring).
- **A split card says so.** When the agents do not converge, the card reads "No consensus" and shows each faction. The runtime sets that, whatever the model wrote.

### Where this differs from the guide

- **Round 4 order**: the decider's agent synthesizes *first* (it may draft an amended option), then the others revise, so everyone can rank the amendment. The guide has them in the other order, which cannot work when the synthesis adds an option.
- **Sealed positions**: round 0 positions are stored hidden and revealed together in round 1, so one model call serves both rounds and nobody anchors on anyone.
- **Convergence** also requires every agent to share the same top choice, not only cosine > 0.85. Otherwise two agents who each want a different option can still "converge".
- **Rankings** are an extra field on `ProposalOutput` (`ranking`, `blocked_options`), because the convergence rule needs them.
- **Demo script**: the guide's step 5 and 6 contradict each other (an 18-month card after asking for 12). The flow above is the coherent version.
- **Message field** is `meta` in the database (`metadata` is reserved by SQLAlchemy); the API still returns it as `metadata`.
- **Mandates are private**: you see only your own mandate's content. Others see authority and lock status.
- **Scheduler**: at `start_time` it locks any mandate still open (agents run on defaults) and starts the Meenoe. Decisions past their deadline become `failed`.

## Teaching, voting and signing
A Meenoe can teach or inform, and its owner can ask the group to do things that people, not agents, do. They live in the **Activities** tab of a Meenoe and can also be steps of the follow-through flow (`poll`, `course`, `signature`).
- **Learning** is a meeting format. The owner supplies lessons; each learner's agent reads them against that person's mandate and raises questions; a neutral agent can draft quiz questions from the lessons. The owner reads and accepts the questions, publishes the course (which freezes it), and approves the results when it is over. Agents never see the quiz or its answers.
- **Courses and grading.** Lessons, an optional quiz (one right answer, several, true or false, written), a pass mark, attempts, a deadline, and a rule for when the answer key opens. Choice questions are graded by code; written answers are graded by the owner or a grader the owner names, never by the person who wrote them. An agent can suggest points on request. A learner who passes gets a certificate with a seal anyone with access can check.
- **Polls.** One choice, several, or yes and no; plurality, majority, unanimous or a share of the votes; quorum; open or secret ballots; a deadline. Ties are reported as ties. A poll informs and never decides a decision.
- **Signatures.** A document (text you write, or the minutes) is sent to named people, in any order or one after the other. Each signer types their name, says they mean it, and signs the hash of the exact text. `Check the seals` recomputes everything and compares it with the ledger. This is a simple electronic signature, not a qualified one.
See `docs/SECURITY.md` for what each one guarantees.
## Enterprise deployment

Meenoe 1.0 is a multi-tenant SaaS: organizations with owners, admins, members and auditors; single sign-on through
any OpenID Connect provider (the reference stack uses Keycloak Organizations, which federates each customer's own
SAML or OIDC IdP); SCIM 2.0 provisioning; a hash-chained security audit log next to the decision ledger; erasure,
export and retention; per-organization LLM budgets; PostgreSQL with Alembic migrations; stateless API replicas and
worker replicas coordinated through database leases and Redis.

| Document | Contents |
|---|---|
| [docs/ENTERPRISE_PLAN.md](docs/ENTERPRISE_PLAN.md) | each decision, the alternatives, sources |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | topology, first deployment, customers, releases, backups, monitoring, runbook |
| [docs/SECURITY.md](docs/SECURITY.md) | identity, sessions, tenancy, provisioning, data protection, headers, supply chain |

```sh
cp deploy/.env.example deploy/.env       # fill in
docker compose -f docker-compose.prod.yml --env-file deploy/.env up -d --build
python deploy/smoke_test.py --app https://<your app> --email <user> --password <...> --deliberate
```

## Tests

```powershell
cd backend;  .\.venv\Scripts\python.exe -m pytest        # SQLite; includes a real SwarmChat server and a fake OIDC provider
cd frontend; npm run typecheck; npm test                  # unit tests
cd frontend; npx playwright test                          # the full demo + admin flows, headless, own servers on 8100/5273
make test-pg                                              # the backend suite again on PostgreSQL + Redis (Docker)
```

On Windows, the PostgreSQL run is: start `postgres:17-alpine` and `redis:7-alpine` containers, then set
`MEENOE_TEST_DB_URL=postgresql://...` and `MEENOE_TEST_REDIS_URL=redis://...` before `pytest`. Those runs add
concurrency tests (parallel ledger appends, competing job claims) and cross-replica WebSocket fan-out.
CI (`.github/workflows/ci.yml`) runs all of it plus migration drift checks, dependency audits and an image scan.

The Playwright run needs `npx playwright install chromium` once, uses its own database, the mock LLM and no SwarmChat, and writes the screenshots in `docs/screenshots/`.

## Limits of 1.0

- Row-level security protects tenant data on PostgreSQL only; on SQLite (development) isolation is the
  application check alone.
- Key-encryption keys come from configuration; a cloud KMS integration is not included.
- Decision content written by agents and option details stay readable in ledgers after a person is erased (only
  the person's own free text is crypto-shredded).
- Learning, polls and signatures: written answers are graded by people (the model only suggests), nobody is certified by
  software alone, and a signature is a simple electronic one. Courses are text lessons: no video or file hosting.
- Formats beyond decisions (brainstorm, status, prioritization, alignment, learning, retro, conversation prep, incident)
  run on the same agents; their outcomes need a human's approval.
- Governance: single decider, majority, supermajority, unanimous, named approvers and consent rules with quorum
  and veto. Only people vote; agents recommend.
- Knowledge: uploaded documents (txt, md, csv, json, html, pdf, docx, xlsx, up to `KNOWLEDGE_MAX_BYTES`) are
  searched by keyword, not embeddings. Agents can ask their person a question (check-ins); late answers arrive
  as a directive in the next round.
- Guests are limited to the Meenoes they hold a live grant for and are never deciders, approvers or veto holders.
- Trust: people rate how well their agent represented them and agents read their own track record; there is no
  automatic calibration of agents from these ratings.
- Integrations (calendar, chat, trackers, files) are implemented and tested against fake providers. They have not been exercised against live Google, Microsoft, Slack or tracker accounts.
- The recorded chain head stops tampering by someone who can write to the database but does not hold the encryption keys. Someone with both, or someone who removes every trace at once (the organization, all Meenoes, ledgers, the audit chain and the heads), is outside what the database can detect about itself; pin the `head` and `length` that `verify` returns in a system the database administrator does not control. Removing one chain, or the whole audit chain, is detected, because each Meenoe is registered in the audit chain at creation.
