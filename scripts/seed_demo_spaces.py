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


COLO = {
    "title": "Renew the Frankfurt colo at +22%, or migrate to Dublin?",
    "objective": ("The Frankfurt lease expires in March. The renewal offer is +22% on a three-year term with no break "
                  "clause; Dublin is cheaper from year two but needs a data-transfer review and nine months of "
                  "dual-running. Running cloud-only is the cheapest on paper and has no plan behind it."),
    "agenda": ["What the +22% actually buys, and what the market says",
               "Renew, migrate, or let the lease lapse",
               "Who owns the fallback if the chosen path slips"],
    "format": "decision",
    "duration_minutes": 45,
    "constraints": [
        {"kind": "required_signoff", "label": "A facility commitment needs legal sign-off",
         "params": {"role": "legal", "applies_to": ["approval"]}},
        {"kind": "approval_above", "label": "Anything above $1.5M a year needs Alice", "params": {"amount": 1500000}},
    ],
    "decisions": [{
        "title": "Where does the primary data centre run from April?",
        "description": ("Frankfurt's operator has offered a three-year renewal at +22%, take it or leave it by "
                        "January. Dublin quotes 1.35M a year from year two with a 600k migration and nine months of "
                        "dual-running. Letting the lease lapse and running cloud-only is cheapest on paper and has "
                        "no funded plan, no schedule and no rollback."),
        "decision_type": "approval",
        "decider_id": "alice",
        "options": [
            {"id": "renew", "label": "Renew Frankfurt for three years",
             "detail": ("1.9M a year, +22%, three-year term, no break clause in their standard terms. No migration, "
                        "no downtime, no data-transfer review. Locks the increase in for three years and commits us "
                        "to a facility we have already outgrown."),
             "amount": 1900000, "term_months": 36, "exit_clause": False},
            {"id": "migrate", "label": "Migrate to Dublin over nine months",
             "detail": ("1.35M a year from year two, plus 600k to migrate and nine months of dual-running. Needs a "
                        "DPIA before any customer data crosses the border. Cheaper than renewing by year three, but "
                        "the execution risk lands squarely in Q1."),
             "amount": 1350000, "term_months": 60, "exit_clause": True},
            {"id": "cloud", "label": "Let the lease lapse and run cloud-only",
             "detail": ("1.1M a year at current volumes and no facility to manage. The cloud migration is unfunded "
                        "and unscheduled, and would have to complete before the lease ends in March. Nothing about "
                        "that plan exists yet beyond the intention."),
             "amount": 1100000, "exit_clause": True},
        ],
    }],
    "invitees": [("bob", "consulted"), ("carol", "consulted"), ("dana", "consulted")],
    "mandates": {
        "alice": {
            "preferences": {"priorities": ["execution risk", "cost", "speed"],
                            "red_lines": ["No unfunded dependency on a migration that has no plan"],
                            "notes": ("I own the Q1 close. Anything that lands between January and March lands on my "
                                      "team, and we do not have the people to absorb it.")},
            "rules": ["Escalate any commitment above $1.5M a year"],
            "escalation_thresholds": {"stakes_above": 1500000},
        },
        "bob": {
            "preferences": {"priorities": ["cost", "leverage"],
                            "red_lines": ["No renewal longer than 12 months without a break clause"],
                            "notes": ("22% is the number they chose because we did not push back last time. Signing "
                                      "three years at that number tells them it worked.")},
            "rules": ["Never accept a headline increase without a comparable market quote"],
            "escalation_thresholds": {"stakes_above": 500000},
        },
        "carol": {
            "preferences": {"priorities": ["regulatory risk", "contract risk"],
                            "red_lines": ["No customer data leaves the EU without a completed DPIA"],
                            "notes": ("Dublin is still inside the EU, but the transfer review is not optional and it "
                                      "is not quick. A nine-month move that assumes it will be signed off is a plan "
                                      "that assumes my team away.")},
            "rules": ["Any data-residency change needs a completed DPIA before it starts"],
            "escalation_thresholds": {"stakes_above": 250000},
        },
        "dana": {
            "preferences": {"priorities": ["auditability", "evidence"],
                            "red_lines": [],
                            "notes": ("I can audit any of the three as long as the fallback is written down and "
                                      "someone owns it. What I cannot audit is a move with no rollback, and the "
                                      "cloud option currently has neither a schedule nor an owner.")},
            "rules": ["Record who owns the fallback for every infrastructure commitment"],
            "escalation_thresholds": {"stakes_above": 250000},
        },
    },
}


