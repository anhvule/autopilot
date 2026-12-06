# Spec pipeline: feature → ticket contracts

**Goal:** ticket contracts a build run can finish without asking anyone. **The spec is done when `hub spec-check <slug>` exits 0.**

The owner is stopped at most twice: once for a scope check, only when the goal is truly unclear, and once for **one batch of product questions**. With `--unattended`, the owner is never stopped: assumptions go in `brief.md`, and leftover questions end the run at stage ASK.

Each stage begins with `hub stage <slug> <STAGE>`, so a resume knows where it is.

## SCOPE

- Read every source the owner linked (threads, docs, tickets, Figma), plus `DECISIONS.md` rows from related tasks.
- Build the **repo map**. Each registered repo the feature touches is one of:
  - `reference`: already ships the behavior, e.g. the web app
  - `backend`: serves the data or action
  - `client`: where tickets land; must be a build repo
- Write `brief.md`: the goal, the repo map, the in and out of scope, and the assumptions. Subagents read this file instead of the chat.

## INVESTIGATE

Pull each repo once with `hub pull <repo> --slug <slug>`. Then dispatch everything in one message, in the background:

- `harness:repo-reader`, one per repo, writing `findings/<repo>.md` with backend-reality rows.
- `harness:figma-cataloger`, one per shard, when there is a Figma link. Get the shard plan first, deterministically: save the Figma metadata XML to `figma/metadata.xml`, then run `hub figma-shards <slug> --metadata figma/metadata.xml`.
- `harness:sweeper`, for the linked threads, docs and PR history, writing `findings/sweep.md`. It reads only what the owner linked.
- **Probes**, for upstream payloads that the docs or code don't pin down:
  ```
  hub probe <slug> <name> --url "https://…" --env-file <deny-listed dev secrets file> --header "Authorization: Bearer ${API_KEY}"
  ```
  Probes are GET only, with dev keys held inside the script and the output redacted. Runs never probe.

## SYNTHESIZE → `findings/synthesis.md`

1. **Coverage matrix**: `| screen / flow | data shown or sent | backend (repo · route) | HAVE / PARTIAL / MISSING | reference behavior | citation |`. Every field a screen shows and every action it takes gets a row.
2. **Product question hunt.** Look for error, expiry, retry and timeout states (refund? double pay?); which amount, unit or token is shown and where it comes from; empty and partial data; limits; offline. Each becomes a question with options and a recommended default, unless a source settles it.
3. Record each fork a source settles: `hub decision <slug> "<decision>" --source "<citation>"`.
4. Mark superseded findings in INDEX.md's Status column **in the same edit** that supersedes them. A stale findings file is worse than a missing one, because a run will believe it.

## ASK

1. For each open product question: `hub question add <slug> --title … --context … --options "A … / B …" --recommend "A, because …"`. Each one must be self-contained.
2. `hub question list <slug>` prints the batch. Send it as **one message**.
3. Record each answer: `hub question answer <slug> P<n> --answer … --source "owner <date>"`. This also writes the `DECISIONS.md` row.
4. Unattended: run `hub question default <slug> P<n>` for each question. It records the recommended answer as an assumption in `brief.md`, and the owner confirms later.

## TICKETS

- Shapes another team builds or serves go in `contracts/<name>.md`.
- Write `PRD.md`: goal, users, flows, non-goals, and `## Security` whenever money, auth, keys or personal data are involved.
- Write `tickets/<T>.md` in exactly the format of the build skill's `references/ticket-contract.md`. Draft ids look like `CHK-1`. When the tracker ticket exists, run `hub ticket link <slug> CHK-1 <tracker id>`.
- **Sizing for agents**, since one ticket is one run is one PR, with a large fixed cost:
  - **Merge** a ticket that proves nothing visible alone (a model, a flag, a client with no caller), polish on a screen another ticket touches, or one that edits the same files as another.
  - **Split** by repo (always), by flows a user reaches separately, by halves that can ship apart, by two device-proof phases, or when a ticket spans more than ~3 modules.
  - `Depends on` names a real blocker only: code not on base yet that can't be mocked. Client and backend run in parallel against a settled API shape, with the client on a mock.
