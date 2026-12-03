# Security model

What a security reviewer usually asks, and where the answer lives in the code.

## Identity and sessions

- **No passwords in Extensyv.** Sign-in is OpenID Connect authorization code flow with PKCE (S256), state and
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

- Every request runs in the session's active organization. Extensyv access goes through one check
  (`require_participant` / `require_reader` in `app/api/deps.py`): same organization and a participant, or an
  admin/auditor for read-only records. Participants must be active members of the same organization.
- Organization roles: owner, admin (manage members, settings, SCIM), member, auditor (read-only ledger and audit
  log). Only owners change owners; the last owner cannot be removed; nobody deactivates themselves.
- Decision authority (decider, consulted, informed, sign-off roles) is enforced in `app/orchestrator/authority.py`
  and the constraint engine, independent of any model output. Sign-off roles come from the membership
  (admin- or SCIM-managed), never from the user.
- Tests that prove the boundaries: `tests/test_enterprise.py::test_tenants_cannot_see_each_other`,
  `test_auditors_read_the_org_ledger_but_cannot_act`, `test_member_lifecycle_is_admin_only_and_audited`.
- Second layer: PostgreSQL row-level security on every tenant table, enforced for the `extensyv_app` role the
  API and workers use (`app/tenancy.py`, migrations `0002` and `0003`, `tests/test_rls.py`). That role is not a
  superuser, cannot bypass RLS, cannot run DDL, cannot update ledger rows and cannot update or delete audit rows.
  Policy by `org_id`: extensyv, ledgerevent, audit_events, scim_groups, llm_usage, org_llm_configs, webhooks,
  webhook_deliveries, action_items, action_item_reminders, format_entries, format_outcomes, documents,
  document_chunks, checkins, guest_grants, magic_link_tokens, representation_ratings, decision_outcomes and the
  integration_* tables. Policy through the row's Extensyv: mandate, decision, card, deliberationmessage, commitment,
  signoff, votes. Without RLS (identity and platform tables, never tenant content): organizations, users,
  memberships, identities, auth_sessions, login_states, scim_tokens, user_keys, jobs, leases, counters,
  email_outbox, busidentity. Pre-authentication lookups (guest magic links, the integration OAuth callback, Slack
  and Teams workspace to organization, SCIM token) run without a tenant and therefore bypass; each then scopes to
  the organization it found.

## Provisioning

SCIM 2.0 at `/scim/v2` with a per-organization bearer token (random, 256-bit, stored hashed, shown once, revocable,
rate limited). A token can only see and change its own organization's memberships.

## Data protection

- Decision ledger and security audit log are append-only, SHA-256 hash-chained (per Extensyv and per organization),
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
- A whole chain cannot be removed quietly either. Each Extensyv is registered in its organization's audit chain when it is
  created, and a purge writes `extensyv_purged`. `verify` reports `missing` for an Extensyv with no ledger events at all,
  `extensyv_removed` when the audit chain registered an Extensyv that is gone without a purge, and `unregistered` for a
  Extensyv the audit chain never registered (what a wiped audit chain looks like). A purge writes `extensyv_purged` before
  it deletes anything, so verifying mid-purge is clean; if the delete fails it writes `extensyv_purge_failed`, and a
  later removal of that Extensyv is still reported. An Extensyv younger than two minutes is
  exempt, because its row is committed just before its first events. Deleting an Extensyv's rows, its ledger and its head
  therefore contradicts the audit chain, and deleting the audit chain contradicts the Extensyvs that remain.
- What is still outside the database's own reach: removing every trace at once (the organization, all its Extensyvs,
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

## Reserved actions

Some actions are never taken by software on its own: deciding, voting, changing or locking a mandate (the floor, fixed in
code), and by default paying, signing, approving spend, committing to contract terms, messaging or sharing outside the
organization, granting access, deleting data, personnel actions, legal filings and production changes. Code that can change
the world declares which classes it touches and passes through `reserved.gate.check` first. An undeclared capability is
refused. A match holds the step and a person either does it (`human_does`) or approves the exact step
(`human_authorizes`). Payments and signatures only allow the first.
- Three tiers: the floor (code, nobody can change it), the organization (shipped classes are on until an admin relaxes one,
  audited, plus rules in words) and the person (classes and rules they add and remove themselves).
