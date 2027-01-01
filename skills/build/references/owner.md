# What only the owner can do

## Owner tokens

**Only the owner answers for the owner.** Go, redirect, stop, another-round, fix, a device result, a Waiver, an accepted retry-pass, ending an owner wait, half as much again at a token cap (`raise`), answering a blocking question in a run Autopilot started, choosing what becomes of a Forward-port, lowering the Lane and keeping App notes each need an **Owner token**. When you need one, give the owner the exact line to type in their own terminal, `harness owner-token <T> <verb> …`, with their words left for them to fill in. When they say it is done, run the verb as written here, without the words: they come from the token. It works once, within 15 minutes. Never run `harness owner-token` yourself: it refuses. An answer in chat alone opens nothing, and a hook refuses the verb until its token exists.

## Waiting

**Waiting on the owner** (an approval, a device step, a decision): run `harness wait <T> owner "<reason>"`. That ends the turn. The owner ends it with `harness owner-token <T> clear "<their answer>"` or a tap in Roci or Tower; after the token, run `harness wait <T> clear`. A wait about the Verifier's result also ends when a Verification passes: see `--returned` in [after-pr.md](after-pr.md). When `clear`, or `another-round`, says `too late` and exits 3, nothing was changed and the token is spent. Either the run asked something else first: the line names that question, and it needs an answer of its own. Or the question was answered already. `done` refuses while the wait is open.

## Questions in a run Autopilot started

**The owner is not in your session, so a blocking question waits on them.** `harness clarify <T> ask --blocking …` exits 3 with `WAITING-OWNER`: end the turn. The owner sees the question with your options as choices, so write each option as an answer they can give, with ` / ` in between; a single option is shown to nobody as a choice. They answer through Roci, or with `harness owner-token <T> answer <Qn> "<their words>"`; after the token, run `harness clarify <T> answer <Qn>`. Then `harness clarify <T> status` has their answer.
- **You cannot close it**, whoever `--by` names, and never on something the owner said before. Offer that instead: `--earlier "<their words>" --said "task/<T>/inputs.md:<line>"`, or `--said "task/<T>/clarify.md <Qn>"`. It becomes their first choice. It is refused when the words are not there as the owner's.
- **Several questions** are asked one after the other. One asked while the run waits on something else follows that.
- A run the owner started or adopted asks them in its session, as the route says.

## Tests the run removed (I6)

**Never weaken, skip or delete a test to get green (I6).** `harness done` fails when the final build ran fewer tests than the base commit, unless `## Removed tests` declares that drop with a reason (a bare integer covers that many, a name covers one) and the handoff quotes each line. The Verifier counts again, and takes the declaration only from a contract the owner approved: when `done` prints `UNAPPROVED`, name that line under Needs you as an `[approval]`, with `harness approve-contract <T>`. Never run that command yourself.

## The harness config

**The harness config is the owner's.** The main checkout's `.harness/config.toml` stays closed while a run is active. A ticket that is meant to change it lists `.harness/config.toml` under `## Touches`, in a contract on the base or one the owner approved: then edit ROOT's copy, which the PR carries. Your own checks still run with the main checkout's config, so say so in the PR's `## Notes`. In a repo that commits no config, or when no such contract lists it, put the change under Needs you.

## Remote actions

**Delivery stops at a draft PR**, opened through `harness pr`. Marking it ready, merging, changing its base and picking reviewers belong to the owner, and the hooks refuse them, through `gh api`, GraphQL or a GitHub tool as well.
