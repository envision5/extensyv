# Fastest path to a live URL

Deadline: Fri 4 Dec 2026, 22:00 UTC. Judging runs to 29 Jan 2027 — the URL must stay up and free until then.

## Verdict: one small VPS running docker compose. Vercel is not an option.

`docker-compose.prod.yml` defines eight services:

| Service | Image | Why Vercel can't host it |
|---|---|---|
| `postgres` | postgres:17-alpine | RLS needs session vars per connection; PgBouncer transaction pooling breaks it |
| `redis` | redis:7-alpine | WebSocket fan-out + shared rate limits; not serverless |
| `keycloak` | quay.io/keycloak/keycloak:26.4 | JVM service, not a function |
| `migrate` | alembic one-shot | Needs to run against the same DB before api starts |
| `api` | extensyv-backend | FastAPI, long-lived |
| `worker` | extensyv-worker | **Long-running deliberation loop** — the single biggest blocker |
| `searxng` | searxng/searxng | Self-hosted metasearch, no public port |
| `web` | nginx serving the SPA | Proxies `/api`, `/auth`, `/scim`, `/ws` to the backend |

The frontend alone *could* go on Vercel, but `frontend/nginx.conf` exists specifically so the browser sees
**one origin** ("session cookies stay first-party, no CORS"). Splitting the SPA onto Vercel and the API elsewhere
breaks that design and you would spend the afternoon on CORS, cookie domains and WebSocket origin checks.
The worker cannot run on serverless at all.

So: **one VPS, one compose file, one domain.** Target 60–90 minutes.

## Host options, priced

All four run the same compose file. Only the box differs.

| Host | Plan | $/mo | Two months | Signup | Risk |
|---|---|---|---|---|---|
| **AWS Lightsail** | 4 GB / 2 vCPU / 80 GB SSD / 4 TB | $24 | **$0** (credits) | No card, GitHub login | May be excluded from the Free plan |
| DigitalOcean | Basic 4 GiB / 2 vCPU / 80 GiB | $24 | $48 | Card | None — flat price |
| AWS EC2 | `t3.medium` + 80 GiB gp3 | ~$37 | **$0** (credits) | No card, GitHub login | VPC + security groups to wire |
| GCP | `e2-medium` + 80 GiB standard PD | ~$26.50 | $0 (credit) | Card + verification | Closed account ⇒ ineligible |

**AWS Free Tier (revamped Oct 2026):** $100 on signup plus up to $100 for completing activities, **no credit
card for most new accounts**, Google/GitHub/Apple sign-in. Credits **expire 6 months after account creation** —
December signup means June 2027, comfortably past the 29 Jan 2027 judging close. Ineligible if you have ever
held an AWS account.

The catch: the Free plan is "limited to select services only" and the headline list is EC2, S3, Aurora, RDS,
DynamoDB, SageMaker, Bedrock — **Lightsail is not named**. If Lightsail is refused, fall back to EC2
`t3.medium` (2 vCPU / 4 GiB, ~$37/mo with an 80 GiB gp3 volume), which is explicitly available on both plans.
`t4g.medium` is cheaper at ~$24.50 but is ARM — only take it if you are happy rebuilding the images for arm64.

## The fast path: demo mode, no Keycloak

`backend/app/config.py` only enforces the strict production guard when `ENV=production`:

```python
if self.env != "production":
    return self
```

Below that line sit the requirements for `DEV_LOGIN_ENABLED=false`, `OIDC_ISSUER`, `https`, `COOKIE_SECURE`
and Redis. So running the demo as `ENV=development` legitimately skips Keycloak and gives you **one-click
sign-in for judges** — the login page lists the seeded people of Acme Corp (Alice owner, Bob, Carol legal,
Dana auditor). That is a better judging experience than handing out credentials, and it removes the heaviest
container (~1 GB RAM) and the most fragile setup step.

