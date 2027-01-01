# 07: Roci shows the second button at a Run cap, and says when the Day ceiling holds tickets back

Status: ready-for-agent
Blocked by: 05, 06

**Built in the Roci repo**, in its pack `autopilot`. Its copy there is `.scratch/autopilot-pack/issues/06-the-pack-shows-the-run-cap-and-the-day-ceiling.md` and holds the answer.

**What to build:** what tickets 05 and 06 add to `status --json` reaches the owner.

- **Two buttons at a token cap.** A ticket whose status has `questions` with two entries gets a card with a button for each, labelled as Autopilot labels them, each with its `means`. A tap answers with that entry's mark. With one entry, or an Autopilot that has no `questions`, the card is the one of today.
- **The Day ceiling.** Autopilot tells the owner itself when the ceiling is reached, so the pack says nothing then. When a goal asked for a ticket and the answer says the day is over its ceiling, the message that the ticket was taken says so too.
- The keys `day`, `cap` and `warned` that the pack does not show are named in the pack's list of keys it reads past, with the reason.
- Every key is optional: an older Autopilot brings the cards of today.
- The status fixtures under `tests/fixtures/autopilot_status/` are copied again from Autopilot, as their README says.

**Done when**

- [ ] A scenario: a run stopped at a token cap shows two buttons; the second raises it and the card closes; at the next stop the card has one button and names `autopilot extend`.
- [ ] A scenario with an Autopilot that has no `questions`: the card of today, and its tap clears the wait.
- [ ] The Roci repo's full test run, lint, and each home's pack suites pass.
