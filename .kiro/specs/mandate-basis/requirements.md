# Requirements: say what a card rested on, and let people ask for the room

## Background
A card's agreement figure is the mean pairwise cosine similarity of the agents' option rankings
(`orchestrator/convergence.py`). Agents with no mandate to defend rank alike, so a room of defaults produces a high
figure that nobody constrained. This was seen in the running system: a 92% card whose agents all ran on defaults, after
the owner pressed "Lock all". The record also could not say it afterwards: the `mandate_locked` event for a forced lock
did not record whether a mandate had been written, and `forced` was true for every mandate that button locked.

A second gap is the shadow meeting. Extensyv replaces a meeting only if the people involved do not hold one anyway. No
code can stop that. It can make "I still want to talk" a recorded act, and it can show the person what was checked so
that "just to be safe" has less to stand on.

This spec was written after the basis work (part A) and before the other two parts (B and C).

## User stories
1. As a decider, I want the card to say how many agents argued from a mandate their person wrote, so that I do not
   read default agreement as consensus.
2. As an auditor, I want the ledger to say what each mandate was when it was locked, whoever pressed the button.
3. As a participant, I want to ask for a live conversation with a reason, so that wanting to talk is a recorded
   request and not a quiet meeting on the side.
4. As a decider, I want to see what the system checked for this card, and to re-verify the record from the card.

## Acceptance criteria (EARS)

### A. Basis
1. THE SYSTEM SHALL classify each non-informed participant's mandate as `written` (saved, with content), `empty`
   (saved, no content) or `default` (never saved, locked as it stood). No other state and no threshold.
2. WHEN a card is created, THE SYSTEM SHALL store the basis (state and name per participant, the count written, the
   total, `all_written`) in the card payload, so the ledger keeps what the decider saw. It SHALL NOT store or expose
   any mandate content.
3. WHEN any participant is not `written`, THE SYSTEM SHALL append a sentence to the convergence reason saying so. It
   SHALL NOT change the computed score.
4. THE SYSTEM SHALL show the computed score as "Agent agreement" with a note that it is not the chance the option is
   right, and SHALL NOT show a figure that is not in the payload.
5. WHEN a mandate is locked by anyone, THE SYSTEM SHALL record `configured` and `has_content` in the `mandate_locked`
   event. `forced` SHALL mean the lock was pressed by someone other than the mandate's person.
6. WHEN a card made before the basis existed is shown, THE SYSTEM SHALL say the basis was not recorded.
7. THE SYSTEM SHALL report, per measured meeting type, how many decisions rested on cards whose agents all wrote a
   mandate, and SHALL count cards without a basis apart.

### B. Assurance on the card
8. THE SYSTEM SHALL show on a card which guarantees apply to it and where each is enforced, using only statements
   that are true of every card.
9. WHEN the person asks to verify the record from the card, THE SYSTEM SHALL run the Extensyv's ledger verification and
   show its actual result, including a failure.

### C. Asking for a live conversation
10. WHEN a participant asks for a live conversation with a reason, THE SYSTEM SHALL record `live_meeting_requested`
    with that person as the actor, seal the reason with their key, tell the room without the reason, and emit the
    same hook the agents' request emits.
11. THE SYSTEM SHALL refuse a request with no reason, from a non-participant, or on a closed Extensyv.
12. THE SYSTEM SHALL report requests by people and by agents as two figures, never one, and SHALL say that a low
    figure does not mean no meeting was held elsewhere.
