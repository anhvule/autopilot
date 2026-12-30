# 05: The guard denies Atlassian's dispatch tools under any server name

**What to build:** inside a run, no tool of an Atlassian server writes to Jira, whatever name the server was connected under.

The guard decides in two steps (`hooks/guard_rules.py`, `remote_write_guard`). The full tool name must hold `jira`, `atlassian`, `linear` or `slack`; then the last part must not start with a reading word. On 2026-12-30 the rule was run against the names Atlassian publishes for its MCP server (<https://support.atlassian.com/atlassian-rovo-mcp-server/docs/supported-tools/>, read that day; the page was cut off after `write_focus`):

- **Server named with `atlassian`** (`mcp__plugin_product-management_atlassian__…`, `mcp__claude_ai_Atlassian__…`): every published write is refused. Four reads are refused too: `atlassianUserInfo`, `discover`, `executeRead`, `lookupJiraAccountId`. That is strict, and safe.
- **Server named with an id** (`mcp__<uuid>__…`, as a connector from claude.ai is named in a session): `executeWrite` and `executeDestructive` pass, because neither name holds one of the four words. They run any write the server has, `editJiraIssue` included. `submitMcpFeedback`, `addTeamworkGraphContext`, and the Confluence and JSM writes pass the same way.

Why it matters: the connector acts as the owner's Jira account. A run that calls `executeWrite` → `editJiraIssue` can write a ready marker that is the Owner's edit by ADR 0009. What it starts still ends at the Verifier and a draft PR (ADR 0007).

- The dispatch tools `executeWrite` and `executeDestructive` are refused in a run on any MCP server.
- Decide and say in the answer: whether a tool on a server with an unknown name is matched by a list of Atlassian's write names, or by a rule on the tool name alone (`Jira`, `Confluence`, `Jsm`, `TeamworkGraph`).
- The known limit in jira-tracker 03 ("the names of the Atlassian tools are from memory") is replaced by what this ticket found.
- The published names go into the guard's tests as a fixture, with the date they were read.

**Blocked by:** none.

**Status:** ready-for-agent

- [ ] In a run, `mcp__<uuid>__executeWrite` and `mcp__<uuid>__executeDestructive` are refused
- [ ] Every published Jira write is refused under a server named with `atlassian` and under one named with an id
- [ ] `getJiraIssue`, `searchJiraIssuesUsingJql` and `listJiraIssueChangelogs` still pass
- [ ] Outside a run nothing changes
- [ ] `python3 selftest.py` passes; plugin version bumped

## Known limits to keep in mind

- `hooks/` holds gate files: this goes through a run and the Verifier like any ticket.
- The names change with Atlassian's server. The fixture is a dated copy, not a promise.
