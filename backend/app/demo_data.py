"""The 'Q4 Vendor Consolidation' demo scenario. Used by python -m app.cli seed-demo and by the tests."""
from __future__ import annotations

from datetime import datetime

DEMO_ORG = {"id": "acme-org", "name": "Acme Corp", "slug": "acme", "external_id": "acme"}
# "roles" are functional roles on the Acme membership; "org_role" is the organization role.
USERS = [
    {"id": "alice", "email": "alice@acme.example", "name": "Alice Chen", "title": "VP Operations", "roles": [],
     "org_role": "owner"},
    {"id": "bob", "email": "bob@acme.example", "name": "Bob Rivera", "title": "Head of Procurement", "roles": [],
     "org_role": "member"},
    {"id": "carol", "email": "carol@acme.example", "name": "Carol Okafor", "title": "General Counsel",
     "roles": ["legal"], "org_role": "member"},
    {"id": "dana", "email": "dana@acme.example", "name": "Dana Ito", "title": "Internal Audit", "roles": [],
     "org_role": "auditor"},
]

CONSTRAINTS = [
    {"kind": "approval_above", "label": "No commitment above $50k without Alice",
     "params": {"amount": 50000, "approver_id": "alice"}},
    {"kind": "required_signoff", "label": "Contracts need legal sign-off",
     "params": {"role": "legal", "applies_to": ["approval"]}},
    {"kind": "max_term_months", "label": "No term longer than 24 months", "params": {"max": 24}},
]

MANDATES = {
    "alice": {
        "preferences": {"priorities": ["cost", "speed", "optionality"], "red_lines": [],
                        "notes": "Budget certainty first. Optionality in Q3 matters, but it comes second."},
        "rules": ["Escalate anything above $50k to me"],
        "escalation_thresholds": {"stakes_above": 50000},
    },
    "bob": {
        "preferences": {"priorities": ["optionality", "cost"],
                        "red_lines": ["Never approve terms longer than 12 months"],
                        "notes": "I care about optionality: we reorganise in Q3."},
        "rules": ["never approve >12 month terms"],
        "escalation_thresholds": {"stakes_above": 100000},
    },
    "carol": {
        "preferences": {"priorities": ["contract risk", "cost"], "red_lines": ["No auto-renewal clauses"],
                        "notes": "Anything we sign needs an exit path."},
        "rules": ["Legal sign-off required on any contract"],
        "escalation_thresholds": {"stakes_above": 250000},
    },
}

ACME = {
    "title": "Acme renewal",
    "description": "Acme's contract expires at the end of Q4. Renew with Acme or switch to Beta Corp?",
    "decision_type": "approval",
    "decider_id": "alice",
    "options": [
        {"id": "acme-18", "label": "Renew Acme — 18 months @ $240k/yr",
         "detail": "Acme's offer: 18-month term, price held at $240k/yr.", "amount": 240000, "term_months": 18},
        {"id": "beta-12", "label": "Switch to Beta Corp — 12 months @ $292.8k/yr",
         "detail": "Beta's only quote: 22% above Acme, 12-month term, migration cost not included.",
         "amount": 292800, "term_months": 12},
    ],
}

LOGISTICS = {
    "title": "Logistics consolidation",
    "description": "Consolidate our three carriers? Pick the arrangement for next year.",
    "decision_type": "vote",
    "decider_id": "alice",
    "options": [
        {"id": "consolidate", "label": "Consolidate to LogiCo — 24 months @ $410k/yr",
         "detail": "Single carrier, volume discount, 24-month commitment.", "amount": 410000, "term_months": 24},
        {"id": "two-carriers", "label": "Keep two carriers — 12 months @ $455k/yr",
         "detail": "Drop the weakest carrier, renew the other two for a year.", "amount": 455000, "term_months": 12},
        {"id": "status-quo", "label": "Status quo — three carriers, month-to-month @ $480k/yr",
         "detail": "No change; no lock-in.", "amount": 480000, "term_months": 0, "reversible": True},
    ],
}


def extensyv_payload(start_time: datetime, with_decisions: bool = True) -> dict:
    return {
        "title": "Q4 Vendor Consolidation",
        "objective": "Decide which vendors to consolidate",
        "agenda": ["Acme renewal", "Logistics consolidation"],
        "constraints": CONSTRAINTS,
        "start_time": start_time.isoformat(),
        "duration_minutes": 30,
        "invitees": [{"user_id": "bob", "authority_level": "consulted"},
                     {"user_id": "carol", "authority_level": "consulted"}],
        "decisions": [ACME, LOGISTICS] if with_decisions else [],
    }
