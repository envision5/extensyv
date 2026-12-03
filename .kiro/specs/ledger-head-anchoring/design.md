# Design: anchor the head of every hash chain

## Approach

Add one table, `chain_heads`, holding the latest `(length, head_hash)` of each chain plus a MAC. The append path
updates it inside the transaction that inserts the event, under the lock that already serialises appends to that
chain. `verify` compares the walked chain to the recorded head.

```
chain_heads
  chain_key   text primary key      "ledger:<extensyv_id>" | "audit:<org_id>"
  org_id      text, indexed         for row-level security
  length      integer
  head_hash   text
  mac         text                  "<kid>.<hex hmac-sha256>" over "chain_key|length|head_hash"
  updated_at  timestamptz
```

## Why this shape

| Option | Detects tail truncation | Detects DB-only attacker | Cost |
|---|---|---|---|
| Head in the org audit log | Only until the audit tail is also cut | No | Couples two chains |
| `chain_heads` row, unkeyed | Yes, against accidental loss | No: attacker updates the row too | One table |
| `chain_heads` row + keyed MAC (chosen) | Yes | Yes, unless the keys are also stolen | One table, one HMAC |
| External transparency log | Yes | Yes | New infrastructure, out of scope |

The MAC key is derived from the active data-encryption key with a fixed label, so it is separate from the AES key
use. The key id is stored in the MAC string, so keyring rotation keeps old anchors valid.

## Components

- `app/models/ledger.py`: `ChainHead` table (not append-only; it is rewritten on every append).
- `app/crypto.py`: `mac(data)` and `check_mac(data, token)` on the keyring.
- `app/services/chain.py`: `advance_head(...)`, `read_head(...)`, `check_anchor(...)`, shared by ledger and audit.
- `app/services/ledger.py`, `app/services/audit.py`: call `advance_head` in `record`, `check_anchor` in `verify`.
- `migrations/versions/0004_chain_heads.py`: table, RLS policy, grants, backfill of existing chains.

## Verify result

```
{ ok, events, broken_at, head, length, anchored, reason }
```

`reason` is `null` when `ok` is true.

## Backfill and legacy chains

The migration computes `(count, last hash)` per chain and writes a head with a MAC. Databases created with
`create_all` (development) have no heads for old rows. They report `anchored: false` until the next append creates
the head from the current tail. This is trust-on-first-use, and `anchored: false` is visible, so it is not silent.

## Testing

- Unit: truncating the last event is reported as `truncated`; editing the head hash is `anchor_invalid`; a head
  with a valid MAC for a longer chain than the rows is `truncated`.
- Property: for any chain of length n in 1..30 and any k in 1..n deleted from the tail, `verify` fails.
- Regression: the existing mid-chain edit and delete detections still fire first.
- PostgreSQL (CI): parallel appends keep `length == count(*)`.

## Amendment 1: design changes

- `check_anchor`: no head row and `length > 0` gives `reason: "unanchored"`. Zero events and no head stays valid.
- `advance_head`: no head row and existing events raises `ChainUnanchored`; it no longer anchors from the current tail.
  Failing closed turns a removed head into a visible outage instead of a silent re-anchor of a shortened chain.
- `chain.anchor_missing_heads(session)`: the single trust-on-first-use step, used by `init_db` (development only),
  and by the `anchor-chains` CLI command. Migration 0004 does the same in SQL for production.
- Trade-off: a development database from before this change is anchored at start-up, which trusts its current
  contents once. That is the same trust the migration places in a production database at upgrade time.

## Amendment 2: design

- `audit.record(org, "extensyv_created", ...)` from `create_extensyv`; `audit.register_missing_extensyvs()` writes
  `extensyv_registered` for rows with no registry event. `init_db` (development) and `anchor-chains` call it after
  `anchor_missing_heads`.
- `ledger.verify`: Extensyv row present, no events, no head, older than `chain.REGISTRY_GRACE_SECONDS` gives `missing`.
- `audit.verify`: after the chain checks, compare registered ids, existing rows and purged ids. `extensyv_removed` and
  `unregistered` come from that comparison. The grace period covers the moment between an Extensyv's commit and its
  first events.
- Production: migration 0004 cannot write audit events (it would have to recompute the audit hash chain in SQL), so the
  upgrade runs `python -m app.cli anchor-chains` once. Until then `verify` fails closed with `unregistered`.
