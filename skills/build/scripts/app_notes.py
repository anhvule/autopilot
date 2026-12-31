"""App notes: what runs learnt about moving through the app, kept for later runs on the owner's approval.

An investigate run proposes additions under `## Notes` of its Diagnosis, and the gate shows them in `result.json`.
Only an Owner token adds them to the main checkout's `.harness/app-notes.md`, which `init` names to every run.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import approval
import core
import diagnosis
import probes

TITLE = "# App notes\n"


def path(main: Path) -> Path:
    return main / core.APP_NOTES


def init_lines(main: Path) -> list[str]:
    """What `init` says of them: the file a run reads first, when there is one."""
    return [f"APP_NOTES={path(main)}"] if path(main).is_file() else []


def proposed(r) -> str:
    """What the run proposes to add: `## Notes` of its Diagnosis, read as `result.json` shows it."""
    return core.sections(diagnosis.read(r)[0]).get("notes", "").strip()


def proposal(r) -> str:
    """The notes the owner may keep now. Refuses when there are none, and when no gate has shown these."""
    if not diagnosis.investigates(r.state()):
        raise core.Usage(f"{r.key} is not an investigate run: only a Diagnosis proposes app notes")
    text = proposed(r)
    if not text:
        raise core.Usage(f"{r.key} proposes no app notes: its diagnosis.md has no `## Notes`")
    if diagnosis.saved_result(r).get("notes") != text:
        raise core.Usage(f"the gate has not shown these notes: `harness wait {r.key} owner \"{diagnosis.GATE_WAIT}\"` "
                         "writes them to result.json, where the owner reads them")
    kept = path(r.main)
    if kept.is_file() and text in kept.read_text(errors="replace"):
        raise core.Usage(f"these notes are already in {kept}")
    if pasted := probes.pasted_problems(r, text, "## Notes"):
        raise core.Fail("; ".join(pasted))
    return text


def mark(text: str) -> str:
    """What a token says of the notes it is for, so that it adds those and no others."""
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def shown(text: str) -> list[str]:
    """The lines the owner is about to keep, safe to print."""
    return [f"  + {approval.shown(line)}" for line in text.splitlines()]


def keep(r, text: str) -> Path:
    """Add the notes after what the file holds, with the run they come from."""
    kept = path(r.main)
    before = kept.read_text() if kept.is_file() else TITLE
    kept.parent.mkdir(parents=True, exist_ok=True)
    tmp = kept.with_suffix(".tmp")
    tmp.write_text(f"{before.rstrip()}\n\n<!-- {r.key}, {core.now()} -->\n{text}\n")
    os.replace(tmp, kept)
    return kept
