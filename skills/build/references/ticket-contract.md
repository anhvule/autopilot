# Ticket contract (v2)

The file a run builds from: `tickets/<T>.md` in the repo, `<hub tasks>/<slug>/tickets/<T>.md`, or any file passed with `--contract`. It should be complete enough that a run needs to ask no one.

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

## Verify
| Item | Method (static · unit · e2e · api · sim · mock:<scenario> · tx · device) |

## Decisions applied
- one line each → DECISIONS.md #n

## Design
Figma node ids, png paths, states, copy source (UI tickets).

## Tracking
| event | fires when | properties | answers |   (screen tickets)

## Touches
`every/existing/file.ext` it may edit (required for auto-merge tickets)

## Out of scope

## Open
none

## Breaking changes
Optional. One `harness api contract-diff` line per line, quoted exactly (a leading `-` or `*` is ignored). On an OpenAPI repo, `harness done` allows a break only when it is listed here and repeated in the handoff. A line the diff does not contain is a warning.

- GET /items response.200 name field removed
- removed POST /items
```

Rules:
- Every field a screen shows, and every action it takes, has a Backend reality row.
- Device-only proofs are decided here: a value-moving tap on a real flow is never a `sim` proof.
- Never pin a simulator or device model.
- `## Open` must say `none` before a run starts. Anything else forces the full lane.
- Name teams or roles, not people.
- **Auto-merge tickets** also carry a default-off flag, a last acceptance item "Prod safety (flag off)" proven by `unit`, `## Touches`, and the line "mock-only — real proof owed by <integration T>".
