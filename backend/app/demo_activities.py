"""The demo follow-ups: what the Activities tab of the demo Extensyv shows.

A poll with a result, a poll still waiting for the owner, a course one learner has passed, and a
document one person has signed. Everything is created through the real services, so the ledger holds
the same events it would in production: the people vote, learn and sign for themselves, and nobody
gets a shortcut. A poll here never closes the decision.

Development only. The Extensyv must have started, because follow-ups belong to an Extensyv that is under
way:

    python -m app.cli seed-activities --extensyv <id>
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlmodel import Session

from .models import User
from .services import courses, polls, signatures
from .util import utcnow

OWNER = "alice"

POLL_LEVER = {
    "title": "Which lever do we pull first with Acme?",
    "detail": "Acme offers 18 months at $240k a year. We get one concession. Which one do we ask for?",
    "options": ["Price", "Term", "Exit clause", "Service levels"],
    "voters": ["alice", "bob", "carol"],
    "votes": {"alice": "Price", "bob": "Price", "carol": "Term"},
}

POLL_WALK_AWAY = {
    "title": "If Acme will not move on price, what is our walk-away point?",
    "detail": "Advisory only. A poll never closes a decision; it tells the room what people believe "
              "before the agents write the card.",
    "options": ["18 months at $240k", "12 months at $240k", "12 months at any price"],
    "voters": ["alice", "bob", "carol"],
    "votes": {"bob": "12 months at $240k"},
}

COURSE = {
    "title": "Vendor due diligence: what to check before you sign",
    "summary": "Two short lessons and three questions, for the people who run renewals.",
    "modules": [
        {"id": "m1", "title": "The four numbers and the notice date", "minutes": 6,
         "body": "Every renewal is four numbers and one date: the price per year, the term in months, the total "
                 "commitment (price x years) and the cost of leaving early. Then find the date the notice window "
                 "opens: a 60-day auto-renewal notice means your real deadline is two months before the term ends, "
                 "not on the last day.\n\nAcme's offer as it stands: $240,000 a year for 18 months. The total "
                 "commitment is $360,000, not $240,000. Beta's offer is $292,800 a year for 12 months: $292,800, "
                 "but it says nothing about what happens in month thirteen."},
        {"id": "m2", "title": "The clauses that cost more than they look", "minutes": 8,
         "body": "Four clauses cost more than they look.\n\n- Auto-renewal with a notice window. A 12-month term "
                 "that renews for another year unless you cancel 60 days ahead is harder to leave than an 18-month "
                 "term you can walk away from.\n- Price escalators. \"The list price, adjusted annually by CPI\" "
                 "turns a fixed budget into a moving one.\n- Termination for convenience. Who may leave, and what "
                 "it costs. Without it, an early exit is a negotiation rather than a right.\n- Liability and "
                 "indemnity caps. If a supplier's liability is capped at three months' fees, the cap is a floor, "
                 "not a limit.\n\nCarol's rule is that nothing auto-renews and there is an exit path we can use. "
                 "Bob's rule is that nothing runs longer than 12 months without an exception. Those two rules are "
                 "why the agents split."},
    ],
    "questions": [
        {"id": "q1", "type": "single", "points": 1,
         "prompt": "Acme's offer is $240,000 a year for 18 months. What is the total commitment?",
         "options": ["$240,000", "$360,000", "$432,000", "$4.32M"], "correct": ["$360,000"],
         "explanation": "18 months is a year and a half: $240,000 x 1.5 = $360,000."},
        {"id": "q2", "type": "true_false", "points": 1,
         "prompt": "A 12-month term with an auto-renewal clause is easier to leave than an 18-month term without one.",
         "answer": False,
         "explanation": "The auto-renewal and its notice window decide how hard it is to leave, not the length."},
        {"id": "q3", "type": "short", "points": 2,
         "prompt": "Name one clause that would make this renewal harder to leave.",
         "rubric": "auto-renewal, a notice period, a termination fee, a price escalator, a liability cap: any clause "
                   "that makes leaving harder or the price movable",
         "model_answer": "Auto-renewal: unless we cancel 60 days before the term ends, the contract rolls over for "
                         "another year at the then-current price."},
    ],
    "pass_percent": 70,
    "max_attempts": 3,
    "learners": ["bob", "carol"],
    "due_days": 14,
}

BOB_ANSWERS = {
    "q1": ["b"],  # "$360,000"
    "q2": ["false"],
    "q3": "Auto-renewal: unless we cancel 60 days before the end of the term, the agreement rolls over for another "
          "12 months at the then-current price.",
}

ALICE_FEEDBACK = "Correct, and it is exactly the clause Carol's mandate forbids."

DOCUMENT = """ACME CORP - RENEWAL REDLINE SUMMARY
Version 2026-11-26. Prepared by Operations for the Acme renewal decision.

