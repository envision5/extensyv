# Walking Extensyv: a test guide

Goal: decide, for each kind of meeting, whether an Extensyv can replace it. Every section says what to do, what you should
see, and what that proves. Tick the box when it holds. Write down anything that does not.

## 0. Running it

| What | Where |
|---|---|
| App | http://localhost:5173 (sign in with one click; development sign-in is on) |
| API docs | http://127.0.0.1:8000/docs |
| Restart from scratch | `.\scripts\dev.ps1 -Demo` wipes the database and reseeds. It also starts the SearXNG container, so Docker Desktop must be running first, or the script stops with a Docker error. Ask for a restart if you would rather not run Docker. |
| Logs | `.data\logs\` (backend, frontend, swarmchat) |

People (Acme Corp): **Alice** (owner, decider), **Bob** (procurement), **Carol** (legal), **Dana** (auditor).
Use a private window per person, or sign out from the user menu and sign in as someone else.

Things that shape what you will see:

- **Real model.** `backend/.env` points at a live model (`agnes-2.5-flash`). Each model call takes about 6 seconds, so
  a deliberation takes several minutes, and answers vary from run to run. For a fast, repeatable run set
  `LLM_PROVIDER=mock` in `backend/.env` and restart.
- **Agent engine.** `AGENT_ENGINE=harness` in `.env` needs Docker (for web search) and the built harness. This session
  runs `stations` (one model call per step) instead. The Room's "Show work" panel is richest with the harness.
- **SwarmChat** (the message bus) is running. The orchestrator works without it.
- **Not wired here:** SMS, WhatsApp, voice, mail and calendar need provider accounts. Those screens load, but sending
  and booking will say "not set up".

## 1. The core claim: a decision meeting without the meeting

This is the demo, step by step. Allow 10 to 15 minutes with the real model.

1. **Alice → Home → Q4 Vendor Consolidation.** Read the objective, the agenda and the owner constraints (no commitment
   above $50k without Alice, contracts need legal sign-off, no term over 24 months).
2. **Bob → the Extensyv → Set my mandate.** Write or review the mandate (for example "never approve more than 12 months"),
   then **Lock mandate**. Check that Alice cannot read Bob's mandate text (she sees authority and lock status only).
3. **Alice → Start now.** Open the **Room**. You should see sealed positions revealed together, then evidence,
   objections and revisions. Open **Show work** on a message.
4. **Alice → Inbox.** If the agents did not converge, the card says **No consensus** and shows each faction. If they did,
   it says recommendation. Either way the **strongest objection** is on the card. Try **Take over**, write an
   instruction, then in the Room **Hand back to agents**.
5. **Carol → Room → Sign off as legal** (a required sign-off from the constraints).
6. **Alice → Inbox → Approve** (or **Object**, which sends it back for a revised card).
7. **Ledger → Decision made.** The card exactly as Alice saw it, her note and the sign-off are in the record.
   Click **Verify chain**.

Proves: agents deliberate under a fixed protocol, only a person closes the decision, the objection cannot be dropped,
and the record is complete.

- [ ] A card reached Alice only when a decision needed her
- [ ] The split case is labelled "No consensus", never "recommendation"
- [ ] The strongest objection is on the card
- [ ] The ledger shows the card as Alice saw it and verify passes

## 2. Can it replace *any* meeting? One test per kind

Create each from **Extensyvs → New Extensyv**. Start with **Describe the meeting**, paste the sentence, press **Draft it**,
read the draft, then **Fill the form with this draft**. Pick the **format** in the picker, invite Bob and Carol, create,
have each of them lock a mandate, then start it.

| Meeting you want to replace | Format | Sentence to paste | What the result should be |
|---|---|---|---|
| Vendor or budget decision | Decision | "Should we renew Acme for 2 years at $120k a year or switch to Globex? Bob and Carol should weigh in. Legal must sign off." | One card for the decider, with the strongest objection. The draft should pick up $120k and 24 months as suggested limits, and offer them as ticks. |
| Policy or committee vote | Governance | "Approve the new travel policy. Majority of approvers, Carol can veto." | A decision put to a vote (majority, consent, approvers or veto). |
| Incident bridge call | Incident | "Checkout is failing for 5% of customers. Decide: roll back or hotfix." | A fast card after two rounds with a short deadline. |
| Ideas meeting | Brainstorm | "Ideas to cut onboarding time from 10 days to 5." | A shortlist of 3 to 6 options with supporters and risks. Promote one to a decision. |
| Weekly status meeting | Status update | "Weekly status for the Q4 migration." | A digest: highlights, blockers, decisions needed, action items. People post updates. |
| Planning or budget meeting | Prioritization | "Rank these 8 backlog items within a 40k budget." | A ranked list and the items funded within the budget. |
| All-hands briefing | Alignment | "Brief everyone on the new security policy and confirm they understood it." | Questions answered and everyone's acknowledgment. |
| Sprint or project retro | Retrospective | "Retro for the last release." | Themes for what went well, badly and what to change, plus actions. |
| Hard 1:1 or negotiation prep | Conversation prep | "Prepare my salary conversation with Alice." | A neutral shared agenda for a short live conversation. The Describe step may say **Better held live**. |
| Training session | Learning | "Teach the team our incident process, with a short quiz." | Lessons and an optional quiz. People learn and are graded by people; the owner approves results. |

For each one, check:

- [ ] The format's inputs panel asks for the right thing (updates, answers, acknowledgments, notes, a course)
- [ ] The **Outcome** tab shows the format's result, not a generic card
- [ ] The result can be approved or promoted by a person, and the ledger records it
- [ ] You would accept this output in place of the meeting. Write down where you would not.

Also test **people, not agents** (Extensyv → **Activities** tab → Add an activity, available once it has started):

| Replaces | Do this | Check |
|---|---|---|
| A show-of-hands vote | New poll; vote as Bob and Carol; try secret ballot and a quorum | Ties are reported as ties. A poll informs, it never closes a decision. |
| "Please sign the minutes" | Request signatures on text or the minutes, in order or in parallel | Each signer types their name and confirms. **Check the seals** recomputes and matches the ledger. |
| A training session | New course with a quiz; learn as Bob, answer a written question; grade as the owner | Choice questions grade by code. Nobody grades their own written answer. A passing learner gets a certificate. |

Shortcut: after an Extensyv has started, `python -m app.cli seed-activities --extensyv <id>` (from `backend\`, with the venv)
adds a demo poll, course and signature request. The Q4 Extensyv's id is in the page address.

## 3. Setting a meeting up faster than scheduling it

- [ ] **Describe the meeting** drafts title, agenda, decisions and limits from one paragraph. Only limits you tick are applied.
- [ ] A name not in the organization appears under "Not found in your organization", with the guest route offered.
- [ ] **Save as a template**, then **Start from a template** on a new Extensyv. Check that no mandate is saved in it.
- [ ] **Repeat**: make it weekly, check the next Extensyv is created ahead of time so people can prepare.
- [ ] **Guests**: on an Extensyv, invite an outside email. A guest is never a decider and sees only that Extensyv.

## 4. Preparing without a meeting

- [ ] **Mandate → Get ready with the assistant**: answer by Form or Chat (Voice needs a speech provider). Read the
      readback, check it against the sample cases, lock it yourself. Only you can see that conversation; others see that
      you prepared.
- [ ] Untick one of the "What the assistant read" sources and check it is not used.
- [ ] **Your last mandate carries forward**: open an Extensyv where you have not written your mandate yet. The page offers
      your previous one — where it came from, what it would fill — and **Use as a starting point** fills the form. It
      does not save or lock anything: you still read it, edit it, and lock it. The offer is gone once this Extensyv has a
      mandate of its own, and it is never someone else's. The ping you receive says "Confirm your mandate" rather than
      "Set your mandate" when there is one waiting.

## 5. After the decision: does the work actually happen?

- [ ] **Flow tab** (appears when a decision is made or an outcome approved): steps, owners, due dates and "Authorized by"
      a ledger event. Accept the plan, mark a step done, block one.
- [ ] **Action items** (sidebar and per Extensyv): an agent can propose one, only a person accepts it.
- [ ] **Documents**: upload a file and open it from the Extensyv.
- [ ] Steps marked **Reserved** are ones software never does. A person does them or approves the exact step.

## 6. Reaching people only when needed

- [ ] **Inbox** holds only cards and check-ins that need that person.
- [ ] **User menu → Account → How you are reached**: channels, order, wait times. In the app and e-mail always work.
- [ ] **Settings → Reserved** (admin) and **Account → Never without me**: add something your agent must never do alone,
      then check it stops and asks. The always-reserved class cannot be turned off.

## 7. The proofs that matter if a meeting is replaced

**Constraints are code, not prompt.** On the Q4 Extensyv the limit is "no term over 24 months". There are two places
to see it, and they are different mechanisms:

- **When a decision is written.** As Alice, add a decision with an option of `term_months: 36`. The request comes back
  409 with `violations[0].kind == "max_term_months"` and nothing is created. (Do not test with the $50k limit: that
  one asks for Alice's approval, and Alice is the decider, so it is refused for a different reason.)
- **When an agent amends an option mid-deliberation.** The decider's agent may amend an option during synthesis; an
  amendment that breaks a constraint is dropped before it is admitted. The Room shows "Rejected before admission" and
  the ledger records `constraint_rejected`. The decision keeps the options it had.

A human takeover is not an amendment: it pauses the agents (`takeover_started`, then `handback` when you resume), so
do not expect a `constraint_rejected` event from it.

**Only people decide.** As Carol (consulted), try to close a decision: you cannot. As an informed participant, your
agent stays silent.

**Mandates are private.** As Alice, open Bob's mandate: you see lock status, not text.

**The record cannot be edited.** Edit a row directly in the database (the app refuses to, so go around it) and verify:

```powershell
cd backend
.\.venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect('extensyv.db'); c.execute(\"update ledgerevent set payload='{}' where seq=2\"); c.commit()"
.\.venv\Scripts\python.exe -m app.cli verify-ledgers     # non-zero exit, names the broken chain
```

Then on the Extensyv's **Ledger** page, **Verify chain** should say the chain is broken. Also try deleting the newest event
(`delete from ledgerevent where seq=(select max(seq) from ledgerevent where extensyv_id=...)`): verify reports `truncated`.
Do this on a throwaway run: it breaks that Extensyv's record for good.

**An agent that cannot answer abstains and the room is told.** With the real model, if a call fails you should see an
abstention in the Room, not a silent fallback. An agent that answers cleanly with nothing also says so ("had nothing
to add"), so a gap in the feed is never ambiguous.

## 8. Does it pay for itself?

- [ ] **Home** and the sidebar footer show hours returned this month.
- [ ] The sidebar card shows a line chart with a month under every point. Hover a point for the month and hours. The
      change against last month sits at the top right, and the figure matches **Insights**.
- [ ] **Insights**: results by meeting type. Rates appear only after enough closed decisions, so expect "Not yet
      measured" until you have run several.
- [ ] **Settings → Audit log** (Dana, the auditor, can read it): every security-relevant action, per organization.

## 9. Where it will not replace a meeting (write these down honestly)

- Conversations that need a live human exchange: the assistant flags **Better held live** and can book a slot only with
  a calendar connected.
- Signatures are simple electronic signatures, not qualified ones.
- Courses are text lessons: no video or file hosting.
- Quality depends on the model and on how well people write mandates. Compare one real run with the mock run.
- See "Limits of 1.0" in the README for the rest.

## 10. Verdict sheet

For each meeting type in section 2, answer:

| Meeting type | Could this replace it? (yes / partly / no) | What was missing | Time the real meeting costs vs the Extensyv |
|---|---|---|---|
| Decision | | | |
| Governance | | | |
| Incident | | | |
| Brainstorm | | | |
| Status | | | |
| Prioritization | | | |
| Alignment | | | |
| Retro | | | |
| Conversation prep | | | |
| Learning | | | |
