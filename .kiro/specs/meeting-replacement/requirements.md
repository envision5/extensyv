# Requirements: replace the whole meeting, not only the discussion

## Background

A meeting is more than the discussion. It has a setup (who, why, what is on the agenda), preparation (people form a
view), the conversation, and the follow-through (who does what next, and did it happen). Extensyv covers the
conversation well: the deliberation protocol, the card, the ledger. The code reviewed for this spec shows the other
parts are partial:

| Part of a meeting | Exists today | Gap |
|---|---|---|
| Setup | `create_extensyv` with title, objective, agenda, constraints, invitees, format; calendar suggestions and booking | The owner writes everything by hand. No import of an existing recurring meeting. |
| Preparation | `Mandate` form (`priorities`, `red_lines`, `notes`, `rules`, `escalation_thresholds`); document upload and keyword search; `conversation_prep` format; agents can look up similar past decisions | Nothing prepares the person before they write the mandate. A blank form is the first thing they see. |
| Being asked | `Card`, `Vote`, `CheckIn` (an agent asks its principal something the mandate does not cover); e-mail for cards; Slack and Teams chat cards with replies; org-level webhooks | No per-person channel choice, no urgency, no escalation, no delivery tracking, no WhatsApp, SMS, push or voice. A busy person who does not open the app misses a deadline. |
| What an agent may never do | The only hard rules are owner constraints on a decision (`constraints.py`) and "only people decide" | No list of reserved actions that a person owns and edits. |
| Follow-through | `ActionItem` (owner, due date, reminders, Jira/Linear/Asana sync, `proposed` state); `minutes`; `promote` (outcome to a decision); `live_meeting_requested` to a booked slot | Action items are a flat list. No dependencies, no steps other than "a human does a task", no templates, no stall handling, no link back to the decision that authorized the work. |

This spec adds four workstreams and orders them. It builds on what exists and does not replace it.

## Terms

- **Ping**: one request for a person's attention. A card, a vote, a check-in, an input request, a reserved-action
  approval or a blocked flow step. A ping has a respond-by time.
- **Channel**: a way to reach a person: in-app, e-mail, Slack, Teams, push, WhatsApp, SMS, voice call.
- **Reserved action**: a class of action that software never performs on its own. A person does it, or a person
  explicitly authorizes it, every time.
- **Flow**: the ordered set of steps that follows an Extensyv: some steps wait for others. (Not the hash chain of the ledger, which stays in `services/chain.py`.)
- **Prep session**: the guided preparation one invitee does before locking a mandate.

## Workstream A: set up the meeting from intent

User stories

1. As an owner, I want to describe the meeting in a sentence, or point at a calendar event or a pasted e-mail thread,
   and get a proposed format, agenda, decisions with options, invitees with authority levels and a deadline, so that
   setup takes a minute.
2. As an owner, I want to convert a recurring meeting from my calendar into a recurring Extensyv, so that I do not
   start from zero every week.

Acceptance criteria

A1. WHEN an owner submits an intent, THE SYSTEM SHALL return a draft Extensyv and create nothing until the owner accepts.
A2. THE draft SHALL mark every constraint the assistant suggests as `suggested`. A suggested constraint SHALL have no
    effect until the owner accepts it, and an accepted one SHALL be enforced exactly like one the owner typed.
A3. THE assistant SHALL only propose invitees who are active members of the organization or existing guests.
A4. WHEN the intent describes a conversation that depends on live interaction (a 1:1, feedback, conflict, an external
    negotiation), THE assistant SHALL recommend a live meeting with a prepared agenda, and SHALL NOT propose agent
    deliberation for it.
A5. WHEN a recurring calendar event is converted, THE SYSTEM SHALL read the calendar with the owner's own connection
    and only the fields needed (title, description, attendees, recurrence).
A6. THE owner SHALL be able to save any accepted draft as an organization template.

