"""Built-in flow templates and the rule that picks one for a decision or an approved outcome.
A step is `{key, kind, title, params, depends_on, owner, due_days, locked}`.
  owner   "owner" (the Extensyv owner), "decider", "participants", "role:<functional role>", or a user id.
  locked  the proposer may not remove this step (for example legal review).
  params  may hold `{{decision.option.amount}}`-style placeholders. `steps.<key>.<field>` placeholders are filled when
          the step runs, from the output of a step it depends on.
A trigger lists what must all be true: `format`, `decision_type`, `outcome_kind` (any of), `keywords` (any appears in the
decision title), `has_amount` (the chosen option carries an amount). The template with the most satisfied criteria wins.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any
@dataclass(frozen=True)
class Template:
    key: str
    name: str
    trigger: dict[str, Any] = field(default_factory=dict)
    steps: tuple[dict[str, Any], ...] = ()
    accept_policy: str = "owner"
def S(key: str, kind: str, title: str, *, params: dict | None = None, depends_on: tuple[str, ...] = (),
      owner: str = "owner", due_days: float = 7, locked: bool = False) -> dict[str, Any]:
    return {"key": key, "kind": kind, "title": title, "params": params or {}, "depends_on": list(depends_on),
            "owner": owner, "due_days": due_days, "locked": locked}
ANNOUNCE = S("announce", "notify", "Tell everyone what was decided", params={
    "to": ["participants"], "subject": "Decided: {{decision.title}}",
    "body": "{{decision.title}}\n\nOutcome: {{decision.option.label}}\n\n{{steps.summary.body}}"},
    depends_on=("summary",))
SUMMARY = S("summary", "draft_document", "Write up the decision", params={
    "purpose": "A short summary of what was decided, why, and what happens next."}, due_days=1)
BUILT_IN: tuple[Template, ...] = (
    Template("generic_decision", "Follow-through for a decision", {}, (
        SUMMARY, ANNOUNCE,
        S("carry_out", "action_item", "Carry out: {{decision.option.label}}", params={
            "detail": "Decided: {{decision.option.label}}. See the decision record for the reasons."},
          depends_on=("announce",), owner="decider", due_days=14),
        S("settle", "wait", "Let it run", params={"days": 30}, depends_on=("carry_out",)),
        S("review", "check", "Did this turn out as intended?", params={
            "question": "Did \"{{decision.title}}\" turn out as intended?"}, depends_on=("settle",), owner="decider",
          due_days=7),
    ), "auto_safe"),
    Template("vendor_approval", "Vendor or contract approval", {"decision_type": ["approval", "resource"],
                                                             "has_amount": True}, (
        SUMMARY,
        S("legal", "approval", "Legal reviews the terms", params={"role": "legal", "reserved_class":
                                                                "commit_contract_terms"},
          depends_on=("summary",), owner="role:legal", due_days=5, locked=True),
        S("po", "action_item", "Issue the purchase order", params={"reserved_class": "authorize_payment", "detail":
                                                                "Amount per year: {{decision.option.amount}}"},
          depends_on=("legal",), owner="role:procurement", due_days=7),
        S("sign", "action_item", "Sign the agreement", params={"reserved_class": "sign_document"},
          depends_on=("legal", "po"), owner="decider", due_days=10, locked=True),
        S("vendor_note", "draft_document", "Draft the note to the vendor", params={
            "purpose": "A short, courteous note telling the vendor we are proceeding, with next steps."},
          depends_on=("sign",), due_days=2),
        S("tell_vendor", "action_item", "Send the note to the vendor", params={
            "reserved_class": "send_external_message", "detail": "{{steps.vendor_note.body}}"},
          depends_on=("vendor_note",), owner="owner", due_days=3),
        ANNOUNCE,
        S("onboarding", "tracker_ticket", "Onboarding: {{decision.option.label}}", depends_on=("sign",),
          due_days=14),
        S("kickoff", "calendar_event", "Kick-off meeting", params={"minutes": 30, "in_days": 7},
          depends_on=("tell_vendor",), due_days=7),
        S("quiet", "wait", "Let the first quarter pass", params={"days": 90}, depends_on=("kickoff",)),
        S("review", "spawn_extensyv", "Open the 90-day review", params={
            "title": "90-day review: {{decision.title}}", "objective": "Is \"{{decision.option.label}}\" delivering?",
            "in_days": 0}, depends_on=("quiet",)),
    )),
    Template("budget_approval", "Budget or spend approval", {"keywords": ["budget", "spend", "purchase", "funding"]}, (
        SUMMARY,
        S("approve_spend", "action_item", "Approve the spend in the finance system", params={
            "reserved_class": "approve_spend"}, depends_on=("summary",), owner="decider", due_days=3),
        S("release", "action_item", "Release the funds", params={"reserved_class": "authorize_payment"},
          depends_on=("approve_spend",), owner="role:finance", due_days=7),
        ANNOUNCE,
    )),
    Template("hiring_or_people", "A decision about a person", {"keywords": ["hire", "hiring", "offer", "promot",
                                                                        "terminat", "layoff", "compensation"]}, (
        S("record", "action_item", "Record the decision with HR", params={"reserved_class": "personnel_action"},
          owner="decider", due_days=3, locked=True),
        S("tell_person", "action_item", "Talk to the person", params={"detail": "This conversation is held by a person."},
          depends_on=("record",), owner="decider", due_days=5, locked=True),
    )),
    Template("policy_adoption", "Adopting a policy or resolution", {"keywords": ["policy", "resolution", "charter", "bylaw",
                                                                 "ratify", "adopt"]}, (
        SUMMARY,
        S("sign", "signature", "Sign the resolution: {{decision.title}}", params={
            "body": "{{decision.title}}\n\nOutcome: {{decision.option.label}}\n\n{{steps.summary.body}}",
            "signers": ["decider"]}, depends_on=("summary",), owner="decider", due_days=7, locked=True),
        S("announce", "notify", "Tell everyone what was adopted", params={
            "to": ["participants"], "subject": "Adopted: {{decision.title}}",
            "body": "{{decision.title}} was adopted and signed.\n\nOutcome: {{decision.option.label}}"},
          depends_on=("sign",)),
    )),
    Template("project_kickoff", "Launch or kick off work", {"keywords": ["launch", "project", "kickoff", "initiative",
                                                                      "rollout"]}, (
        SUMMARY, ANNOUNCE,
        S("ticket", "tracker_ticket", "Plan: {{decision.option.label}}", depends_on=("announce",), due_days=7),
        S("kickoff", "calendar_event", "Kick-off meeting", params={"minutes": 30, "in_days": 3},
          depends_on=("announce",), due_days=7),
    ), "auto_safe"),
    Template("incident_followup", "Incident follow-up", {"format": ["incident"]}, (
        S("postmortem", "draft_document", "Draft the post-incident review", params={
            "purpose": "A blameless review: what happened, what was decided, what to change."}, due_days=1),
        S("ticket", "tracker_ticket", "Fix: {{decision.option.label}}", depends_on=("postmortem",), due_days=5),
        S("announce", "notify", "Tell everyone what was decided", params={
            "to": ["participants"], "subject": "Incident decision: {{decision.title}}",
            "body": "{{steps.postmortem.body}}"}, depends_on=("postmortem",)),
        S("review", "spawn_extensyv", "Review the fix in two weeks", params={
            "title": "Incident review: {{decision.title}}", "objective": "Did the fix hold?", "in_days": 14},
          depends_on=("announce",)),
    ), "auto_safe"),
    Template("learning_followup", "Follow-through for a learning session", {"outcome_kind": ["learning"]}, (
        S("minutes", "publish_minutes", "File the minutes and results", params={"visibility": "extensyv"}),
        S("announce", "notify", "Share the results", params={
            "to": ["participants"], "subject": "Results: {{extensyv.title}}",
            "body": "The results of \"{{extensyv.title}}\" were approved. Certificates are on each learner's course page."},
          depends_on=("minutes",)),
        S("settle", "wait", "Let the learning settle", params={"days": 60}, depends_on=("announce",)),
        S("refresher", "check", "Does anyone need a refresher?", params={
            "question": "Does anyone who took \"{{extensyv.title}}\" need a refresher?"}, depends_on=("settle",),
          due_days=7),
    ), "auto_safe"),
    Template("outcome_followup", "Follow-through for a meeting outcome",
             {"outcome_kind": ["shortlist", "digest", "ranking", "alignment", "retro", "agenda"]}, (
        S("minutes", "publish_minutes", "File the minutes", params={"visibility": "extensyv"}),
        S("announce", "notify", "Share the outcome", params={
            "to": ["participants"], "subject": "Outcome: {{extensyv.title}}",
            "body": "The outcome of \"{{extensyv.title}}\" was approved. The minutes are in the Extensyv library."},
          depends_on=("minutes",)),
        S("act", "action_item", "Act on the outcome", params={"detail": "See the approved outcome of \"{{extensyv.title}}\"."},
          depends_on=("announce",), owner="owner", due_days=7),
    ), "auto_safe"),
)
def by_key(key: str) -> Template | None:
    return next((t for t in BUILT_IN if t.key == key), None)
def _score(trigger: dict[str, Any], facts: dict[str, Any]) -> int | None:
    """Number of satisfied criteria, or None when any criterion fails."""
    score = 0
    for k, want in trigger.items():
        if k == "has_amount":
            if bool(want) != bool(facts.get("has_amount")):
                return None
        elif k == "keywords":
            title = str(facts.get("title") or "").lower()
            if not any(w in title for w in want):
                return None
            score += 2  # a keyword is the most specific signal
        else:
            if facts.get(k) not in want:
                return None
        score += 1
    return score
def choose(facts: dict[str, Any], org_templates: list[Any] | None = None) -> tuple[str, str, list[dict], str]:
    """(key, name, steps, accept_policy). `facts`: format, decision_type, outcome_kind, title, has_amount.
    Organization templates win ties, then the more specific template wins."""
    best: tuple[int, int, str, str, list[dict], str] | None = None
    for t in org_templates or []:
        sc = _score(t.trigger or {}, facts)
        if sc is not None and t.active:
            cand = (sc, 1, t.key, t.name, [dict(s) for s in t.steps], t.accept_policy)
            best = cand if best is None or cand[:2] > best[:2] else best
    for t in BUILT_IN:
        sc = _score(t.trigger, facts)
        if sc is not None:
            cand = (sc, 0, t.key, t.name, [dict(s) for s in t.steps], t.accept_policy)
            best = cand if best is None or cand[:2] > best[:2] else best
    assert best is not None  # generic_decision has an empty trigger and always matches decisions
    return best[2], best[3], best[4], best[5]