PRICE = {
    "title": "Price the Team plan at $19 or hold at $29?",
    "objective": ("Sales says the $29 list price is losing every deal against a competitor at $19. Finance says "
                  "the margin at $19 does not cover support. The board wants a number by Friday, and the annual "
                  "discount on the table needs legal review before anyone signs it."),
    "agenda": ["What the last two quarters of lost deals actually say",
               "Hold at $29, drop to $19, or introduce a $24 tier",
               "Who owns the pricing page change and the migration of existing accounts"],
    "format": "decision",
    "duration_minutes": 40,
    "constraints": [
        {"kind": "required_signoff", "label": "Any annual discount needs legal review",
         "params": {"role": "legal", "applies_to": ["approval"]}},
    ],
    "decisions": [{
        "title": "What does the Team plan cost from January?",
        "description": ("Sales has lost nine of the last fourteen deals to a competitor priced at $19 and wants to "
                        "match. Finance says support cost per seat is $11 and a $19 price leaves too little. A "
                        "middle tier at $24 keeps the list price intact but adds a plan to maintain."),
        "decision_type": "approval",
        "decider_id": "alice",
        "options": [
            {"id": "hold", "label": "Hold the Team plan at $29",
             "detail": ("No change, no migration, no new plan. Sales keeps losing deals at the current rate and has "
                        "no counter to the $19 competitor. Margin stays at 62%."),
             "amount": 0, "exit_clause": True},
            {"id": "drop", "label": "Drop the Team plan to $19",
             "detail": ("Matches the competitor. Support cost is $11 per seat, so margin falls to 42%. Needs every "
                        "existing account migrated to the new price, and a 20% annual discount is being offered to "
                        "close Q1 which legal has not reviewed."),
             "amount": 190000, "term_months": 12, "exit_clause": True},
            {"id": "tier", "label": "Introduce a $24 tier alongside $29",
             "detail": ("Keeps the $29 list price for accounts that already pay it and gives sales a $24 answer. "
                        "Costs an engineering quarter to build plan gating, and the pricing page has to explain two "
                        "tiers to a buyer who currently sees one."),
             "amount": 240000, "term_months": 12, "exit_clause": True},
        ],
    }],
    "invitees": [("bob", "consulted"), ("carol", "consulted"), ("dana", "consulted")],
    "mandates": {
        "alice": {
            "preferences": {"priorities": ["win rate", "speed"],
                            "red_lines": ["No price change that leaves existing accounts on a worse deal"],
                            "notes": ("I have to give the board a number on Friday. Nine of fourteen is not a "
                                      "coincidence, but I am not repricing the book twice in one year.")},
            "rules": ["Escalate any pricing change that touches existing contracts"],
            "escalation_thresholds": {"stakes_above": 150000},
        },
        "bob": {
            "preferences": {"priorities": ["margin", "predictability"],
                            "red_lines": ["No price below $22 without a support-cost model"],
                            "notes": ("Support is $11 a seat. At $19 we are running a charity with a login page, and "
                                      "the annual discount makes it worse in the only quarter that matters.")},
            "rules": ["Never approve a price without the margin it implies"],
            "escalation_thresholds": {"stakes_above": 100000},
        },
        "carol": {
            "preferences": {"priorities": ["contract risk", "regulatory risk"],
                            "red_lines": ["No annual discount offered before I have reviewed the terms"],
                            "notes": ("Sales is already quoting a 20% annual discount to close Q1 and nobody has sent "
                                      "me the terms. If that lands in a signed contract I own the fallout.")},
            "rules": ["Any discount that changes renewal terms needs review first"],
            "escalation_thresholds": {"stakes_above": 100000},
        },
        "dana": {
            "preferences": {"priorities": ["measurability", "single source of truth"],
                            "red_lines": ["No price change we cannot measure the win rate against"],
                            "notes": ("Last time we changed pricing nobody defined what winning looked like, so we "
                                      "argued about it for a quarter. I want the metric and the owner before we ship.")},
            "rules": ["Every pricing change ships with the number that proves it worked"],
            "escalation_thresholds": {"stakes_above": 100000},
        },
    },
}


