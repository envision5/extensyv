# How Kiro was used to build Meenoe

Meenoe was built in **Kiro IDE**, in the Kiroween 2026 submission period (first commit 23 Nov 2026, 21:50 -04:00, after the
first session below had started). This page says what was done with Kiro and what was not. The claims can be checked
against the Kiro session store on the author's machine (`~/.kiro/sessions/`) and the git history.

## Sessions

| Session (Kiro IDE, workspace `Meenoe`) | Dates (UTC) | Model | Work |
|---|---|---|---|
| Meenoe Async Meeting Prototype Guide | 23 Nov 13:43 to 23:44 | GLM 5 | Built the v0.1 prototype from a written guide: orchestrator, protocol rounds, stations, cards, ledger, React frontend, Playwright demo |
| Production Readiness Audit For Meenoe | 24 Nov 01:42 to 25 Nov 14:04 | Claude Opus 5.5 | Enterprise work: OIDC, organizations, SCIM, Postgres and Alembic, row-level security, crypto-shredding, full-agent engine, formats, governance, knowledge, people, integrations, UI redesign |
| Understand Meenoe Architecture And Purpose, then the compliance and gap-closing work | 25 Nov 12:59 onward | Claude Sonnet 5.5, Opus 5.5 | Architecture review, the hackathon compliance pass, the fixes listed below |

| Hackathon polish (session `sess_7d1029c3-6e1a-4cb4-8cda-3e417ce77915`) | 26 Nov to 29 Nov (local time, from the commits) | Claude Sonnet 5.5 | Committed the earlier work, the ghost states, a layout fix, the testing guide, the mandate basis on cards, and the two parts after it. See "Changes made in the 26 to 29 Nov session" |
The session store also holds one older session ("New Session", 13 Nov, workspace `AI billing`). It belongs to a different
project and did not touch this repository.

All sessions ran in autopilot "vibe" mode with Kiro's semantic review enabled. Kiro's own spec-plan and workflow
settings were off in every session; the spec, steering and hooks in `.kiro/` are files this project uses, and the specs
were written and followed by hand in a vibe-mode session rather than driven by Kiro's spec workflow. The transcripts are in the session store.
They are not copied into the repository because they contain local paths and the full text of tool output.

## Kiro features

**Spec-driven development.** Used from 25 Nov, for work that had a clear contract. `.kiro/specs/ledger-head-anchoring`
has EARS requirements, a design with the alternatives compared, and a task list. The spec came out of an adversarial
review that found the one real hole in the ledger: deleting its newest events still verified. Writing the acceptance
criteria first (for example "`verify` returns `truncated`, `head_mismatch` or `anchor_invalid`") fixed the response
shape, the migration's backfill rule and the test list before any code. The earlier, larger body of work (v0.1 and the
enterprise layer) was built by conversation, without specs. Meenoe's own guide, the document the first session worked
from, played that role. Two more specs sit beside it: `meeting-replacement` (seven phases, requirements first, then the
work) and `mandate-basis` (what a card rested on, an assurance block, and people asking for a live conversation).

**Steering.** `.kiro/steering/` has four files: `product.md`, `tech.md` and `structure.md` (always included) and
`invariants.md` (included when backend files are open). They were written on 25 Nov from the finished code, so they steer
future work and did not shape the earlier build. The strategy that matters is `invariants.md`: it lists the rules the
product depends on (constraints are code, the objection cannot be dropped, `verify` must catch five kinds of tampering) and
ties each to the test that enforces it.

**Agent hooks.** `.kiro/hooks/` has three `PostFileSave` hooks, each running the fastest test that guards that area:
`chain-guard` (hash chain and encryption code), `prompt-guard` (LLM prompts and station schemas) and
`frontend-typecheck`. The typecheck hook command caught a missing import on the first run. `prompt-guard` exists because
of a bug found on 25 Nov: escape sequences written into two prompts had turned `\recommendation`, `\ranking`,
`\red_lines`, `\blocked_options`, `\amended_option` and `\reversible` into control characters, so the model was told about
fields that did not exist and no test failed. A parametrized test now rejects control characters in any prompt and checks
that each prompt names the fields its schema requires.

**Property-based testing.** `backend/tests/test_chain_heads.py` uses Hypothesis: for any chain of 1 to 25 events and any
number of newest events removed, `verify` must fail with `truncated` and report the right length. Example tests cover
the other tamper cases (edited row, forged head, rows added outside the app), but the property is what states the claim
for every length at once.

**Not used.** Kiro CLI, Kiro Web and Kiro Crew were not used. No custom agents and no Kiro powers. No MCP servers were
configured in Kiro itself. Meenoe has its own MCP server (`backend/app/agents/mcp_tools.py`) that its advocate agents
call, which is part of the product and unrelated to Kiro's MCP support.

## Changes made in the 25 Nov compliance pass

Each has a test or a command that shows it working.

