# Security model

What a security reviewer usually asks, and where the answer lives in the code.

## Identity and sessions

- **No passwords in Meenoe.** Sign-in is OpenID Connect authorization code flow with PKCE (S256), state and
  nonce, against one configured issuer (`app/auth/oidc.py`). ID tokens are verified against the provider's JWKS:
  signature (asymmetric algorithms only), issuer, audience, `azp`, expiry, nonce. Keys are re-fetched once on an
  unknown `kid` (rotation).
- **Login CSRF.** The `state` is single use, expires after 10 minutes, and is bound to the browser that started the
  login with an HttpOnly cookie; a callback opened in another browser fails.
- **Account linking.** A new external identity is linked to an existing account by e-mail only when the provider
  says the address is verified (`OIDC_REQUIRE_VERIFIED_EMAIL`).
- **Sessions** (`app/services/sessions.py`): 256-bit random token in an `HttpOnly; Secure; SameSite=Lax` cookie with
  the `__Host-` prefix; only its SHA-256 is stored. Idle timeout 2 h, absolute 12 h (configurable). Revoked on
  logout, on deactivation, on SCIM de-provisioning and on erasure; users can end their other sessions.
  Logout also returns the provider's end-session URL.
- **CSRF** (`app/api/deps.py`): every state-changing request needs the per-session `X-CSRF-Token` header and, when
  the browser sends `Origin`/`Referer`, one of our origins. WebSockets check the cookie and `Origin`, and re-check
  the session every 30 s and on every message.
- **Open redirects**: `return_to` accepts only same-site relative paths.
- **Development sign-in** exists only with `DEV_LOGIN_ENABLED=true` and is refused in production.

## Authorization and tenancy

- Every request runs in the session's active organization. Meenoe access goes through one check
  (`require_participant` / `require_reader` in `app/api/deps.py`): same organization and a participant, or an
  admin/auditor for read-only records. Participants must be active members of the same organization.
- Organization roles: owner, admin (manage members, settings, SCIM), member, auditor (read-only ledger and audit
  log). Only owners change owners; the last owner cannot be removed; nobody deactivates themselves.
- Decision authority (decider, consulted, informed, sign-off roles) is enforced in `app/orchestrator/authority.py`
  and the constraint engine, independent of any model output. Sign-off roles come from the membership
  (admin- or SCIM-managed), never from the user.
- Tests that prove the boundaries: `tests/test_enterprise.py::test_tenants_cannot_see_each_other`,
  `test_auditors_read_the_org_ledger_but_cannot_act`, `test_member_lifecycle_is_admin_only_and_audited`.
- Second layer: PostgreSQL row-level security on every tenant table, enforced for the `meenoe_app` role the
  API and workers use (`app/tenancy.py`, migrations `0002` and `0003`, `tests/test_rls.py`). That role is not a
  superuser, cannot bypass RLS, cannot run DDL, cannot update ledger rows and cannot update or delete audit rows.
  Policy by `org_id`: meenoe, ledgerevent, audit_events, scim_groups, llm_usage, org_llm_configs, webhooks,
  webhook_deliveries, action_items, action_item_reminders, format_entries, format_outcomes, documents,
  document_chunks, checkins, guest_grants, magic_link_tokens, representation_ratings, decision_outcomes and the
  integration_* tables. Policy through the row's Meenoe: mandate, decision, card, deliberationmessage, commitment,
  signoff, votes. Without RLS (identity and platform tables, never tenant content): organizations, users,
  memberships, identities, auth_sessions, login_states, scim_tokens, user_keys, jobs, leases, counters,
  email_outbox, busidentity. Pre-authentication lookups (guest magic links, the integration OAuth callback, Slack
  and Teams workspace to organization, SCIM token) run without a tenant and therefore bypass; each then scopes to
  the organization it found.

## Provisioning

SCIM 2.0 at `/scim/v2` with a per-organization bearer token (random, 256-bit, stored hashed, shown once, revocable,
rate limited). A token can only see and change its own organization's memberships.

## Data protection

