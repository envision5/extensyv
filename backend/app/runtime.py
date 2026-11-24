"""The wiring: one Runtime holds the LLM client, bus, stations and orchestrator."""
from __future__ import annotations

from dataclasses import dataclass

from .agents import Stations, default_stations
from .bus.swarmchat_adapter import Bus, build_bus
from .config import Settings, get_settings
from .llm.client import LLMClient, build_client


@dataclass
class Runtime:
    settings: Settings
    llm: LLMClient
    bus: Bus
    stations: Stations
    orchestrator: "object"  # orchestrator.runner.Orchestrator (set after construction)


_rt: Runtime | None = None


def build_runtime(settings: Settings | None = None, llm: LLMClient | None = None, bus: Bus | None = None,
                  stations: Stations | None = None) -> Runtime:
    from .orchestrator.runner import Orchestrator

    settings = settings or get_settings()
    rt = Runtime(settings=settings, llm=llm or build_client(settings), bus=bus or build_bus(settings),
                 stations=stations or default_stations(), orchestrator=None)
    rt.orchestrator = Orchestrator(rt)
    return rt


def set_runtime(rt: Runtime | None) -> None:
    global _rt
    _rt = rt


def get_runtime() -> Runtime:
    if _rt is None:
        raise RuntimeError("Runtime not initialised")
    return _rt
