---
inclusion: always
---

# Extensyv: product

Extensyv replaces decision meetings with asynchronous deliberation. An **Extensyv space** is created like a meeting (objective,
agenda, owner constraints, invitees). Each invitee configures an advocate agent (their **mandate**) and locks it. At
the start time the agents deliberate under a fixed protocol while people watch. A person is asked for input with one
**card**, only when a decision needs them. Every decision lands in an append-only, hash-chained **ledger** together
with the exact card the decider saw.

## Words to use

- **Space** (an Extensyv space): the meeting-like container. Say "space" on screen, and "Extensyv" for the product. **Decision**: one question inside it, with options.
- **Mandate**: a person's private instructions to their agent. Others see authority and lock status only.
- **Decider**: the one person whose response closes a decision. **Consulted** agents argue but cannot amend.
  **Informed** agents stay silent.
- **Card**: `recommendation` (agents converged) or `disagreement` (they did not). Never call a split card a
  recommendation.
- **Ledger**: the decision record, per space. **Audit log**: the security record, per organization.

## What the product promises

1. Owner constraints are enforced by code, not by prompt.
2. Only people decide. Agents recommend.
3. The strongest objection is always on the card and the synthesizer cannot remove it.
4. The record cannot be edited, shortened or extended without `verify` saying so.
5. When an agent cannot produce valid output it abstains and the room is told. Nothing silently falls back.

Anything that weakens one of these needs an explicit decision from the project owner, not a quiet change.
