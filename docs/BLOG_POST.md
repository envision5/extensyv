# Blog post draft (Kiroween 2026)

A draft to publish on a blog, a dev.to, a Medium or a LinkedIn post, and to reuse on the submission page. It is
written to be pasted: the title, the body and the tags are separate. Replace the repository link with the real one.

**Title:** We built a meeting that can be replaced by its record

**Tags:** `#KiroweenHackathon26` `#Kiro` `#AI` `#Meetings`

---

## The problem is the frequency, not the people

Ask anyone why their team has too many meetings and they will talk about personalities. The real cause is arithmetic.

A meeting repeats because it cannot finish: the same people go round in circles, small talk eats the room, a deadline
nobody keeps, and next week there is another one. The human input in a meeting is rarely the bottleneck. The
*bunching* of it is. So the fix cannot be "make meetings better" — it has to be "run the meeting without the meeting".

That is what **Extensyv** does. You set it up like a meeting — objective, agenda, constraints, invitees — and each invitee
writes a **private mandate** for their own advocate agent: what they care about, what they will never agree to, when to
escalate. The mandate never leaves them. The agents deliberate under a fixed protocol, and a human is pinged with
exactly **one card**, and only when a decision actually needs a person.

In the demo, three agents argue about renewing a $240k vendor contract. The room shows the sealed positions, the
evidence with live sources, the objections, the revision — and then the card arrives saying *"No consensus. The agents
split between the options below, and the choice is yours."* Nobody gets to approve what the rules do not allow: the
approve buttons read **Waiting for legal sign-off** until the legal role signs.

## The record is the point

Every decision lands in an append-only ledger together with the exact card that was shown, and anyone can verify the
chain. When a card is edited or removed, verification says so. The ledger is not a summary of what happened; it is
the thing that happened.

## A meeting can also teach, ask, or collect a signature

The same machinery covers the meetings that are not decisions:

- **Teach** — lessons, a quiz, grading by people (nobody grades their own attempt), and a sealed certificate.
- **Ask** — a poll that informs and never decides. A tie is reported as a tie.
- **Sign** — a document that named people sign; each signature carries a seal over the hash of the exact text they
  were shown, and *"check the seals"* recomputes everything against the ledger.

## Built with Kiro

The Kiro artefacts are in the repository, not in a slide:

- **Steering** (`.kiro/steering/`) — the rules the product depends on, each one tied to the test that enforces it.
- **Spec-driven development** (`.kiro/specs/`) — acceptance criteria written before the code, for the ledger's head
  anchoring and for the whole "replace a meeting" programme.
- **Agent hooks** (`.kiro/hooks/`) — three `PostFileSave` hooks that run the fastest test guarding the file that was
  just saved.
- **Property-based testing** — for any chain length and any number of removed events, tampering must be detected.

Stack: React + TypeScript + Tailwind, FastAPI + SQLModel, PostgreSQL 17 with Alembic and row-level security, Redis,
SwarmChat for the message bus, SearXNG for the agents' web search, Hypothesis for the property tests. MIT licensed.

**Try it:** `<repository link>` · **Video:** `<YouTube link>`

`#KiroweenHackathon26`
