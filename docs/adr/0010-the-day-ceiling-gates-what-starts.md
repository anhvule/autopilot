# The Day ceiling gates what Autopilot starts by itself, and stops nothing

**Status:** accepted (2027-01-01, by the owner)

A Run cap limits one run. Nothing limited a day: ten tickets were ten runs with nobody asked. The owner wants a Day ceiling, in tokens, over all repos.

The plain way to build one is a hard stop: at the ceiling every run is told to stop and nothing moves until midnight. It saves the most on the day it fires.

## Decision

- **At the Day ceiling Autopilot picks up nothing more by itself.** A ready ticket stays where it is, and a request waits. After the owner's local midnight they are taken, in the order they would have had.
- **It stops nothing that is under way.** A run in flight goes on to its own Run cap. A claim is verified. A delivered PR is watched and gets its CI turns. The owner's answers reach their runs.
- **A start the owner asked for themselves goes through,** and is counted: `autopilot start`, and a request that carries the owner's word from the Owner channel. The notice says the day is over its ceiling.
- **The Verifier's own reviews count toward the day and are never held back.**
- **Only the owner raises it,** for that day, from their own terminal.

## Why

- A run stopped halfway has spent its tokens and delivered nothing. Its worktree, its review rounds and its context are paid for again when it resumes, or lost.
- A claim that waits unverified blocks a delivery that is already paid for, and a red PR nobody watches is found by a person later, at a higher price.
- An Incident does not wait for midnight because routine tickets used the day. The owner's own word was always above Autopilot's choices (ADR 0008).

## What it costs

The ceiling is not a promise about the day's total. Runs in flight, Verifications and the owner's own starts can take the day well past it. It is a promise about what Autopilot adds by itself. `status` shows the use beside the ceiling, so the difference is seen and not hidden.
