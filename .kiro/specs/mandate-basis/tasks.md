# Tasks: say what a card rested on, and let people ask for the room
## A. Basis
- [x] 1. `services/mandate_basis.py`: `state`, `has_content`, `lock_fields`, `for_decision`, `caveat`.
- [x] 2. `mandate_locked` records `configured` and `has_content` on both lock paths; `forced` means "locked by someone else".
- [x] 3. Card payload carries `basis`; the convergence reason carries the caveat; the score is untouched.
- [x] 4. Card shows "Agent agreement" (the computed score) and the basis line; an old card says it was not recorded.
- [x] 5. Insights: share of decisions that rested on written mandates, older cards counted apart.
- [x] 6. Mandate page: what a good mandate holds; a warning while it is empty.
- [x] 7. Tests: states, all-written card, owner lock-all with one default, ledger copy equals card, Insights share,
      Card rendering of all three cases.
## B. Assurance on the card
- [x] 8. `Assurance` block on the card with the always-true statements.
- [x] 9. "Verify the record" button that shows the server's result, failures included.
- [x] 10. Tests: statements render, verify shows ok, verify shows a broken chain.
## C. Live request
- [x] 11. `live.request_by_person` and `POST /api/extensyvs/{id}/live`.
- [x] 12. Card: "Ask for a live conversation" with a required reason.
- [x] 13. Insights: requests by people and by agents, with the caveat.
- [x] 14. Tests: recorded with the person as actor and the reason sealed, room line without the reason, refused without a
      reason or from a non-participant or on a closed Extensyv, hook emitted, Insights split.
## Found by a review of the finished work
- [x] 15. A frozen agent does not run, so the basis counts only agents that argued (the runner's own test).
- [x] 16. A lock pressed by the person records the same shape as one pressed by the owner (`user_id`, `forced`, `configured`, `has_content`).
## Found by a browser run of the finished work (three engines)
- [x] 17. The explanation sentence on the card says "left empty" for an empty mandate and "without a written mandate" for a default one,
      so the line under the figure and the tooltip agree (`caveat` branches on state).
- [x] 18. Insights shows the "older decisions did not record this" count whenever decisions exist, including when none recorded a basis.
- [x] 19. The Insights sentence no longer claims anything about cards it has not looked at; a low share points the reader to the basis line.
- [x] 20. `GET /api/integrations/calendar/upcoming` returns an empty list when nothing is connected, so no page logs a 409 on load.
- [x] 21. Tests for each of 15 to 20, including a frozen agent through the API.
