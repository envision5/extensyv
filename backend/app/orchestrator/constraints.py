"""Owner-set constraints, checked by the runtime. A rule that only lives in a prompt is not a rule.

Kinds:
  max_amount        {max}                       no option / proposal / amendment may exceed this amount
  max_term_months   {max}                       no option / proposal / amendment may exceed this term
  field_max         {field, max}                numeric option key `field` may not exceed `max`
  field_min         {field, min}                numeric option key `field` may not be below `min`
  field_required    {field, value?}             option key `field` must be present and truthy (or equal `value`)
  approval_above    {amount, approver_id?}      options above `amount` may only be decided by the approver
                                                (default: the Extensyv owner)
  required_signoff  {role, applies_to?}         the decision cannot be committed until a human holding `role`
                                                has signed off (`applies_to` limits it to decision types)
  rule              {text}                      a qualitative owner rule ("must not delay the Q1 launch"), checked
                                                by a neutral judge (`judge_rules`) at commit time

Options carry `amount` (per year) and `term_months` as plain numeric keys; any other numeric key can be capped with
field_max / field_min. Hard constraints (everything except `rule`, `approval_above` and `required_signoff`) are
checked in code at creation, amendment and commit.
"""
from __future__ import annotations

import re
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

ConstraintKind = Literal["max_amount", "max_term_months", "approval_above", "required_signoff",
                         "field_max", "field_min", "field_required", "rule"]
_FIELD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_RESERVED_FIELDS = {"id", "label", "detail"}


def _short_id() -> str:
    return uuid.uuid4().hex[:8]


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


class Constraint(BaseModel):
    id: str = Field(default_factory=_short_id)
    kind: ConstraintKind
    label: str = ""
    params: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_params(self) -> "Constraint":
        p = self.params
        if self.kind in ("max_amount", "max_term_months"):
            if not _is_num(p.get("max")) or p["max"] < 0:
                raise ValueError(f"{self.kind} needs params.max (a non-negative number)")
        elif self.kind == "approval_above":
            if not _is_num(p.get("amount")) or p["amount"] < 0:
                raise ValueError("approval_above needs params.amount (a non-negative number)")
        elif self.kind == "required_signoff":
            if not isinstance(p.get("role"), str) or not p["role"].strip():
                raise ValueError("required_signoff needs params.role")
        elif self.kind in ("field_max", "field_min", "field_required"):
            f = p.get("field")
            if not isinstance(f, str) or not _FIELD_RE.match(f) or f in _RESERVED_FIELDS:
                raise ValueError(f"{self.kind} needs params.field (an option key such as exit_clause)")
            bound = {"field_max": "max", "field_min": "min"}.get(self.kind)
            if bound and not _is_num(p.get(bound)):
                raise ValueError(f"{self.kind} needs params.{bound} (a number)")
        elif self.kind == "rule":
            if not isinstance(p.get("text"), str) or not p["text"].strip() or len(p["text"]) > 500:
                raise ValueError("rule needs params.text (1-500 characters)")
            p["text"] = p["text"].strip()
        if not self.label:
            self.label = default_label(self)
        return self


def default_label(c: Constraint) -> str:
    p = c.params
    if c.kind == "max_amount":
        return f"No amount above ${p['max']:,.0f}"
    if c.kind == "max_term_months":
        return f"No term longer than {p['max']:g} months"
    if c.kind == "approval_above":
        return f"No commitment above ${p['amount']:,.0f} without {p.get('approver_id') or 'the owner'}"
    if c.kind == "field_max":
        return f"{p['field']} at most {p['max']:g}"
    if c.kind == "field_min":
        return f"{p['field']} at least {p['min']:g}"
    if c.kind == "field_required":
        return f"Requires {p['field']}" + (f" = {p['value']}" if "value" in p else "")
    if c.kind == "rule":
        return p["text"]
    return f"Requires {p['role']} sign-off"


class Violation(BaseModel):
    constraint_id: str
    kind: str
    label: str
    reason: str


def parse(raw: list[dict]) -> list[Constraint]:
    return [Constraint.model_validate(c) for c in raw or []]


def _num(option: dict, key: str) -> float | None:
    v = option.get(key)
    return float(v) if _is_num(v) else None


def _name(option: dict) -> str:
    return str(option.get("label", option.get("id")))


