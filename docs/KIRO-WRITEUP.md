# How Kiro was used to build Extensyv

Paste-ready answer for the Devpost field "Provide a write-up on how Kiro was used". Roughly 750 words.
Every claim here is traceable to `.kiro/`, the git history, or `docs/KIRO.md`.

---

Extensyv is an asynchronous replacement for meetings: each participant writes a private mandate for their own
advocate agent, the agents deliberate under a fixed protocol, and a person receives exactly one card — and only
when a decision needs one. Every decision lands in an append-only ledger with the card that was shown, and
anyone can verify the chain.

It was built in **Kiro IDE** between 23 November and 3 December 2026, across the seven sessions listed in `docs/KIRO.md`, on GLM 5, Claude Opus 5.5
and Claude Sonnet 5.5. Everything below is in the repository and can be checked.

## Which Kiro surfaces, and why only one

I used **Kiro IDE** for the whole build and did not use CLI, Web or Crew. The work was a long-running
conversation with a codebase that grew to a FastAPI backend, a React frontend and 600+ tests; the IDE was the
surface that let me keep the diff, the test run and the spec in one window. Splitting across surfaces would have
cost context for no gain on a project this size.

## Spec-driven development

Three specs sit in `.kiro/specs/`, and the one that matters most is `ledger-head-anchoring`. It exists because
an adversarial review found the single real hole in the ledger: **deleting its newest events still verified
clean**. The spec has EARS requirements, a design that compares the alternatives, and a task list.

Writing the acceptance criteria first — `verify` must return `truncated`, `head_mismatch` or `anchor_invalid` —
fixed three things before any code existed: the response shape, the migration's backfill rule, and the list of
tests. That is the difference from vibe coding. In vibe mode I described the behaviour and reviewed what came
back; here the contract was written down first and the code had to satisfy it.

Two more specs followed the same pattern: `meeting-replacement` (seven phases, requirements before
implementation) and `mandate-basis` (what a card rested on, an assurance block, and people asking for a live
conversation).

I should be precise about one thing: I authored these specs by hand in the repository and followed them myself,
rather than driving Kiro's built-in spec workflow. The artifacts are real and the discipline was real; the
toggle was off. The earlier v0.1 prototype and the enterprise layer were built by conversation, with Extensyv's
own written guide standing in for a spec.

## Steering docs

Four files in `.kiro/steering/`: `product.md`, `tech.md`, `structure.md` always included, and `invariants.md`
included when backend files are open.

`invariants.md` made the biggest difference, and its strategy is simple: it lists the rules the product depends
on and ties each one to the test that enforces it. Constraints are code. The objection cannot be dropped.
`verify` must catch five kinds of tampering. When I later added polls, signatures and follow-up flows, I extended
that file first and wrote the tests second. Steering became the place where a new rule had to earn its test
before it could enter the codebase.

## Agent hooks

Three `PostFileSave` hooks, each running the fastest test that guards its area: `chain-guard` for the hash chain
and encryption, `prompt-guard` for LLM prompts and station schemas, `frontend-typecheck` for the frontend.

`frontend-typecheck` caught a missing import on its first run.

`prompt-guard` exists because of a specific bug. Escape sequences written into two prompts had turned
`\recommendation`, `\ranking`, `\red_lines`, `\blocked_options`, `\amended_option` and `\reversible` into control
characters. The model was being told about fields that did not exist, and **no test failed** — the prompts were
syntactically valid strings. A parametrized test now rejects control characters in any prompt and asserts that
each prompt names the fields its schema requires. That hook turned a silent, invisible class of bug into a
build failure.

## Property-based testing

`backend/tests/test_chain_heads.py` uses Hypothesis. The property: for any chain of 1 to 25 events, and any
number of newest events removed, `verify` must fail with `truncated` and report the correct length.

Example tests cover the other tamper cases — an edited row, a forged head, rows inserted outside the app — but
the property is what states the claim for every length at once, including lengths I would never have thought to
write by hand.

## What I did not use

No custom agents, no Kiro powers, and no MCP servers configured inside Kiro. Extensyv ships its own MCP server
(`backend/app/agents/mcp_tools.py`) that its advocate agents call, but that is part of the product, not Kiro's
MCP support, and I am not going to claim otherwise.

## Where the discipline paid off

Running the full suite against real PostgreSQL 17 instead of SQLite found three defects SQLite cannot see — a
migration that created seven tenant tables without row-level security, a grant that made the ledger's "never
edited" promise void, and a column the application role could not update. Each is now covered by a test that
enumerates tables or asserts immutability, which is the same shape as `invariants.md`: a rule, and the test that
holds it up.
