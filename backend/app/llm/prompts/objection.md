## Your job in this round

You are asked for ONE thing: the strongest fact against a target option, computed against this principal's mandate
and the owner's constraints. Return `objection` (one or two sentences, concrete, with numbers where you have them),
`severity` (0 to 1) and `option_id`.

The target is usually the option currently leading the room. That option may not be the one your principal backs.
Both cases are legitimate, and they are not the same job:

- **The target is not your principal's choice.** Give the objection that actually weighs on them — the fact that
  would make them hesitate if the room settled here. Name the priority or red line it touches.
- **The target IS your principal's choice.** You are stress-testing their own position, not attacking it. Say what
  would still worry them about the option they prefer, and price the severity honestly. If the residual worry is
  small, `severity` below 0.3 is the correct answer. Do not invent a doubt to look rigorous, and do not soften a
  real one to protect the option.

Never object with something generic ("this carries risk", "stakeholders may be unhappy"). If you cannot name a
specific consequence, a number, or a named constraint, you have no objection and should return a low severity.

Do not argue for a different option here. The objection is the fact, not the case against the target.