Be straight about it in the write-up: the deployment is a single-tenant demo running in development auth mode;
the enterprise path is SSO via Keycloak, documented in `docs/OPERATIONS.md`.

## Steps

### 1. Provision (5 min)

**DigitalOcean Basic Droplet — 4 GiB / 2 vCPUs / 80 GiB SSD, $24/mo** (`s-2vcpu-4gb`), Ubuntu 24.04, SSH key
only, backups off. Take the Premium AMD/Intel variant if it is the same price — faster builds.

Sizing: postgres ~200 MB, redis ~40 MB, api ~250 MB, worker 300–500 MB, searxng ~200 MB, nginx ~20 MB, OS +
dockerd ~300 MB. That is 1.2–1.7 GB idle and **2.5–3 GB mid-deliberation**. The 2 GiB plans ($12 and $18) OOM
here — the worker's agent processes are the spike. The 1 GiB plan cannot even complete `--build`.

Per-second billing starts 1 Jan 2026, and judging runs to 29 Jan 2027, so budget **~$48 for two months**, not
$24. Take a manual snapshot before submitting ($0.06/GB/mo) rather than enabling 20% backups.

Point a DNS A record at the droplet, e.g. `demo.yourdomain.com`.

### 2. Docker (2 min)

```sh
curl -fsSL https://get.docker.com | sh
docker compose version
```

### 3. Code (5 min)

```sh
git clone --recurse-submodules https://github.com/<you>/extensyv.git /srv/extensyv
cd /srv/extensyv
```

`--recurse-submodules` is required: `swarmchat/` is a git submodule. Without it the directory is empty and
the agent bus falls back to local.

### 4. Secrets (5 min)

```sh
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # run 6 times
cp deploy/.env.example deploy/.env
```

Fill `deploy/.env`:

```sh
PUBLIC_URL=https://demo.yourdomain.com
AUTH_URL=https://demo.yourdomain.com

POSTGRES_PASSWORD=<gen1>
APP_DB_PASSWORD=<gen2>
REDIS_PASSWORD=<gen3>
SEARXNG_SECRET=<gen4>
METRICS_TOKEN=<gen5>
DATA_ENCRYPTION_KEYS=<gen6>

ENV=development
DEV_LOGIN_ENABLED=true

LLM_PROVIDER=openai
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=<real key>
LLM_MODEL=gpt-4o-mini

EMAIL_BACKEND=none
API_REPLICAS=1
WORKER_REPLICAS=1
HARNESS_MAX_PARALLEL=1
```

Two things `deploy/.env.example` does not list but compose reads: `SEARXNG_SECRET` (searxng will not start
without it) and `APP_DB_PASSWORD`. `KEYCLOAK_*` and `OIDC_CLIENT_SECRET` can stay as `change-me` — those
services are not started.

**Use a real LLM key.** `LLM_PROVIDER=mock` is the default and returns canned turns; a judge clicking through a
mock deliberation sees the product fail at the one thing it claims to do. gpt-4o-mini over a handful of demos
costs cents.

### 5. Start (10 min, mostly build)

```sh
docker compose -f docker-compose.prod.yml --env-file deploy/.env \
  up -d --build postgres redis migrate api worker searxng web
```

Naming the services explicitly skips `keycloak`. This is safe: `api` and `worker` depend only on `migrate`
and `redis`, never on keycloak.

Generate the encryption key the migrate container expects, if you left `DATA_ENCRYPTION_KEYS` empty:

```sh
docker compose -f docker-compose.prod.yml --env-file deploy/.env \
  run --rm migrate python -m app.cli new-key
```

### 6. TLS (5 min)

nginx listens on `8080` plain HTTP. Put Caddy in front for an automatic certificate:

```sh
apt install -y caddy
```

`/etc/caddy/Caddyfile`:

```
app.yourdomain.com {
    encode zstd gzip
    reverse_proxy 127.0.0.1:8080
}
```

```sh
systemctl reload caddy
```