## Workstream B: prepare each person before they set their mandate

User stories

1. As an invitee, I want my agent to read the meeting's intent, my role and the material I can already see, and tell me
   what I should think about, so that my mandate is informed.
2. As an invitee, I want to answer in the form I prefer: a step-by-step form, a chat, or a spoken conversation.
3. As an invitee, I want to see exactly what my agent will argue before I lock it, and test it on cases.

Acceptance criteria

B1. WHEN a person is invited to an Extensyv, THE SYSTEM SHALL offer a prep session. Prep SHALL be optional. A person MAY
    skip it and fill in the mandate form directly, as today.
B2. THE prep agent SHALL use: the Extensyv's objective, agenda, decisions and options; the person's membership role,
    functional roles, title and authority level in this Extensyv; documents the person is allowed to see; similar past
    decisions in the organization; and sources the person has connected and opted into for this Extensyv.
B3. THE prep agent SHALL ask the person whether other notes, e-mails or documents should be added, and SHALL list every
    source it used so the person can remove any of them.
B4. Connected mailboxes SHALL be read-only, used only for the Extensyv's prep, and only after the person opts in for
    that Extensyv. THE SYSTEM SHALL NOT store message bodies beyond the prep session.
B5. THE prep session SHALL support three modes (form, chat, voice) over one question plan. A person MAY switch mode
    midway and keep their answers.
