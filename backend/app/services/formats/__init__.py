"""Meeting formats: the registry. Each format declares its rounds, the stations its agents run, the neutral
synthesis step and the artifact it produces. "decision", "governance" and "incident" run the decision protocol
(orchestrator/runner.py); the others run their own rounds through `engine.run` and end with a FormatOutcome.
"""
from __future__ import annotations

import importlib
import json
from dataclasses import dataclass, field
from typing import Any

from ..errors import Invalid

EFFORTS = ("fast", "standard", "thorough")
THOROUGH_FROM, FAST_BELOW = 250_000, 25_000  # stakes (largest option amount or item cost) that set the effort


@dataclass(frozen=True)
class FormatSpec:
    name: str
    label: str
    protocol: str  # "decision" (decision protocol R0..R4 + card) or "format" (engine.run)
    rounds: tuple[str, ...]
    stations: tuple[str, ...]  # advocate stations each agent runs, in order
    synthesis: str | None  # the neutral step (station name or "code: ...")
    artifact: str | None  # FormatOutcome.kind
    module: str | None = None  # services/formats/<module>.py with `async def run(engine)`
    config_keys: tuple[str, ...] = ()
    human_inputs: tuple[str, ...] = ()  # endpoints people use in this format
    notes: str = ""
    extra: dict = field(default_factory=dict)


FORMATS: dict[str, FormatSpec] = {s.name: s for s in [
    FormatSpec("decision", "Decision", "decision",
               ("R0 sealed positions", "R1 reveal", "R2 evidence + convergence", "R3 objections", "R4 revision"),
               ("proposal", "evidence", "objection"), "card", None,
               notes="Choose among owner-supplied options; the decider answers a card."),
    FormatSpec("governance", "Governance", "decision",
               ("R0 sealed positions", "R1 reveal", "R2 evidence + convergence", "R3 objections", "R4 revision"),
               ("proposal", "evidence", "objection"), "card", None,
               notes="A decision whose decisions use voting rules (rule, quorum, approvers, veto)."),
    FormatSpec("incident", "Incident", "decision", ("R0 sealed positions", "R1 reveal"), ("proposal",), "card", None,
               notes="Fast decision protocol: R0 + R1 then straight to the card; short deadline."),
    FormatSpec("brainstorm", "Brainstorm / problem solving", "format",
               ("R0 sealed ideas", "R1 reveal", "R2 build-on / critique", "R3 clustering + shortlist"),
               ("ideas", "critique"), "cluster", "shortlist", "brainstorm", ("problem",),
               ("POST /outcome/promote",), "Shortlist of 3-6 options; the owner can promote it to a decision."),
    FormatSpec("status", "Status / standup", "format", ("R0 compile updates", "R1 digest"), ("status",), "digest",
               "digest", "status", ("period",), ("POST /updates", "POST /outcome/promote"),
               "Highlights, blockers, decisions needed (promotable) and proposed action items."),
    FormatSpec("prioritization", "Prioritization", "format", ("R0 scores", "R1 weighted Borda + budget"),
               ("scores",), "code: weighted Borda count, then greedy budget allocation by score/cost", "ranking",
               "prioritization", ("items", "budget", "decider_id", "decider_weight"), ("POST /outcome/approve",),
               "Ranked list and funded set; the decider approves."),
    FormatSpec("alignment", "Alignment / kickoff", "format", ("R0 briefing review", "R1 answers + acknowledgments"),
               ("briefing",), "code: Q&A, acknowledgments and open concerns", "alignment", "alignment",
               ("briefing",), ("POST /answers", "POST /acknowledge"), "Owner answers questions; everyone acknowledges."),
    FormatSpec("retro", "Retrospective", "format", ("R0 went well / badly / change", "R1 clustering"),
               ("retro",), "themes", "retro", "retro", ("period",), ("POST /updates",),
               "Themes per column and proposed action items."),
    FormatSpec("learning", "Learning / training", "format",
               ("R0 agents study the lessons", "R1 draft course and quiz suggestions"), ("study",),
               "code: course, grading by people, completion records", "learning", "learning",
               ("modules", "material", "pass_percent", "max_attempts", "require_modules", "reveal", "due_days",
                "draft_quiz", "graders", "learners"),
               ("POST /courses", "POST /answers", "POST /outcome/approve"),
               "Lessons and an optional quiz. People learn and are graded by people; the owner approves the results."),
    FormatSpec("conversation_prep", "Conversation prep (1:1, feedback, conflict)", "format",
               ("R0 private talking points", "R1 shared agenda"), ("prep",), "agenda", "agenda", "prep",
               ("kind", "topic"), ("POST /notes",),
               "Extensyv prepares, people talk: private talking points, a neutral agenda, a 15-30 minute conversation."),
]}
DECISION_FORMATS = {n for n, s in FORMATS.items() if s.protocol == "decision"}