- Decision ledger and security audit log are append-only, SHA-256 hash-chained (per Meenoe and per organization),
  with appends serialised across replicas by PostgreSQL advisory locks. The ORM refuses updates and deletes; any
  raw edit, and any deletion from the middle of a chain, is detected by `verify`. `python -m app.cli verify-ledgers`
  checks every chain.
- Removing the newest events of a chain leaves a chain that is still internally consistent, so each chain also has a
  recorded head (`chain_heads`: length and head hash) written in the same transaction as every append and protected
  with a keyed MAC derived from the encryption keyring. `verify` reports `truncated`, `head_mismatch` or
  `anchor_invalid` when the chain and its head disagree, and returns `length` and `head` so an auditor can pin them
  outside the database. A party with database write access but without the keys cannot forge a matching head. A party
  with both can, which is what external pinning of the head is for. A chain with events and no head record is an error
  (`unanchored`), so deleting the head together with the newest events does not downgrade the chain to a legacy one,
  and an append to such a chain is refused instead of re-anchoring it. Chains written before heads existed are anchored
  once and explicitly: by migration 0004 in production, by `init_db` on development databases, or by
  `python -m app.cli anchor-chains`.
- A whole chain cannot be removed quietly either. Each Meenoe is registered in its organization's audit chain when it is
  created, and a purge writes `meenoe_purged`. `verify` reports `missing` for a Meenoe with no ledger events at all,
  `meenoe_removed` when the audit chain registered a Meenoe that is gone without a purge, and `unregistered` for a
  Meenoe the audit chain never registered (what a wiped audit chain looks like). A purge writes `meenoe_purged` before
  it deletes anything, so verifying mid-purge is clean; if the delete fails it writes `meenoe_purge_failed`, and a
  later removal of that Meenoe is still reported. A Meenoe younger than two minutes is
  exempt, because its row is committed just before its first events. Deleting a Meenoe's rows, its ledger and its head
  therefore contradicts the audit chain, and deleting the audit chain contradicts the Meenoes that remain.
- What is still outside the database's own reach: removing every trace at once (the organization, all its Meenoes,
  ledgers, the audit chain and every head). Only a value stored elsewhere covers that, which is why `verify` returns
  `length` and `head`; pin them in a system the database administrator does not control. Both gaps above were found by
  adversarial review of the running system; specified in `.kiro/specs/ledger-head-anchoring`.
- User ids are opaque; names and e-mails are only in `users` and resolved at read time, so erasure removes them
  from every screen and export. Free text people write into the ledger is sealed with a per-person key; erasure
  destroys the key (crypto-shredding) and the chain still verifies.
- Encryption at rest (`app/crypto.py`): AES-256-GCM envelope encryption with a rotating key-encryption keyring
  (`DATA_ENCRYPTION_KEYS`) for per-person keys, organization LLM API keys, webhook URLs and signing secrets, each
  bound to its owner and purpose. The API never returns these secrets.
- Outbound calls to tenant-configured URLs (LLM endpoints, webhooks) are https-only and must resolve to public
  addresses, checked at save and before each call; redirects are not followed.
- Mandates are private to their owner in the API. They are sent to the configured LLM provider as prompt input;
  choose a provider whose data-processing terms fit your customers, and set per-organization call budgets.
- Prompt injection: models only propose. Constraints, authority and commits are checked in code
  (`app/orchestrator/constraints.py`), so a manipulated model output cannot close a decision or exceed a limit.

## Transport and headers

TLS at the load balancer, HSTS. API responses: `Cache-Control: no-store`, `default-src 'none'` CSP, `nosniff`,
`X-Frame-Options: DENY`, strict referrer policy. SPA: a strict CSP without inline scripts (`frontend/security-headers.inc`).
Request bodies are capped at 1 MB. Rate limits (Redis-backed, shared by replicas) on sign-in, the API and SCIM.
Errors never include stack traces.

## Supply chain and runtime

Containers run as non-root with a read-only root filesystem, all capabilities dropped and `no-new-privileges`.
CI runs `pip-audit`, `npm audit` and a Trivy image scan, plus the test suites on SQLite and PostgreSQL.

## Reporting

Report vulnerabilities privately to the maintainers; do not open public issues for them.