1. Term. 18 months from the start date, at $240,000 a year. Total commitment $360,000.
2. Auto-renewal. REMOVED. The agreement ends at the end of the term unless both sides agree in writing to continue.
3. Price. Fixed for the term. No escalator and no indexation.
4. Exit. Acme may terminate for convenience on 90 days' written notice. We may do the same, with no termination fee.
5. Liability. The cap is raised from three months' fees to twelve months' fees. The indemnity is unchanged.
6. Notice. 30 days before the term ends, unless section 2 applies.

Open items: sections 2 and 6 are agreed in principle and still to be drafted by legal. No other change is requested."""


def _option_ids(options: list[str]) -> dict[str, str]:
    return {label: f"opt-{n}" for n, label in enumerate(options, 1)}


def _poll(s: Session, extensyv_id: str, actor_id: str, spec: dict[str, Any], *, auto_close: bool,
          closes_at=None) -> Any:
    p = polls.create(s, extensyv_id=extensyv_id, actor_id=actor_id, title=spec["title"], detail=spec["detail"],
                     kind="single", options=list(spec["options"]), rule="plurality", quorum=0,
                     voters=list(spec["voters"]), auto_close=auto_close, closes_at=closes_at)
    ids = _option_ids(spec["options"])
    for uid, label in spec["votes"].items():
        polls.cast(s, p.id, uid, [ids[label]])
    return p


def add(s: Session, extensyv_id: str, actor_id: str = OWNER) -> dict[str, Any]:
    """Add the demo follow-ups to an Extensyv that has started. Returns what was created."""
    done = _poll(s, extensyv_id, actor_id, POLL_LEVER, auto_close=True)
    waiting = _poll(s, extensyv_id, actor_id, POLL_WALK_AWAY, auto_close=False,
                    closes_at=utcnow() + timedelta(days=3))

    course = courses.create(s, extensyv_id=extensyv_id, actor_id=actor_id, title=COURSE["title"],
                            summary=COURSE["summary"], modules=COURSE["modules"], questions=COURSE["questions"],
                            pass_percent=COURSE["pass_percent"], max_attempts=COURSE["max_attempts"],
                            require_modules=True, reveal="after_pass", learners=list(COURSE["learners"]),
                            graders=[], due_at=utcnow() + timedelta(days=COURSE["due_days"]))
    courses.publish(s, course.id, actor_id)
    for module in COURSE["modules"]:
        courses.mark_module(s, course.id, "bob", module["id"])
    attempt = courses.submit(s, course.id, "bob", BOB_ANSWERS)
    courses.grade(s, attempt.id, actor_id, [{"question_id": "q3", "points": 2, "feedback": ALICE_FEEDBACK}])
    courses.mark_module(s, course.id, "carol", COURSE["modules"][0]["id"])  # carol is still working

    request = signatures.create(s, extensyv_id=extensyv_id, actor_id=actor_id,
                                title="Acme renewal - redline summary", body=DOCUMENT, source="text",
                                signers=[{"user_id": "bob", "role": "Procurement"},
                                         {"user_id": "carol", "role": "Legal"}],
                                ordered=True, due_at=utcnow() + timedelta(days=7))
    # the signer types the name on their own account, so take it from the account
    bob = s.get(User, "bob")
    signatures.sign(s, request.id, "bob", typed_name=bob.name if bob else "Bob Rivera",
                    body_hash=request.body_hash, intent=True)

    return {"poll_closed": done.id, "poll_open": waiting.id, "course": course.id, "signature": request.id}
