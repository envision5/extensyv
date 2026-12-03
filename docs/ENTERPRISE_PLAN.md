# Extensyv enterprise plan

Goal: turn the v0.1 prototype into a multi-tenant B2B SaaS that an enterprise security review can accept.
This document records each decision, the alternatives considered, and where the work lives in the code.
Status markers: **[built]** is implemented and tested in this repository; **[ops]** needs an account,
certificate or infrastructure decision that only the operator can make.

## Decisions

### 1. Identity: delegate to a standards-based identity broker, Extensyv is an OIDC relying party

- **Choice.** Extensyv never stores passwords. It signs users in with OpenID Connect (authorization code + PKCE)
  against one configurable issuer. The reference deployment uses **Keycloak 26 with Organizations**: one realm,
  one issuer, each customer organization gets its own federated IdP (SAML or OIDC: Entra ID, Okta, Google,
  ADFS) and email-domain routing. Keycloak also provides MFA, passkeys, password policy and brute-force
  protection. Any other OIDC provider (WorkOS, Auth0, Entra ID directly) works by changing four settings.
- **Why.** Industry guidance for B2B SaaS is to buy or self-host identity rather than build SAML/MFA in-house
  ([Security Boulevard, build vs buy](https://securityboulevard.com/2026/06/build-vs-buy-enterprise-identity-management-for-saas-companies/)).
  Keycloak is Apache-2.0 and the most mature self-hosted option for SAML and federation
  ([Skycloak comparison](https://skycloak.io/blog/open-source-authentication-comparison-2026/)); its
  Organizations feature models exactly "one IdP per customer, one issuer" and puts membership in the token
  ([Phase Two](https://phasetwo.io/tutorials/authorization/multi-tenancy/),
  [home-realm discovery](https://skycloak.io/blog/home-realm-discovery-keycloak-organizations/)).
  WorkOS is the faster managed alternative ([Keycloak vs WorkOS](https://skycloak.io/blog/keycloak-vs-workos-comparison/)).
  Because Extensyv only speaks OIDC, switching later is configuration, not code.
- **Rejected.** Building SAML and password storage into Extensyv (large security surface, slow to certify);
  realm-per-tenant Keycloak (operationally heavy).

### 2. Browser sessions: backend-for-frontend, opaque server-side session cookie

- **Choice.** The SPA never sees a token. The backend completes the OIDC flow and issues a random 256-bit
  session ID in an `HttpOnly; Secure; SameSite=Lax` cookie (`__Host-` prefix in production). Only the SHA-256
  hash is stored. Idle timeout (default 2 h) and absolute lifetime (default 12 h), revocation on logout,
  deactivation and SCIM de-provisioning. Mutating requests need a per-session CSRF token header and a
  same-origin `Origin`. WebSockets authenticate with the same cookie plus an `Origin` check.
- **Why.** OWASP session guidance and the IETF browser-app BCP rank BFF + HttpOnly cookie as the safest
  option for SPAs ([OWASP Session Management](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html),
  [summary of the BCP](https://nhimg.org/session-cookies-vs-bearer-tokens-guide)).
- **Rejected.** JWTs in `localStorage` (XSS-exfiltratable, cannot be revoked).

### 3. Provisioning: SCIM 2.0 in Extensyv

- **Choice.** `/scim/v2/Users` and `/scim/v2/Groups` (RFC 7643/7644), authenticated with a per-organization
  bearer token that admins create in the UI (stored hashed, shown once). `active: false` (how Entra
  de-provisions) deactivates the membership and revokes sessions. SCIM groups map to Extensyv functional roles
  (a group named "Legal" grants the `legal` sign-off role).
- **Why.** Keycloak does not ship SCIM; enterprises expect joiner/leaver automation from Entra and Okta
  ([Microsoft SCIM tutorial](https://learn.microsoft.com/en-us/entra/identity/app-provisioning/use-scim-to-provision-users-and-groups),
  [Entra soft-delete behaviour](https://learn.microsoft.com/en-us/answers/questions/5646806/question-about-patch-or-delete-user-in-a-scim-impl)).

### 4. Tenancy: shared schema with `org_id`, enforced at one choke point, tested for isolation

- **Choice.** `organizations` and `memberships` tables. A user is a global identity with one membership per
  organization (role `owner | admin | member | auditor`, functional roles such as `legal`, status
  `invited | active | deactivated`). Every Extensyv and ledger event carries `org_id`; all other tenant data hangs
  off an Extensyv. Every request runs in the session's active organization and every Extensyv lookup checks it.
- **Why.** Shared schema + tenant column is the standard default for B2B SaaS
  ([Makerkit](https://makerkit.dev/blog/tutorials/multi-tenant-saas-architecture)).
- **[built] Second layer: PostgreSQL row-level security** on every tenant table
  ([Encore guide](https://encore.dev/articles/postgres-row-level-security-multi-tenant)). Each transaction sets a
  transaction-local `app.org_id` (`app/tenancy.py`); policies in migration `0002` show and accept only that
  organization's rows. The API and workers connect as `extensyv_app`, which owns nothing and holds DML only, so the
  policies apply; it also cannot update ledger rows or update/delete audit rows. Platform duties without a tenant
  (sign-in, scheduler, retention, deliveries) set `app.bypass_rls`. This catches a query that forgot its
  organization filter; it is not a defence against arbitrary SQL as the application role.

### 5. Data: PostgreSQL + Alembic in production; SQLite stays for local development and tests

- **[built]** Alembic migrations, a database-backed global sequence (Postgres `SEQUENCE`, a counter row on
  SQLite) instead of the in-process counter, per-Extensyv ledger chain locking with `pg_advisory_xact_lock`,
  foreign keys on the new tables. Production settings refuse to start on SQLite.
- **[ops]** Managed Postgres with PITR backups; restore drill documented in `docs/OPERATIONS.md`.

### 6. Horizontal scaling: API replicas + worker replicas

- **Choice.** The orchestrator no longer runs deliberation as fire-and-forget tasks in the web process.
  Starting or resuming a decision enqueues a **job row**; workers claim jobs with `FOR UPDATE SKIP LOCKED`
  and hold a renewable lease. A lease that expires (crashed worker) is reaped and the decision is
  handed back to humans exactly as a restart was before. The scheduler (start times, deadlines, retention,
  e-mail outbox) runs on whichever process holds the `scheduler` lease. WebSocket events fan out through
  **Redis pub/sub** so any API replica can serve any user. With `RUN_WORKER=true` (default in development)
  one process does everything, as before.
- **Rejected.** Celery (another broker and process model for one job type); sticky sessions (break on deploys).

### 7. Security hardening

- **[built]** Security headers (HSTS, `nosniff`, frame denial, strict referrer policy, `no-store` on API
  responses, CSP on the SPA via nginx), request body limit, rate limits (Redis-backed fixed window, in-memory
  fallback) on auth, API and SCIM, OpenAPI docs off in production, open-redirect protection on login,
  strict production config validation, secrets readable from files (`/run/secrets`), `.env` never in images.
- **[built]** Prompt-injection containment stays structural: constraints and authority are enforced in code,
  so a manipulated model output cannot commit a decision. Human text is passed to models as data.
- **[ops]** Penetration test, WAF, dependency scanning results review.

### 8. Audit, privacy and retention

- **[built]** A hash-chained **security audit log** per organization: logins, failed logins, logouts,
  session revocation, invitations, role changes, deactivation, SCIM changes, token creation, settings
  changes, exports, erasure, retention purges. Admins and auditors can read and verify it.
- **[built]** Pseudonymous user IDs (UUIDs). Ledger rows store IDs; names are resolved at read time.
  **Erasure** anonymises the user record, deletes identities and sessions, and clears mandate content
  and the user's free-text in mutable tables. The append-only ledger keeps IDs and decision records, which an
  organization normally retains as a business record; if a customer requires erasure inside the ledger,
  **[built] crypto-shredding**: free text a person writes into the ledger (card notes, sign-off notes,
  posts in the room) is sealed with their own data key (AES-256-GCM, wrapped by a key-encryption key). Erasure
  deletes the key: the hash chain still verifies, the text reads `[erased]`
  ([approach](https://dev.to/veritaschain/how-i-solved-the-unsolvable-gdpr-mifid-ii-paradox-with-crypto-shredding-2k61)).
- **[built]** Per-organization retention (`retention_days`) purges closed Extensyvs and records the final chain
  hash in the audit log as proof. Ledger export (JSON with verification) and personal data export.

### 9. Notifications and LLM governance

- **[built]** Transactional e-mail through an outbox table (SMTP or console backend): decision cards,
  organization invitations, Extensyv invitations. Delivery is retried and survives restarts.
- **[built]** Per-organization LLM usage metering (calls and tokens per month) and an optional monthly
  call budget; when exceeded, agents abstain visibly instead of silently spending.
- **[built]** Organizations can bring their own model provider (endpoint, model, API key). Keys, webhook URLs
  and signing secrets are encrypted with the key-encryption keyring (`app/crypto.py`, rotation with
  `app.cli rewrap-keys`); swapping the keyring for a cloud KMS client is a two-method change.
- **[built]** Slack, Microsoft Teams (Workflows webhooks with Adaptive Cards; Office 365 connectors were retired in
  2026, [Microsoft](https://devblogs.microsoft.com/microsoft365dev/retirement-of-office-365-connectors-within-microsoft-teams))
  and signed generic webhooks, delivered from an outbox with retries. Tenant-configured URLs are SSRF-checked
  (https, public addresses only) when saved and before every call.
- **[ops]** Data-processing agreement with the platform LLM provider; a cloud KMS for the key-encryption keys.

### 10. Operations

- **[built]** JSON logs with request IDs, `/health/live` and `/health/ready` (database and Redis), Prometheus
  `/metrics` (token-protected), production Dockerfiles (non-root, no dev server), `docker-compose.prod.yml`
  with Postgres, Redis, Keycloak (realm import with an example organization), migration job, API, worker,
  nginx. GitHub Actions CI: lint, tests on SQLite and Postgres, frontend typecheck/tests/build, dependency audit.
- **[ops]** TLS certificates and a load balancer, a container registry, alerting rules, on-call.

## Phases (order of work)

1. Git baseline (done), data layer: Postgres, Alembic, DB sequence, ledger locking.
2. Identity: OIDC login, sessions, CSRF, logout, WebSocket auth; development login for local use only.
3. Organizations, memberships, admin API, invitations, SCIM, security audit log.
4. Workers, job leases, scheduler lease, Redis fan-out.
5. Hardening middleware, rate limits, config validation, secrets.
6. Privacy: erasure, export, retention; notifications; LLM metering.
7. Frontend: login, user menu, org switcher, admin pages; e2e update.
8. Containers, compose, Keycloak realm, CI, operations docs.