def get(name: str) -> FormatSpec:
    spec = FORMATS.get(name)
    if spec is None:
        raise Invalid(f"format must be one of {sorted(FORMATS)}")
    return spec


def uses_protocol(name: str) -> bool:
    return get(name).protocol == "decision"


def runner(name: str):  # noqa: ANN201
    spec = get(name)
    return importlib.import_module(f"{__name__}.{spec.module}").run


def spec_out(spec: FormatSpec) -> dict[str, Any]:
    return {"name": spec.name, "label": spec.label, "protocol": spec.protocol, "rounds": list(spec.rounds),
            "stations": list(spec.stations), "synthesis": spec.synthesis, "artifact": spec.artifact,
            "config_keys": list(spec.config_keys), "human_inputs": list(spec.human_inputs), "notes": spec.notes}


# ----------------------------------------------------------------------------------------------- effort
def _num(v: Any) -> float | None:  # noqa: ANN401
    try:
        return float(v) if v is not None and not isinstance(v, bool) else None
    except (TypeError, ValueError):
        return None


def stakes(decision_specs: list[dict] | None, config: dict | None) -> float | None:
    amounts = [a for spec in decision_specs or [] for o in spec.get("options", []) if (a := _num(o.get("amount")))
               is not None]
    amounts += [a for i in (config or {}).get("items", []) or [] if isinstance(i, dict)
                and (a := _num(i.get("cost"))) is not None]
    return max(amounts) if amounts else None


def derive_effort(fmt: str, decision_specs: list[dict] | None = None, config: dict | None = None) -> str:
    """incident -> fast; else largest amount >= 250k -> thorough, < 25k -> fast, otherwise (or unknown) standard."""
    if fmt == "incident":
        return "fast"
    top = stakes(decision_specs, config)
    if top is None:
        return "standard"
    return "thorough" if top >= THOROUGH_FROM else "fast" if top < FAST_BELOW else "standard"


# ----------------------------------------------------------------------------------------------- config
def _text(config: dict, key: str, limit: int, required: bool = False, default: str = "") -> str:
    v = config.get(key, default)
    if v is None:
        v = default
    if not isinstance(v, str):
        raise Invalid(f"format_config.{key} must be text")
    v = v.strip()
    if required and not v:
        raise Invalid(f"format_config.{key} is required for this format")
    if len(v) > limit:
        raise Invalid(f"format_config.{key} is longer than {limit} characters")
    return v


def _int(config: dict, key: str, low: int, high: int, default: int) -> int:
    v = config.get(key, default)
    if v is None:
        v = default
    if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
        raise Invalid(f"format_config.{key} must be a whole number from {low} to {high}")
    return v
