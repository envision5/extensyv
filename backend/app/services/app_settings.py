"""Numbers an organization can tune, with their limits and the platform value they fall back to. One list, so the API that
checks them, the code that reads them and the screen that shows them cannot disagree. A value an administrator clears goes back
to the platform's. The settings that are not numbers (retention, budget, provisioning) keep their own checks in `orgs`."""
from __future__ import annotations
from typing import Any, NamedTuple
from ..config import get_settings
from .errors import Invalid
class Spec(NamedTuple):
    key: str
    kind: str  # int | float
    low: float
    high: float
    group: str  # measurement | notifications | setup
    platform: str | float  # the name of the platform setting, or a plain default
    members_see: bool = False  # members need it to fill in forms, so `GET /api/org` returns it to them
SPECS: tuple[Spec, ...] = (
    Spec("insights_min_evidence", "int", 1, 100, "measurement", "insights_min_evidence"),
    Spec("insights_min_pings", "int", 1, 100, "measurement", "insights_min_pings"),
    Spec("trust_minutes_per_action", "float", 0.1, 120, "measurement", "trust_minutes_per_action"),
    Spec("ping_escalation_minutes_max", "int", 5, 1440, "notifications", "ping_escalation_minutes_max"),
    Spec("setup_default_duration_minutes", "int", 5, 480, "setup", 30, True),
    Spec("setup_default_lead_hours", "int", 1, 336, "setup", 24, True),
)
BY_KEY = {s.key: s for s in SPECS}
KEYS = frozenset(BY_KEY)
def platform_value(spec: Spec) -> float:
    return float(getattr(get_settings(), spec.platform)) if isinstance(spec.platform, str) else float(spec.platform)
def _cast(spec: Spec, v: float) -> int | float:
    return int(v) if spec.kind == "int" else float(v)
def check(spec: Spec, value: Any) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Invalid(f"{spec.key} must be a number")
    if spec.kind == "int" and (isinstance(value, float) and not value.is_integer()):
        raise Invalid(f"{spec.key} must be a whole number")
    if not spec.low <= value <= spec.high:
        raise Invalid(f"{spec.key} must be between {spec.low:g} and {spec.high:g}")
    return _cast(spec, value)
def validate(changes: dict[str, Any]) -> dict[str, Any]:
    """The changes to these settings, checked and cast. None means "use the platform's value"."""
    return {k: (None if v is None else check(BY_KEY[k], v)) for k, v in changes.items() if k in BY_KEY}
def effective(org_settings: dict[str, Any] | None, key: str) -> int | float:
    spec = BY_KEY[key]
    own = (org_settings or {}).get(key)
    if isinstance(own, (int, float)) and not isinstance(own, bool) and spec.low <= own <= spec.high:
        return _cast(spec, own)
    return _cast(spec, platform_value(spec))
def for_org(org_id: str, key: str) -> int | float:
    """The value in force for an organization. Reads the organization row; falls back to the platform's if it cannot."""
    from ..db import session_scope
    from ..models import Organization
    try:
        with session_scope() as s:
            org = s.get(Organization, org_id)
            return effective(org.settings if org else None, key)
    except Exception:  # noqa: BLE001 - a number that tunes reporting must never stop the thing being measured
        return effective(None, key)
def listing(org_settings: dict[str, Any] | None) -> list[dict[str, Any]]:
    out = []
    for sp in SPECS:
        own = (org_settings or {}).get(sp.key)
        out.append({"key": sp.key, "group": sp.group, "kind": sp.kind, "min": sp.low, "max": sp.high,
                    "default": _cast(sp, platform_value(sp)), "value": effective(org_settings, sp.key),
                    "custom": isinstance(own, (int, float)) and not isinstance(own, bool)})
    return out
def member_defaults(org_settings: dict[str, Any] | None) -> dict[str, int | float]:
    return {sp.key: effective(org_settings, sp.key) for sp in SPECS if sp.members_see}
