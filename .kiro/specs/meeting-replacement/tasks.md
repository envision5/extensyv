# Tasks: replace the whole meeting

Order matters. D is first because C and E call its gate. E before B because follow-through is what turns a good
decision into a result, and B improves quality of what is decided. C ships in two steps so the people who already use
Slack and Teams are not left waiting for new providers.

All schema work goes in migration `0005` (one file per phase if the phases ship apart: `0005`, `0006`, `0007`), each with
`org_id`, RLS and grants in the style of `0002` and `0004`. Run `alembic upgrade head; alembic check` after each.

## Phase 1: the reserved list and the gate (D)

- [x] 1.1 `app/reserved/registry.py`: action classes, modes, floor flags. A test checks every class has labels in `en` and `es`.
- [x] 1.2 Model `ReservedEntry` and migration `0005`. Shipped classes are on by default (no seeding); an admin relaxation is an `org` row with `effect=relax`.
- [x] 1.3 `app/reserved/gate.py`: `check()`, `UndeclaredCapability`, effective-list resolution.
- [x] 1.4 API: list, add personal, remove personal (own), add and remove org (admin); audit events for each.
- [x] 1.5 Account screen section "Never without me": enforced and judged labels, add and remove.
- [x] 1.6 Judge for rules in words (`app/reserved/judge.py`). It is its own judge, not `judge_rules`: that one passes a rule it cannot check, and here every doubt must hold the step.
- [x] 1.7 Tests: floor cannot be removed, unknown class refused, org entry cannot be removed by a member, personal removal applies to later checks only.
- [x] 1.8 Update `invariants.md` (the gate, the floor) and `docs/SECURITY.md`.

## Phase 2: Flows (E)

- [x] 2.1 Models `FlowTemplate`, `Flow`, `FlowStep`; migration; DAG validation (cycle, unknown key, unknown kind).
- [x] 2.2 Step kind registry with declared classes; handlers `action_item`, `notify`, `calendar_event`, `tracker_ticket`, `publish_minutes`, `wait`, `approval`, `check`.
- [x] 2.3 Executor `flows.tick()`: promotion, conditional claim, gate, constraint check, output, retries with backoff, block and ping on failure. Wire into `runner._loop`.
- [x] 2.4 Ledger events with `anchor_event_hash`; sealing of free text; `verify` test after a full flow run.
- [x] 2.5 Hook subscribers (`decision_closed`, `outcome_ready`, `extensyv_closed`) that only insert a proposal job.
- [x] 2.6 `FlowProposer` station, prompt in `llm/prompts/`, schema in `agents/schemas.py`, offline version for tests; abstain on invalid output.
- [x] 2.7 Starter templates: vendor approval, hiring offer (reserved, human-only), incident follow-up, retro actions, project kickoff, budget approval.
- [x] 2.8 Tracker two-way: a Jira/Linear/Asana status change completes the matching step.
- [x] 2.9 `draft_document`, `webhook` and `spawn_extensyv` kinds.
- [x] 2.10 UI: proposal review (accept, edit, reject), flow graph, "waiting on me" and "I am waiting on", flow tab on the Extensyv page. Strings in `en` and `es`.
- [x] 2.11 Insights: completion rate, time to last step, late steps; helpers in `frontend/src/lib/` with tests.
- [x] 2.12 Tests: dependency order, two workers one run, idempotency, retries, failure blocks dependents, held step never runs, constraint violation blocks a step.

## Phase 3: pings and channels (C), first release

- [x] 3.1 Models `Ping`, `PingDelivery`, `NotificationChannel`, `NotificationPrefs`; migration.
- [x] 3.2 `Channel` interface; move e-mail, Slack, Teams behind it without changing their behavior (existing chat tests stay green).
- [x] 3.3 `pings.needed()` and creation from `card_created`, `checkin_created`, voting open, flow steps, reserved approvals, `mandate_needed`.
- [x] 3.4 Ladder engine `pings.advance()` in the scheduler loop; urgency from deadlines; the 20% rule; digest.
- [x] 3.5 Channel linking and verification, privileges, revoke; audit events.
- [x] 3.6 Web push channel (service worker, VAPID keys).
- [x] 3.7 Reply path: authenticated inbound, mapping, `cards.respond()`, `rendered_hash` and `channel` in the ledger event.
- [x] 3.8 Settings UI: channels, ladder editor with a preview ("this is what happens to a card due in 90 minutes"), quiet hours, pause.
- [x] 3.9 Tests with a fake clock: ladder timing, quiet hours, revoked channel mid-ladder, unauthenticated reply rejected, disagreement card on a short channel.

## Phase 4: prep (B), form and chat

- [x] 4.1 Model `PrepSession`; migration; sealed fields.
- [~] 4.2 Prep MCP tools (`extensyv_brief`, `my_role`, `org_context`, `search_documents`, `similar_decisions`, `my_sources`, `ask_user`) and the scoped token. NOT DONE: context is gathered in plain Python (app/prep/context.py), not through MCP tools and a scoped token.
- [x] 4.3 `PrepStation` (question plan) and `ReadbackStation` (summary and scenarios); prompts and schemas; offline versions; neutrality test.
- [x] 4.4 API and UI: prep offered on the invitation, form mode and chat mode over one plan, source list with remove, draft with origin per field, readback and scenario marks, confirm, lock.
- [x] 4.5 `mandate_prepared` ledger event (no content); `prep_status` visible to the owner.
- [x] 4.6 Reminders and ladder for `mandate_needed` before the start time.
- [x] 4.7 Tests: nothing is written without confirmation, owner gets 403 on a briefing, erasure shreds the session.

## Phase 5: more channels and voice (C and B)

- [x] 5.1 WhatsApp channel (templates, interactive buttons, delivery receipts, inbound signature).
- [~] 5.2 SMS channel with single-use links. PARTLY: the SMS carries a link that opens the item behind sign-in; a single-use link is not built.
- [x] 5.3 `llm/speech.py`: provider interface, org settings, mock for tests.
- [x] 5.4 Browser voice mode for prep (push-to-talk, barge-in, transcript saved sealed, notice before start).
- [~] 5.5 Voice call channel for urgent pings (outbound call that reads the title and deadline and takes a spoken yes or no only for options the person allowed `reply` on). CHANGED: voice calls notify only (decided with the owner); a spoken yes or no is not built.
- [x] 5.6 Mail connector for prep (read-only, per-Extensyv opt-in, bodies not stored).

## Phase 6: setup assistant and recurring meetings (A)

- [x] 6.1 `SetupStation`, schema `ExtensyvDraft`, prompt, offline version; `suggested` flag on constraints.
- [x] 6.2 Relational-meeting branch (A4) producing a `conversation_prep` draft and a live-meeting recommendation.
- [x] 6.3 Create-from-intent UI and API; draft review before creation.
- [x] 6.4 Calendar series conversion and the scheduler duty that creates the next occurrence.
- [x] 6.5 Save as template.

## Phase 7: measurement

- [x] 7.1 Shadow mode: run Extensyv next to a real meeting or on past decisions, and compare the card with the outcome.
- [x] 7.2 Insights by meeting type: agreement rate, ping response time per channel, flow completion, minutes returned.
- [x] 7.3 Gate formats on evidence: a team sees "not yet measured" until it has enough closed decisions of that type.

## Definition of done for each phase

- Backend tests, `ruff` command from `tech.md`, `npm run typecheck; npm test`, `alembic upgrade head; alembic check`.
- `tests/test_chain_heads.py` still passes (the new code adds ledger events only through `ledger.record`).
- `docs/KIRO.md` table and `invariants.md` updated for any new enforced rule.
