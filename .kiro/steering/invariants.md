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

## Ledger and audit log

- Append through `ledger.record` or `audit.record` only. They take the per-chain lock and update the chain head in
  the same transaction. Never insert `LedgerEvent` or `AuditEvent` rows directly outside tests.
- Only `privacy.purge_meenoe` removes ledger rows, and it removes the chain head with them.
- `verify` must keep detecting six things: an edited row or a deleted middle row (`edited`), deleted newest rows
  (`truncated`), a removed head record (`unanchored`), rows added outside the app (`head_mismatch`), and a forged head
  (`anchor_invalid`). `tests/test_chain_heads.py` covers each, and a property test covers removal of any number of newest
  rows with and without the head. See `.kiro/specs/ledger-head-anchoring`.
- Chains cannot vanish quietly. `create_meenoe` registers each Meenoe in the audit chain (`meenoe_created`) and
  `purge_meenoe` records `meenoe_purged`. `ledger.verify` reports `missing` for a Meenoe with no ledger events; the audit
  `verify` reports `meenoe_removed` (registered, gone, not purged) and `unregistered` (exists, never registered). New
  code that creates or deletes Meenoes must go through those two functions.
- A chain with events and no head is an error, and an append to it is refused. Never make "no head" a soft state, and
  never anchor a chain as a side effect of an append. Anchoring is explicit: migration 0004, `init_db` on development
  databases, or `python -m app.cli anchor-chains`.
- Free text people write into the ledger is sealed with their per-person key so erasure can crypto-shred it.

## Failure behaviour

- An agent that cannot produce valid output abstains and the room is told. Do not add a silent mock fallback.
- Row-level security is a second line of defence. New tenant tables get an `org_id` and a policy in the migration.
