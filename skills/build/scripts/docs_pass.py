"""Docs pass: public docs move with the code, for a repo that says which docs those are.

`[docs] watch` maps a code glob to a doc path. A change to a file the glob matches needs that doc changed too, or a
line under the PR's `## Notes` saying why not. `harness pr` and `done` ask it of the run's HEAD with the run's config.
The Verifier asks it of the PR head with the config on the base, which no run edits.
"""
from __future__ import annotations

import re
from pathlib import Path

import core
import risk

WAIVER = "Docs: none needed for {doc} — <reason>"
MALFORMED = '[docs] watch must be a table of "<code glob>" = "<doc path>"'


def watch(cfg: dict):
    """`[docs] watch` as written, for `problems` to check. {} when there is nothing to ask."""
    return cfg.get("docs", {}).get("watch", {})


def waived(notes: str, doc: str) -> bool:
    """A line for this doc with a reason in it: words, and not the `<reason>` still to be filled in."""
    line = rf"(?m)^[ \t]*(?:[-*+][ \t]+)?Docs: none needed for {re.escape(doc)}(?:[ \t]*[—–]|[ \t]+-)(.*)$"
    return any(re.search(r"[^\W_]", reason.replace("<reason>", "")) for reason in re.findall(line, notes))


def problems(cfg: dict, root: Path, head: str, changed: list[str], body: str) -> list[str]:
    """What the PR `body` lacks for the `changed` files of `head`, a commit that `root` can read."""
    rules = watch(cfg)
    if not isinstance(rules, dict) or not all(isinstance(doc, str) and doc for doc in rules.values()):
        return [MALFORMED]
    seen = re.sub(r"(?s)<!--.*?(?:-->|\Z)", "", body)  # nobody who reads the PR sees a comment
    notes, out = core.sections(seen).get("notes", ""), []
    for glob, doc in rules.items():
        own = [path for path in changed if path.lower() == doc.lower()]  # a glob ignores case too
        hits = [path for path in changed if path not in own and risk.glob_match(path, glob)]
        updated = any(core.git_run(root, "cat-file", "-e", f"{head}:{path}").returncode == 0 for path in own)
        if hits and not updated and not waived(notes, doc):
            out.append(f"`{glob}` changed ({', '.join(hits[:3])}) but {doc} was not updated: update it, or add "
                       f"`{WAIVER.format(doc=doc)}` under the PR's `## Notes`")
    return out


def run_problems(r: core.Run, body: str) -> list[str]:
    """The run's side. Changed files are from the merge base, so a `sync` brings in none."""
    if watch(r.config) == {}:
        return []
    return problems(r.config, r.root, "HEAD", core.changed_files(r), body)