def _learning_config(config: dict, objective: str) -> None:
    """Lessons and course settings. Quiz questions are not accepted here: this config is read by every participant's agent,
    and the answer key must not be. Questions are added to the course once the Extensyv has started."""
    from ..courses import norm_modules
    from ...models import REVEAL_MODES
    if "questions" in config:
        raise Invalid("format_config.questions is not accepted: add quiz questions to the course after the Extensyv starts, "
                      "so they stay out of the agents' view")
    material = _text(config, "material", 40_000)
    modules = config.get("modules")
    if not modules and material:
        modules = [{"id": "m1", "title": "Material", "body": material}]
    config.pop("material", None)
    config["modules"] = norm_modules(modules or [])
    if not config["modules"]:
        raise Invalid("format_config.modules (or material) is required for a learning Extensyv")
    config["pass_percent"] = _int(config, "pass_percent", 1, 100, 70)
    config["max_attempts"] = _int(config, "max_attempts", 0, 20, 3)
    config["quiz_size"] = _int(config, "quiz_size", 1, 10, 5)
    config["require_modules"] = bool(config.get("require_modules", True))
    config["draft_quiz"] = bool(config.get("draft_quiz", True))
    reveal = config.get("reveal") or "after_pass"
    if reveal not in REVEAL_MODES:
        raise Invalid(f"format_config.reveal must be one of {list(REVEAL_MODES)}")
    config["reveal"] = reveal
    if config.get("due_days") is not None:
        days = _num(config.get("due_days"))
        if days is None or not 1 <= days <= 365:
            raise Invalid("format_config.due_days must be between 1 and 365")
        config["due_days"] = days
    for key in ("graders", "learners"):
        v = config.get(key)
        if v is not None and (not isinstance(v, list) or any(not isinstance(x, str) for x in v) or len(v) > 200):
            raise Invalid(f"format_config.{key} must be a list of user ids")
def validate_config(fmt: str, config: dict | None, *, objective: str = "", has_decisions: bool = False) -> dict:
    """Check and normalise the format inputs. Raises Invalid with a message naming the bad field."""
    spec = get(fmt)
    config = dict(config or {})
    if len(json.dumps(config, default=str)) > 60_000:
        raise Invalid("format_config is too large")
    if spec.protocol == "format" and has_decisions:
        raise Invalid(f"The {fmt} format does not take decisions up front (promote its outcome instead)")
    if fmt == "brainstorm":
        config["problem"] = _text(config, "problem", 2000) or objective.strip()[:2000]
        if not config["problem"]:
            raise Invalid("format_config.problem (or an objective) is required for a brainstorm")
    elif fmt in ("status", "retro"):
        config["period"] = _text(config, "period", 200)
    elif fmt == "alignment":
        config["briefing"] = _text(config, "briefing", 20_000, required=True)
    elif fmt == "learning":
        _learning_config(config, objective)
    elif fmt == "conversation_prep":
        kind = config.get("kind", "1:1")
        if kind not in ("1:1", "feedback", "conflict", "other"):
            raise Invalid("format_config.kind must be one of 1:1, feedback, conflict, other")
        config["kind"] = kind
        config["topic"] = _text(config, "topic", 500, default=objective)
    elif fmt == "prioritization":
        items = config.get("items")
        if not isinstance(items, list) or not 2 <= len(items) <= 50:
            raise Invalid("format_config.items must list 2 to 50 items")
        out, seen = [], set()
        for n, raw in enumerate(items, 1):
            if not isinstance(raw, dict):
                raise Invalid("every item must be an object with a label")
            label = str(raw.get("label") or "").strip()
            if not label or len(label) > 200:
                raise Invalid(f"item {n} needs a label (at most 200 characters)")
            iid = str(raw.get("id") or f"item-{n}").strip()[:64]
            if iid in seen:
                raise Invalid(f"Duplicate item id {iid}")
            seen.add(iid)
            item = {"id": iid, "label": label, "detail": str(raw.get("detail") or "")[:2000]}
            if raw.get("cost") is not None:
                cost = _num(raw.get("cost"))
                if cost is None or cost < 0:
                    raise Invalid(f"item {iid}: cost must be a number >= 0")
                item["cost"] = cost
            out.append(item)
        config["items"] = out
        if config.get("budget") is not None:
            budget = _num(config.get("budget"))
            if budget is None or budget < 0:
                raise Invalid("format_config.budget must be a number >= 0")
            config["budget"] = budget
        if config.get("decider_weight") is not None:
            w = _num(config.get("decider_weight"))
            if w is None or not 1 <= w <= 10:
                raise Invalid("format_config.decider_weight must be between 1 and 10")
            config["decider_weight"] = w
        if config.get("decider_id") is not None and not isinstance(config["decider_id"], str):
            raise Invalid("format_config.decider_id must be a user id")
    return config


__all__ = ["DECISION_FORMATS", "EFFORTS", "FORMATS", "FormatSpec", "derive_effort", "get", "runner", "spec_out",
           "stakes", "uses_protocol", "validate_config"]
