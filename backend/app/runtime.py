"""The wiring: one Runtime holds the LLM client, bus, identity provider, stations and orchestrator."""
from __future__ import annotations

from dataclasses import dataclass

import httpx

from .agents import Stations, default_stations
from .auth.oidc import OIDCProvider
from .bus.swarmchat_adapter import Bus, build_bus
from .config import Settings, get_settings
from .llm.client import LLMClient, build_client


@dataclass
class Runtime:
    settings: Settings
    llm: LLMClient
    bus: Bus
    stations: Stations
    oidc: OIDCProvider
    orchestrator: "object"  # orchestrator.runner.Orchestrator (set after construction)


_rt: Runtime | None = None


def build_runtime(settings: Settings | None = None, llm: LLMClient | None = None, bus: Bus | None = None,
                  stations: Stations | None = None, oidc_http: httpx.AsyncClient | None = None) -> Runtime:
    from .llm.metering import MeteredClient
    from .orchestrator.runner import Orchestrator

    settings = settings or get_settings()
    inner = llm or build_client(settings)
    metered = inner if isinstance(inner, MeteredClient) else MeteredClient(inner)
    rt = Runtime(settings=settings, llm=metered, bus=bus or build_bus(settings),
                 stations=stations or _stations(settings), oidc=OIDCProvider(settings, oidc_http), orchestrator=None)
    rt.orchestrator = Orchestrator(rt)
    return rt


def _stations(settings: Settings) -> Stations:
    if settings.agent_engine == "harness":
        from .agents.agentic import harness_stations
        return harness_stations(default_stations(), settings)
    return default_stations()


def set_runtime(rt: Runtime | None) -> None:
    global _rt
    _rt = rt


def get_runtime() -> Runtime:
    if _rt is None:
        raise RuntimeError("Runtime not initialised")
    return _rt
