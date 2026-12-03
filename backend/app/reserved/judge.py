"""Judging reserved rules written in words. A class is matched by code; a rule in words needs a reader.
The question is the reverse of an owner constraint: "does this step fall inside what the person keeps for themselves?"
A wrong "no" lets software act, a wrong "yes" only asks a person, so every doubt resolves to "yes":
- the judge's answer is missing, malformed or late: the rule applies,
- a rule the judge does not mention: it applies,
- the offline judge (mock provider, tests) applies a rule when the step's text shares any meaningful word with it.
Rules are labeled "judged" in the UI. Classes are labeled "enforced".
"""
from __future__ import annotations
import json
import logging
from typing import Any
from pydantic import BaseModel, Field
from ..orchestrator.constraints import _NEGATIONS, _STOP, _words
from .service import Rule
log = logging.getLogger("extensyv.reserved")
class RuleVerdict(BaseModel):
    rule_id: str
    applies: bool
    reason: str = ""
class RuleVerdicts(BaseModel):
    verdicts: list[RuleVerdict] = Field(default_factory=list)
JUDGE_SYSTEM = (
    "You are a neutral judge. You represent no one. A person keeps some things for themselves and does not let "
    "software do them without asking. For each rule, decide whether the described step falls inside that rule. "
    "Say applies=true whenever the step could reasonably be covered, or when the description is too thin to tell. "
    "Say applies=false only when the step clearly has nothing to do with the rule. "
    "Answer with JSON only: {\"verdicts\": [{\"rule_id\": ..., \"applies\": true|false, \"reason\": one sentence}]}."
)
def _content_words(text: str) -> set[str]:
    return {w for w in _words(_NEGATIONS.sub(" ", text)) if w not in _STOP and len(w) > 2}
def offline(rules: list[Rule], subject: str) -> RuleVerdicts:
    words = _content_words(subject)
    out = []
    for r in rules:
        hits = sorted(_content_words(r.text) & words)
        out.append(RuleVerdict(rule_id=r.entry_id, applies=bool(hits),
                               reason=(f"The step mentions {', '.join(hits)} (offline judge)." if hits
                                       else "Nothing in the step matches this rule (offline judge).")))
    return RuleVerdicts(verdicts=out)
async def judge(rules: list[Rule], subject: dict[str, Any], llm: Any = None) -> dict[str, RuleVerdict]:
    """A verdict for every rule, keyed by entry id. Never raises."""
    if not rules:
        return {}
    text = " ".join(str(v) for v in subject.values() if v)
    fallback = {r.entry_id: RuleVerdict(rule_id=r.entry_id, applies=True,
                                        reason="The judge did not answer, so the rule is treated as applying.")
                for r in rules}
    if llm is None:
        result = offline(rules, text)
    else:
        user = json.dumps({"rules": [{"rule_id": r.entry_id, "rule": r.text} for r in rules], "step": subject},
                          default=str)
        try:
            result = await llm.structured(station="reserved_judge", system=JUDGE_SYSTEM, user=user,
                                          schema=RuleVerdicts, offline=lambda: offline(rules, text))
        except Exception:  # noqa: BLE001 - an outage must hold the step, not wave it through
            log.warning("reserved rule judge failed; every rule is treated as applying", exc_info=True)
            return fallback
    answered = {v.rule_id: v for v in result.verdicts if v.rule_id in fallback}
    return {rid: answered.get(rid, fallback[rid]) for rid in fallback}
