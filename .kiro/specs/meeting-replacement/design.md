# Design: replace the whole meeting

## The lifecycle this adds to

```
 SETUP            PREP               DELIBERATE          ASKED               FOLLOW-THROUGH
 intent ->        per invitee:       exists today        Ping on the         Flow: steps with
 draft Extensyv     briefing,          (R0-R4, card,       person's channel,   dependencies,
 (A)              interview,         ledger)             ladder, reserved    human gates,
                  readback, lock (B)                     list (C, D)         integrations (E)
```

The orchestrator and the five promises do not move. Each workstream attaches through a seam that already exists.

| Workstream | Seam it uses | New package |
|---|---|---|
| A Setup assistant | `services/extensyvs.create_extensyv`, `integrations/calendar.py` | `agents/setup.py` (a station), `api/setup_api.py` |
| B Prep | `Mandate`, `knowledge.search`, harness MCP, `similar decisions` tool | `app/prep/`, `agents/prep.py`, `llm/speech.py` |
| C Pings and channels | `hooks` (`card_created`, `checkin_created`, ...), `notify`, `webhooks`, `integrations/chat.py`, `integrations/jobs.py` | `app/pings/` |
| D Reserved actions | `constraints.py` pattern (code, not prompt), `authority.py` | `app/reserved/` |
| E Flows | `hooks` (`decision_closed`, `extensyv_closed`, `outcome_ready`), `actions.py`, `integrations/sync.py`, `booking.py`, `minutes.py`, `promote.py` | `app/flows/` |

The new code goes in packages named for the concept, not into `services/chain.py` (the hash chain) so that the
`chain-guard` hook and the tamper-evidence tests stay scoped to what they protect.

## D. Reserved actions (build first: C and E depend on it)

### Registry in code

```python
# app/reserved/registry.py
class ActionClass(BaseModel):
    id: str                       # "authorize_payment"
    label_key: str                # i18n key
    modes: tuple[Literal["human_does", "human_authorizes"], ...]
    tier_floor: bool = False      # cannot be removed from anyone's list

REGISTRY = {c.id: c for c in [...]}   # the classes listed in requirements D1
```

### The gate

```python
# app/reserved/gate.py
def check(principal_id: str, org_id: str, classes: Sequence[str]) -> GateResult:
    """Allowed, or Held(classes, mode). Unknown class or an empty `classes` raises UndeclaredCapability."""
```

- Every flow step kind registers `(kind, classes, handler)`. Registration with an empty class tuple fails at import.
  A test enumerates the step registry and the MCP tool table and fails on any entry without declared classes.
- The executor calls `gate.check` before running a handler. A `Held` result sets the step to `held` and creates a
  `reserved_approval` ping. There is no path from `held` to `running` except a person's release.
- Effective list = floor tier (code) + org rows + personal rows, read at check time. Removing a personal row
  changes later checks, never a decision already made.

### Free-text entries

A person can write "never commit us to anything with exclusivity". That cannot be matched by code. It is stored as a
`rule` entry, evaluated at step time by the neutral judge that already evaluates `rule` constraints, and shown as
"judged". The UI says what each label means: "enforced" is code, "judged" is a model's reading. This is the same split
`constraints.py` documents between hard and `rule` constraints.

### Table

```
reserved_entries
  id, org_id, tier (org|personal), user_id (null for org), effect (require|relax), class_id (null for a rule),
  rule_text (org rule in words), rule_sealed (personal rule in words, sealed with the author's key),
  created_by, created_at, removed_at, removed_by
```

Shipped classes are on by default and need no rows. An admin who relaxes one writes an `org` entry with `effect=relax`;
reinstating removes it. This keeps new classes on for everyone when a release adds them, and means no seeding step.

Entries are soft-deleted so the audit trail can show what was in force at any past time.

### Two outcomes

| Class | `human_does` | `human_authorizes` |
|---|---|---|
| `authorize_payment`, `sign_document` | yes (a task with proof note) | no |
| `send_external_message`, `commit_contract_terms`, `grant_access` | yes | yes (person approves exact payload, system sends) |
| `decide`, `vote`, `change_mandate`, `lock_or_unlock_mandate` | only through the existing card, vote and mandate paths | no |