B6. THE prep agent SHALL produce a draft mandate. Each field SHALL carry its origin: `stated` (the person said it),
    `inferred` (derived from a source the person can see) or `suggested` (the agent's proposal). Only `stated` fields
    and fields the person explicitly accepted SHALL be written to the mandate.
B7. BEFORE locking, THE SYSTEM SHALL show a readback of the mandate in plain language and at least three scenario
    tests (for example: "A vendor offers the lowest price with a 36-month term. Your agent would: ...").
B8. THE prep agent SHALL NOT lock a mandate, change a locked mandate or write a mandate without the person's explicit
    confirmation.
B9. THE questions SHALL be neutral. A test SHALL fail if a question contains a recommendation toward one option.
B10. THE briefing, the answers and the transcript SHALL be visible only to the person. The owner and other invitees
     SHALL see only that prep happened (`prep_status`: none, started, done) and the mode.
B11. Voice transcripts SHALL be sealed with the person's key (`crypto.seal`) so erasure shreds them. Audio SHALL NOT
     be stored unless the organization enables it, and the person SHALL be told before the call starts.
B12. THE ledger SHALL record `mandate_prepared` with the mode, the number of questions and the number of sources, and
     no content (the existing rule: mandate content stays private).
B13. WHEN a person has not locked a mandate and the start time is near, THE SYSTEM SHALL ping them through their
     escalation ladder (workstream C).

## Workstream C: reach the person, only when needed

User stories

1. As a busy person, I want to be asked on the channel I actually watch, so that I do not miss a time-sensitive request.
2. As a person, I want to decide how I am notified, and change it at any time.
3. As a person, I want my agent to ask me only when it truly cannot or should not decide.

Acceptance criteria

C1. THE SYSTEM SHALL create a Ping for each request for a person's attention: `decision_card`, `vote`, `checkin`,
    `input_request`, `reserved_approval`, `flow_step`, `mandate_needed`, `live_session`.
C2. THE SYSTEM SHALL raise a ping only when (a) the person is the decider or a voter, (b) the agent has no mandate
    coverage for a question and no safe default (the existing check-in rule), (c) a reserved action needs the person,
    (d) a flow step is assigned to the person, or (e) the owner asked for input. Everything else stays in the room.
C3. EACH ping SHALL have `respond_by` (from the decision deadline, the voting deadline, the check-in wait, the step due
    date) and an urgency derived from the time left.
C4. A person SHALL configure, per ping kind and per urgency: which channels to use, in what order, how long to wait
    on each before the next (the ladder), quiet hours and time zone, and a pause for one Extensyv or a time range.
C5. A person SHALL be able to link, verify, unlink and re-prioritize channels at any time. A new channel SHALL be
    usable only after verification (a code sent to it).
C6. Each channel SHALL have privileges the person sets and can revoke at once: `notify` (title and link only),
    `reply` (answer in the channel), `authorize` (complete a reserved approval in the channel). A new channel SHALL
    start with `notify` only.
C7. Content sent to a channel SHALL follow the channel's level. External messaging channels (WhatsApp, SMS, voice)
    SHALL carry a title, the deadline and a single-use link, and SHALL NOT carry mandate content or notes.
C8. WHEN a decision is answered inside a channel, THE card the person saw there SHALL be the full card (options,
    recommendation or "No consensus", and the strongest objection), and THE ledger SHALL record the channel and the hash of
    what was rendered, in addition to the existing card snapshot.
C9. THE SYSTEM SHALL track each delivery (`queued`, `sent`, `delivered`, `seen`, `failed`) and climb the ladder when a
    ping is not acknowledged in time. A final rung that fails SHALL tell the owner, and SHALL be shown in the room.
C10. Low-urgency pings SHALL be batched into a digest at the time the person chose. A ping within its last 20% of
     time SHALL never be batched.
C11. EVERY change to a person's channels, privileges or ladder SHALL write an audit event and apply to pings not yet
     sent.
C12. A channel provider SHALL be an extension behind one interface (send, parse inbound, verify identity, capabilities),
     so adding a provider adds no change to the orchestrator.
C13. Inbound replies SHALL be authenticated (signature or token), mapped to a person through a verified link, and
     checked by the same authority code as the web app (`cards.respond`).

## Workstream D: the reserved-actions list

User stories

1. As a person, I want a list of what my agent and the system must never do without me, and I want to add to it and
   remove my additions whenever I like.
2. As an organization admin, I want to add organization-wide reserved actions people cannot remove.

Acceptance criteria

D1. THE SYSTEM SHALL ship a registry of action classes. The first set: `decide`, `vote`, `change_mandate`,
    `lock_or_unlock_mandate`, `authorize_payment`, `approve_spend`, `sign_document`, `commit_contract_terms`,
    `send_external_message`, `share_confidential_externally`, `grant_access`, `delete_data`,
    `personnel_action`, `legal_or_regulatory_filing`, `production_change`.
D2. THE list SHALL have three tiers: `floor` (shipped, cannot be removed by anyone: `decide`, `vote`, `change_mandate`,
    `lock_or_unlock_mandate`), `org` (an admin adds or removes), `personal` (the person adds or removes).
    The effective list for a person is the union of all three. A new organization is seeded with every other registry
    class as an `org` entry, so the shipped list is on from the first day, and only an admin can relax it (audited).
D3. EVERY capability that can change the world (a flow step kind, an MCP tool that writes, an integration call)
    SHALL declare its action classes in code. THE gate `reserved.check(principal, classes)` SHALL run before it
    executes.
D4. A capability with no declared classes SHALL be refused. There is no default-allow.
D5. WHEN the gate matches a reserved class, THE SYSTEM SHALL NOT execute. It SHALL create a `reserved_approval` ping
    for the responsible person, with the exact step and parameters, and hold the step.
D6. THE gate SHALL support two outcomes per class: `human_does` (a person performs it outside Extensyv and marks it
    done with a note; used for `sign_document` and `authorize_payment`) and `human_authorizes` (a person approves
    the exact step, then the system performs it with an integration; used for `send_external_message`).
    The class decides which outcomes are allowed. `sign_document` and `authorize_payment` allow only `human_does`.
D7. A person SHALL add personal entries by choosing a class or writing a rule in words. A rule in words SHALL be
    evaluated by the neutral judge (as `rule` constraints are) and SHALL be labeled "judged" in the UI. A chosen class
    SHALL be labeled "enforced".
D8. WHEN a person removes a personal entry, THE SYSTEM SHALL apply it to steps not yet started. A step already held
    for approval SHALL stay held until a person releases it.
D9. EVERY add, remove and gate decision SHALL be audited, and gate decisions on a flow step SHALL be in the ledger.
D10. THE floor tier SHALL be covered by tests that fail if any entry is removed, or if a code path can close a decision
     without a human response.

## Workstream E: Flows, the follow-through after an Extensyv

User stories

1. As an owner, I want the work that follows a decision to be created, ordered, assigned and tracked, so that the meeting's
   outcome actually happens.
2. As a participant, I want one place to see what is waiting on me and what I am waiting on.
3. As an auditor, I want every step tied to the decision that authorized it.

Acceptance criteria

E1. WHEN a decision closes as `decided`, or a format outcome is approved, or an Extensyv closes, THE SYSTEM SHALL propose a
    flow from the best matching template plus anything the decision's terms require. The hook handler SHALL only insert rows.
E2. A flow SHALL be a directed acyclic graph of steps. THE SYSTEM SHALL reject a cycle, an unknown dependency and a
    step kind that is not registered.
E3. A step SHALL start only when all steps it depends on are `done`. A step MAY use the output of the steps it depends on.
E4. Step kinds in the first release: `action_item`, `draft_document`, `notify`, `calendar_event`, `tracker_ticket`,
    `publish_minutes`, `wait` (for a time or an event), `approval` (a human gate), `check` (verify an outcome), `webhook`,
    `spawn_extensyv` (open a follow-up Extensyv, for example a 30-day review).
E5. A proposed flow SHALL not run until the owner (or the decider, when the template says so) accepts it. Templates
    MAY mark step kinds as auto-accepted only when none of them touches a reserved class.
E6. THE executor SHALL claim a ready step with a conditional update, run it once per attempt, and be safe on several
    workers. External calls SHALL carry an idempotency key.
E7. A failing step SHALL retry with backoff up to a limit, then become `failed`, block its dependents and ping the owner
    with the choices retry, skip, reassign and cancel the flow.
E8. A human step that stays unanswered past its due time SHALL climb the person's ladder and then tell the owner.
E9. A step that carries an amount or term SHALL be checked against the Extensyv's owner constraints before it runs.
E10. THE ledger SHALL record `flow_proposed`, `flow_accepted`, `flow_step_started`, `flow_step_done`,
     `flow_step_failed`, `flow_step_held`, `flow_step_released`, `flow_cancelled`, each with the hash of the
     `decision_made` (or outcome approval) event that authorized the flow.
E11. Steps that mirror to Jira, Linear or Asana SHALL use the existing tracker sync. A tracker status change that
     completes the ticket SHALL complete the step.
E12. A person SHALL see "waiting on me" and "I am waiting on" across all Extensyvs, and the owner SHALL see each flow as
     a graph with the state of every step.
E13. THE Insights screen SHALL report, per template and per team, the share of flows finished, the time from decision
     to the last step, and the steps most often late.
E14. Existing `ActionItem` rows and APIs SHALL keep working. A flow's `action_item` step SHALL create an `ActionItem`.

## Cross-cutting

X1. EVERY new tenant table SHALL have `org_id`, an RLS policy and grants, in the same migration (0005).
X2. User-facing strings SHALL exist in `locales/en` and `locales/es`.
X3. Free text a person writes SHALL be sealed with their key.
X4. A model that cannot produce valid output SHALL abstain and the person SHALL be told. There is no silent fallback.

## Out of scope for this spec

- Federation between organizations (an external party with their own agent).
- Real-time meeting transcription of a live call.
- An agent that executes payments, signatures or filings. These are reserved and stay with people.
- Delegating a decision to another person ("deputy decider"). Recorded as an open decision in `design.md`.
