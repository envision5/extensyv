"""Runtime settings, read from environment variables or backend/.env."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

STATION_NAMES = ("proposal", "evidence", "objection", "card", "convergence")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- storage
    db_url: str = "sqlite:///meenoe.db"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # --- LLM layer. "mock" is a deterministic offline provider (no network, no key).
    llm_provider: Literal["mock", "openai", "ollama"] = "mock"
    llm_base_url: str = "https://api.openai.com/v1"  # any OpenAI-compatible endpoint
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_timeout: float = 90.0
    llm_temperature: float = 0.3
    llm_max_attempts: int = 2  # tries for a valid structured answer (invalid JSON / schema mismatch)
    llm_http_retries: int = 6  # extra tries for 429 / 5xx / network errors, with backoff
    llm_retry_base_seconds: float = 1.5
    llm_max_concurrency: int = 2  # simultaneous requests to the provider (agents in a round call in parallel)
    # optional per-station model overrides, e.g. LLM_MODEL_CARD=gpt-4o
    llm_model_proposal: str = ""
    llm_model_evidence: str = ""
    llm_model_objection: str = ""
    llm_model_card: str = ""
    llm_model_convergence: str = ""
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"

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
    max_iterations: int = 4  # object -> re-deliberate loops before a decision is marked failed

    def model_for(self, station: str) -> str:
        if self.llm_provider == "ollama":
            return getattr(self, f"llm_model_{station}", "") or self.ollama_model
        return getattr(self, f"llm_model_{station}", "") or self.llm_model

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