- `tickets/README.md` lists the waves:
  ```
  ## W1 — foundation (only if one is needed)
  - CHK-1
  ## W2 — parallel slices on disjoint files
  - CHK-2
  - CHK-3
  ## W3 — integration (real backend, device proof)
  - CHK-4
  ```
- Write `INDEX.md` routes for what a builder needs ("I need X → file § section").

## Repo reality

Before a ticket may carry the ready marker, its contract has a `## Repo reality` table. Each row maps a type, screen or module the ticket assumes to a `file:line` on the target repo's base, or to `MISSING — prerequisite: <ticket>`.

`hub reality <repo> <contract> --reader "<command>"` runs that command (the cold reader) against the registered repo. The command is given the checkout path and the contract path, and it prints the table. `hub reality` writes that table into the contract for the owner to review. The reader does not edit the file. Set `HARNESS_COLD_READER` to supply the same command. The checker that later accepts the ready marker never calls a model: it only reads the table and the repo's base.

Autopilot refuses a ready ticket whose table is missing or untrue, and does not claim it. `harness init` runs the same check and stops before planning. `--no-reality-check` is the owner's override: it proceeds and records the skip in the journal. An unattended run cannot pass it.

## COLD READ

1. For every ticket, dispatch `harness:cold-reader` with the ticket path and the task folder, all in one message. Each writes `coldread/<T>.md`.
2. Record each one: `hub coldread <slug> <T> --file coldread/<T>.md`.
3. When there are questions, fix the contract (or add a decision) and read it cold again until it raises 0 questions.
4. A cold read is pinned to the contract's hash, so any later edit requires a fresh one.

## BREAK-IT

One pass on the ticket contracts, before READY. Not every task kind gets one: a task with no `break-it.md` is checked exactly as before, and `spec-check` does not require the file.

1. For each ticket contract, dispatch `harness:critic` twice in one message. Both get the same TICKET and TASK. One gets STANCE `owner` and OUT `break-it/<T>-owner.md`. The other gets STANCE `partner` and OUT `break-it/<T>-partner.md`. There is one critic definition; the stance is an input. Each call writes only its own OUT, never `break-it.md`.
2. After every ticket, merge those files into one `break-it.md` in the task folder. A later ticket appends rows and does not replace the file. Renumber ids `B1`, `B2`, … across the whole file. A stance that found nothing adds no rows. Put the ticket id in the finding text so a disposition still names the contract.

   | id | stance | finding | disposition | reason |
   |---|---|---|---|---|
   | B1 | owner | CHK-1: Fee unit is not pinned |  |  |

   Stance is `owner` or `partner`. A finding does not contain `|`.
3. Every finding needs a disposition before READY: `fixed` (the contract now closes it), `asked` (it became a product question), `rejected` with a reason, or `handed` (another team's fix). Leave the reason blank except for `rejected`, which must have one. `spec-check` exits non-zero while any disposition is empty, unknown, or `rejected` without a reason, and when a row's cell count does not match the header.
4. Fill the disposition when the contract, a decision, or the owner settles it. Do not drop a row.

## READY

- `hub spec-check <slug>` exits 0. It checks the files, the contract sections, one Verify row per item, value-moving items that aren't sim proofs, unpinned simulators, no @people, sourced decisions, waves and dependencies, same-wave Touches overlap, the auto-merge fields, cold reads at the current hash, no open questions, the Security section, and, when `break-it.md` exists, every finding's disposition.
- Write `findings.md` with the Read-this box.
- Then, each on its own explicit yes from the owner:
  1. create the tracker tickets (dependencies become blocked-by), then `hub ticket link` each one
  2. print the kickoffs with `hub kickoffs <slug>` (the owner pastes one per repo session)
