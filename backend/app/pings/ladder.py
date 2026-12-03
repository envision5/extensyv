"""The ladder: who is reached how, and how long Extensyv waits before the next rung.
A rung is `{"channels": [...], "wait": minutes}`. Extensyv sends on the channels of rung 0, waits `wait` minutes for the
person to acknowledge, and then sends on the next rung. After the last rung it tells the Extensyv owner. Urgency comes
from the time left: high (under two hours, or the last fifth of the time), normal (under a day) and low (more). A low ping
is not sent at once: it goes into the person's daily digest, unless it becomes urgent first. Waits are capped to a
quarter of the time left, so a short deadline is never used up by waiting.
"""
from __future__ import annotations
from datetime import datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from ..services.errors import Invalid
from ..util import to_utc
from .channels import SPECS
LOW, NORMAL, HIGH = "low", "normal", "high"
HIGH_UNDER = timedelta(hours=2)
NORMAL_UNDER = timedelta(hours=24)
LAST_FRACTION = 0.2  # a ping in the last fifth of its time is never batched
MAX_RUNGS = 8
MAX_WAIT = 24 * 60
DEFAULT_LADDERS: dict[str, list[dict[str, Any]]] = {
    HIGH: [{"channels": ["in_app", "push"], "wait": 5}, {"channels": ["whatsapp", "slack", "teams"], "wait": 10},
           {"channels": ["sms"], "wait": 10}, {"channels": ["voice"], "wait": 15}],
    NORMAL: [{"channels": ["in_app"], "wait": 60}, {"channels": ["slack", "teams", "push"], "wait": 120},
             {"channels": ["email"], "wait": 240}],
    LOW: [],  # digest only
}
KIND_DEFAULTS: dict[str, dict[str, list[dict[str, Any]]]] = {
    # the invitation e-mail already went out, so the first reminders stay in the app
    "mandate_needed": {NORMAL: [{"channels": ["in_app"], "wait": 240}, {"channels": ["email"], "wait": 480}]},
}
def URGENCY_RANK(urgency: str) -> int:  # noqa: N802
    return (LOW, NORMAL, HIGH).index(urgency)
def urgency_for(respond_by: datetime | None, created_at: datetime, now: datetime, *, base: str = LOW) -> str:
    """`base` is the urgency of a ping that has no deadline."""
    if respond_by is None:
        return base
    now, created_at, respond_by = to_utc(now), to_utc(created_at), to_utc(respond_by)
    left = respond_by - now
    total = max(respond_by - created_at, timedelta(seconds=1))
    if left <= HIGH_UNDER or left <= total * LAST_FRACTION:
        return HIGH
    if left <= NORMAL_UNDER:
        return NORMAL
    return LOW
def validate_ladder(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or len(raw) > MAX_RUNGS:
        raise Invalid(f"A ladder is a list of at most {MAX_RUNGS} rungs")
    out = []
    for rung in raw:
        if not isinstance(rung, dict):
            raise Invalid("Each rung is {channels, wait}")
        channels = rung.get("channels")
        if not isinstance(channels, list) or not channels or any(c not in SPECS for c in channels):
            raise Invalid("Each rung needs one or more known channels")
        wait = rung.get("wait", 0)
        if isinstance(wait, bool) or not isinstance(wait, (int, float)) or not 0 <= wait <= MAX_WAIT:
            raise Invalid(f"wait is minutes between 0 and {MAX_WAIT}")
        out.append({"channels": list(dict.fromkeys(channels)), "wait": int(wait)})
    return out
def validate_per_kind(raw: Any) -> dict[str, dict[str, list[dict[str, Any]]]]:
    from ..models.pings import PING_KINDS
    if not isinstance(raw, dict):
        raise Invalid("per_kind is an object")
    out: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for kind, by_urgency in raw.items():
        if kind != "*" and kind not in PING_KINDS:
            raise Invalid(f"Unknown ping kind: {kind}")
        if not isinstance(by_urgency, dict) or set(by_urgency) - {LOW, NORMAL, HIGH}:
            raise Invalid("Each kind maps urgency (low, normal, high) to a ladder")
        out[kind] = {u: validate_ladder(l) for u, l in by_urgency.items()}
    return out
def effective(per_kind: dict[str, Any] | None, kind: str, urgency: str) -> list[dict[str, Any]]:
    per_kind = per_kind or {}
    for key in (kind, "*"):
        if urgency in (per_kind.get(key) or {}):
            return list(per_kind[key][urgency])
    return list(KIND_DEFAULTS.get(kind, {}).get(urgency, DEFAULT_LADDERS[urgency]))
def usable_rungs(ladder: list[dict[str, Any]], available: set[str]) -> list[dict[str, Any]]:
    """The ladder as this person can actually be reached: channels they have, rungs that still have any."""
    out = []
    for rung in ladder:
        ch = [c for c in rung["channels"] if c in available]
        if ch:
            out.append({"channels": ch, "wait": rung["wait"]})
    return out
def capped_wait(wait: int, now: datetime, respond_by: datetime | None, cap: int) -> timedelta:
    minutes = min(wait, cap)
    if respond_by is not None:
        left = (to_utc(respond_by) - to_utc(now)).total_seconds() / 60
        minutes = min(minutes, max(1.0, left * 0.25))
    return timedelta(minutes=minutes)
# ----------------------------------------------------------------------------------------------- quiet hours
def zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return ZoneInfo("UTC")
def parse_hhmm(raw: str | None) -> time | None:
    if raw is None:
        return None
    try:
        h, m = raw.split(":")
        return time(int(h), int(m))
    except (ValueError, AttributeError):
        raise Invalid("Times look like 07:30") from None
def in_quiet(now: datetime, tz: str, start: str | None, end: str | None) -> bool:
    s, e = parse_hhmm(start), parse_hhmm(end)
    if s is None or e is None or s == e:
        return False
    t = to_utc(now).astimezone(zone(tz)).time()
    return (s <= t < e) if s < e else (t >= s or t < e)
def quiet_ends_at(now: datetime, tz: str, start: str | None, end: str | None) -> datetime:
    """The next moment quiet hours end, in UTC."""
    z, e = zone(tz), parse_hhmm(end)
    local = to_utc(now).astimezone(z)
    candidate = datetime.combine(local.date(), e, tzinfo=z)
    if candidate <= local:
        candidate += timedelta(days=1)
    return candidate.astimezone(timezone.utc)
def local_date_and_time(now: datetime, tz: str) -> tuple[str, time]:
    local = to_utc(now).astimezone(zone(tz))
    return local.date().isoformat(), local.time()
def preview(per_kind: dict | None, kind: str, urgency: str, minutes_left: float | None, available: set[str],
            cap: int) -> list[dict[str, Any]]:
    """The timeline of sends for a ping created now, as the person's own ladder would run it."""
    now = datetime(2000, 1, 1, tzinfo=timezone.utc)
    respond_by = now + timedelta(minutes=minutes_left) if minutes_left is not None else None
    ladder = usable_rungs(effective(per_kind, kind, urgency), available)
    at, out = now, []
    for i, rung in enumerate(ladder):
        out.append({"rung": i, "at_minute": round((at - now).total_seconds() / 60), "channels": rung["channels"]})
        at += capped_wait(rung["wait"], at, respond_by, cap)
        if respond_by is not None and at >= respond_by:
            break
    out.append({"rung": len(out), "at_minute": round((at - now).total_seconds() / 60), "channels": [], "owner_notice": True})
    return out
