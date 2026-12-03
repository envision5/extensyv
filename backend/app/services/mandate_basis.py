"""What each agent's position rested on, as a fact the card can state.

Three states, none of them a judgement about quality:
  written  the person saved a mandate and it says something (a priority, a red line, a rule or a note)
  empty    the person saved a mandate and it says nothing
  default  nobody wrote one: it was locked as it stood (by the owner's "lock all" or at the start time)

Why it matters: the agents' agreement is how alike their rankings are. Agents with nothing to defend rank alike, so a
room of defaults looks like consensus. The card therefore says how many positions were written by a person.
Only the state is exposed. The mandate's content stays private.
"""
from __future__ import annotations
from typing import Any
from sqlmodel import Session, select
from ..models import Mandate

WRITTEN, EMPTY, DEFAULT = "written", "empty", "default"


def has_content(m: Mandate) -> bool:
    """Whether a mandate says anything a person would want carried forward."""
    prefs = m.preferences or {}
    return bool([p for p in prefs.get("priorities") or [] if str(p).strip()]
                or [r for r in prefs.get("red_lines") or [] if str(r).strip()]
                or str(prefs.get("notes") or "").strip()
                or [r for r in (m.rules or []) if str(r).strip()])


def state(m: Mandate) -> str:
    if not m.configured:
        return DEFAULT
    return WRITTEN if has_content(m) else EMPTY


def lock_fields(m: Mandate) -> dict[str, bool]:
    """Recorded on every `mandate_locked` event, whoever pressed the button, so the record says what was locked."""
    return {"configured": bool(m.configured), "has_content": has_content(m)}


def for_decision(s: Session, extensyv_id: str, views: dict[str, Any]) -> dict[str, Any]:
    """The basis of one card. `views` is the deliberation context's mandates: user id to a view with `name`, `authority`
    and `agent_state`. Only agents that argued are counted: informed participants are silent and frozen agents do not run. The result goes into the card payload, so the
    ledger keeps exactly what the decider saw."""
    rows = {m.user_id: m for m in s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id)).all()}
    people = []
    for uid, v in views.items():
        # the same test as the runner's for who argues: an informed participant is silent and a frozen agent does not run,
        # so neither had a position that this card could have rested on
        if v.authority == "informed" or v.agent_state != "active" or uid not in rows:
            continue
        people.append({"user_id": uid, "name": v.name, "state": state(rows[uid])})
    written = sum(1 for p in people if p["state"] == WRITTEN)
    return {"people": people, "written": written, "total": len(people), "all_written": written == len(people)}


def caveat(basis: dict[str, Any]) -> str:
    """One sentence for the convergence reason when any position was not written by a person. Empty when all were."""
    if basis["all_written"]:
        return ""
    def names(wanted: str) -> list[str]:
        return [p["name"] for p in basis["people"] if p["state"] == wanted]

    def join(xs: list[str]) -> str:
        return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]

    # two different facts, said separately: nobody wrote a mandate, or a mandate was saved with nothing in it
    default, empty = names(DEFAULT), names(EMPTY)
    parts = []
    if default:
        parts.append(f"{default[0]}'s agent ran without a written mandate." if len(default) == 1
                     else f"The agents of {join(default)} ran without a written mandate.")
    if empty:
        parts.append(f"{empty[0]}'s mandate was left empty." if len(empty) == 1
                     else f"The mandates of {join(empty)} were left empty.")
    return "Not agreement between written positions: " + " ".join(parts)
