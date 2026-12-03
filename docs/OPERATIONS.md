# Operating Extensyv

## Topology

| Component | Image / command | Scale | State |
|---|---|---|---|
| `web` | `frontend/Dockerfile` (nginx, static SPA, reverse proxy) | 2+ | none |
| `api` | `backend/Dockerfile`, `RUN_WORKER=false` | 2+ | none |
| `worker` | `backend/Dockerfile`, `python -m app.worker` | 1+ | none |
| `migrate` | `alembic upgrade head` | one-off per release | |
| PostgreSQL 15+ | managed service recommended | HA pair, PITR | system of record |
| Redis 7 | managed service recommended | single node is fine | ephemeral (fan-out, rate limits) |
| Keycloak 26 (or another OIDC provider) | `quay.io/keycloak/keycloak` | 2+ | its own database |
| SwarmChat (optional) | internal only, never public | 1 | its own volume |

Browsers reach one origin (`PUBLIC_URL`) that serves the SPA and proxies `/api`, `/auth`, `/scim`, `/ws`. The
identity provider has its own origin (`AUTH_URL`). TLS terminates at your load balancer. `/metrics` and
`/docs` are blocked at nginx; scrape `api:8000/metrics` on the private network with `METRICS_TOKEN`.

`docker-compose.prod.yml` wires all of this together and is the reference for Kubernetes manifests: each service maps
to a Deployment, `migrate` to a Job that runs before the rollout.

## First deployment

```sh
cp deploy/.env.example deploy/.env           # fill in every value; generate secrets, never reuse
docker compose -f docker-compose.prod.yml --env-file deploy/.env up -d --build
# a customer organization: in Keycloak (identity) and in Extensyv (tenant), with the same alias
docker compose -f docker-compose.prod.yml --env-file deploy/.env exec -T \
  -e ORG_ALIAS=acme -e ORG_NAME="Acme" -e ORG_DOMAIN=acme.com keycloak sh < deploy/keycloak/bootstrap-org.sh
docker compose -f docker-compose.prod.yml --env-file deploy/.env run --rm migrate \
  python -m app.cli create-org --name "Acme" --slug acme --external-id acme --owner-email it-admin@acme.com
python deploy/smoke_test.py --app https://extensyv.example.com --email <staging user> --password <...> --deliberate
```

Then, in the Keycloak admin console (realm `extensyv` > Organizations > Acme), link the customer's own identity
provider (SAML or OIDC: Entra ID, Okta, Google Workspace, ADFS) and turn on "redirect when email domain matches".
Their users then sign in with their corporate account and MFA; Extensyv never sees a password.

The organization owner signs in, opens **Admin**, and either invites people or creates a **SCIM token** for their
directory (Entra ID: Enterprise app > Provisioning, tenant URL `https://<app>/scim/v2`, secret token = the token).
SCIM groups become functional roles: a group named `Legal` grants the `legal` sign-off role.

## Configuration

All settings are environment variables (see `backend/app/config.py`, `backend/.env.example`). Secrets can be files
under `EXTENSYV_SECRETS_DIR` (default `/run/secrets`), one file per setting, named in lower case
(`oidc_client_secret`, `db_url`, `llm_api_key`, `smtp_password`, `metrics_token`).

With `ENV=production` the backend refuses to start when dev sign-in is on, OIDC is not configured, the database is
SQLite, `PUBLIC_URL` is not https, cookies are not secure, `REDIS_URL` is missing or `DATA_ENCRYPTION_KEYS` is unset.

Database roles: migrations (and `app.cli` operator commands) run as the owner; `api` and `worker` connect as
`extensyv_app`, created by `deploy/postgres/init-keycloak-db.sh` (on managed PostgreSQL, create it yourself with
`NOSUPERUSER NOBYPASSRLS` before the first migration; migration `0002` grants it DML). Never give the API the owner
credentials: row-level security does not apply to table owners.