| Change | Evidence |
|---|---|
| Ledger and audit log chain heads, keyed MAC, migration `0004` with backfill | `tests/test_chain_heads.py`, `alembic upgrade head && alembic check && alembic downgrade base`, backfill checked on a populated database |
| A chain with events and no head is an error; appends to it are refused; anchoring is explicit (`anchor-chains`, migration, dev `init_db`) | `tests/test_chain_heads.py` (head removed with newest events, refused append, property test with and without the head) |
| A whole chain cannot vanish: Meenoes are registered in the audit chain at creation, and `verify` reports `missing`, `meenoe_removed` and `unregistered` | `tests/test_chain_heads.py` (whole ledger removed, Meenoe and chain removed, audit chain wiped, legitimate purge, registration of old Meenoes) |
| Reserved actions: registry with a four-class floor, declared capabilities, a gate that holds or denies, personal and organization lists, migration `0005` | `tests/test_reserved.py` (floor cannot change, undeclared refused, judge failure holds, only `services/decisions.py` closes decisions), `ReservedList.test.tsx`, `alembic upgrade head && alembic check` |
| Corrupted LLM prompts restored, guard test added | `tests/test_prompts_and_cards.py` |
| Split cards always read "No consensus" (set in code, shown in the UI) | `test_a_split_card_never_carries_a_recommendation_whatever_the_model_wrote`, `Card.test.tsx` |
| One shared definition of hours returned this month (UTC month), used by the sidebar and Insights | `lib/timeReturned.test.ts` |
| Demo seed starts 10 hours out so Bob's mandate is not auto-locked while filming | `app/cli.py`, README demo section |
| `LICENSE` (MIT), `.gitmodules` for SwarmChat, `.kiro/` no longer ignored | repository root |
| README corrected: live-model claim, demo script, submodule clone | `README.md` |
| Ghost empty states, a 404 inside the app, an unreachable-server message, error hints by kind of failure, and a crash screen | `lib/errors.test.ts`, `components/Ghosts.test.tsx`, `api/client.test.ts`, both locales |

## Changes made to replace any kind of meeting
Spec: `.kiro/specs/meeting-replacement`. Seven phases, each with tests, a migration where it adds tables, and strings in English and Spanish.
| Phase | What it adds | Evidence |
|---|---|---|
| 1 Reserved actions | See the section above | `tests/test_reserved.py` |
| 2 Flows | Follow-through after a decision, anchored to the ledger | `tests/test_flows_engine.py`, `Flows.test.tsx`, migration `0006` |
| 3 Pings | Channels with privileges, a ladder per urgency, replies in messages, web push | `tests/test_pings.py`, `lib/notifications.test.ts`, migration `0007` |
| 4 Prep | Guided preparation by form, chat or voice, readback with cases | `tests/test_prep.py`, `PrepWizard.test.tsx`, migration `0008` |
| 5 Speech and mail | Transcription and speech with no audio kept, read-only mail previews | `tests/test_prep_voice_mail.py`, migration `0009` |
| 6 Setup | Describe a meeting, recurring Meenoes, templates | `tests/test_setup.py`, `Setup.test.tsx`, `SeriesList.test.tsx`, migration `0010` |
| Models and voice | A model per station, temperature and wait, speech to text and text to speech services, tunable numbers with limits, and a development database that adds missing columns | `tests/test_ai_settings.py`, `tests/test_dev_schema.py`, `Ai.test.tsx`, migration `0012` |
| Provider catalog | Several providers, models found from each provider's own list for text, speech to text and text to speech, and a member's choice of model for their agent | `tests/test_ai_catalog.py`, `Ai.test.tsx`, migration `0013` |
| 7 Measurement | Shadow runs and Insights by meeting type with an evidence gate | `tests/test_measure.py`, `Measure.test.tsx`, migration `0011` |
| Teaching, voting and signing | The `learning` format, and polls, courses with grading and signature requests, as Activities on a Meenoe and as flow steps (`poll`, `course`, `signature`) | `tests/test_learning_format.py`, `tests/test_polls.py`, `tests/test_courses.py`, `tests/test_signatures.py`, `tests/test_followup_flows.py`, migration `0014` |

## What the PostgreSQL runs found

The whole backend suite (601 tests) now runs against a real PostgreSQL 17 with the restricted application role, so
row-level security is enforced rather than assumed. That run found three defects that SQLite cannot see, and all
three are fixed:

- Migration `0014` created the seven follow-up tables without calling `_rls_up()`, so they had no policy and the
  application role could read every tenant's rows. `tests/test_rls.py::test_every_tenant_table_has_row_level_security`
  now enumerates every table with an `org_id` and fails on any one without a policy.
- Migration `0002` grants UPDATE to every table created afterwards, so the "never edited" promise on the ledger, the
  audit log and a shadow comparison was silently void. Each of them now has an explicit `REVOKE UPDATE`, checked by
  `tests/test_rls.py::test_the_app_role_cannot_update_a_row_that_must_not_change`.
- The application role could not UPDATE the signed columns of a signature, but erasing a person still has to clear the
  free-text reason of a decline, so that one column is granted by column and the rest stays immutable.

The suite is green on both databases: 581 passed and 20 skipped on SQLite (the 20 are the PostgreSQL-only tests), 601
passed and none skipped on PostgreSQL. The Alembic cycle (`upgrade` → `downgrade base` → `upgrade head` → `alembic
check`) is clean on both.

