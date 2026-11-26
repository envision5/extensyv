# The demo video (under 3 minutes)

Everything below is written to be **recorded in short clips after the state is prepared**, so nothing in the video
waits, loads, or types. Target length **2:35**. It has to be public on YouTube and reachable from the project page.

The rule that makes a three-minute video possible: **prepare the product first, then film the product.** With
`LLM_PROVIDER=mock` the deliberation is deterministic and finishes in about a minute, so you let it run, let the card
land, and *then* start recording. Every shot below is a screen that is already sitting there, waiting to be filmed.

## Before you press record

1. `.\scripts\dev.ps1 -Demo` — fresh database, the seeded people, SwarmChat, backend, frontend.
2. Sign in as **Bob** and write + lock his mandate (the README's demo does this; the seed leaves it unlocked on purpose).
3. Sign in as **Alice** and press **Start now** on *Q4 Vendor Consolidation*.
4. Let the deliberation run to the end. The card lands in Alice's **Inbox**; the ledger has the events.
5. Leave the browser signed in as Alice on the Room. Do not touch the machine again except to film.

Everything after this is ten seconds of filming per shot. If a shot needs a click, click it in the recording and
jump-cut the rest of it.

## The shots

| Time | What is on screen | On-screen text | Notes |
|---|---|---|---|
| 0:00–0:12 | The **Inbox** with the card waiting | *Meetings don't fail because people talk. They fail because there are too many of them.* | Product working in the first ten seconds. No intro, no logo, no "hi". |
| 0:12–0:24 | The **Meenoe overview** — status, participants, the ghost line under the title | *Nobody has to sit in a room for this one. The agents are waiting for mandates.* | The ghost line is the guide: one quiet line that says where you are. |
| 0:24–0:52 | The **Room**, the thread: sealed positions → reveal → evidence → objections. Jump-cut between rounds. | *Each person writes a private mandate. Their agent argues from it, and cannot go past it.* | Do not film it live. Cut round to round; each round is one static screen. |
| 0:52–1:04 | The Room, the rejection: Bob's agent refuses the 18-month option on his red line | *The constraints are code, not a prompt.* | The one "scare me" beat. It is the thing a viewer cannot do in a slide deck. |
| 1:04–1:28 | The **card** in the Inbox: recommendation, the strongest objection, the amount | *One card. Only when a decision needs a person.* | Scroll once, slowly, to the objection. Then stop. |
| 1:28–1:48 | Alice **approves** | *You are asked once. The agents do the rest.* | One click. Cut the waiting. The toast is the payoff. |
| 1:48–2:08 | The **Ledger**: the decision, her note, the sign-off. Press **Verify chain**. | *And the exact card she saw, in a ledger anyone can verify.* | The verdict should read *Chain verified*. This is the proof shot. |
| 2:08–2:30 | An editor: `.kiro/specs/ledger-head-anchoring/requirements.md`, then `.kiro/steering/invariants.md`, then `.kiro/hooks/chain-guard.json` | *Written spec-first in Kiro. Steering, hooks, and a spec in the repository.* | Three tabs, five seconds each. This is the "do not make me hunt for proof" shot. |
| 2:30–2:35 | The Meenoe overview again | *Meenoe — the record instead of the meeting. github.com/…/meenoe* | End card. No music. |

## Recording notes

- 1920×1080, 30 fps. Record **each shot as its own clip** so one bad take costs ten seconds, not twenty minutes.
- Jump-cut every pause. Do not film yourself typing: paste long text, or cut to the result.
- No music and no third-party trademarks you do not have rights to. Silence, or your own voice over the top.
- Voice-over is optional. The on-screen text carries the argument; if you add one, keep it to three sentences.
- Filming the editor for the Kiro shot: open the files before you record, so the shot is three tab switches.

## If you have twenty more seconds

Only if the demo seed carries one: after the ledger shot, show the **Activities** tab for eight seconds — a poll, a
course, a signature — with the text *A meeting can also teach, ask, or collect a signature.* Do not walk through them.
One strong example is the point; a second example is a list.

## What not to film

- The sign-in page, the setup assistant, a typing sequence, a loading spinner, the SwarmChat viewer, the admin screens.
- A meeting in progress with the agents still thinking: that is the wait the judge does not have time for.