BUILD = {
    "title": "Do we build the usage-metering service or buy one?",
    "objective": ("Finance reconciles customer usage from a spreadsheet and a cron job that has broken twice this "
                  "quarter. Building it ourselves is 180k and five months; buying is 165k a year and six weeks, but "
                  "the per-seat price climbs and the data leaves our environment. Shipping the current thing is free "
                  "and already costing us nine days a month."),
    "agenda": ["What the two failures last quarter actually cost",
               "Build, buy, or keep the current thing for one more quarter",
               "What has to be true before we can turn the old path off"],
    "format": "decision",
    "duration_minutes": 40,
    "constraints": [
        {"kind": "required_signoff", "label": "A vendor contract needs legal sign-off",
         "params": {"role": "legal", "applies_to": ["approval"]}},
        {"kind": "approval_above", "label": "Anything above $150k needs Alice", "params": {"amount": 150000}},
    ],
    "decisions": [{
        "title": "How do we meter customer usage from Q1?",
        "description": ("The spreadsheet and cron job behind usage billing broke twice last quarter and finance no "
                        "longer trusts the number. A build is 180k and five months of two engineers. The vendor "
                        "quotes 165k a year with six weeks to live, priced per seat, and usage data leaves our "
                        "environment. Keeping the current path costs nothing and is already costing nine days a "
                        "month of reconciliation."),
        "decision_type": "approval",
        "decider_id": "alice",
        "options": [
            {"id": "build", "label": "Build it in-house",
             "detail": ("180k fully loaded for two engineers over five months. We own it, it runs inside our own "
                        "environment, and the schema is ours to change. It lands after the board date I already "
                        "committed to, and the two people who would build it are the two who currently keep the "
                        "spreadsheet alive."),
             "amount": 180000, "term_months": 5, "exit_clause": True},
            {"id": "buy", "label": "Buy the vendor's metering service",
             "detail": ("165k a year, six weeks to live, priced per seat so the bill grows with headcount. Usage "
                        "data leaves our environment and lands in theirs. Twelve-month term, no break clause, and "
                        "their procurement review alone takes six weeks."),
             "amount": 165000, "term_months": 12, "exit_clause": False},
            {"id": "keep", "label": "Keep the spreadsheet for one more quarter",
             "detail": ("No spend, no migration, no decision this quarter. The cron job has broken twice in three "
                        "months and reconciliation took nine days last close. Nobody owns it, and nothing about it "
                        "is documented."),
             "amount": 0, "exit_clause": True},
        ],
    }],
    "invitees": [("bob", "consulted"), ("carol", "consulted"), ("dana", "consulted")],
    "mandates": {
        "alice": {
            "preferences": {"priorities": ["launch date", "control"],
                            "red_lines": ["No dependency I cannot cancel inside a quarter"],
                            "notes": ("I have already given the board a date for usage billing. A five-month build "
                                      "misses it, and a twelve-month licence with no break clause outlives the "
                                      "date I am being held to.")},
            "rules": ["Escalate any commitment above $150k"],
            "escalation_thresholds": {"stakes_above": 150000},
        },
        "bob": {
            "preferences": {"priorities": ["cost", "predictability"],
                            "red_lines": ["No annual licence above $150k without a break clause"],
                            "notes": ("Per-seat pricing is exactly how we got burned on the last three contracts. "
                                      "The headline is 165k and the bill is whatever headcount does next year.")},
            "rules": ["Never sign a per-seat contract without a cap"],
            "escalation_thresholds": {"stakes_above": 100000},
        },
        "carol": {
            "preferences": {"priorities": ["data residency", "contract risk"],
                            "red_lines": ["No customer usage data leaves our environment"],
                            "notes": ("The vendor's whole model is that the data sits with them. Their DPA is a "
                                      "standard one and our procurement review takes six weeks before I can even "
                                      "read it.")},
            "rules": ["Any processor holding customer data needs a completed review first"],
            "escalation_thresholds": {"stakes_above": 100000},
        },
        "dana": {
            "preferences": {"priorities": ["auditability", "single source of truth"],
                            "red_lines": ["No meter nobody can reconcile to the invoice"],
                            "notes": ("I reconcile revenue every month. Last quarter it took nine days because the "
                                      "cron job silently dropped a day of events and nobody noticed until the "
                                      "invoice did not match.")},
            "rules": ["Every number in a bill must trace to a record someone owns"],
            "escalation_thresholds": {"stakes_above": 100000},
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
    ap.add_argument("--only", choices=("incident", "northwind", "cap", "colo", "build", "price"), default=None,
                    help="create just one space instead of all three")
    a = ap.parse_args()

    base = a.app
    sessions: dict[str, Client] = {}
    for who in ("alice", "bob", "carol", "dana"):
        sessions[who] = Client(base).login(f"{who}@acme.example")
        print(f"signed in as {who}")

    plans = (("incident", INCIDENT, 90), ("northwind", EXCEPTION, 150), ("cap", CAP, 120),
             ("colo", COLO, 120), ("build", BUILD, 120), ("price", PRICE, 120))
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
