# The demo video (under 3 minutes)

Written from the running product, not from memory: every line of on-screen text below is a string the app really
prints, and every frame is a screen that already exists by the time you press record. Target length **2:40**, so
there is room for a take that is a second slow.

The rule that makes a three-minute video possible: **prepare the product first, then film the product.** The seeded
deliberation has already run (it takes a couple of minutes with the full-agent engine), the cards are waiting and the
ledger is full. Nothing in the video waits, loads or types.

## Before you press record

1. `.\scripts\dev.ps1 -Demo` — fresh database, the seeded people, SwarmChat, backend, frontend.
2. Sign in as **Bob**, write his mandate and **lock** it. The seed leaves it unlocked on purpose, so that the demo
   can be walked through by hand; for the video, lock it first.
3. Sign in as **Alice**, open *Q4 Vendor Consolidation* and press **Start now**.
4. Let the deliberation run. With `AGENT_ENGINE=harness` each advocate is a full agent that searches the web, so
   this takes a few minutes — and the evidence the agents bring in is what makes the video worth watching.
5. When the cards have landed, add the demo activities, so the **Activities** tab is not empty:

   ```
   cd backend
   .\.venv\Scripts\python.exe -m app.cli seed-activities
   ```

   It creates a closed poll with a result, a poll still waiting for a vote, a course one learner has passed, and a
   document one person has signed — through the real services, so every line lands in the same ledger.
6. **Do not touch the machine again** except to film.

The state you should be filming: a card saying *The agents disagree* in the Inbox, the Room full of rounds, an
Activities tab with a poll, a course and a signature, and a ledger with 40-odd entries and *Chain verified* at the top.

## The shots

| Time | What is on screen | On-screen text | Notes |
|---|---|---|---|
| 0:00–0:12 | The **Inbox**, the card waiting | *Meetings don't fail because people talk. They fail because there are too many of them.* | Product working in the first ten seconds. No logo, no "hi", no sign-in. |
| 0:12–0:24 | The **Extensyv overview**: status, participants, and the quiet line under the title | *Nobody has to sit in a room for this one.* | The ghost line is the guide — one line, in the product's own voice. |
| 0:24–0:48 | The **Room**, the thread: *Sealed · done, Reveal · done, Evidence · done, Objections · done, Revision · done, Card*. Jump-cut between rounds. | *Each person writes a private mandate. Their agent argues from it, and cannot go past it.* | Do not film it live. Each round is one static screen. |
| 0:48–1:02 | The **Room**, Bob's agent: Beta Corp for 12 months, because an 18-month term crosses his 12-month ceiling. Under it, *Show work · Full agent · 59s · 8 tools · 1 search*. | *The constraints are code, not a prompt.* | The "scare me" beat. Nobody in a slide deck can show you an agent that refused. |
| 1:02–1:28 | The **card**: *No consensus. The agents split between the options below, and the choice is yours.* Then the strongest objection, the two options with their amounts, and *Where the agents split*. | *One card. Only when a decision needs a person.* | Scroll once, slowly, to the strongest objection. It cites sources; let it breathe. |
| 1:28–1:40 | The same card, the buttons: *Go with Renew Acme…* and *Go with Switch to Beta…*, both reading **Waiting for legal sign-off** | *Nobody approves what the rules do not allow.* | This is the runtime refusing a human. The most convincing ten seconds in the video. |
| 1:40–2:00 | The **Ledger**: *Chain verified · 46 entries · head ead2…*, then scroll to *Card shown* and *Decision made*. | *And the exact card she saw, in a ledger anyone can verify.* | Press **Verify** if you want the verdict to move; the shot works either way. The entry count depends on the run: the point is the verdict. |
| 2:00–2:10 | The **Activities** tab: the closed poll (*Price won · 66.7% · 2 votes*), the course (*1 of 2 passed*), the document (*1 of 2 signed*) | *A meeting can also teach, ask, or collect a signature.* | One scroll, no narration. The poll never closes the decision; that is the line on screen. |
| 2:10–2:30 | An editor: `.kiro/specs/ledger-head-anchoring/requirements.md`, then `.kiro/steering/invariants.md`, then `.kiro/hooks/chain-guard.json` | *Spec-first in Kiro. Steering, hooks, and the spec in the repository.* | Three tabs, five seconds each. The "do not make me hunt for proof" shot. |
| 2:30–2:38 | The Extensyv overview again | *Extensyv — solving meeting burnout with AI. github.com/…/extensyv* | End card. No music. |

## Recording notes

- 1920×1080, 30 fps. Record **each shot as its own clip**, so one bad take costs ten seconds and not twenty minutes.
- Jump-cut every pause. Never film yourself typing: paste long text, or cut to the result.
- No music and no third-party trademarks you do not have rights to. Silence, or your own voice over the top.
- Voice-over is optional. The on-screen text carries the argument; if you add one, keep it to three sentences.
- Open the three Kiro files before you record, so that shot is three tab switches.
- The agents' own citations (the objection quotes ContractKen, Rework, vendorbenchmark) are on screen. That is the
  "we would not have imagined this" moment — do not crop it out.

## If you want the full arc instead

The seeded demo ends in a **split**, because the agents honestly disagree: Alice and Carol back the 18-month Acme
renewal with a termination clause, Bob backs the 12-month Beta switch. To film the other ending, prepare it first
and then film the result:

1. **Carol** opens the Room and signs off as legal — the button reads *Waiting for legal sign-off* until she does.
2. **Alice** takes over, writes *"Push for 12 months + exit clause, not 18."*, hands back to the agents, and approves
   the revised card.
3. The ledger then carries *Option amended*, *Card answered*, and *Decision made* with her note.

That is a better story and a longer recording: three more shots, about forty seconds, and the approve has to wait for
legal. Keep it to the shot list above unless the video has room.

## If you have twenty more seconds

The Activities tab is already in the shot list (2:00–2:10). If you want a longer version, open the course and show
Bob's certificate — the pass mark, the score and the seal — without walking through the quiz. If you have less time,
cut that shot instead of the ledger: the ledger is the proof, the activities are the range.

Do not walk through all three activities. One strong example is the point; a second example is a list.

## What not to film

- The sign-in page, the setup assistant, a typing sequence, a loading spinner, the SwarmChat viewer, the admin screens.
- A deliberation that is still running: that is the wait the judge does not have time for.
