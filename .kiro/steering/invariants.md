---
inclusion: fileMatch
fileMatchPattern: "backend/app/**/*.py"
---

# Backend invariants

Each rule below is enforced by a test. If a change makes one of these tests fail, the change is wrong, not the test.

## Constraints and authority

- Owner constraints (`max_amount`, `max_term_months`, `approval_above`, `required_signoff`) are checked at decision
  creation, on every agent amendment before it is admitted, and at commit. Never move a check into a prompt.
- Authority is per decision. Only the decider's own response, or a direct decision after a takeover, closes it. Roles
  such as `legal` come from organization membership and are never self-declared.

## Cards

- `CardInput` requires an `ObjectionOutput` from a separate `ObjectionStation` call. `CardStation` overwrites
  `strongest_objection` with the objector's text, and sets `recommendation` to "No consensus" on a disagreement card.
  Both are done in code after the model answers (`tests/test_units.py`, `tests/test_prompts_and_cards.py`).
- Prompts name the schema fields the model must return. Edit a prompt or a schema and the other together.
- A card says what its agents rested on (`services/mandate_basis.py`, `tests/test_mandate_basis.py`). Each non-informed
  participant is `written`, `empty` or `default`, and nothing else: no threshold, no judgement of quality. The basis goes
  into the card payload (so the ledger keeps what the decider saw) and exposes states and names, never mandate content.
  The agreement figure on a card is the computed `convergence.score`, never a number the model wrote and never a capped
  one. When any position was not written, the explanation says so in the same words as the basis line: "without a
  written mandate" for a default, "left empty" for an empty one. The score is untouched. A card without a `basis`
  is an old card and says so.
- A `mandate_locked` event records `configured` and `has_content` whoever pressed the button, and `forced` means someone
  other than the mandate's person locked it. Read what a mandate was from those facts, not from `forced`.
- A person's request for a live conversation (`orchestrator/live.py::request_by_person`) is recorded with that person as
  the actor and the reason sealed with their key; the room is told without the reason. Insights reports requests by
  people and by agents (actor `system`) as two figures and never adds them (`tests/test_live_request.py`).

## Ledger and audit log

- Append through `ledger.record` or `audit.record` only. They take the per-chain lock and update the chain head in
  the same transaction. Never insert `LedgerEvent` or `AuditEvent` rows directly outside tests.
- Only `privacy.purge_extensyv` removes ledger rows, and it removes the chain head with them.
- `verify` must keep detecting six things: an edited row or a deleted middle row (`edited`), deleted newest rows
  (`truncated`), a removed head record (`unanchored`), rows added outside the app (`head_mismatch`), and a forged head
  (`anchor_invalid`). `tests/test_chain_heads.py` covers each, and a property test covers removal of any number of newest
  rows with and without the head. See `.kiro/specs/ledger-head-anchoring`.
- Chains cannot vanish quietly. `create_extensyv` registers each Extensyv in the audit chain (`extensyv_created`) and
  `purge_extensyv` records `extensyv_purged`. `ledger.verify` reports `missing` for an Extensyv with no ledger events; the audit
  `verify` reports `extensyv_removed` (registered, gone, not purged) and `unregistered` (exists, never registered). New
  code that creates or deletes Extensyvs must go through those two functions.
- A chain with events and no head is an error, and an append to it is refused. Never make "no head" a soft state, and
  never anchor a chain as a side effect of an append. Anchoring is explicit: migration 0004, `init_db` on development
  databases, or `python -m app.cli anchor-chains`.
- Free text people write into the ledger is sealed with their per-person key so erasure can crypto-shred it.
- A test that changes a protected row to see whether `verify` notices must act as the **database owner**
  (`tests/helpers_followups.py::tamper`), not as the application role. The application role may not change those rows
  by design (no UPDATE on the ledger or a signature, no DELETE on the audit log), so a change it could make would prove
  nothing, and on PostgreSQL the test fails with "permission denied" instead of testing the thing it means to test.
  The threat is the database, not the application.

## Reserved actions

