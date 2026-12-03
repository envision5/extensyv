# Requirements: anchor the head of every hash chain

## Background

The decision ledger (per Extensyv) and the security audit log (per organization) are hash chains. `verify` walks the
rows and recomputes each hash, so editing a row or deleting a row in the middle is detected. Deleting the last N
rows is not: the shorter chain is still internally consistent, so `verify` returns `ok: true`. This was found by an
adversarial review of the running system (raw SQL against a copy of the demo database).

## User stories

1. As an auditor, I want `verify` to fail when the newest ledger events were deleted, so that "nothing was edited"
   also covers "nothing was removed".
2. As an organization owner, I want the expected chain length and head hash to be exportable, so that I can pin them
   outside the database and detect a rollback that the database itself cannot see.
3. As an operator, I want existing deployments to migrate without breaking verification of their current chains.

## Acceptance criteria (EARS)

1. WHEN an event is appended to a ledger or audit chain, THE SYSTEM SHALL update that chain's recorded head
   (length and head hash) in the same database transaction as the append.
2. WHEN `verify` runs, THE SYSTEM SHALL compare the recomputed length and head hash with the recorded head and
   return `ok: false` with `reason: "truncated"` if the chain is shorter than recorded, or `reason: "head_mismatch"`
   if the length matches but the hash does not.
3. THE SYSTEM SHALL protect the recorded head with a keyed MAC derived from the encryption keyring, so that a party
   with write access to the database but without the key cannot forge a head that matches a truncated chain.
   WHEN the MAC does not validate, `verify` SHALL return `ok: false` with `reason: "anchor_invalid"`.
4. WHEN a chain has rows but no recorded head (created before this change), THE SYSTEM SHALL report `ok: true` with
   `anchored: false`, and SHALL NOT create a head implicitly during `verify`.
5. THE migration that adds the head table SHALL record a head for every existing chain.
6. THE `verify` response SHALL include `length`, `head` and `anchored` so that callers can pin them externally.
7. THE head table SHALL be covered by row-level security on PostgreSQL in the same way as the other tenant tables.
8. WHILE two writers append to the same chain concurrently, THE SYSTEM SHALL keep the recorded length equal to the
   number of rows (the existing per-chain advisory lock covers this).

## Out of scope

- External anchoring (a transparency log or object-store receipt). The `verify` output makes it possible, but this
  change does not ship a publisher.
- Protection against an attacker who holds both database write access and the encryption keys.

## Amendment 1: a missing head is an error

Found by a second adversarial review: deleting the newest events and also the `chain_heads` row downgraded the chain to
"legacy" mode, and `verify` returned `ok: true` with `anchored: false`. Criterion 4 above is replaced.

4. (replaces the earlier criterion 4) WHEN a chain has events but no recorded head, THE SYSTEM SHALL return
   `ok: false` with `reason: "unanchored"`. A chain with no events and no head is valid.
9. WHEN an event is appended to a chain that has events but no recorded head, THE SYSTEM SHALL refuse the append and
   leave the chain unchanged, so a removed head cannot be silently recreated from a shortened chain.
10. THE SYSTEM SHALL provide one explicit way to anchor chains that predate heads: migration 0004 in production,
    `init_db` on development databases (which are built without migrations), and `python -m app.cli anchor-chains`.
    The CLI SHALL write an audit event saying how many chains it anchored.
11. THE property test SHALL cover removal of the head together with any number of newest events.

## Amendment 2: a chain cannot disappear without a trace

Amendment 1 left one gap: delete a whole chain, head included, and there is nothing left to verify. The fix is to make the
existence of each chain independently attested, so that removing it is itself a detectable inconsistency.

12. WHEN an Extensyv is created, THE SYSTEM SHALL record `extensyv_created` in its organization's audit chain. Extensyvs that
    predate this are registered once, explicitly, as `extensyv_registered` (same anchoring step as the chain heads).
13. WHEN an Extensyv row exists, is older than a short grace period, and has no ledger events and no head, `verify`
    SHALL return `ok: false` with `reason: "missing"`.
14. WHEN the audit chain registers an Extensyv that has no row and no `extensyv_purged` event, the audit `verify` SHALL return
    `ok: false`, `reason: "extensyv_removed"` and the ids in `missing_extensyvs`.
15. WHEN an Extensyv row exists, is older than the grace period and is not registered in the audit chain, the audit `verify`
    SHALL return `ok: false` with `reason: "unregistered"` (this is what a wiped audit chain looks like).
16. WHEN an Extensyv is purged by `privacy.purge_extensyv`, the audit chain SHALL carry the `extensyv_purged` event before any
    row is deleted, so a legitimate purge verifies at every moment. WHEN the delete fails, THE SYSTEM SHALL record
    `extensyv_purge_failed`, and a failed purge SHALL NOT excuse a later removal of that Extensyv.

Still out of scope: removing every trace at once (organization, Extensyvs, ledgers, audit chain, heads). That needs an
anchor outside the database; `verify` returns `length` and `head` for that purpose.
