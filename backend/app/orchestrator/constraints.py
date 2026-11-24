"""Owner-set constraints, checked by the runtime. A rule that only lives in a prompt is not a rule.

Kinds:
  max_amount        {max}                       no option / proposal / amendment may exceed this amount
  max_term_months   {max}                       no option / proposal / amendment may exceed this term
  approval_above    {amount, approver_id?}      options above `amount` may only be decided by the approver
                                                (default: the Meenoe owner)
  required_signoff  {role, applies_to?}         the decision cannot be committed until a human holding `role`
                                                has signed off (`applies_to` limits it to decision types)

Options carry `amount` (per year) and `term_months` as plain numeric keys.
"""
from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

ConstraintKind = Literal["max_amount", "max_term_months", "approval_above", "required_signoff"]


def _short_id() -> str:
    return uuid.uuid4().hex[:8]


class Constraint(BaseModel):
    id: str = Field(default_factory=_short_id)
    kind: ConstraintKind
    label: str = ""
    params: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_params(self) -> "Constraint":
        p = self.params
        if self.kind in ("max_amount", "max_term_months"):
            if not isinstance(p.get("max"), (int, float)) or p["max"] < 0:
                raise ValueError(f"{self.kind} needs params.max (a non-negative number)")
        elif self.kind == "approval_above":
            if not isinstance(p.get("amount"), (int, float)) or p["amount"] < 0:
                raise ValueError("approval_above needs params.amount (a non-negative number)")
        elif self.kind == "required_signoff":
            if not isinstance(p.get("role"), str) or not p["role"].strip():
                raise ValueError("required_signoff needs params.role")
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
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def check_option(constraints: list[Constraint], option: dict) -> list[Violation]:
    """Hard caps. Used for decision setup, agent proposals and amendments (pre-admission)."""
    out: list[Violation] = []
    amount, term = _num(option, "amount"), _num(option, "term_months")
    for c in constraints:
        if c.kind == "max_amount" and amount is not None and amount > c.params["max"]:
            out.append(Violation(constraint_id=c.id, kind=c.kind, label=c.label,
                                 reason=f"{option.get('label', option.get('id'))}: ${amount:,.0f} exceeds "
                                        f"the ${c.params['max']:,.0f} cap"))
        if c.kind == "max_term_months" and term is not None and term > c.params["max"]:
            out.append(Violation(constraint_id=c.id, kind=c.kind, label=c.label,
                                 reason=f"{option.get('label', option.get('id'))}: {term:g}-month term exceeds "
                                        f"the {c.params['max']:g}-month cap"))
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
) -> list[Violation]:
    """Commit time: caps, approval rights and required sign-offs. Empty list means the commit may proceed."""
    out = check_option(constraints, option)
    amount = _num(option, "amount")
    for c in constraints:
        if c.kind == "approval_above" and amount is not None and amount > c.params["amount"]:
            approver = approver_for(c, owner_id)
            if actor_id != approver:
                out.append(Violation(constraint_id=c.id, kind=c.kind, label=c.label,
                                     reason=f"Only {approver} may commit more than ${c.params['amount']:,.0f}"))
        if c.kind == "required_signoff":
            applies = c.params.get("applies_to")
            if (not applies or decision_type in applies) and c.params["role"] not in signoff_roles:
                out.append(Violation(constraint_id=c.id, kind=c.kind, label=c.label,
                                     reason=f"Waiting for {c.params['role']} sign-off"))
    return out
