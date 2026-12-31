#!/usr/bin/env python3
"""The Owner's edit checker: `trigger.py check <T> --from <ticket.json> --owner <id> [--repo <checkout>]`.

Exit 0 only when the ticket is assigned to the owner, open, carries the Ready marker
(`- agent: ready` in the notes block at the end of the description), the owner made the
last description edit, and the description's `## Repo reality` table holds. Each `file:line`
row must exist at `--repo`'s base. Each MISSING row must name a prerequisite ticket.
Anything else exits 1 with `REFUSE [reason]`.

The same block may mark the ticket for an investigation: `- kind: investigate`. Whoever creates the
ticket for an Incident writes that line. The Autopilot then starts no ordinary build on it, and waits for
`autopilot start <T> --investigate --evidence <dir>`. `kind` has no other value: any other is refused.

The ticket JSON is read from a file, never fetched here, so tests run on recorded history:
  {"id": "ABC-1", "assignee": "<id>", "state_type": "started",
   "description": "...", "description_history": [{"at": "<iso>", "editor": "<id>"}, ...]}
This script never talks to Jira.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
import reality  # noqa: E402

TICKET_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*-[0-9]+$")
CLOSED = {"completed", "canceled"}
NOTES_HEADING = re.compile(r"^\W*owner['\u2019]?s notes\W*$", re.I)  # Jira's editor turns ' into \u2019
NOTE_LINE = re.compile(r"^\s*[-*]\s*(\w+)\s*:\s*([^#\n]*?)\s*(#.*)?$")
INVESTIGATE = "investigate"  # the one value of `kind`


def parse_notes(description: str) -> dict:
    """The key: value lines of the last `Owner's notes` block, or {} when there is none."""
    lines = description.splitlines()
    starts = [i for i, l in enumerate(lines) if NOTES_HEADING.match(l)]
    if not starts:
        return {}
    notes = {}
    for line in lines[starts[-1] + 1:]:
        m = NOTE_LINE.match(line)
        if m:
            notes[m.group(1).lower()] = m.group(2).strip()
        elif line.strip():
            break
    return notes


def investigates(notes: dict) -> bool:
    """The notes mark the ticket for an investigation. They are the owner's word only when `check` passed on them."""
    return notes.get("kind") == INVESTIGATE


def check(ticket: dict, owner: str, repo: Path | None = None, *, files: bool = True) -> tuple[bool, str, dict]:
    """(ok, reason, notes). The reason is a stable word the Autopilot notifies once per distinct value.

    `repo` is the target checkout. File:line rows are read at its configured base after a fetch.
    MISSING rows do not need a checkout. `files=False` checks the table's shape and skips git.
    """
    if ticket.get("assignee") != owner:
        return False, "not-assigned-to-owner", {}
    if ticket.get("state_type") in CLOSED:
        return False, "ticket-closed", {}
    notes = parse_notes(ticket.get("description", ""))
    agent = notes.get("agent", "")
    if not agent:
        return False, "no-ready-marker", notes
    if agent != "ready":
        return False, f"marker-is-{agent}", notes
    history = sorted(ticket.get("description_history") or [], key=lambda e: e.get("at", ""))
    if not history:
        return False, "no-edit-history", notes
    if history[-1].get("editor") != owner:
        return False, "last-edit-not-owner", notes
    if notes.get("kind") and not investigates(notes):  # the owner's word by now. A misspelt marker must not end as an ordinary build
        return False, f"kind-is-{notes['kind']}", notes
    text = ticket.get("description", "")
    if not files:
        problems = reality.reality_problems(text, files=False)
    elif repo is not None and reality.has_file_rows(text):
        ref, ref_problem = reality.prepare_base(Path(repo), fetch=True)
        problems = reality.reality_problems(text, Path(repo), ref=ref, ref_problem=ref_problem)
    else:
        problems = reality.reality_problems(text, Path(repo) if repo is not None else None)
    if problems:
        return False, "; ".join(problems), notes
    return True, "ok", notes


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="trigger.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("check", help="exit 0 only for an Owner's edit on a ready ticket")
    s.add_argument("ticket")
    s.add_argument("--from", dest="source", required=True, help="ticket JSON file")
    s.add_argument("--owner", default=os.environ.get("HARNESS_OWNER", ""), help="owner's Jira account id")
    s.add_argument("--repo", help="target checkout; file:line rows must exist at its base")
    a = p.parse_args(argv)
    if not TICKET_RE.match(a.ticket):
        print(f"ERROR not a ticket id: {a.ticket}", file=sys.stderr)
        return 2
    if not a.owner:
        print("ERROR give --owner or set HARNESS_OWNER", file=sys.stderr)
        return 2
    ticket = json.loads(Path(a.source).read_text())
    if str(ticket.get("id", "")).upper() != a.ticket.upper():
        print(f"ERROR {a.source} is for {ticket.get('id')}, not {a.ticket}", file=sys.stderr)
        return 2
    repo = Path(a.repo).expanduser() if a.repo else None
    ok, reason, notes = check(ticket, a.owner, repo)
    if not ok:
        print(f"REFUSE {a.ticket.upper()} [{reason}]")
        return 1
    extras = "".join(f" {k}={notes[k]}" for k in ("repo", "mc", "ai", "kind") if notes.get(k))
    print(f"OK {a.ticket.upper()}{extras}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
