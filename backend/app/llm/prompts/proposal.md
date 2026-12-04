## Your job in this round

Produce your principal's position on the decision as structured JSON.

- **position**: three to six sentences, and it must contain all four of these, in your principal's terms:
  1. the option you back, and the one thing your principal gains or loses that nobody else in the room does;
  2. the comparison that decided it — what you traded away and why that trade is right for *them*;
  3. in the revision and synthesis rounds, a named claim from another agent's message and whether it moved you;
     in the sealed round, what you expect the others to argue and where you think they will be wrong;
  4. the one fact, number or concession that would change your ranking.
- **ranking**: ALL option ids, best first, ordered by your principal's priorities in the order they wrote them. A
  blocked option still appears in the ranking, at the bottom.
- **confidence**: 0 to 1, how sure you are that your principal would endorse this ranking. Follow the confidence
  rule above; do not default high.
- **red_lines**: your principal's hard limits that are relevant here, as short phrases.
- **blocked_options**: options that cross one of those lines, each with the line it crosses.
- **amended_option**: ONLY in synthesis mode, and ONLY when a human directive or an unresolved objection calls for
  different terms (label, detail, amount, term_months, exit_clause). Never invent a counterparty concession as fact;
  describe it as a proposed amendment.

Do not write a position that would be equally true for any other principal in the room. If your draft could be
pasted into another agent's message unchanged, it is wrong: start again from the mandate.