Using another identity provider instead of Keycloak: set `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, and
`OIDC_ORG_CLAIM` to a claim that names the customer (or leave it unset and rely on invitations and SCIM).
For Entra ID directly, set `OIDC_REQUIRE_VERIFIED_EMAIL=false` (Entra does not send `email_verified`) and only
use it in a single-customer deployment, because e-mail ownership is asserted by that tenant alone.

## Releases and migrations

1. Build and push both images with the same version tag.
2. Run `migrate` (`alembic upgrade head`). When upgrading from a release that has no chain heads (before migration 0004),
   run `python -m app.cli anchor-chains` once afterwards. Migration 0004 anchors the existing ledger and audit chains,
   and the command registers existing Extensyvs in the audit log. Until it has run, the audit log's verify reports
   `unregistered`, by design. Run `python -m app.cli verify-ledgers` after it and expect "all chains verified". Migrations must stay backwards compatible with the previous release
   (expand, deploy, contract), because old pods keep serving during the rollout. `0003` (formats, governance,
   knowledge, people, integrations) only adds tables and columns; every new column on `extensyv` and `decision` has
   a server default (`format` 'decision', `effort` 'standard', `effort_auto` true, `rule` 'single', JSON lists
   '[]' and objects '{}'), so existing rows migrate and the previous release can keep writing.
3. Roll `api`, then `worker`, then `web`. A worker that is stopped fails its running iterations gracefully: the
   room says so and the decider can resume. A worker that crashes has its leases reaped within `JOB_LEASE_SECONDS`
   (30 s) by the scheduler on another worker.

New migration: change the models, then `alembic revision --autogenerate -m "..."` in `backend/`, review the file,
and run `alembic check` (CI fails if models and migrations drift).
`0014` (polls, courses with grading, signature requests) only adds tables, so the previous release keeps working during the rollout. The scheduler, on every pass, closes polls and courses past their deadline, expires signature requests past theirs, cancels a follow-up whose flow step a person skipped, and finishes the flow steps whose follow-up is over. Nothing else needs configuring. The application role gets no UPDATE on `signatures`.

`0016` renames the product in the schema (tables, columns, indexes, the global sequence, and the application role `meenoe_app` to `extensyv_app` when only the old one exists). It does not rewrite stored values. A ledger row is hashed over its field names and event type, so a database with ledgers written before the rename reports them as edited in `verify`. Sealed data and issued agent tokens also used the old key labels and will not open. Run `0016` only on a database whose records you can discard or re-create. Before it, set `EXTENSYV_APP_DB_ROLE` where `MEENOE_APP_DB_ROLE` was set. The migration needs permission to rename the role.

## Backups and restore

- PostgreSQL: continuous archiving / point-in-time recovery from your provider; additionally a nightly
  `pg_dump -Fc extensyv` kept 35 days in another account or region. Keycloak's database the same way.
- Redis holds nothing that needs a backup.
- **Restore drill (quarterly):** restore the latest dump into a scratch database, point a `migrate` container at it
  with `python -m app.cli verify-ledgers` (exit code 0 means every ledger and audit hash chain recomputes), and
  record the time it took.

## Monitoring

- Liveness `/health/live`, readiness `/health/ready` (database and Redis; 503 when either fails).
- Prometheus metrics (`extensyv_*`): HTTP rate/latency per route, logins by outcome, running jobs, LLM calls by
  station and outcome (including `over_budget`), open WebSockets.
- Suggested alerts: readiness failing > 2 min; 5xx ratio > 2 % for 10 min; `extensyv_logins_total{outcome!="ok"}`
  spike; `extensyv_jobs_total{outcome="error"}` increasing; LLM `error` ratio > 20 %.
- Logs are JSON on stdout with `request_id`, `user_id`, `org_id`. Query strings are never logged (they carry OAuth
  codes). Ship them to your log platform; keep them 90 days or per your policy.

## Routine operations

| Task | How |
|---|---|
| Add a customer | Keycloak organization + `app.cli create-org` (above) |
| Off-board a person | Owner/admin: Admin > Members > Deactivate (sessions end at once), or SCIM `active=false` |
| Erasure request | Owner: Admin > Members > Erase. Name, e-mail, identities, mandate content and their free text are removed; decision records keep the pseudonymous id |
| Data export request | The person: Account > Download my data. Ledger export: Ledger > Export (audited) |
| Retention | Admin > Settings > retention days. Closed Extensyvs older than that are purged hourly; the audit log keeps the final ledger hash |
| Rotate the OIDC client secret | Keycloak client > Credentials > Regenerate, update the secret, roll `api` |
| Rotate a SCIM token | Create a new one, update the directory, revoke the old one |
| Verify integrity | `python -m app.cli verify-ledgers` |
| Rotate the data encryption key | `app.cli new-key`; put it first in `DATA_ENCRYPTION_KEYS` (keep the old one), roll, `app.cli rewrap-keys`, then remove the old key |
| Customer's own model provider | Admin > Model provider (their key is encrypted; deliberation text goes to their endpoint) |
| Slack / Teams notifications | Admin > Integrations; failed deliveries are retried 6 times and listed per webhook |
| LLM spend cap | Admin > Settings > monthly call budget; agents abstain visibly when it is reached |
