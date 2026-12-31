#!/usr/bin/env python3
"""PreToolUse guard for the harness plugin. Exit 2 blocks the tool call; stderr tells the agent why.

- secrets: refuse to read secret files, in every repo (scripts copy or source them instead).
- shell, draft-only and main-tree rules: only in harness repos (a `.harness/config.toml`, or run folders).
- tap guard: in a harness repo whose app moves value, a UI tap that reaches a value-moving control (or one the
  guard cannot resolve to a label) is refused unless a [tx] proof is armed. One arming allows one
  value-moving tap, then the guard clears it. The 15-minute limit is only a ceiling. Confirm, Approve,
  and `[ios] approve_words` count as value-moving. PostToolUse caches each UI snapshot. mobilebuildmcp 2.7.1
  sends a compact capture with no frames: while that lists a value-moving control, every tap is refused.
  When an elements array carries a frame for every element, the tap's centre is hit-tested against elements
  drawn later and landing on a value-moving control is refused without consuming the arming. A snapshot
  older than 60 seconds, or one that does not list every element, refuses the tap.
  On an iOS run the guard also records each simulator screenshot with that snapshot's labels.
- shell taps: during an iOS run, Bash that invokes axe, `idb ui`, cliclick, or an osascript click is refused.
  The UI driver is the only way to tap. eval, a variable as the command word, and bash -c or sh -c are refused too.
  `harness ios type --text-env … --env-file …` may name a secret file, and `harness ios type --otp`
  may run as that whole command. Assigning `HARNESS_AXE` on either swaps the program that receives the
  secret and is refused. Any other shell use of axe or `idb ui` stays refused.
- draft only: marking a PR ready, merging it or changing its base is the owner's, through `gh pr`, `gh api`,
  GraphQL, curl to GitHub, or a GitHub MCP tool. A write whose request the guard cannot read is refused.
- gate files: the state file, review records, Proof rows, the checks result, the rest of `gate_guard.GATE_FILES`
  and every adapter's `gate_files` are refused to Edit, Write and the common shell writes. So is the main checkout's
  config while a run is active, and the run's own copy unless a contract the owner approved lists it. So are the main
  checkout's App notes while a run is active. `gate_guard.py` holds this and the next two rules.
- owner verbs: `owner-token`, `autopilot answer` and the approvals are refused. A verb that needs an Owner token is refused until one waits.
- base branch: while a run is active, a `git push` straight to its base is refused.
- phase 0: while an investigate run has not had the owner's go, raw network and production clients, production
  MCP tools, WebFetch and the probe scripts themselves are refused. `harness probe` is the way out.
- Tower free-text: when HARNESS_TOWER=1 or cwd has `.tower-session`, refuse every write and outbound action.
- Tower Slack Send (M4): Slack write tools stay refused unless `.tower-slack-send` (or HARNESS_TOWER_SLACK_SEND=1) is armed by an owner Send tap.
- stale plugin: when this checkout is not on main or is behind the last-fetched origin/main, warn once per session. Exit stays 0. The warning is a JSON systemMessage plus additionalContext, because stderr from an exit-0 hook is not shown. A blocked call carries the same line on stderr instead.

The rules are in `guard_rules.py`, and those of one stack in its adapter: `adapters/ios_guard.py` has the tap guard and the
shell taps. Outside a harness repo most calls have nothing to check. `fast_path.py` answers those before any of it loads.

Any failure of this guard, imports included, refuses the call (exit 2). Never exit 1. ADR 0004.
"""
from __future__ import annotations


def _run(raw: bytes = b"") -> None:
    """Ask the rules and print their answer. Only here is an import that may fail: whatever is raised, the footer refuses."""
    import json
    import os
    import sys
    sys.path.append(os.path.dirname(os.path.realpath(__file__)))
    import guard_rules
    answer = guard_rules.check(raw)
    if answer.refusal:
        print(f"{answer.warning}\n" if answer.warning else "", f"harness guard: {answer.refusal}", sep="", file=sys.stderr)
        sys.exit(2)
    if answer.warning:
        print(json.dumps({
            "systemMessage": answer.warning,
            "hookSpecificOutput": {
                "hookEventName": answer.event,
                "additionalContext": answer.warning,
            },
        }))


def _nothing_to_check(raw: bytes) -> bool:
    """True when the fast path is sure of it. Any doubt or failure there means the full guard answers."""
    import os
    import sys
    try:
        sys.path.append(os.path.dirname(os.path.realpath(__file__)))
        import fast_path
        return fast_path.nothing_to_check(raw)
    except Exception:
        return False


if __name__ == "__main__":
    try:
        import sys
        raw = sys.stdin.buffer.read()
        if not _nothing_to_check(raw):
            _run(raw)
    except SystemExit:
        raise
    except Exception as e:  # a broken guard must refuse, never look like a pass
        print(f"harness guard error: {e}", file=sys.stderr)
        sys.exit(2)