## C. Pings and channels

### Model

```
pings            id, org_id, user_id, kind, ref_type, ref_id, urgency, respond_by, status
                 (pending|acknowledged|answered|expired|escalated_to_owner), content_hash, created_at, answered_at
ping_deliveries  id, ping_id, channel_id, rung, status (queued|sent|delivered|seen|failed), provider_ref,
                 rendered_hash, sent_at, delivered_at, seen_at, last_error
notification_channels
                 id, org_id, user_id, kind, address_sealed, verified_at, status,
                 privileges {notify, reply, authorize}, assurance (low|medium|high), priority
notification_prefs
                 org_id, user_id, timezone, quiet_hours, per_kind {kind: {urgency: ladder}}, digest_at, paused_until
```

`Card`, `CheckIn` and `Vote` stay the source of truth. A ping points at them. The existing hooks
`card_created` and `checkin_created` gain a second subscriber, `pings.on_card_created`, which creates the ping.
`integrations/chat.py` keeps its own subscriber during migration and is moved behind the channel interface in
phase 3, so Slack and Teams do not regress.

### Ladder

A ladder is an ordered list of rungs: `{channel, wait_minutes}` with the last rung `{owner_notice}`.

```
urgency high  (<2h left):  push 0m -> whatsapp 5m -> sms 10m -> voice call 15m -> notice to owner
urgency normal(<24h):      in-app+email 0m -> slack 60m -> whatsapp 180m -> notice to owner
urgency low:               digest at the person's chosen time
```

Defaults ship per urgency. A person edits them. `wait_minutes` is capped to a fraction of the time left so a short
deadline cannot be consumed by long waits. The scheduler tick (`runner._loop`) calls `pings.advance()`, which claims due
rungs with a conditional update, the pattern in `integrations/jobs.py` and `notify.py`.

### Channel interface

```python
class Channel(Protocol):
    kind: str
    capabilities: Capabilities            # supports_buttons, supports_reply, delivery_receipts, max_chars
    async def send(self, link: ChannelLink, msg: PingMessage) -> SendResult: ...
    def parse_inbound(self, request) -> InboundReply | None: ...      # verifies the signature or token
    async def verify_start(self, link) -> None: ...                    # sends the code
```

First release channels: in-app and e-mail (exist), Slack and Teams (exist, moved behind the interface), web push.
Second release: WhatsApp (Business Cloud API, approved templates outside the 24 hour window), SMS (a provider with
signed webhooks), voice call (STT/TTS, see B). Each provider is an extension: connection settings under
`IntegrationConnection`, the personal link under `notification_channels`.

### Replying in a channel

A reply is a person deciding, so the existing promise applies: the decider sees the exact card.

1. The channel message for a `decision_card` ping renders the same fields as the web card: options, the
   recommendation (or "No consensus" on a disagreement card) and the strongest objection. If it does not fit
   (SMS), the channel gets a single-use link and `reply` is not offered on that channel for decisions.
2. The reply is authenticated by the provider's signature, mapped through the verified link, and passed to
   `cards.respond()`. Authority checks are unchanged.
3. The ledger event adds `channel`, `assurance` and `rendered_hash` to the card snapshot already stored.
4. `authorize` (reserved approvals) is offered only on `assurance=high` channels (signed Slack/Teams identity, push
   with device binding). WhatsApp and SMS are `medium` and `low`: they can answer a card if the person allowed `reply`,
   and they can never complete a reserved approval.

### When to ping at all

The rule is in code in one function, `pings.needed(kind, ctx)`. It returns false for anything an agent can settle
inside its mandate. The existing check-in path already follows this rule: a check-in is created only when the mandate has
no coverage, and it carries a default answer if nobody responds by `wait_until`.
This workstream adds the other four kinds. The model never decides whether to ping a person about a reserved class.
The gate does.

### Digest and fatigue

Low-urgency pings collect into one digest per person at their chosen time. A ping in the last 20% of its time cannot
be digested. A person with `paused_until` set receives nothing except pings that would otherwise expire, which are
escalated to the owner instead of the person.

