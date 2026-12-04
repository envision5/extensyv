"""Runtime settings, read from environment variables, backend/.env, or secret files.

Secrets can be mounted as files (Docker/Kubernetes secrets): set EXTENSYV_SECRETS_DIR (default /run/secrets) and
name each file after the setting, e.g. /run/secrets/oidc_client_secret.
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

STATION_NAMES = ("proposal", "evidence", "objection", "card", "convergence")


def _secrets_dir() -> str | None:
    d = os.environ.get("EXTENSYV_SECRETS_DIR", "/run/secrets")
    return d if os.path.isdir(d) else None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", secrets_dir=_secrets_dir())

    # --- deployment
    env: Literal["development", "test", "production"] = "development"
    public_url: str = "http://localhost:5173"  # where browsers reach the app (SPA + /api + /auth behind one origin)
    version: str = "1.0.0"

    # --- storage
    db_url: str = "sqlite:///extensyv.db"
    db_pool_size: int = 10
    cors_origins: str = ""  # only needed if the SPA is served from another origin; same-origin needs none
    redis_url: str = ""  # required in production: WebSocket fan-out across replicas and shared rate limits

    # --- identity (OpenID Connect relying party; Keycloak, Entra ID, Okta, Auth0, WorkOS, ...)
    oidc_issuer: str = ""
    # Optional internal URL of the discovery document (e.g. http://keycloak:8080/realms/extensyv) when the backend
    # reaches the provider over a private network. The document must still name OIDC_ISSUER as its issuer.
    oidc_discovery_url: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_scopes: str = "openid email profile"
    oidc_org_claim: str = "organization"  # Keycloak Organizations claim; list, dict or string of org aliases
    oidc_extra_auth_params: str = ""  # e.g. "prompt=login" (querystring form)
    oidc_require_verified_email: bool = True
    oidc_timeout: float = 10.0
    dev_login_enabled: bool = False  # local development only; refused in production

    # --- sessions
    session_cookie_name: str = ""  # default: __Host-extensyv_session when secure, extensyv_session otherwise
    cookie_secure: bool | None = None  # default: True when public_url is https
    session_idle_minutes: int = 120
    session_absolute_hours: int = 12

    # --- encryption at rest (crypto.py). "kid:base64(32 bytes)" entries, comma separated; the first is active.
    data_encryption_keys: str = ""
    # Outbound URLs that organizations configure (LLM endpoints, webhooks): extra hosts allowed besides public ones
    outbound_allow_hosts: str = ""

    # --- integrations (app/integrations). Client secrets can be secret files, e.g. /run/secrets/jira_client_secret.
    # Redirect URI registered at every OAuth provider: {PUBLIC_URL}/integrations/callback/{provider}
    integrations_timeout: float = 20.0
    integrations_max_file_bytes: int = 20_000_000
    jira_client_id: str = ""
    jira_client_secret: str = ""
    jira_scopes: str = "read:jira-work write:jira-work read:jira-user offline_access"
    jira_auth_url: str = "https://auth.atlassian.com"
    jira_api_url: str = "https://api.atlassian.com"
    jira_webhook_secret: str = ""  # fallback when an organization has not set its own
    linear_client_id: str = ""
    linear_client_secret: str = ""
    linear_scopes: str = "read,write"
    linear_auth_url: str = "https://linear.app"
    linear_api_url: str = "https://api.linear.app"
    linear_webhook_secret: str = ""
    asana_client_id: str = ""
    asana_client_secret: str = ""
    asana_scopes: str = "default"
    asana_auth_url: str = "https://app.asana.com"
    asana_api_url: str = "https://app.asana.com/api/1.0"
    google_client_id: str = ""
    google_client_secret: str = ""
    google_scopes: str = ("openid email https://www.googleapis.com/auth/calendar.events "
                          "https://www.googleapis.com/auth/calendar.freebusy https://www.googleapis.com/auth/drive.readonly")
    google_auth_url: str = "https://accounts.google.com"
    google_token_url: str = "https://oauth2.googleapis.com"
    google_api_url: str = "https://www.googleapis.com"
    microsoft_client_id: str = ""
    microsoft_client_secret: str = ""
    microsoft_tenant: str = "organizations"
    microsoft_scopes: str = "offline_access openid email User.Read Calendars.ReadWrite Files.Read.All Sites.Read.All"
    microsoft_login_url: str = "https://login.microsoftonline.com"
    microsoft_graph_url: str = "https://graph.microsoft.com/v1.0"
    slack_client_id: str = ""
    slack_client_secret: str = ""
    slack_signing_secret: str = ""
    slack_scopes: str = "chat:write im:write users:read users:read.email"
    slack_auth_url: str = "https://slack.com"
    slack_api_url: str = "https://slack.com/api"
    teams_app_id: str = ""
    teams_app_password: str = ""
    teams_app_tenant: str = "botframework.com"  # home tenant of a single-tenant bot registration
    teams_openid_url: str = "https://login.botframework.com/v1/.well-known/openidconfiguration"
    teams_issuer: str = "https://api.botframework.com"
    teams_service_hosts: str = "smba.trafficmanager.net,.botframework.com,.teams.microsoft.com"

    # --- abuse protection
    vapid_private_key: str = ""  # web push: base64url P-256 private key (python -m app.cli vapid-keys)
    vapid_public_key: str = ""  # web push: base64url uncompressed public key, handed to browsers
    vapid_subject: str = "mailto:admin@extensyv.local"
    twilio_account_sid: str = ""  # WhatsApp, SMS and voice go through Twilio
    twilio_auth_token: str = ""
    twilio_from_sms: str = ""  # +15551234567
    twilio_from_whatsapp: str = ""  # +15551234567 (the number registered with WhatsApp)
    twilio_from_voice: str = ""  # +15551234567
    twilio_api_url: str = "https://api.twilio.com/2010-04-01"
    speech_provider: Literal["none", "mock", "openai"] = "none"  # turns spoken answers into text and questions into speech
    speech_base_url: str = "https://api.openai.com/v1"  # any OpenAI-compatible /audio endpoint
    speech_api_key: str = ""
    speech_stt_model: str = "whisper-1"
    speech_tts_model: str = "tts-1"
    speech_voice: str = "alloy"
    speech_timeout: float = 60.0
    google_mail_scopes: str = "https://www.googleapis.com/auth/gmail.readonly"  # asked for only when a person opts into mail
    microsoft_mail_scopes: str = "Mail.Read"
    ping_escalation_minutes_max: int = 240  # no single wait on a ladder is longer than this
    rate_limit_auth_per_minute: int = 30
    rate_limit_api_per_minute: int = 600
    rate_limit_scim_per_minute: int = 1200
    rate_limit_inquiry_per_minute: int = 20  # questions to the card clerk, per person per minute (it calls a model)
    max_body_bytes: int = 1_000_000
    metrics_token: str = ""  # bearer token for /metrics; empty = only reachable in development
    docs_enabled: bool | None = None  # OpenAPI UI; default off in production

    # --- e-mail
    email_backend: Literal["console", "smtp", "none"] = "console"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True
    email_from: str = "Extensyv <no-reply@extensyv.local>"

    # --- workers
    run_worker: bool = True  # this process also runs deliberations and the scheduler
    worker_poll_seconds: float = 0.25
    job_lease_seconds: float = 30.0
    scheduler_lease_seconds: float = 15.0

    # --- LLM layer. "mock" is a deterministic offline provider (no network, no key).
    llm_provider: Literal["mock", "openai", "ollama"] = "mock"
    llm_base_url: str = "https://api.openai.com/v1"  # any OpenAI-compatible endpoint
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_timeout: float = 90.0
    llm_temperature: float = 0.3
    llm_max_attempts: int = 3  # tries for a valid structured answer (invalid JSON / schema mismatch)
    # Completion budget. The advocate prompts ask for a real argument, so replies are long; a provider
    # default that is too low truncates the JSON mid-object and the agent silently abstains.
    llm_max_tokens: int = 4096
    llm_http_retries: int = 6  # extra tries for 429 / 5xx / network errors, with backoff
    llm_retry_base_seconds: float = 1.5
    llm_max_concurrency: int = 2  # simultaneous requests to the provider (agents in a round call in parallel)
    # optional per-station model overrides, e.g. LLM_MODEL_CARD=gpt-4o
    llm_model_proposal: str = ""
    llm_model_evidence: str = ""
    llm_model_objection: str = ""
    llm_model_card: str = ""
    llm_model_convergence: str = ""
    station_models: dict[str, str] = Field(default_factory=dict)  # any station by name, e.g. STATION_MODELS={"prep_chat": "gpt-4o"}
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"

    # --- agent engine. "stations": one structured LLM call per step. "harness": every advocate is a full agent
    # (forked DeepSeek Harness, profile extensyv) with tools, web search, subagents and memory across rounds.
    agent_engine: Literal["stations", "harness"] = "stations"
    harness_entry: str = ""  # path to deepseek-harness/apps/cli/lib/bin.js (default: the sibling fork checkout)
    harness_node: str = "node"
    harness_home: str = ""  # where agent homes live (default ../.data/agents)
    harness_timeout_seconds: float = 240.0  # per agent turn; the process is killed when it is exceeded
    harness_max_tokens: int = 8192
    harness_max_parallel: int = 2  # agents working at the same time (protects the provider's rate limit)
    harness_llm_retries: int = 10  # model-request retries inside an agent turn (rate limits, 5xx), with backoff
    harness_fallback: bool = True  # on a harness failure, the classic single-call station answers (and says so)
    # effort modes (Extensyv.effort): per-turn harness time limits; "standard" uses harness_timeout_seconds
    harness_timeout_fast_seconds: float = 90.0
    harness_timeout_thorough_seconds: float = 360.0
    # --- the clerk: the agent a person asks about a card before they answer it (app/inquiry)
    inquiry_max_steps: int = 5  # record reads per question in the in-process loop (harness agents decide for themselves)
    inquiry_harness_timeout_seconds: float = 120.0  # one clerk turn on the harness
    # --- meeting formats (services/formats)
    format_decider_weight: float = 2.0  # prioritization: weight of the decider's ranking in the weighted Borda count
    action_reminder_interval_seconds: float = 300.0  # how often the scheduler looks for due / overdue action items
    mcp_internal_url: str = "http://127.0.0.1:8000/mcp/"  # how agent runtimes reach Extensyv's tool server
    searxng_url: str = "http://127.0.0.1:8888"

    # --- message bus. "auto" uses SwarmChat when reachable and falls back to local.
    bus: Literal["auto", "swarmchat", "local"] = "auto"
    swarmchat_url: str = "http://127.0.0.1:8484"
    swarmchat_admin_token: str = ""
    swarmchat_data_dir: str = ""  # used to find admin.token when the token is not set

    # --- orchestrator
    step_delay_seconds: float = 0.8  # pause between agent posts so humans can follow (tests use 0)
    scheduler_interval_seconds: float = 1.0
    objection_threshold: float = 0.3  # objections below this severity are not posted
    convergence_threshold: float = 0.85
    max_iterations: int = 6  # ceiling on deliberation passes before the room is asked to decide as it stands
    auto_redeliberate: bool = True  # run another pass while the room is split and still moving (see runner)
    # --- knowledge: company documents and agent check-ins
    knowledge_storage_dir: str = ""  # encrypted originals (default ../.data/documents/<org>/<id>)
    knowledge_max_bytes: int = 15_000_000
    checkin_wait_seconds: float = 90.0  # how long ask_my_person waits for an answer before the default applies
    checkin_ttl_hours: float = 24.0  # pending check-ins older than this expire

    # --- people: external guests and trust measurement (services/guests.py, services/trust.py)
    guest_magic_link_minutes: int = 15  # single-use sign-in links e-mailed to guests
    guest_session_hours: int = 8  # absolute lifetime of a guest's session
    guest_default_days: int = 14  # grant lifetime when the inviter does not say
    guest_max_days: int = 90
    trust_minutes_per_action: float = 3.0  # human time per card view, check-in answer, post or vote
    insights_min_evidence: int = 5  # closed decisions (or shadow comparisons) a meeting type needs before Insights reports rates for it
    insights_min_pings: int = 3  # answered pings a channel needs before its response time is shown
    trust_follow_up_days: int = 30  # "was it the right call?" becomes available this long after the rating

    @model_validator(mode="after")
    def _production_guard(self) -> "Settings":
        """Refuse configurations that are unsafe outside a developer laptop."""
        if self.env != "production":
            return self
        problems = []
        if self.dev_login_enabled:
            problems.append("DEV_LOGIN_ENABLED must be false")
        if not (self.oidc_issuer and self.oidc_client_id):
            problems.append("OIDC_ISSUER and OIDC_CLIENT_ID are required")
        if self.db_url.startswith("sqlite"):
            problems.append("DB_URL must point at PostgreSQL")
        if urlparse(self.public_url).scheme != "https":
            problems.append("PUBLIC_URL must be https")
        if self.cookie_secure is False:
            problems.append("COOKIE_SECURE cannot be false")
        if not self.redis_url:
            problems.append("REDIS_URL is required")
        if not self.data_encryption_keys:
            problems.append("DATA_ENCRYPTION_KEYS is required")
        if problems:
            raise ValueError("Unsafe production configuration: " + "; ".join(problems))
        return self

    # ---- derived values
    def model_for(self, station: str) -> str:
        own = self.station_models.get(station) or getattr(self, f"llm_model_{station}", "")
        if self.llm_provider == "ollama":
            return own or self.ollama_model
        return own or self.llm_model

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def public_origin(self) -> str:
        u = urlparse(self.public_url)
        return f"{u.scheme}://{u.netloc}"

    @property
    def allowed_origins(self) -> set[str]:
        """Origins allowed to make state-changing requests and open WebSockets."""
        return {self.public_origin, *self.cors_list}

    @property
    def secure_cookies(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return urlparse(self.public_url).scheme == "https"

    @property
    def cookie_name(self) -> str:
        if self.session_cookie_name:
            return self.session_cookie_name
        return "__Host-extensyv_session" if self.secure_cookies else "extensyv_session"

    @property
    def show_docs(self) -> bool:
        return self.docs_enabled if self.docs_enabled is not None else self.env != "production"

    @property
    def is_postgres(self) -> bool:
        return self.db_url.startswith("postgresql")


@lru_cache
def get_settings() -> Settings:
    return Settings()