def check_option(constraints: list[Constraint], option: dict) -> list[Violation]:
    """Hard caps. Used for decision setup, agent proposals and amendments (pre-admission)."""
    out: list[Violation] = []
    amount, term = _num(option, "amount"), _num(option, "term_months")
    for c in constraints:
        p = c.params
        if c.kind == "max_amount" and amount is not None and amount > p["max"]:
            out.append(Violation(constraint_id=c.id, kind=c.kind, label=c.label,
                                 reason=f"{_name(option)}: ${amount:,.0f} exceeds the ${p['max']:,.0f} cap"))
        if c.kind == "max_term_months" and term is not None and term > p["max"]:
            out.append(Violation(constraint_id=c.id, kind=c.kind, label=c.label,
                                 reason=f"{_name(option)}: {term:g}-month term exceeds the {p['max']:g}-month cap"))
        if c.kind == "field_max":
            v = _num(option, p["field"])
            if v is not None and v > p["max"]:
                out.append(Violation(constraint_id=c.id, kind=c.kind, label=c.label,
                                     reason=f"{_name(option)}: {p['field']} {v:g} exceeds the maximum {p['max']:g}"))
        if c.kind == "field_min":
            v = _num(option, p["field"])
            if v is not None and v < p["min"]:
                out.append(Violation(constraint_id=c.id, kind=c.kind, label=c.label,
                                     reason=f"{_name(option)}: {p['field']} {v:g} is below the minimum {p['min']:g}"))
        if c.kind == "field_required":
            v = option.get(p["field"])
            ok = (v == p["value"]) if "value" in p else bool(v)
            if not ok:
                out.append(Violation(constraint_id=c.id, kind=c.kind, label=c.label,
                                     reason=f"{_name(option)}: {p['field']} is required"
                                            + (f" to be {p['value']}" if "value" in p else "")))
    return out


def approver_for(c: Constraint, owner_id: str) -> str:
    return c.params.get("approver_id") or owner_id


def check_authority(constraints: list[Constraint], options: list[dict], decider_id: str, owner_id: str) -> list[Violation]:
    """Decision setup: the decider must hold the approval right for every option above an approval threshold."""
    out: list[Violation] = []
    for c in constraints:
        if c.kind != "approval_above":
            continue
        approver = approver_for(c, owner_id)
        for o in options:
            amount = _num(o, "amount")
            if amount is not None and amount > c.params["amount"] and decider_id != approver:
                out.append(Violation(constraint_id=c.id, kind=c.kind, label=c.label,
                                     reason=f"{o.get('label', o.get('id'))} (${amount:,.0f}) needs {approver} as "
                                            f"decider, not {decider_id}"))
    return out


def check_commit(
    constraints: list[Constraint],
    *,
    decision_type: str,
    option: dict,
    actor_id: str,
    owner_id: str,
    signoff_roles: set[str],
    endorsed_by: set[str] | None = None,
    role_holders: dict[str, list[str]] | None = None,
) -> list[Violation]:
    """Commit time: caps, approval rights and required sign-offs. Empty list means the commit may proceed.
    `endorsed_by`: for decisions closed by a vote, the people who voted for `option`; an approver among them
    satisfies `approval_above`. `role_holders` maps a functional role to the people who hold it, so a sign-off
    blocker can name who has to act instead of only the role. Qualitative `rule` constraints are judged
    separately (`judge_rules`)."""
    out = check_option(constraints, option)
    amount = _num(option, "amount")
    for c in constraints:
        if c.kind == "approval_above" and amount is not None and amount > c.params["amount"]:
            approver = approver_for(c, owner_id)
            if actor_id != approver and approver not in (endorsed_by or set()):
                out.append(Violation(constraint_id=c.id, kind=c.kind, label=c.label,
                                     reason=f"Only {approver} may commit more than ${c.params['amount']:,.0f}"))
        if c.kind == "required_signoff":
            applies = c.params.get("applies_to")
            if (not applies or decision_type in applies) and c.params["role"] not in signoff_roles:
                role = c.params["role"]
                who = (role_holders or {}).get(role) or []
                # "Waiting for legal sign-off" tells the decider nothing they can act on. Name the person.
                by = f" from {' or '.join(who)}" if who else ""
                out.append(Violation(constraint_id=c.id, kind=c.kind, label=c.label,
                                     reason=f"Waiting for {role} sign-off{by}"))
    return out