## B. Prep session

### Flow

```
invited -> prep offered -> context gathered -> question plan -> interview (form | chat | voice)
        -> draft mandate (+ origin per field) -> readback + scenario tests -> person confirms -> person locks
```

### Context gathering

The prep agent is a harness run (`AGENT_ENGINE=harness`) with its own MCP tool set, scoped to one person and one
Extensyv by a token like `agent_token.py`. Tools are read-only:

| Tool | Reads |
|---|---|
| `extensyv_brief` | objective, agenda, decisions, options, owner constraints (as every invitee sees them) |
| `my_role` | membership role, functional roles, title, authority level in this Extensyv |
| `org_context` | reporting line and groups from SCIM/membership, teammates in the Extensyv |
| `search_documents` | documents the person may see (`knowledge.access_predicate`) |
| `similar_decisions` | how the organization decided similar questions (exists) |
| `my_sources` | the person's opted-in connections: files (Drive, SharePoint), calendar, and, in release 2, mail |
| `ask_user` | puts a question in front of the person and returns the answer |

Mail is a new read-only connector under the Google and Microsoft providers. Scopes are separate from the sign-in
scopes and granted per person. Message bodies are read into the session's working memory and not stored. What is
stored is the list of source ids and the person's answers.

### Output

```
prep_sessions   id, org_id, extensyv_id, user_id, mode, status, question_plan,
                briefing_sealed, answers_sealed, draft_mandate_sealed, sources (ids and titles only),
                started_at, confirmed_at
```

The draft is a `MandateIn` plus an `origin` per field. Writing it to the mandate goes through the existing
`PUT /api/extensyvs/{id}/mandates/me`, called by the person's confirmation in the UI. The prep agent has no token for that
route and none for `lock`.

### Readback and scenario tests

After the interview, a second station produces: a plain-language summary of what the agent will argue and where it will
refuse, and N scenarios built from the Extensyv's real options plus edge cases ("the best option exceeds your red line by
10%"). For each scenario the agent states what it would do. The person marks each right or wrong. A wrong mark reopens the
related question. The marks are kept in the session, not in the ledger.

### Interview modes

All three read from one `question_plan` (ordered, each with a purpose, a type and a skip condition).

- **Form**: the plan rendered as steps. Each step shows the agent's suggestion and the source it came from.
- **Chat**: the plan as a conversation. The agent may ask a follow-up and must return to the plan.
- **Voice**: STT and TTS behind `llm/speech.py` (`SpeechProvider`: `transcribe(stream)`, `synthesize(text)`), configured
  per organization like `llm_config.py`. First release is in-browser (WebRTC or WebSocket audio on the existing `/ws`
  path), push-to-talk and barge-in. Phone call delivery (the agent calls the person) comes after the SMS and
  WhatsApp channels exist, because it needs the same provider and consent work. The transcript is what the agent works
  from. Audio is not kept by default.

### Guard rails

- Neutral questions: a test feeds each question template through a check that rejects wording that names a preferred
  option. This extends the existing prompt tests (`prompt-guard` hook).
- The owner and invitees cannot read a person's briefing or answers. Row access in `prep` services requires the person's
  own id. RLS covers the table.
- If the model cannot produce a valid plan, the person gets the plain form with a note that the assistant was not
  available. This is a different surface from deliberation, but it is still told, not silent.

## A. Setup assistant

A station that takes `{intent_text, calendar_event?, pasted_thread?}` and returns an `ExtensyvDraft` (the schema
`create_extensyv` already accepts, plus `suggested` flags). The draft goes to the existing creation form, pre-filled. A
classifier branch implements A4: if the intent is relational, the draft is a `conversation_prep` Extensyv plus a
recommendation to schedule the live part (the existing `live_meeting_requested` route).

Recurring conversion: `integrations/calendar.py` already lists events. A new endpoint takes an event series id and
returns the draft plus a recurrence rule. The first Extensyv is created on acceptance, and a scheduler duty creates the next
one the day before its start, copying agenda and invitees and leaving mandates unlocked (people re-confirm each time).

## E. Flows

### Model