## Changes made in the 26 to 29 Nov session
Third spec: `.kiro/specs/mandate-basis`. It was written by hand in a vibe-mode session, after the first part was built
and before the other two, and its task list says which. Each change below has a test or a measurement.
| Change | Evidence |
|---|---|
| Committed the meeting-replacement work as one baseline (backend suite and 210 frontend tests green first) | `5ece0a0` |
| Ghost empty states, a 404 inside the app, an unreachable-server message, error hints by kind of failure, a crash screen | `lib/errors.test.ts`, `components/Ghosts.test.tsx`, `api/client.test.ts`, both locales, `2c833b5` |
| Two scroll areas and dead space under the app: visually hidden labels are absolutely positioned and escaped the scroll column, stretching the page (measured 1612 px of document in a 732 px window). One class on `<main>`. | `frontend/e2e/layout.spec.ts`, which fails without the class (document 1001 px in a 720 px window), `da36b1a` |
| Testing guide: how to walk the system and test each of the ten meeting kinds | `docs/TESTING_GUIDE.md` |
| The agreement figure on a card is how alike the agents' rankings are, so a room of defaults looks like consensus. Cards now say how many agents argued from a mandate their person wrote (`written`, `empty`, `default`), show the computed score under the label "Agent agreement", and add a sentence to the explanation when any position was not written. | `tests/test_mandate_basis.py`, `Card.test.tsx`, `12294dd` |
| `mandate_locked` now records `configured` and `has_content` on both lock paths, and `forced` means someone other than the person locked it (before, "Lock all" marked every mandate forced) | `tests/test_mandate_basis.py` |
| Insights: how often decisions rested on written mandates, with older cards counted apart | `tests/test_mandate_basis.py` |
| "What was checked" on the card, with a button that verifies the record and prints the server's answer, failure included | `components/CardProof.test.tsx` |
| A person can ask for a live conversation with a reason: recorded with them as the actor, the reason sealed, the room told without it, and Insights counts people's requests and the agents' apart, with a caveat that it counts only people who told Meenoe | `tests/test_live_request.py`, `CardProof.test.tsx` |
| Steering: `invariants.md` gained the rules for the basis, the lock event and live requests | `.kiro/steering/invariants.md` |
| An independent test of the basis (code, suites, three browser engines) found two statements on a card that were untrue and three smaller faults. A frozen agent was reported as having run on defaults, and an empty mandate got the sentence for a default one while the line above it said "left empty". Both are fixed, along with the older-decisions count that never rendered when no card had a basis, a sentence that claimed something about cards it had not looked at, and a calendar endpoint that answered 409 for "nothing connected" and put an error in the console of every page | `tests/test_mandate_basis.py` (frozen agent through the API, the sentence per state), `Measure.test.tsx`, `tests/test_integrations_calendar.py` |
Things that did not work the first time, kept here because they are the reason for the rules above: the plan for the basis
proposed capping the displayed confidence, and a review of it against the code showed that a capped number is a figure
nobody computed, so the card and the ledger payload would hold two values for one decision. It was dropped. The same review
found that `forced` did not mean what the plan said it did.
## After the Kiro sessions
Work by another coding assistant on the same checkout, which is why it is listed here and not above. A separate tool
(WorkBuddy) ran a QA pass against the live stack on 28 Nov and fixed what it found: a dialog that overflowed the viewport, a
status update dropped during a recompile, a Meenoe that could be locked with no decisions, the wording of a no-consensus
card, a format that stayed "Running", an empty station that said nothing, uploads to a closed Meenoe, and Spanish compact
money. On 29 Nov it added mandate carry-over (offer a person their last mandate as a starting point) and an autouse
rate-limit reset that stopped the backend suite failing at random. Its work was committed together with the mandate basis
in `12294dd`, so that commit holds both; the commit message says so. Its working notes are kept out of the repository.

The learning, polling and signing workstream, and the PostgreSQL verification above, were done after the last Kiro
session, in a different assistant (MiniMax Code) — the Kiro transcripts cover the earlier build, not this part. The
steering files were used as written and extended: `.kiro/steering/invariants.md` gained the rules for the follow-up
work (a signature is never updated, a poll never closes a decision, a tamper test acts as the database owner) and, on
26 Nov, the rules that the clock must never repeat a reading and that a deadline sweep must be given an explicit
clock. Every one of those rules is enforced by a test.

Not exercised against real providers: Twilio, web push services, speech providers, Gmail and Microsoft Graph mail.
The PostgreSQL path is no longer on that list; it was run in full on 26 Nov.
## Third-party code

SwarmChat (MIT, git submodule), a fork of DeepSeek Harness (MIT; only our patches are in `harness/patches`), SearXNG (run
as a container), Twilio (WhatsApp, SMS and voice, called over its REST API, no SDK), the Web Push standards (RFC 8291, 8188 and VAPID, implemented in-house), a speech provider you configure, Gmail and Microsoft Graph (read-only mail scopes), and the open-source libraries in `backend/pyproject.toml` and `frontend/package.json`.
