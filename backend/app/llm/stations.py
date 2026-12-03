"""Every model call is made by a station. This is the list an administrator can give its own model to, grouped by what the
station does. A station with no model of its own uses the organization's (or the platform's) default model. A test fails
when code calls a station that is not listed here."""
from __future__ import annotations
from typing import NamedTuple
class Station(NamedTuple):
    name: str
    group: str  # agents | formats | assistants | judges
class Group(NamedTuple):
    id: str
    stations: tuple[str, ...]
GROUPS: tuple[Group, ...] = (
    # the advocates that argue for people, one call per step; "agent" is the full agent used when AGENT_ENGINE=harness
    Group("agents", ("proposal", "evidence", "objection", "card", "convergence", "agent")),
    # steps of the other meeting formats (brainstorm, status, prioritization, alignment, retro, conversation prep, learning)
    Group("formats", ("ideas", "critique", "cluster", "status", "digest", "scores", "briefing", "retro", "themes", "prep", "agenda", "study", "quiz", "grade")),
    # helpers that talk to a person: setup, prep, follow-through, suggestions
    Group("assistants", ("extensyv_setup", "prep_plan", "prep_chat", "prep_readback", "flow_proposer", "flow_draft", "trust")),
    # models that check something and say yes or no: owner rules in words, reserved actions
    Group("judges", ("judge", "reserved_judge")),
)
# the stations that speak for one person: each runs on the model that person chose for their agent
ADVOCATES: frozenset[str] = frozenset({"proposal", "evidence", "objection", "agent", "ideas", "critique", "status", "scores", "briefing", "retro", "prep", "study"})
STATIONS: tuple[Station, ...] = tuple(Station(n, g.id) for g in GROUPS for n in g.stations)
NAMES: frozenset[str] = frozenset(s.name for s in STATIONS)
def group_of(name: str) -> str | None:
    return next((s.group for s in STATIONS if s.name == name), None)