```
flow_templates  id, org_id, name, trigger {format, decision_type, outcome_kind}, steps (JSON), accept_policy
flows           id, org_id, extensyv_id, decision_id, template_id, status
                 (proposed|active|blocked|done|cancelled), anchor_event_hash, proposed_by, accepted_by, created_at
flow_steps      id, flow_id, org_id, key, kind, params, depends_on [keys], owner_id, due, status
                 (pending|ready|running|held|awaiting_human|done|failed|skipped|cancelled),
                 attempts, run_after, idempotency_key, output_sealed, last_error, started_at, finished_at
```

`anchor_event_hash` is the `hash` of the `decision_made` ledger event (or the outcome-approved event). Every flow
event in the ledger repeats it, so a reader can follow a step back to the decision that authorized it.

### Creating a flow

1. A hook subscriber on `decision_closed` (outcome `decided`), `outcome_ready` after approval and `extensyv_closed` inserts a
   `flow_proposal` job row and returns. (Hooks are synchronous and must not raise.)
2. The scheduler runs the job: pick the template by trigger, then run a **FlowProposer** station that reads the decision, the
   chosen option's terms (`Commitment.terms`), constraints, linked documents and the template, and returns steps to add,
   remove or reassign. The proposer can only use registered step kinds.
3. The result is validated (acyclic, kinds known, owners are members, amounts within constraints) and saved as `proposed`.
   The owner (or decider) is pinged with the flow as a card-like view: accept, edit, reject.
4. On accept the flow becomes `active`, steps with no dependencies become `ready`.

### Executing a flow

`flows.tick()` runs in the scheduler loop. It:

1. Promotes `pending` steps whose dependencies are `done` to `ready`.
2. Claims `ready` steps with a conditional update (as `integration_jobs` does), and for each runs
   `gate.check` then constraints check, then the handler.
3. Records output, marks `done`, and repeats promotion for dependents in the same tick.
4. On failure, applies the retry policy, then `failed`, `flow.status = blocked` and pings the owner.

Handlers are at-least-once, so each takes an idempotency key (`flow_id:step_key:attempt_group`) and external handlers
pass it to the provider when the provider supports it, and check for an existing artifact when it does not. Rollback
is not automatic. A failure becomes a ping, and the owner chooses.

### Step kinds in the first release

| Kind | What it does | Reserved classes |
|---|---|---|
| `action_item` | creates an `ActionItem` for a person; done when the item is done (tracker sync can complete it) | none |
| `draft_document` | an agent drafts a document or e-mail from the decision and prior outputs; stored as an artifact for review | none |
| `notify` | tells people or a channel the outcome | `send_external_message` when any recipient is outside the organization |
| `calendar_event` | books a follow-up through `booking.py` | none |
| `tracker_ticket` | creates a Jira/Linear/Asana item through the existing sync | none |
| `publish_minutes` | renders `minutes.py` output and files it to Drive or SharePoint | `share_confidential_externally` when the target is external |
| `wait` | a time, or an event such as another step or another Extensyv closing | none |
| `approval` | a human gate with a named person or role | the class set on the step |
| `check` | asks the owner or a system whether the outcome happened; feeds Insights | none |
| `webhook` | a signed call to an allowed host (`outbound.check_url`) | `production_change` unless the host is marked safe by an admin |
| `spawn_extensyv` | opens a follow-up Extensyv (the 30 day review) using `extensyvs.create_extensyv` | none |

Any kind that can move money, bind the organization or sign is not a kind. It is an `approval` or an `action_item`
that a person completes.

### Worked example: a vendor contract

Decision: "Choose analytics vendor", chosen option `vendor_b`, `amount 84000`, `term_months 24`.
Constraint on the Extensyv: `required_signoff legal`.

```
1 draft_document  contract summary and redlines vs our standard         -> output: summary
2 approval        Legal reviews (role: legal)               needs 1      class: commit_contract_terms
3 action_item     Procurement issues PO  (human_does)       needs 2      class: authorize_payment
4 action_item     Authorized signer signs (human_does)      needs 2,3    class: sign_document
5 notify          Tell the vendor (draft by agent, approved) needs 4     class: send_external_message (human_authorizes)
6 tracker_ticket  Onboarding project in Jira                needs 4
7 calendar_event  Kick-off meeting                          needs 5
8 spawn_extensyv    90-day review: "Is vendor_b delivering?"  wait 90 days after 7
```

