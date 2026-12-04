"""Create the showcase spaces on a running demo deployment, with per-person mandates.

    python scripts/seed_demo_spaces.py --app https://app.extensyv.com
    python scripts/seed_demo_spaces.py --app https://app.extensyv.com --only cap --start

Demo mode only: it signs in through /auth/dev-login, which the app refuses when ENV=production.
Idempotent in the sense that it will create duplicates if run twice; it does not delete anything.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.cookiejar import CookieJar

INCIDENT = {
    "title": "Checkout p99 at 2.4s: roll back the pricing engine?",
    "objective": ("Decide how to recover checkout latency before the 18:00 peak, after the 14:05 "
                  "pricing-engine deploy took p99 from 320ms to 2.4s."),
    "agenda": ["What broke, and what the 14:05 deploy changed",
               "Rollback, hotfix forward, or disable the tax rules only",
               "Decide before 17:00 so the fix is live for the peak"],
    "format": "incident",
    "duration_minutes": 20,
    "constraints": [
        {"kind": "rule",
         "label": "Any customer-facing rollback needs the incident commander's written go-ahead",
         "params": {"text": "Any customer-facing rollback needs the incident commander's written go-ahead"}},
        {"kind": "approval_above", "label": "More than $25k of revenue at risk needs Alice",
         "params": {"amount": 25000}},
        {"kind": "required_signoff", "label": "Invoice corrections need legal sign-off",
         "params": {"role": "legal", "applies_to": ["approval"]}},
    ],
    "decisions": [{
        "title": "How do we recover checkout before the peak?",
        "description": ("The 14:05 pricing-engine deploy took checkout p99 from 320ms to 2.4s. 41 orders were "
                        "priced inside the window. Peak traffic starts at 17:00 and runs to 19:00."),
        "decision_type": "approval",
        "decider_id": "alice",
        "options": [
            {"id": "rollback", "label": "Roll back to the 13:40 build",
             "detail": ("Reverts the pricing engine. Checkout is back to 320ms in about six minutes. The 41 orders "
                        "priced in the window get re-rated, roughly $18k of invoice corrections that need a "
                        "documented basis."),
             "amount": 18000, "reversible": True},
            {"id": "hotfix", "label": "Ship the index hotfix at 16:30",
             "detail": ("Keeps the new pricing rules live. Checkout stays degraded until the hotfix lands, which "
                        "means carrying 2.4s through the start of the peak. A missed hotfix breaches the SLA for a "
                        "second month running."),
             "amount": 240000},
            {"id": "partial", "label": "Disable the regional tax rules only",
             "detail": ("Keeps 80% of the new engine and reverts tax calculation to the cached table. EU orders are "
                        "priced from a stale table until Monday and need a reconciliation pass."),
             "amount": 46000},
        ],
    }],
    "mandates": {
        "alice": {
            "preferences": {"priorities": ["customer trust", "revenue", "speed"],
                            "red_lines": ["No second SLA breach this quarter"],
                            "notes": "Peak starts at 17:00. I want checkout under 500ms before then."},
            "rules": ["Escalate anything above $25k of revenue at risk"],
            "escalation_thresholds": {"stakes_above": 25000},
        },
        "bob": {
            "preferences": {"priorities": ["commercial leverage", "cost"],
                            "red_lines": ["Never waive the SLA credit clause"],
                            "notes": ("A breach triggers 10% service credits. If we roll back we should file the "
                                      "claim this quarter, not after the books close.")},
            "rules": ["SLA credit claims must be filed within 30 days"],
            "escalation_thresholds": {"stakes_above": 50000},
        },
        "carol": {
            "preferences": {"priorities": ["contract risk", "auditability"],
                            "red_lines": ["No invoice re-rating without a documented basis"],
                            "notes": ("Re-rating 41 invoices is a legal event. The basis has to be recorded before "
                                      "it happens, not reconstructed afterwards.")},
            "rules": ["Legal sign-off before any invoice correction"],
            "escalation_thresholds": {"stakes_above": 25000},
        },
    },
}

EXCEPTION = {
    "title": "Northwind will sign if SSO ships by 15 January",
    "objective": ("Northwind ($1.1M ARR) gates signature on the SSO integration. Their SOC 2 Type II report is "
                  "six weeks out, so shipping on time means shipping before the security review completes."),
    "agenda": ["What Northwind needs, and the date their board decides",
               "What the security baseline actually requires",
               "Scoped approval, defer to February, or full approval now"],
    "format": "decision",
    "duration_minutes": 30,
    "constraints": [
        {"kind": "required_signoff", "label": "Security exceptions need legal sign-off",
         "params": {"role": "legal", "applies_to": ["approval"]}},
        {"kind": "rule", "label": "No production integration before a completed security review",
         "params": {"text": "No production integration ships before a completed security review"}},
        {"kind": "rule", "label": "Customer data may not leave the EU region",
         "params": {"text": "Customer data may not leave the EU region"}},
    ],
    "decisions": [{
        "title": "Approve the Northwind security exception?",
        "description": ("Northwind signs only if SSO is live by 15 January; their board meets on 22 January. Their "
                        "SOC 2 Type II report lands six weeks from now, and our baseline says no production "
                        "integration ships before a completed security review."),
        "decision_type": "approval",
        "decider_id": "alice",
        "options": [
            {"id": "scoped", "label": "Ship read-only SSO behind a feature flag",
             "detail": ("Read-only profile sync only, IP allowlist, 30-day log retention, security review completed "
                        "retroactively by 20 February. Northwind signs on time and we can defend the controls in "
                        "writing."),
             "amount": 1100000, "exit_clause": True},
            {"id": "defer", "label": "Tell Northwind 15 February",
             "detail": ("Waits for the report. Northwind's board meets 22 January and their procurement reopens in "
                        "Q2, so the deal slips a quarter and reopens against a new budget cycle."),
             "amount": 0, "exit_clause": True},
            {"id": "full", "label": "Ship full write scope now",
             "detail": ("Meets the date with no compensating controls. Write paths are exposed before the report "
                        "lands; if the report shows a gap we have an incident to disclose, not an exception to "
                        "document."),
             "amount": 1100000, "exit_clause": False},
        ],
    }],
    "mandates": {
        "alice": {
            "preferences": {"priorities": ["revenue", "risk", "speed"],
                            "red_lines": ["No unsupported security claim to a customer"],
                            "notes": ("$1.1M is about 8% of ARR, but I will not sign something we cannot defend in "
                                      "an audit.")},
            "rules": ["Any customer-facing security commitment needs Carol's sign-off"],
            "escalation_thresholds": {"stakes_above": 250000},
        },
        "bob": {
            "preferences": {"priorities": ["revenue", "speed"],
                            "red_lines": ["Never let a deal slip past the customer's board cycle"],
                            "notes": ("Northwind's board meets 22 January. If we miss that, we lose the quarter and "
                                      "probably the renewal.")},
            "rules": ["Flag any date that puts a signature past a board meeting"],
            "escalation_thresholds": {"stakes_above": 500000},
        },
        "carol": {
            "preferences": {"priorities": ["contract risk", "compliance"],
                            "red_lines": ["No production integration before a completed security review"],
                            "notes": ("The baseline exists because of the 2024 incident. Compensating controls have "
                                      "to be in writing, not agreed on a call.")},
            "rules": ["Security exceptions must name the compensating controls"],
            "escalation_thresholds": {"stakes_above": 100000},
        },
    },
}


CAP = {
    "title": "Cap every vendor term at 12 months?",
    "objective": ("The Q3 consolidation took us from 31 vendors to 9. Procurement wants a standing rule for contract "
                  "terms so the Q1 renewal cycle starts from a policy instead of nine separate negotiations, and "
                  "legal wants the exit-clause language settled before anything is adopted."),
    "agenda": ["What nine Q1 renewals exposed about auto-renewal exposure",
               "A hard 12-month cap, 24 months with an exit, or case-by-case",
               "Adopt as policy, with legal's exit-clause language attached"],
    "format": "governance",
    "duration_minutes": 30,
    "constraints": [
        {"kind": "required_signoff", "label": "A policy vote needs legal sign-off",
         "params": {"role": "legal", "applies_to": ["vote"]}},
        {"kind": "max_term_months", "label": "No term longer than 24 months", "params": {"max": 24}},
    ],
    "decisions": [{
        "title": "Adopt a standing cap on vendor contract terms",
        "description": ("All nine remaining vendors renew in Q1 on the terms we inherited from the consolidation. "
                        "Six of them auto-renew for a further term if nobody gives notice, and nobody owns that "
                        "calendar. This decides the rule every renewal is measured against."),
        "decision_type": "vote",
        "decider_id": "alice",
        "rule": "supermajority", "threshold": 0.75, "quorum": 3,
        "voters": ["alice", "bob", "carol", "dana"],
        "veto_ids": ["carol"],
        "options": [
            {"id": "cap12", "label": "Cap every term at 12 months",
             "detail": ("Every renewal goes back to market annually. We keep maximum leverage and no auto-renewal "
                        "survives past twelve months. Nine renegotiations a year instead of nine every three, and "
                        "legal's exit language stops mattering because nothing runs long enough to need it."),
             "term_months": 12},
            {"id": "cap24", "label": "24 months with a 90-day exit clause",
             "detail": ("Locks pricing across two cycles while keeping a documented way out. Depends on the exit "
                        "clause legal has drafted but not signed off, and puts a notice calendar on six vendors."),
             "term_months": 24, "exit_clause": True},
            {"id": "case", "label": "Case-by-case, with a recorded rationale",
             "detail": ("No standing rule. Each renewal records why the term was chosen and who chose it. Keeps "
                        "procurement flexible and leaves the auto-renewal exposure exactly where it is today.")},
        ],
    }],
    "invitees": [("bob", "consulted"), ("carol", "consulted"), ("dana", "consulted")],
    "mandates": {
        "alice": {
            "preferences": {"priorities": ["optionality", "cost", "speed"],
                            "red_lines": ["No rule that makes every renewal a fresh negotiation"],
                            "notes": ("We reorganise in Q3. A two-year lock on nine vendors is a bet that the org "
                                      "chart does not move, and it will.")},
            "rules": ["Escalate any term commitment beyond 24 months"],
            "escalation_thresholds": {"stakes_above": 250000},
        },
        "bob": {
            "preferences": {"priorities": ["leverage", "cost"],
                            "red_lines": ["No auto-renewal without a notice calendar and an owner"],
                            "notes": ("Annual renegotiation is the only leverage we have left after consolidating. "
                                      "Nine renewals a year is work, but it is work we control.")},
            "rules": ["Every renewal must name the person who owns the notice date"],
            "escalation_thresholds": {"stakes_above": 100000},
        },
        "carol": {
            "preferences": {"priorities": ["contract risk", "auditability"],
                            "red_lines": ["No term adopted before the exit-clause language is signed off"],
                            "notes": ("The cap itself is fine. What I will not do is bless a term structure while "
                                      "the exit language is still a draft, because the draft is where the risk is.")},
            "rules": ["No policy adopted ahead of its supporting contract language"],
            "escalation_thresholds": {"stakes_above": 100000},
        },
        "dana": {
            "preferences": {"priorities": ["auditability", "evidence"],
                            "red_lines": ["No policy without a recorded rationale per renewal"],
                            "notes": ("Internal audit cannot test a rule nobody recorded a decision against. "
                                      "Whatever is adopted needs a written basis attached to each renewal.")},
            "rules": ["Record the basis for every term exception"],
            "escalation_thresholds": {"stakes_above": 50000},
        },
    },
}


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = ""

    def _call(self, method: str, path: str, body: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self.csrf:
            req.add_header("X-CSRF-Token", self.csrf)
        try:
            with self.opener.open(req, timeout=60) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:400]
            raise SystemExit(f"{method} {path} -> HTTP {e.code}: {detail}") from None

    def login(self, email: str) -> "Client":
        self._call("POST", "/auth/dev-login", {"email": email})
        me = self._call("GET", "/api/me")
        self.csrf = me["csrf_token"]
        return self

    def get(self, path: str):
        return self._call("GET", path)

    def post(self, path: str, body: dict | None = None):
        return self._call("POST", path, body if body is not None else {})

    def put(self, path: str, body: dict):
        return self._call("PUT", path, body)


def create(client: Client, spec: dict, start_in_minutes: int) -> str:
    payload = {
        "title": spec["title"],
        "objective": spec["objective"],
        "agenda": spec["agenda"],
        "constraints": spec["constraints"],
        "start_time": (datetime.now(timezone.utc) + timedelta(minutes=start_in_minutes)).isoformat(),
        "duration_minutes": spec["duration_minutes"],
        "invitees": [{"user_id": uid, "authority_level": level}
                     for uid, level in spec.get("invitees", (("bob", "consulted"), ("carol", "consulted")))],
        "decisions": spec["decisions"],
        "format": spec["format"],
    }
    space = client.post("/api/extensyvs", payload)
    print(f"  created {space['id']}  format={space['format']}  effort={space['effort']}")
    return space["id"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", required=True)
    ap.add_argument("--start", action="store_true", help="start the deliberation after creating")
    ap.add_argument("--only", choices=("incident", "northwind", "cap"), default=None,
                    help="create just one space instead of all three")
    a = ap.parse_args()

    base = a.app
    sessions: dict[str, Client] = {}
    for who in ("alice", "bob", "carol", "dana"):
        sessions[who] = Client(base).login(f"{who}@acme.example")
        print(f"signed in as {who}")

    plans = (("incident", INCIDENT, 90), ("northwind", EXCEPTION, 150), ("cap", CAP, 120))
    ids = []
    for key, spec, offset in plans:
        if a.only and key != a.only:
            continue
        print(f"\n{spec['title']}")
        sid = create(sessions["alice"], spec, offset)
        ids.append(sid)
        for who, mandate in spec["mandates"].items():
            sessions[who].put(f"/api/extensyvs/{sid}/mandates/me", mandate)
            print(f"  mandate set for {who}")

    if a.start:
        for sid in ids:
            space = sessions["alice"].post(f"/api/extensyvs/{sid}/start")
            print(f"\nstarted {sid}: status={space['status']}")

    print("\nspace ids:", ", ".join(ids))
    return 0


if __name__ == "__main__":
    sys.exit(main())
