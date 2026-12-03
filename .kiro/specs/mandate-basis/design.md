# Design: say what a card rested on, and let people ask for the room

## A. Basis
`services/mandate_basis.py` owns the definition. `state(mandate)` returns `written`, `empty` or `default` from two facts
the row already has (`configured`, and whether any priority, red line, rule or note has text). `for_decision` builds the
card's basis from the deliberation context's participants (informed participants are silent and frozen agents do not
run, so neither is counted: it is the runner's own test for who argues). `caveat` is the sentence added to the
convergence reason.

```
card.payload.basis = { people: [{user_id, name, state}], written, total, all_written }
mandate_locked     = { user_id, forced, configured, has_content, agent_model? }   (the same shape on every path)
```

### Why this shape
- **Read the row, record the same facts in the ledger.** A locked mandate cannot change, so the row at card time equals
  what was locked. Reading the row also works for Extensyvs locked before the ledger carried these fields.
- **Three states, no threshold.** "Thin" is an opinion about a named person, printed on a decision record.
  `written` and `default` are checkable; `empty` is precisely "saved with nothing in it".
- **No cap on the figure.** A capped number is a figure nobody computed: the card and the ledger payload would hold two
  values for one decision. The score stays as computed, the label says what it is, and the basis line says what stood
  behind it.
- **The model's own `confidence` stays in the payload** but is not displayed.
- **Old cards** have no `basis`: the UI says so and Insights counts them apart.

## B. Assurance
A `details` block on the card, "What was checked", with statements true of every card and the place each is enforced
(owner limits in code, mandates locked before agents start, the objection from a separate call that the synthesizer
cannot remove, only a person closes the decision). One button runs `GET /ledger/verify` and prints the result as the
server returns it. It uses the API client directly (no query provider) so every screen that renders a card can show it.
The Inbox turns it on; the ledger view and the login preview do not, because the ledger page already has its own verify
and the preview has no session.

## C. Live request
`POST /api/extensyvs/{id}/live` `{decision_id?, reason}` for a participant. `live.request_by_person` records
`live_meeting_requested` with `actor_id = user`, the reason sealed with `crypto.seal`, publishes the same event and
emits the same hook as the agents' path (calendar booking and pings are unchanged). The room gets a neutral line
without the reason. One request per person per decision. Insights counts Extensyvs with a request by an agent
(`actor_id == "system"`) and by a person separately.

## Limits
Without a calendar connection nothing can detect a meeting booked outside Extensyv. The Insights copy says the figures
count only the people who told Extensyv.
