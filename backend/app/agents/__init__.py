"""Station registry. Swap a station (e.g. ConvergenceStation -> a micro-model) by replacing it here."""
from __future__ import annotations

from dataclasses import dataclass, field

from .card import CardStation
from .convergence import ConvergenceStation
from .evidence import EvidenceStation
from .format_stations import FormatStation
from .format_stations import build as build_format_stations
from .objection import ObjectionStation
from .proposal import ProposalStation


@dataclass
class Stations:
    proposal: ProposalStation = field(default_factory=ProposalStation)
    evidence: EvidenceStation = field(default_factory=EvidenceStation)
    objection: ObjectionStation = field(default_factory=ObjectionStation)
    card: CardStation = field(default_factory=CardStation)
    convergence: ConvergenceStation = field(default_factory=ConvergenceStation)
    # meeting-format stations by name (ideas, critique, cluster, status, digest, scores, briefing, retro, themes,
    # prep, agenda); see agents/format_stations.py and services/formats
    formats: dict[str, FormatStation] = field(default_factory=build_format_stations)


def default_stations() -> Stations:
    return Stations()
