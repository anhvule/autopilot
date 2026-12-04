# 06: Risk areas and waivers

**What to build:** Gap analysis I7 and C7 (plan Q16), as a core rule for every adapter.

- `intent.md` declares `Risk areas:` with one or more of `transactions`, `auth`, `persistence`, `money`, `security`, or `none`. The risk tag becomes `risk:<area>`.
- Every declared area needs at least one item tagged for it with a non-static pass, and `transactions` needs a `tx` pass.
- A risk item recorded `not verified` fails `done` unless the ticket contract quotes the owner's **waiver** under a new `## Waivers` section. Waived items show as WAIVED, not PASS, in the verify index, PR body and handoff.
- Contracts and intents carry 2–6 acceptance items; outside that range `intent` fails with the count.
- An intent using the old bare `risk` tag fails with a message showing the new form.

Reuse the declared-in-contract parsing from gap-closure 04 and 08. Update the run-files and ticket-contract references.

**Blocked by:** 01 (Green suite).

**Status:** done

- [x] An intent without a `Risk areas:` line fails `intent`
- [x] A declared area with no tagged item fails `done`, naming the area
- [x] A `transactions` area proven only by `sim` fails `done`
- [x] A `not verified` risk item fails `done` without a waiver and passes with one, shown as WAIVED in the index, PR body and handoff
- [x] A contract with 1 or 7 items fails `intent`
- [x] `Risk areas: none` with no risk tags passes
- [x] Tested through the harness CLI with `done` as judge (test point B)
- [x] `python3 selftest.py` passes on Linux with Python 3.12: 452 tests, 0 failures