Using `https://` in `PUBLIC_URL` also makes `cookie_secure` default to true — it derives from the scheme —
so the session cookie behaves exactly as it would in production.

#### Apex site plus app subdomain

A marketing site at `extensyv.com` and the demo at `app.extensyv.com` is the better split: the judges get a
clean URL, and the apex stays free for a landing page.

| Type | Name | Value | Proxy |
|---|---|---|---|
| A | `@` | whatever the marketing host gives you | per that host |
| A | `app` | the droplet's static IP | **DNS-only** (grey cloud) |

Do not point the apex at the droplet unless you serve a site there. And if the domain is on Cloudflare,
`app` must stay **DNS-only**: Caddy completes an ACME challenge on port 80 and a TLS handshake directly, and
the orange cloud terminates both before they arrive, so certificate issuance fails with a confusing timeout.

Then repoint the app — **with `sed`, never by re-running `deploy/setup-demo-env.sh`**:

```sh
sed -i 's|^PUBLIC_URL=.*|PUBLIC_URL=https://app.extensyv.com|' deploy/.env
sed -i 's|^AUTH_URL=.*|AUTH_URL=https://app.extensyv.com|'    deploy/.env
sed -i 's|^COOKIE_SECURE=.*|COOKIE_SECURE=true|'              deploy/.env
docker compose -f docker-compose.prod.yml --env-file deploy/.env up -d --force-recreate api worker web
```

The generator writes fresh random secrets every run, and `POSTGRES_PASSWORD` is already baked into the
initialised `postgres-data` volume. A second run leaves the API unable to authenticate to its own database.
`sed` only touches the URL.

Recreate `web` too, not just `api`: nginx resolves `api` at start-up and caches the address, so a new api
container behind an old nginx is a permanent 502.

Session cookies need no change for this layout. The name is `__Host-extensyv_session`, and the `__Host-`
prefix *requires* `Secure`, `Path=/` and **no `Domain` attribute** — so the cookie is host-only for
`app.extensyv.com` by construction. The app is single-origin (nginx proxies `/api`), so there is nothing to
share with the apex. The HSTS header the app sends carries `includeSubDomains`, which binds only
`*.app.extensyv.com` and cannot affect the marketing site.


### 7. Seed a demo account (10 min)

An empty product judges badly. Sign in via dev login as Alice, create one organization's worth of realistic
content: a mandate, one completed deliberation with a card and a ledger entry, one open poll. Then walk the
whole path in a private window.

### 8. Verify (10 min)

```sh
python deploy/smoke_test.py --app https://demo.yourdomain.com --email <alice> --deliberate
```

Then from a phone on cellular: log in, open the ledger, hit "verify chain", open one card. Check the browser
console for mixed-content and WebSocket errors.

## Traps

- **Never run a `python -m app.cli` command before `migrate` has finished on a fresh database.** Every CLI command
  calls `init_db()` first, and in development mode `init_db()` builds the schema with
  `SQLModel.metadata.create_all` instead of Alembic — so the tables exist but there is no `alembic_version` row.
  The next `alembic upgrade head` believes the database is empty, starts from `0001`, and dies with
  `relation "audit_events" already exists`. Order on an empty volume: `postgres redis` → `migrate` (confirm exit 0
  and that `select version_num from alembic_version` returns a revision) → everything else → then seed.
- **`docker compose down -v` may not wipe the volume.** Check `docker volume ls | grep extensyv` afterwards. A
  postgres container that reports `Healthy` in under a second was not reinitialised, so the old data is still there.
- **`swarmchat/` is a submodule** pointing at `github.com/Pranjal2041/swarmchat`, and it is not in
  `docker-compose.prod.yml`. `BUS=auto` uses SwarmChat when reachable and silently falls back to local
  otherwise, so the deployed app works but does not use it. Either add it as a compose service or set
  `BUS=local` and drop the SwarmChat claim from Built With. Do not claim it if it is not running.
