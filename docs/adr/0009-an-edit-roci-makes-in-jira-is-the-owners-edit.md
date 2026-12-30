# An edit Roci makes in Jira is the Owner's edit

**Status:** proposed (2026-12-30; for the owner to accept)

A run starts only on the Owner's edit: the ticket is assigned to the owner, carries the ready marker, and the owner made the last change to its description. The owner's tickets are in Jira now, and Roci is to plan a feature into Jira subtasks. The owner approves the feature's tickets in Roci, and Roci then writes the ready marker, one ticket at a time.

Roci does that with the owner's own Jira account. Jira's changelog names one account for each change, so what Roci writes and what the owner types look the same there. Autopilot cannot tell them apart.

## Decision

- **The Owner's edit is a change by the owner's Jira account,** whoever typed it. Autopilot compares the account of the last change to the description with `owner` in its config, and asks nothing more.
- **Roci writes the ready marker only after the owner approved that ticket in Roci.** That is Roci's rule to keep. This repo does not check it.
- This is the decision of ADR 0008, "an answer in Roci counts as the owner's", for one more thing the owner says there. It adds a way to make an Owner's edit. It changes no ready check.

## Consequences

- The owner approves a feature once, and its tickets are built in order without another edit in Jira.
- Anyone or anything that can act as the owner's Jira account can start a run, a Jira automation rule that runs as the owner included. The API tokens of that account are as sensitive as the owner's shell.
- A run could do it too, if it found such a token. What it started would still end at the Verifier and at a draft PR (ADR 0007).
- An edit by any other account after the marker still stops the ticket, until the owner's account edits the description again.
- If Roci writes a marker the owner did not approve, nothing here notices. Roci's own journal is the place to look.

## Considered options

- **An account of Roci's own, listed beside the owner's.** The changelog would then tell the two apart. Not chosen: it needs a second Jira seat and a second identity to trust, and Autopilot would accept both in the same way.
- **A signature from Roci in the ticket.** Not chosen: Roci and the owner's shell run as the same user, so a key would prove no more than the account does (ADR 0007).
- **Only edits typed by hand count.** Not chosen: Jira does not record that, and the owner would have to open every subtask of a feature they had approved already.