- Software never does a reserved action on its own (`app/reserved`, `tests/test_reserved.py`). Code that can change the
  world declares its action classes with `capabilities.register(...)` (or `register_readonly(...)`) and calls
  `gate.check(...)` before it acts. A capability with no declaration is refused. There is no default-allow.
- Four classes are the floor and nobody can add, relax or remove them: `decide`, `vote`, `change_mandate`,
  `lock_or_unlock_mandate`. A floor class is denied, not held for approval. Only `services/decisions.py` marks a decision
  decided, and a test fails if any other module does.
- A rule in words is judged and every doubt resolves to "held": a judge that fails, answers late, answers badly or skips a
  rule holds the step, and so does a rule with no description of the step to read. Never add a fail-open path here.
- The audit log records who changed which list and never the text of a rule. A person's rules are sealed with their key.

## Follow-through, pings, prep, setup and measurement
- A flow (`app/flows`) is authorized by a ledger event (`decision_made` or `outcome_approved`) and every flow event carries that
  anchor hash. Steps in a reserved class are done by a person or approved against the exact parameters (a params hash), never
  run by software alone (`tests/test_flows_engine.py`). Free text in a flow is sealed, never in the ledger.
- A reply to a card inside a message (WhatsApp, SMS) needs the channel's `reply` privilege, a stakes cap the person set, and a
  recommendation card. A split card is never answered from a message. The ledger keeps the channel and the hash of the exact
  text the person saw (`tests/test_pings.py`). Voice is notify-only.
- Prep (`app/prep`) writes a mandate only when the person confirms accepted fields, and never locks it (an AST test in
  `tests/test_prep.py`). The assistant's questions are neutral: a question that leans toward an option is refused in code.
  Audio is never stored. Mail is read-only, previews only, opt-in per Extensyv, bodies never stored.
- Setup (`app/assistant`): a draft creates nothing. A suggested limit survives only if it quotes the owner's words and its numbers
  are in that quote. A conversation about a person is `conversation_prep` with no decisions whatever the model said. Only
  members who can deliberate can be invited. A series never copies, sets or locks a mandate, and creates each occurrence once
  (`tests/test_setup.py`, including a source test).
- A shadow Extensyv (`extensyv.shadow`, set at creation and written to the ledger) is never acted on: no flow, no
  `decision_made` webhook, no minutes returned, and it does not repeat. The real outcome is written once and never changed
  (no UPDATE grant), and says whether it was written before the card existed (`tests/test_measure.py`).
- Insights by meeting type show counts only until a type has enough closed decisions (`insights_min_evidence`). Shadow runs
  are measured apart and never counted as evidence for the real thing.