- Classes are matched by code and shown as "Enforced". Rules in words are read by a neutral judge and shown as "Judged". Any
  doubt holds the step.
- Changes go to the audit log (`reserved_entry_added`, `reserved_entry_removed`, `reserved_class_relaxed`,
  `reserved_class_reinstated`) without the text of a rule. A person's rules are sealed with their key, exported with their
  data and deleted when they are erased. The table has row-level security (migration `0005`).

## Follow-through, pings, prep and setup
Follow-through flows are anchored to the ledger event that authorized them. Replying to a card in WhatsApp or SMS needs a per-channel `reply` privilege, a stakes cap and a recommendation card, and the ledger keeps the channel and a hash of the exact text shown. Voice only notifies. The prep assistant writes a mandate only when its person confirms, and never locks it; its transcripts are sealed with the person's key and audio is not stored. Read-only mail access is opt-in per Extensyv and keeps previews only. A setup draft creates nothing, a suggested limit must quote the owner, and only people who can deliberate can be invited. Recurring Extensyvs never carry a mandate. A shadow Extensyv is never acted on and records what the real meeting decided once, with no UPDATE grant. All of these tables have row-level security (migrations `0006` to `0011`).
## Polls, courses and signatures
Built-in follow-up actions are done by people and recorded in the Extensyv's ledger. They are created by the Extensyv's owner (or by a flow step the owner accepted) in a started Extensyv that is not a shadow, and they act only on people of that Extensyv, so a guest with a grant can vote, learn or sign and nobody outside can be reached.
- **Voting.** `polls.cast` takes the voter's own id and nothing else, so nobody can vote for someone else, and a test fails if any module under `agents/`, `orchestrator/` or `llm/` imports the poll, course or signature services. A poll is advisory and never closes a decision. A secret ballot is sealed with the voter's key and never reaches the ledger or the result (only counts do); a person who is erased leaves a ballot nobody can open again. A tie is reported as a tie.
- **Courses.** Choice questions are graded by code from the key the owner wrote; free-text answers wait for a person and nobody grades their own attempt. An agent may suggest points and draft questions, but a suggestion is stored apart and counts for nothing until a person grades or accepts it. The answer key never enters an agent's context or the ledger, and a learner sees it only when the course's `reveal` setting allows. Published content is frozen and hashed, so a grade always refers to the exact questions the learner saw.
- **Signatures.** This is a simple electronic signature: the signer's own signed-in account, their typed name, a statement of intent and the hash of the exact text they were shown, under a keyed seal. A signature is never updated: the ORM refuses it and the application role has no UPDATE on the signed columns (the name, the seal, the hash and the moment). The one exception is a column, not a row: erasing a person removes the free-text reason of a decline, so the application role may update that column and nothing else. `verify` recomputes the text hash and every seal and compares them with the ledger, so an edited or removed signature is reported. It is not a qualified signature (eIDAS) and does not replace one where the law asks for it. A signature step in a flow always carries the reserved class `sign_document`, so it is never accepted automatically and is done by a person.
- **Erasure and export.** Erasing a person removes their ballots, their quiz answers and the feedback they wrote as a grader. Their signatures stay, because the other signers rely on the record; only a free-text reason for declining is removed. A person's export lists their ballots, attempts and signatures. Purging an Extensyv removes all of it.
- The tables have row-level security (migration `0014`).
## Models and voice
An administrator can give each kind of model call its own model, set the temperature and wait time, and choose the speech to text and text to speech services for voice mode (`/api/org/ai`). Their addresses must be public https (the same SSRF check as webhooks and the model provider, repeated at use). Their keys are encrypted with the organization's key, never returned, and left out of the audit log, which records the model names and which fields changed. The platform's own speech key is only ever sent to the platform's own address. Voice can be switched off for the whole organization. Several providers can be added (`/api/org/ai/providers`), each an OpenAI-compatible API or an Ollama server. Their addresses pass the same outbound check as webhooks (public https, again at use) and their keys are encrypted and never returned. The models an organization offers are chosen from what a provider reports (`/discover`). Members can pick, for their own agent, only a text model the administrator marked as offered. The pick belongs to the mandate: it cannot change after the lock and the ledger records the model and its provider at the lock. Tables `ai_providers` and `ai_models` have row-level security (migration `0013`).
The numbers an organization can tune (`/api/org/app-settings`) have fixed limits.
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