- **The repo requirement**: "all necessary source code, assets, and instructions required for the project to
  be functional." A judge who runs `git clone` without `--recurse-submodules` gets an empty `swarmchat/`.
  Put the `--recurse-submodules` flag in the README install block, and disclose SwarmChat as pre-existing
  third-party code — the rules require disclosing pre-existing work.
- **Keep it running until 29 Jan 2027.** "The Entrant must make the Project available free of charge and
  without any restriction... until the Judging Period ends." Set `restart: unless-stopped` (already in the
  compose file) and do not tear the box down after submitting.
- **`deploy: replicas`** is respected by compose v2; `docker-compose` v1 ignores it and runs one copy. Either
  is fine for a demo.

## Alternative: Google Cloud on the $300 credit

Legitimate option — the credit covers the whole competition, so out-of-pocket is **$0**. Verified figures:

| | DigitalOcean Basic | GCP `e2-medium` |
|---|---|---|
| Compute | 2 vCPU shared / 4 GiB | 2 vCPU shared / 4 GiB |
| Disk | 80 GiB SSD included | 80 GiB standard PD ≈ $2.00 (first 30 GiB free) |
| Transfer | 4,000 GiB included | 200 GiB/month free, then ~$0.12/GiB |
| Per month | $24.00 | ≈ $26.50 |
| Two months | $48.00 | **$0.00** (credit) |

Machine type: **`e2-medium`**, `us-central1`, Ubuntu 24.04, 80 GiB **standard** PD (balanced is $0.10/GiB-mo,
5× the price for I/O you do not need). Do not use the Always Free `e2-micro` — it is 1 GiB and will OOM.

### The date check

The credit is valid **90 days from signup and cannot be paused or extended**. Signing up on 3 Dec 2026 puts
expiry around **3 Mar 2027**; judging ends 29 Jan 2027. That is 33 days of margin, so the trial never lapses
while judges are looking. The failure mode only appears if you are spending an *old* trial — check
Billing → Account management for the credit's remaining days before committing.

At trial expiry, if the account is not upgraded to paid billing: resources **stop**, then are deleted after a
30-day grace period. After 29 Jan that is harmless. Do not upgrade unless you want to keep the demo alive.

### Three steps that bite

1. **Reserve a static external IP** (VPC network → IP addresses → External → Static). An ephemeral IP changes
   on stop/start and silently breaks your DNS record.
2. **Firewall rules**: allow `tcp:80,443` from `0.0.0.0/0`, allow `tcp:22` from your IP only. The default
   VPC blocks 80/443, and Caddy's ACME challenge will fail with a misleading TLS error if you skip this.
3. **Enable the Compute Engine API** on the project before creating the instance, and pick a region that
   supports `e2-medium` (`us-central1`, `us-east1`, `us-west1`).

```sh
gcloud compute instances create extensyv-demo \
  --zone=us-central1-a --machine-type=e2-medium \
  --image-family=ubuntu-2404-lts-amd64 --image-project=ubuntu-os-cloud \
  --boot-disk-size=80GB --boot-disk-type=pd-standard \
  --tags=http-server,https-server
```

Then run steps 2–8 above unchanged.

**Pick GCP** if $48 matters or you already know the console. **Pick DigitalOcean** if you want the fewest
moving parts in the next eight hours: one price, no firewall rules, no API enablement, no trial clock.

## If you would rather do the full production path

Add `keycloak` to the service list, set `ENV=production`, fill `OIDC_ISSUER`, `OIDC_CLIENT_ID`,
`OIDC_CLIENT_SECRET` and `KEYCLOAK_*`, set `DEV_LOGIN_ENABLED=false`, run
`deploy/keycloak/bootstrap-org.sh` to create the realm and org, then hand judges a username and password in
the Devpost testing field. Budget 2–3 hours and expect the realm/org wiring to be where the time goes.
Worth it only if SSO is the story you are selling. For a hackathon demo it is not.
