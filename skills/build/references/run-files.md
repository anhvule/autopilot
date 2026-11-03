# Run files

Everything a run writes lives in `task/<T>/` in the main checkout. That folder is git-excluded, and code lives only in ROOT. The scripts own `state.yaml`, `journal.md`, `verify/` and `reports/reviews.json`. You write the files below.

## `intent.md`

```markdown
# <T> intent

## Acceptance
- A1 [unit] Quote endpoint returns 422 with code AMOUNT_TOO_LOW below the minimum
- A2 [api, risk] Deposit quote is idempotent on the client's request id
- A3 [device] Buy flow shows the new fee line on a real phone

## Steps
1. <step> → files: <paths> → proves: A1

## Decided
- <statement, with source when one exists>
```

- One item per contract acceptance item, in the same order. The verify index fails when the counts differ.
- **Method** is the first tag, and exactly one per item:

  | method | means |
  |---|---|
  | `static` | reading the code is enough (types, config, copy) |
  | `unit` | a unit test that runs in `checks` |
  | `e2e` | an end-to-end test against a local server or app |
  | `api` | one live call to the local dev server |
  | `sim` | driven in a simulator or browser |
  | `mock:<scenario>` | driven against the mock backend scenario; the real proof is owed by a named integration ticket |
  | `tx` | a value-moving action, only on an explicitly armed test account |
  | `device` | needs the owner's real device: record `not-verified` and list it as `[device]` in the handoff |

- How a pass gets recorded: `unit`, `e2e` and `api` only through `prove --cmd` (exit code and log decide); `sim`, `mock` and `tx` only with an `--evidence` file; `static` only with a `--note` citing what was read.
- **`risk`** marks money, auth, data loss or anything else an owner would page about. A risk item can't be proven `static`.

## Reviewer output: `reports/review-<n>-<kind>.json`

```json
{"kind": "code", "head": "<full sha reviewed>",
 "findings": [{"severity": "P1", "file": "src/x.ts", "line": 42,
               "summary": "one sentence: what breaks and when", "check": "RC-3"}]}
```

- `kind` is one of `plan | code | fresh`. Code and fresh reviews must cover the current HEAD.
- `check` is optional. Citing a learned review check raises a P3 to P2 (the lesson floor).
- Severity scale: P1 wrong or unsafe behavior a user would hit · P2 a defect or missing case that should block the merge · P3 polish.

## `pr-body.md`

```markdown
## What
2–5 release-note lines.

## Proof
- A1 unit — `QuoteTests.testMinimum` passes
- A3 device — not verified: needs the owner's phone (in handoff)

## Notes
Statements only: assumed decisions, deferrals, open P3s.
```

- Every acceptance id must appear in `## Proof`.
- No tool attribution.
- Repo-specific sections (for example `## Production impact`, or `Closes <T>`) come from the repo guide.

## `handoff.md`

```markdown
# <T> handoff

## Needs you
- [device] A3: on a real phone, open Buy → enter 10 → the fee line reads "Network fee". Takes ~2 min.

## Decided for you
- Rounded the fee to 2 decimals, matching the web app (DECISIONS #4).
```

- Needs-you items start with `[device]`, `[product]`, `[approval]` or `[risk]`, and each carries its own context, recommendation and one concrete ask.
- With no items, the section is exactly: `Nothing needs you. Good to ship.`
- Decided-for-you holds statements, never questions.
- Every `not-verified` item must be named somewhere in the handoff.

## Clarify block (written by `harness clarify ask`)

```
## Q3
status: OPEN            # OPEN → ANSWERED | NEEDS-OWNER
blocking: true
asked: <date> (<stage>)
context: <the fork, what was read, why no source settles it>
options: A … / B …
assumed: <what the run does meanwhile; required when not blocking>
answer: · source: · answered: · answered_by: · cause:
```

The file goes to `<hub tasks>/<slug>/clarify/<T>.md` when the run has a hub, and to `task/<T>/clarify.md` otherwise. Whoever answers fills `answer:` and `source:` and sets `status: ANSWERED`.
