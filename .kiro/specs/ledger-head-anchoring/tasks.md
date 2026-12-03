# Tasks: anchor the head of every hash chain

- [x] 1. Keyring MAC helpers in `app/crypto.py` (`mac`, `check_mac`); unit tests including rotation.
- [x] 2. `ChainHead` model and export it from `app/models/__init__.py`.
- [x] 3. `advance_head`, `read_head`, `check_anchor` in `app/services/chain.py`.
- [x] 4. Ledger: update the head inside `record`; return `length`, `anchored`, `reason` from `verify`.
- [x] 5. Audit log: same two changes.
- [x] 6. Migration `0004_chain_heads` with RLS, grants and backfill; run the migration drift check.
- [x] 7. Tests: tail truncation, forged head, legacy chain, property test over truncation depth.
- [x] 8. Surface `anchored` and `length` in the ledger UI "Verify chain" result; update `docs/SECURITY.md`.

## Amendment 1 tasks

- [x] 9. `check_anchor` reports `unanchored`; `advance_head` fails closed with `ChainUnanchored`.
- [x] 10. `anchor_missing_heads`, called by `init_db` (non-production) and the `anchor-chains` CLI command.
- [x] 11. Tests: head removed with newest events, append refused, explicit anchoring, empty chain, extended property test.
- [x] 12. UI reason, `verify-ledgers` output, `invariants.md` (six classes), `SECURITY.md`.

## Amendment 2 tasks

- [x] 13. Registry events at creation and purge; `register_missing_extensyvs`; `init_db` and CLI call it.
- [x] 14. `missing`, `extensyv_removed`, `unregistered` in `verify`; UI strings; `verify-ledgers` output.
- [x] 15. Tests for each reason, the legitimate purge, and explicit registration after a wipe.
- [x] 16. `invariants.md`, `SECURITY.md`, `OPERATIONS.md` upgrade step.
