# Ticket contract (v2)

The file a run builds from: `tickets/<T>.md` in the repo, `<hub tasks>/<slug>/tickets/<T>.md`, or any file passed with `--contract`. `init --contract` copies that file into the run folder and records the copy. It should be complete enough that a run needs to ask no one.

```markdown
# <T> — <title>
Repo: <repo> · Size: S|M|L
Depends on: <T> | none · Flag: <name, default off> | none · Merge: manual | auto

## Goal
2–3 sentences: what a user or client can do once this ships.

## Acceptance
1. Each item checkable by ONE proof.
2. …

## Backend reality
| Needs | Served by (repo · route) | HAVE / PARTIAL / MISSING → <T> | file:line@sha or probes/ |

## Repo reality
| Assumes | Where |
| --- | --- |
| Expense entry | Sources/Expense.swift:42 |
| Transaction list | MISSING — prerequisite: IOS-9 |

## Verify
| Item | Method (static · unit · e2e · api · sim · mock:<scenario> · tx · device) |

## Decisions applied
- one line each → DECISIONS.md #n

## Design
Figma node ids, png paths, states, copy source (UI tickets).

## Tracking
| event | fires when | properties | answers |   (screen tickets)

## Touches
`every/existing/file.ext` it may edit (required for auto-merge tickets, and for one that changes `.harness/config.toml`)

## Out of scope

## Open
none
```

Rules:
- Every field a screen shows, and every action it takes, has a Backend reality row.
- **Repo reality** is required. Each row maps a type, screen or module the ticket assumes to a `file:line` that exists at the target repo's base, or to `MISSING — prerequisite: <ticket>`. The checker proves that line is in the file at base. It does not prove the line is the named type. `hub reality <repo> <contract>` writes the table the cold reader prints. Autopilot and `harness init` refuse a ready contract whose table is missing or untrue. `harness init --no-reality-check` is the owner's override: it proceeds and journals the skip. An unattended run cannot pass it. The checker never calls a model.
- Device-only proofs are decided here: a value-moving tap on a real flow is never a `sim` proof.
- Never pin a simulator or device model.
- `## Open` must say `none` before a run starts. Anything else forces the full lane.
- Name teams or roles, not people.
- **Breaking changes** (optional). Omit `## Breaking changes` when there is nothing to declare. Every non-empty line under it is matched exactly against `harness api contract-diff` (a leading `-` or `*` is ignored) and must also appear in the handoff. A line the diff does not contain is a warning. On an OpenAPI repo, `harness done` allows a break only when it is listed here. The Verifier reads the list from an approved copy (below).
- **Removed tests** (optional). Omit `## Removed tests` when the suite does not shrink. Each line is a count or a test name, a colon, and the reason. A bare integer covers that many tests; any other subject is one name, or several names separated by commas. The lines together must cover the drop. A line without a reason fails `harness done`. Every line must also appear in the handoff. A declared line that the count does not reflect is a warning. The Verifier reads the list from an approved copy (below).
- **Which copy counts.** A run can edit its contract, the main checkout's `tickets/` and a hub's folder, so the Verifier takes `## Removed tests` and `## Breaking changes` from neither. It reads `tickets/<T>.md` as committed on the base, and the copy the owner approved. Autopilot approves the text it picks up. For any other run, or after an edit, the owner runs `harness approve-contract <T> [--file <contract>]` from their own terminal; it prints what changed since the last approval. It refuses inside an agent session.
- **Waivers** (optional). Omit `## Waivers` when every risk item is proven. One line per item id, with the owner's words in double quotes. A risk item recorded `not verified` passes `done` only when its line is here, and it is reported as WAIVED, never PASS. The line counts only in a contract committed on the base or one the owner approved. During a run, the owner records a Waiver with an Owner token instead: `harness owner-token <T> waive <item> "<their words>"`.
- **Auto-merge tickets** also carry a default-off flag, a last acceptance item "Prod safety (flag off)" proven by `unit`, `## Touches`, and the line "mock-only — real proof owed by <integration T>".

```markdown
## Breaking changes
- GET /items response.200 name field removed
- removed POST /items

## Removed tests
- 1: the greeting test guarded a contract this change replaces

## Waivers
- A2: "no test wallet this week; ship the quote check"
```
