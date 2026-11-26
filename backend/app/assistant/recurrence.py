"""A small recurrence rule: daily, weekly (on chosen weekdays) or monthly (on a day of the month), every N periods, at a local
time in a time zone. It is deliberately not iCalendar: the rule a person confirms is the rule that runs, and it fits in a form.
{"freq": "weekly", "interval": 1, "weekdays": [0], "time": "10:00", "tz": "Europe/Madrid"}   (Monday is 0)
"""
from __future__ import annotations
import calendar
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from ..services.errors import Invalid
from ..util import to_utc
FREQS = ("daily", "weekly", "monthly")
MAX_INTERVAL = 52
def zone(name: str | None):  # noqa: ANN201
    from ..pings.ladder import zone as z
    return z(name)
def validate(rule: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(rule, dict):
        raise Invalid("A recurrence is {freq, interval, weekdays, time, tz}")
    freq = rule.get("freq")
    if freq not in FREQS:
        raise Invalid(f"freq must be one of {list(FREQS)}")
    interval = rule.get("interval", 1)
    if isinstance(interval, bool) or not isinstance(interval, int) or not 1 <= interval <= MAX_INTERVAL:
        raise Invalid(f"interval is a whole number from 1 to {MAX_INTERVAL}")
    try:
        h, m = str(rule.get("time", "09:00")).split(":")
        at = time(int(h), int(m))
    except (ValueError, TypeError):
        raise Invalid("time looks like 10:00") from None
    tz = str(rule.get("tz") or "UTC")
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(tz)
    except Exception:  # noqa: BLE001
        raise Invalid(f"Unknown time zone: {tz}") from None
    out: dict[str, Any] = {"freq": freq, "interval": interval, "time": f"{at.hour:02d}:{at.minute:02d}", "tz": tz}
    if freq == "weekly":
        days = rule.get("weekdays")
        if not isinstance(days, list) or not days or any(isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6 for d in days):
            raise Invalid("A weekly rule needs weekdays, Monday is 0 and Sunday is 6")
        out["weekdays"] = sorted(set(days))
    if freq == "monthly":
        dom = rule.get("day_of_month")
        if isinstance(dom, bool) or not isinstance(dom, int) or not 1 <= dom <= 31:
            raise Invalid("A monthly rule needs day_of_month from 1 to 31")
        out["day_of_month"] = dom
    return out
def _at(d: date, rule: dict[str, Any]) -> datetime:
    h, m = (int(x) for x in rule["time"].split(":"))
    return datetime.combine(d, time(h, m), tzinfo=zone(rule["tz"])).astimezone(timezone.utc)
def _add_months(d: date, n: int, day: int) -> date:
    y, mo = divmod(d.year * 12 + (d.month - 1) + n, 12)
    return date(y, mo + 1, min(day, calendar.monthrange(y, mo + 1)[1]))
def first_after(rule: dict[str, Any], after: datetime) -> datetime:
    """The first occurrence strictly after `after`. Weekly rules with an interval count weeks from the week of `after`."""
    rule = validate(rule)
    after = to_utc(after)
    local = after.astimezone(zone(rule["tz"]))
    d = local.date()
    if rule["freq"] == "daily":
        cand = _at(d, rule)
        return cand if cand > after else _at(d + timedelta(days=rule["interval"]), rule)
    if rule["freq"] == "weekly":
        week_start = d - timedelta(days=d.weekday())
        for week in range(0, rule["interval"] * 2 + 1):
            if week % rule["interval"]:
                continue
            for wd in rule["weekdays"]:
                cand = _at(week_start + timedelta(weeks=week, days=wd), rule)
                if cand > after:
                    return cand
        raise Invalid("No next occurrence")  # unreachable: the loop always finds one within two intervals
    cand = _at(_add_months(d.replace(day=1), 0, rule["day_of_month"]), rule)
    return cand if cand > after else _at(_add_months(d.replace(day=1), rule["interval"], rule["day_of_month"]), rule)
def next_after(rule: dict[str, Any], previous: datetime) -> datetime:
    """The occurrence that follows `previous` (an occurrence of the same rule)."""
    rule = validate(rule)
    if rule["freq"] == "weekly" and rule["interval"] > 1:
        # skip the weeks in between: after the last chosen weekday of this week, jump `interval` weeks
        local = to_utc(previous).astimezone(zone(rule["tz"]))
        week_start = local.date() - timedelta(days=local.date().weekday())
        later = [wd for wd in rule["weekdays"] if _at(week_start + timedelta(days=wd), rule) > to_utc(previous)]
        if later:
            return _at(week_start + timedelta(days=later[0]), rule)
        return _at(week_start + timedelta(weeks=rule["interval"], days=rule["weekdays"][0]), rule)
    return first_after(rule, previous)
def from_event(start: datetime, tz: str = "UTC", weekly: bool = True) -> dict[str, Any]:
    """The rule an event suggests: every week on its weekday at its time (or every day, when `weekly` is false)."""
    local = to_utc(start).astimezone(zone(tz))
    rule: dict[str, Any] = {"freq": "weekly" if weekly else "daily", "interval": 1, "time": local.strftime("%H:%M"), "tz": tz}
    if weekly:
        rule["weekdays"] = [local.weekday()]
    return validate(rule)
def describe(rule: dict[str, Any]) -> str:
    names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    every = "" if rule["interval"] == 1 else f"every {rule['interval']} "
    if rule["freq"] == "daily":
        return f"{'Every day' if not every else 'Every ' + str(rule['interval']) + ' days'} at {rule['time']}"
    if rule["freq"] == "weekly":
        days = ", ".join(names[d] for d in rule["weekdays"])
        return f"Every {'week' if rule['interval'] == 1 else str(rule['interval']) + ' weeks'} on {days} at {rule['time']}"
    return f"Every {'month' if rule['interval'] == 1 else str(rule['interval']) + ' months'} on day {rule['day_of_month']} at {rule['time']}"
