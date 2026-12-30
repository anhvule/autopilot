# 01: A Jira ticket reads as a ticket

**What to build:** a Jira client beside the Linear one, and one Jira issue read into the same ticket shape the ready checks and `contract_text` use today. Nothing picks up from Jira yet. See the spec's Decisions.

- `tracker.py` gets a Jira client: the site and email from config, the token from the Keychain or an env variable, a timeout, and an error that says what Jira said.
- One issue by key gives: id, title, description as text, assignee, state type (from the status category), archived (never, on Jira), the project key, the description's history (who changed it and when, from the changelog, with the creation as the first entry), and `blocked_by` from "is blocked by" links.
- The description's document tree becomes text with headings, lists, tables, code blocks and links kept. A node kind it does not know becomes its plain text, never an error.
- `autopilot ticket <KEY> --contract <file>` works on a Jira key.
- A changelog longer than one page is read as far back as the last description change.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] A stand-in issue with headings, a table, a list and a code block gives a contract with the same headings and rows
- [x] The description history names the right last editor in these cases: never edited, edited by the owner, edited by another after the owner, a change beyond the first page
- [x] A blocked-by link to an open issue is listed; one to a done issue is listed as done; a parent is not a blocker
- [x] An unknown key gives none, and Jira out of reach gives an error that says so
- [x] No secret is printed; the Linear client and its tests are untouched
- [x] `python3 selftest.py` passes; plugin version bumped (0.7.90; see The suite)

## What was decided

- **Where it is.** `tracker.Jira` is the shared client: login, timeout and errors. `autopilot/jira.py` adds one read, `Jira.issue(key)`, and `text(tree)` for the description. Ticket 02 adds the search and the move.
- **Config.** A `[jira]` table with `site` and `email`. The token is in the Keychain entry `harness-jira` or in `HARNESS_JIRA_TOKEN`. The names are the harness's own, so a token Roci sets is never picked up by accident.
- **Which tracker `autopilot ticket` reads.** Jira when the config has `[jira]`, and Linear otherwise, so that the Linear tests stay as they are until ticket 03. The command reads `config.toml` now, so a broken one stops it.
- **The ticket keeps its field names.** The project key is in `team`, and the status categories are `unstarted`, `started` and `completed`, so `route` and the ready checks need no change. A status with no category is `undefined`, which nothing picks up.
- **The issue is read before its changelog.** The other way round, an edit made in between would show its text under the editor before.
- **Every page of the changelog is read.** Jira gives the oldest first, so the last edit is known only at the end. A page that does not lead to an end is an error, never a shorter history.
- **Times are turned into UTC,** because the Owner's edit checker sorts them as text and Jira's offsets can differ.
- **A refused login is not an unknown key.** Jira may answer 404 for both. The header `X-Seraph-LoginReason` tells them apart.
- **Text.** Bold, italics and colours go. Struck-out words keep `~~`, because without it a dropped requirement would read as a live one. An address or a file name that Jira made a link of by itself stays plain, so `App/run.py:12` still counts in Repo reality.

## What differs

Two changes also reach Linear tickets. The Owner's notes heading is found with `’` as well as `'`, because Jira's editor types that one. And `contract_text` no longer takes the closing fence of a code block that stands right before the notes.

## Known limits

- **Tried on live Jira only for three plain tasks** (ticket 04, 2026-12-30). The stand-in, `tests/fake_jira.py`, follows Atlassian's published API and document schemas. Three things come from memory and not from those: the `X-Seraph-LoginReason` header, the words "is blocked by" as Jira's default, and the editor's `’`. Ticket 04 tries it live.
- A link type counts as a blocker only when its inward words are "is blocked by". A site that renamed them has no blockers here.
- An image leaves nothing in the text but its alt words. A cell that spans several rows is given once, so the cells below it move left.
- A Jira link card is its address. In Repo reality `prerequisite:` needs the key typed as text.

## The suite

One full run with 4 jobs: 1801 tests, and only `test_a_health_that_is_no_path_fails_the_start_and_leaves_no_server` in `test_api` failed. It wants its port refused after the server stopped, and something listened there. Another session was running `test_api` on the same Mac about then, and `selftest.py` gives every suite the same port ranges, so the likely cause is that suite's server on the same port. All 167 tests of `test_api` then passed on the same code with ports of their own. No code of this ticket is involved.
