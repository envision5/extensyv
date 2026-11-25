# Tasks: anchor the head of every hash chain

- [x] 1. Keyring MAC helpers in `app/crypto.py` (`mac`, `check_mac`); unit tests including rotation.
- [x] 2. `ChainHead` model and export it from `app/models/__init__.py`.
- [x] 3. `advance_head`, `read_head`, `check_anchor` in `app/services/chain.py`.
- [x] 4. Ledger: update the head inside `record`; return `length`, `anchored`, `reason` from `verify`.
- [x] 5. Audit log: same two changes.
- [x] 6. Migration `0004_chain_heads` with RLS, grants and backfill; run the migration drift check.
- [x] 7. Tests: tail truncation, forged head, legacy chain, property test over truncation depth.
- [x] 8. Surface `anchored` and `length` in the ledger UI "Verify chain" result; update `docs/SECURITY.md`.
