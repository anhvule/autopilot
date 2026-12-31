---
name: hub
description: Planning hub for multi-repo projects — answer a question, investigate across repos with citations, or answer build runs' parked questions. Usage — /harness:hub <the ask> | /harness:hub clarify [<slug>] [--autopilot] | /harness:hub init <path>
disable-model-invocation: true
argument-hint: <the ask> | clarify [<slug>] | init <path>
---

# Hub

The hub owns knowledge, decisions and answers. **It never builds tickets.** Ticket work goes to `/harness:build <T> --hub <slug>` in the product repo.

`hub` below means `python3 "<this skill's base directory>/scripts/hub.py"`. Run it from inside the hub repo, the folder with `hub.toml`. If there's no hub yet, `/harness:hub init <path>` runs `hub init <path>`, and each repo is then registered with `hub repo add <name> --path <checkout> --role "<what it is, how it deploys, who calls it, its gotchas>" [--investigate-only]`.

## Hard limits

1. **Pull before reading** a repo: `hub pull <repo> --slug <slug>`. If it prints `NOT PULLED`, read at the sha it gives (`git show`, `git grep`), never the working tree. The pull never stashes, resets or discards, and neither do you.
2. **Cite every claim** as `repo:path:line@sha`, at the sha the task pulled.
3. **Disk is memory.** Resume a task in this order: `state.yaml` → `INDEX.md` → `DECISIONS.md` → the journal tail → only the files INDEX routes to. When the journal and a state field disagree, the journal wins: fix the field and say so.
4. **No edits in product repos** from the hub. Edits go through a `/harness:build` run in that repo. `hub repo add` linking a harness is the one exception.
5. **External writes** (tickets, chat posts, PR comments) each need their own yes from the owner, and are never made from a test.
6. **Read a repo's registry row** (`hub repo list`, then its `[repos.<name>]` table in `hub.toml`) and its `guides` before working in it.

## Route

1. **Find the task.** Run `hub find "<the whole ask>"`.
   - `RESUME <slug>`: resume that task from disk.
   - `ASK <a> <b>`: ask one multiple-choice question: a, b, or a new task.
   - `NEW`: pick the slug yourself (kebab-case, at most 4 words, no ticket ids), then `hub new <slug> --kind <size> --ask-file <file with the ask verbatim>`.
2. **Size it, and say the size in one line** so the owner can redirect:
   - **answer:** a few reads settle it. Answer inline with citations, add `findings.md` with the Read-this box and the citations, then run `hub check <slug>`.
   - **investigate:** "why does X happen" or "how does Y work across services".
     - Pull each repo involved.
     - Dispatch `harness:repo-reader` agents, one per repo, all in one message. Each gets the question, the repo row, the pulled sha and an output path `tasks/<slug>/findings/<repo>.md`.
     - You synthesize `findings.md`. Keep the judgement to yourself, because the readers only bring facts.
     - Run `hub check <slug>` until it prints `READY`.
   - **spec** ("build feature X", which becomes several tickets): create the task with `--kind spec`, then follow [spec.md](references/spec.md) stage by stage. On a ticket contract, that pass runs `harness:critic` twice in one message — STANCE `owner` writing `break-it/<T>-owner.md`, STANCE `partner` writing `break-it/<T>-partner.md` — then merges every ticket into one `break-it.md`. The spec is done when `hub spec-check <slug>` exits 0. A recorded finding with an empty or unknown disposition, or `rejected` without a reason, keeps it from READY. A task with no break-it record is unchanged. Add `--unattended` and the run never stops for the owner.
   - **clarify:** see below.
3. **Deliver.** `findings.md` opens with the box below, and every reply says what the files now contain.

```
**Read this**
What: ≤3 lines: what we found
Needs you: 1. <context> · <recommendation> · <one concrete question>
           | Nothing needs you — findings are final.
```

"Needs you" holds only decisions no source settles, approvals, device steps and risks. "Confirm my recommendation" is never an item: decide it and say so.

## Clarify: answering parked build questions

`/harness:hub clarify [<slug>] [--autopilot]`:

1. Run `hub clarify list [<slug>]`.
2. Answer each OPEN question **only from settled sources**: a `DECISIONS.md` row, an earlier answered block, the ticket contract, the non-superseded PRD, or code at a pulled sha.
   - Dispatch the `harness:lookup` agent per question, in one message. It returns a cited answer or `NOT-SETTLED`.
   - A cited answer: `hub clarify answer <slug> <T> <Qn> --answer "…" --source "…" --cause <kind>`.
   - A durable answer (one the next ticket will hit too) also becomes a decision: `hub decision <slug> "<decision>" --source "<source>"`.
3. **A "likely" in a findings file never settles a product call.** Without a citation, run `hub clarify needs-owner <slug> <T> <Qn>`. Ask the owner all NEEDS-OWNER questions in one batch, each self-contained with a recommendation first, unless `--autopilot` is set, in which case end the turn with the list.
4. When the owner answers: `hub clarify answer … --by owner --source "owner <date>"`, then `hub decision …`.
5. Questions that are approval gates (plan approval, device test, ship, external writes) belong to the owner. Mark them NEEDS-OWNER.
6. A question on a ticket that already merged is answered from the merged code.

The build run picks up the answers by itself. `harness clarify <T> status` reads ANSWERED blocks. A run Autopilot started waits on the owner with its blocking question: after your answer it goes on once the owner has cleared that wait.