Steps 3 and 4 never run in software. They become pings to the assigned people with the proof they need to provide. Step 5
becomes a `reserved_approval` ping with the exact message, and the system sends only after a person approves that text.

### Views

- "Waiting on me" and "I am waiting on": one query over `flow_steps` and `pings` for the person.
- Flow graph on the Extensyv page, next to the ledger tab.
- Insights: completion rate, time from `decision_made` to the last step, steps most often late, by template and team.
  The pure helpers live in `frontend/src/lib/` with tests, as the structure rule requires.

### Relationship to `ActionItem`

`ActionItem` stays as the human task record. A flow's `action_item` step creates one and reads its status. Formats that
create items today (retro, status, alignment) keep doing so. A later change can let those formats propose a flow
instead. Nothing in this spec removes the existing paths.

## Promise check

| Promise | How this design keeps it |
|---|---|
| 1. Owner constraints enforced by code | Flow steps carrying `amount` or `term_months` pass `constraints.check_option` before running. Suggested constraints from the setup assistant take effect only when the owner accepts. |
| 2. Only people decide | `decide`, `vote`, `change_mandate` and `lock_or_unlock_mandate` are floor entries. Prep drafts a mandate and cannot write or lock it. Channel replies go through `cards.respond()`. Reserved approvals never complete on low-assurance channels. |
| 3. Strongest objection on the card | A channel that cannot show the full card does not offer in-channel reply for decisions. The ledger stores the rendered hash. |
| 4. Record cannot be edited | New ledger events use `ledger.record`. Flow events carry the authorizing event hash. No code touches `chain.py` or `ledger` internals. |
| 5. Abstain, no silent fallback | The proposer, prep agent and setup station abstain with a visible message when output is invalid. A failed channel climbs the ladder and the last failure tells the owner. |

## Decisions (settled by the project owner)

1. **Name: "Flow".** The follow-through feature is a Flow in the UI, in the `app/flows/` package and in the tables
   (`flows`, `flow_steps`, `flow_templates`). "Chain" stays the word for the hash chains of the ledger and audit log.
2. **Replying to a decision inside WhatsApp or SMS.** Allowed only when the person enabled `reply`, only for decisions
   below a stakes level the person sets, and never for a disagreement card. The ledger stores the channel and a hash of
   what was rendered.
3. **No deputy decider.** The owner may name an alternate decider at creation, visible to everyone. The ladder reaches the
   decider first.
4. **Reserved entries.** Four floor entries are fixed in code. Every other shipped class is an org entry that only an
   admin can relax, with an audit event. People can add personal entries and remove their own.
5. **E-mail for prep.** Release 2, read-only, opt-in per Extensyv, bodies not stored.
6. **Voice audio.** Transcript only, sealed with the person's key. Audio is kept only if the organization turns it on, with a
   notice at the start of each call.
7. **Flow auto-accept.** Allowed for templates whose steps touch no reserved class. Otherwise the owner accepts.
## Testing

- Registry test: every step kind and every MCP write tool declares at least one class, and the floor tier cannot be removed.
- Gate tests: a held step never runs; removing a personal entry does not release a held step; an unknown class is refused.
- Executor tests: dependency order, a cycle is rejected, two workers never run the same step, retries and backoff, a failed
  step blocks dependents, idempotency key reuse.
- Ping tests: ladder timing with a fake clock, quiet hours, digest vs the last 20% rule, a revoked channel mid-ladder, replies
  authenticated and mapped, `reply` refused for a disagreement card on a short channel.
- Prep tests: draft never written without confirmation, origin per field, neutral wording check, privacy (owner gets 403 on a
  person's briefing), sealed transcripts shredded on erasure.
- Ledger tests: every flow event carries the anchor hash, and `verify` still passes after a flow run.
- Migration: `alembic upgrade head; alembic check; alembic downgrade base` with RLS policies for all new tables.
