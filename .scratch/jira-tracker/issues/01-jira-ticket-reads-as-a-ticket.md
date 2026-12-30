# 01: A Jira ticket reads as a ticket

**What to build:** a Jira client beside the Linear one, and one Jira issue read into the same ticket shape the ready checks and `contract_text` use today. Nothing picks up from Jira yet. See the spec's Decisions.

- `tracker.py` gets a Jira client: the site and email from config, the token from the Keychain or an env variable, a timeout, and an error that says what Jira said.
- One issue by key gives: id, title, description as text, assignee, state type (from the status category), archived (never, on Jira), the project key, the description's history (who changed it and when, from the changelog, with the creation as the first entry), and `blocked_by` from "is blocked by" links.
- The description's document tree becomes text with headings, lists, tables, code blocks and links kept. A node kind it does not know becomes its plain text, never an error.
- `autopilot ticket <KEY> --contract <file>` works on a Jira key.
- A changelog longer than one page is read as far back as the last description change.

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

- [ ] A stand-in issue with headings, a table, a list and a code block gives a contract with the same headings and rows
- [ ] The description history names the right last editor in these cases: never edited, edited by the owner, edited by another after the owner, a change beyond the first page
- [ ] A blocked-by link to an open issue is listed; one to a done issue is listed as done; a parent is not a blocker
- [ ] An unknown key gives none, and Jira out of reach gives an error that says so
- [ ] No secret is printed; the Linear client and its tests are untouched
- [ ] `python3 selftest.py` passes; plugin version bumped
