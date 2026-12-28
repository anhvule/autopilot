# Hooks need Python 3.11+ and fail closed without it

The harness scripts import `tomllib`, which arrived in Python 3.11. The hooks ran as `python3 -I hooks/guard.py`, and on macOS `python3` is often the system 3.9. There the guard crashed on import and exited 1. Claude Code blocks a tool call only on exit 2, so the secret, draft-only, main-tree and tap guards all let calls through without saying so (gap analysis D1).

## Decision

- `hooks.json` runs every hook through a small launcher. When the `python3` that starts it is 3.11+, the hook runs in that same process (see "One start per hook"). Otherwise the launcher tries `python3.13`, `python3.12`, `python3.11`, then `python3` if it is 3.11+, then `uv python find '>=3.11'`, and runs the hook with the first match.
- If no 3.11+ interpreter is found, the launcher exits 2 with one line saying to install Python 3.11+.
- `guard.py` treats any failure of its own, including imports, as a refusal: exit 2 with the error, never 1. Since gate integrity ticket 21 the rules are a plain module, `guard_rules.py`, and `guard.py` imports it inside that protection.
- Selftests run the launcher with only an old interpreter available and assert exit 2.

- The guard also refuses an event it cannot parse, and any call in a repo whose `[adapter] name` is unknown or whose adapter cannot load. The adapter's rules would otherwise vanish in silence. Harness commands exit 2 there too.

## One start per hook

Added 2026-12-27 (gate integrity ticket 17). A hook runs before every tool call, and the lookup started two more programs each time.

- A `python3` that is new enough runs the hook itself. It comes first now, before `python3.13`.
- An older one keeps the interpreter it found in `~/.harness/interpreter` (`$HARNESS_HOME` moves it): the path, and the file's time, size and inode. A hit starts no version probe.
- A run can edit that file, so an entry counts only while PATH itself gives that exact path for `python3.13`, `python3.12`, `python3.11` or `python3`, and the file is unchanged. An edited entry can then only pick a Python that was already in reach. If that one is too old, the launcher does the full lookup.
- An interpreter only uv knows is not cached, because nothing on PATH vouches for it.
- A cache that is missing, stale or unreadable means the full lookup, and exit 2 when that finds nothing.

Outside a harness repo, `hooks/fast_path.py` answers a call that names no secret-shaped path before the harness loads. It answers only when it is sure, and an error in it means the full guard answers. A test counts the modules and programs such a call loads and starts. The time is printed and fails nothing.

## Session-end hook

`api_session_end.py` runs after the session is over. There is no tool call to block, so its exit code guards nothing. The launcher exits 0 when no 3.11+ interpreter is found: the install line is printed, and a server left running is reaped later by `harness api server gc`. When the harness itself cannot load, the hook exits 2 so the owner sees the error. It never exits 1, which Claude Code would treat as a hook that ran and failed quietly.

## Note

The same finder (`hooks/py311.py`) covers the entry scripts too: `harness.py`, `hub.py`, `autopilot.py` and `tower.py`. Each calls it before importing `tomllib`. When the running interpreter is older than 3.11, the script re-execs under the first 3.11+ the finder returns, keeping the arguments, stdin and exit code. A guard variable stops a second re-exec. With none found, the script exits 2 with one line naming what it looked for and how to install one. The skills still invoke plain `python3`.

## Consequences

On a machine with no Python 3.11+, every guarded tool call (Bash, Read, Edit, Write, Grep, Glob, MCP) is refused until one is installed. That is intended: an unknown guard state must look like a stop, not like a pass.

## Considered options

- Fail closed with no launcher: rejected; it locks out machines that do have 3.11+ under a versioned name.
- Make the guard run on 3.9 (lazy `tomllib`, or a fallback parser): rejected; the guard and the rest of the harness would support different Python versions, and the next 3.11-only import would reopen the hole.