# ----------------------------------------------------------------------------------------------- the rule judge
class RuleVerdict(BaseModel):
    constraint_id: str
    violated: bool
    reason: str = ""


class RuleVerdicts(BaseModel):
    verdicts: list[RuleVerdict] = Field(default_factory=list)


JUDGE_SYSTEM = (
    "You are a neutral compliance judge. You represent no participant. For each owner rule, decide whether "
    "choosing the given option would break it, using only the option's stated facts. If the facts do not show a "
    "breach, the rule is not violated. Answer with JSON only: {\"verdicts\": [{\"constraint_id\": ..., "
    "\"violated\": true|false, \"reason\": one sentence}]}."
)
_NEGATIONS = re.compile(r"\b(must not|mustn't|should not|shouldn't|cannot|can't|may not|never|no|not|avoid|without|"
                        r"don't|do not|prohibit\w*|forbid\w*)\b", re.I)
_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "any", "our", "we", "us", "be", "is", "are",
         "must", "should", "shall", "may", "will", "can", "with", "by", "at", "from", "it", "this", "that", "than",
         "more", "less", "into", "its", "their", "they", "all", "have", "has", "been", "being", "there", "anything"}


def _stem(w: str) -> str:
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def _words(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", text.lower())]


def _option_text(option: dict) -> str:
    parts = []
    for k, v in option.items():
        if k == "id":
            continue
        if isinstance(v, str):
            parts.append(v)
        elif v is True:
            parts.append(k.replace("_", " "))
    return " ".join(parts)


def judge_rules_offline(rules: list[Constraint], option: dict) -> list[RuleVerdict]:
    """Deterministic keyword judge for the mock provider. A prohibition ("must not delay the Q1 launch") is broken
    when the option's text mentions most of the prohibited words (at least two, or all if fewer). Positive rules
    cannot be verified from keywords and pass with a note."""
    text = set(_words(_option_text(option)))
    out = []
    for c in rules:
        rule = c.params["text"]
        neg = bool(_NEGATIONS.search(rule))
        content = [w for w in _words(_NEGATIONS.sub(" ", rule)) if w not in _STOP and len(w) > 1]
        content = list(dict.fromkeys(content))
        if not neg or not content:
            out.append(RuleVerdict(constraint_id=c.id, violated=False,
                                   reason="Not contradicted by the option's stated facts (offline judge)."))
            continue
        hits = [w for w in content if w in text]
        need = min(2, len(content)) if len(content) <= 3 else max(2, (len(content) + 1) // 2)
        violated = len(hits) >= need
        out.append(RuleVerdict(constraint_id=c.id, violated=violated,
                               reason=(f"{_name(option)} mentions {', '.join(hits)}, which the rule prohibits."
                                       if violated else "Nothing in the option's stated facts breaks this rule.")))
    return out


def rule_constraints(constraints: list[Constraint]) -> list[Constraint]:
    return [c for c in constraints if c.kind == "rule"]


async def judge_rules(rules: list[Constraint], option: dict, llm: Any = None) -> list[Violation]:
    """Neutral judge for qualitative `rule` constraints. Uses the LLM client's structured call (the mock provider,
    or no client, runs `judge_rules_offline`). Returns the violated rules as Violations."""
    rules = rule_constraints(rules)
    if not rules:
        return []

    def offline() -> RuleVerdicts:
        return RuleVerdicts(verdicts=judge_rules_offline(rules, option))

    if llm is None:
        result = offline()
    else:
        import json
        user = json.dumps({"rules": [{"constraint_id": c.id, "rule": c.params["text"]} for c in rules],
                           "option": option}, default=str)
        try:
            result = await llm.structured(station="judge", system=JUDGE_SYSTEM, user=user, schema=RuleVerdicts,
                                          offline=offline)
        except Exception:  # noqa: BLE001 - a judge outage must not silently pass a rule: fall back to code
            result = offline()
    by_id = {c.id: c for c in rules}
    out = []
    for v in result.verdicts:
        c = by_id.get(v.constraint_id)
        if c and v.violated:
            out.append(Violation(constraint_id=c.id, kind="rule", label=c.label,
                                 reason=f"Breaks owner rule \"{c.params['text']}\": {v.reason}".strip()))
    return out