- Models and voice (`app/services/ai_settings.py`, `tests/test_ai_settings.py`): an organization's model per station comes from the list in `app/llm/stations.py`, and a test fails when code calls a station that is not on it. Speech keys are encrypted, never returned and never in the audit log. The platform's speech key is sent only to the platform's own address, never to one an organization chose. Addresses must pass `outbound.check_url`, again at use. Numbers organizations can tune live in `app/services/app_settings.py`, with limits, and are read from there.
- Model catalog (`app/services/ai_catalog.py`, `tests/test_ai_catalog.py`): providers and models are chosen from what a provider reports, not typed in. A model that is chosen for something (a default, a station, voice, or a member's agent) can be switched off but not removed, and a call whose chosen model is gone or off fails with `ModelUnavailable`: the agent abstains and the room is told. Nothing else is used in its place. A member's model is part of their mandate: it is set before the lock, locked with it, and the model name and its provider (never a key) go in the `mandate_locked` ledger event. Members choose only models marked as offered to them. Advocate stations (`llm/stations.py ADVOCATES`) run on the model of the person they speak for.
## Polls, courses and signatures
- These are done by people (`services/polls.py`, `courses.py`, `signatures.py`, tested in `tests/test_polls.py`, `test_courses.py`,
  `test_signatures.py`, `test_followup_flows.py`). `cast`, `submit`, `sign` and `decline` take the person's own id and nothing else,
  and a test fails if anything under `agents/`, `orchestrator/` or `llm/` imports those services. A poll is advisory and never
  closes a decision. A tie is reported as a tie.
- Demo content is content: the seeded poll, course and signature request are created through the same services as the
  product's, never by inserting rows (`app/demo_activities.py`, `python -m app.cli seed-activities`), so the demo ledger
  holds the same events a real one does. An Extensyv that has not started refuses them like any other follow-up
  (`tests/test_demo_activities.py`).
- The answer key never goes in `format_config`, an agent's context, the ledger or a flow screen (`step_out` drops `questions`). An
  agent may draft questions and suggest points; both are stored apart and count for nothing until a person accepts or grades.
  Nobody grades their own attempt. Published course content is frozen and hashed.
- A secret ballot's choice is sealed with the voter's key and is never in the ledger or the result. Free text (titles, feedback,
  decline reasons, typed names) is sealed in the ledger. A signature is never updated (ORM guard, and the application role has no
  UPDATE on the signed columns); erasing a person clears the free-text reason of a decline, and that column is the one exception.
  `verify` must keep reporting an edited text, an edited or removed signature, and a ledger event with no row.
- A `signature` flow step always carries `sign_document`, so it is never auto-accepted. It is a simple electronic signature; never
  describe it as a qualified one.
- Only `complete_waiting` finishes a flow step that waits on a poll, course or signature request (one winner when two workers race).
  Follow-ups are refused in a shadow Extensyv and before the Extensyv has started.## Order and time
- `created_at` carries the order of things: the steps of a flow, the events of a ledger, every "what happened first" list.
  The clock (`app/util.py::utcnow`) never repeats a reading, because the system clock resolves in whole milliseconds and
  two rows written together would otherwise share a timestamp, leaving the order to the database. SQLite keeps rows in
  the order they were written and PostgreSQL does not, so the same code can show its steps in a different order on one
  database than on the other. A list ordered by `created_at` also carries `id` as a tiebreaker.
  (`tests/test_units.py::test_the_clock_never_repeats_itself`)
- The scheduler sweeps every few hundred milliseconds and closes what is overdue (a poll, a course, a signature request).
  A test that counts what a deadline sweep closed therefore races the worker and fails at random. Give the sweep an
  explicit clock (`polls.close_due(now)`, `courses.close_due(now)`, `signatures.expire_due(now)`) with a deadline that is
  still in the future, and the count is the test's own again (`tests/test_polls.py`, `test_courses.py`, `test_signatures.py`).

## Failure behaviour
- An agent that cannot produce valid output abstains and the room is told. Do not add a silent mock fallback.
- Row-level security is a second line of defence. New tenant tables get an `org_id` and a policy in the migration.
- A migration that creates a table must call `_rls_up()` at the end of `upgrade()`, or that table is visible to every
  tenant. `tests/test_rls.py::test_every_tenant_table_has_row_level_security` lists every table with an `org_id` and
  fails on any one without a policy, so a forgotten call is caught by the suite and not by a read of the migration.
- Migration 0002 sets `ALTER DEFAULT PRIVILEGES ... GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES`, so every table
  created afterwards inherits UPDATE from the application role. A GRANT only adds privileges: a table that must never
  change (the ledger, the audit log, a shadow comparison, a signature) needs an explicit
  `REVOKE UPDATE ... FROM extensyv_app`, checked by
  `tests/test_rls.py::test_the_app_role_cannot_update_a_row_that_must_not_change`.
- The clerk answers about a card and can never answer it. Every tool in `app/inquiry/record.py` is read-only and scoped to one
  person, one card, one decision: `tests/test_inquiry.py::test_the_record_tools_can_read_but_never_write` fails if the surface
  grows an action, and `test_a_card_from_another_person_is_not_on_this_record` fails if it stops checking whose card it is. The
  conversation is sealed with the asker's key and leaves with them
  (`test_a_conversation_is_exported_with_its_person_and_erased_with_them`); it is never written to the ledger, because asking
  a question is not a decision.
