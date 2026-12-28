"""A Stale base: the base moved while the run worked, in files the run changed or into a merge conflict.

`done` asks it of the run's HEAD, and the Verifier of the PR head, because the base can move after `done` too.
Nothing here merges: the trial merge writes objects only, so no worktree changes.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

import core
import hotfix

PREFIX = "stale base: "


class Moved(NamedTuple):
    """What the base has that the head does not: how many commits, and where they meet the change."""
    ref: str
    commits: int
    overlap: list[str]
    conflicts: list[str]
    foreign: list[str]  # the conflicts in files the change did not touch

    @property
    def stale(self) -> bool:
        return bool(self.overlap or self.conflicts)


def _paths(text: str) -> list[str]:
    return [path for path in text.split("\0") if path]


def _changed(root: Path, since: str, head: str) -> list[str]:
    return _paths(core.git(root, "diff", "--name-only", "--no-renames", "-z", since, head))


def _conflicts(root: Path, head: str, tip: str) -> list[str]:
    """The paths a merge of `tip` into `head` leaves conflicted."""
    p = core.git_run(root, "merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", head, tip)
    if p.returncode not in (0, 1):  # 1 is a conflict. An older git does not know the option
        raise core.Fail(f"cannot try the merge with the base (it needs git 2.38 or newer): {p.stderr.strip()[:200]}")
    return sorted(set(_paths(p.stdout)[1:])) if p.returncode else []  # the first field is the merged tree


def look(root: Path, head: str, tip: str, ref: str, mine: list[str] | None = None) -> Moved:
    """How `tip`, the base's newest commit, has moved since `head` left it. `mine`: the files the change touches."""
    fork = core.git(root, "merge-base", head, tip, check=False)
    if not fork:
        raise core.Fail(f"{ref} and the change share no commit")
    commits = int(core.git(root, "rev-list", "--count", f"{fork}..{tip}"))
    if not commits:
        return Moved(ref, 0, [], [], [])
    mine = _changed(root, fork, head) if mine is None else mine
    conflicts = _conflicts(root, head, tip)
    return Moved(ref, commits, sorted(set(mine) & set(_changed(root, fork, tip))), conflicts,
                 sorted(set(conflicts) - set(mine)))


def count(commits: int) -> str:
    return f"{commits} commit" if commits == 1 else f"{commits} commits"


def problems(moved: Moved) -> list[str]:
    out = []
    if moved.overlap:
        out.append(f"{PREFIX}{moved.ref} moved {count(moved.commits)} and changed files this run changed: "
                   f"{', '.join(moved.overlap)}")
    if moved.conflicts:
        out.append(f"{PREFIX}merging {moved.ref} conflicts in {', '.join(moved.conflicts)}")
    return out


# ---------------------------------------------------------------- the run's side: `done`

def fetched(r: core.Run) -> Moved:
    """Fetch the run's base, then look. The other gates read the same remote branch after this."""
    remote, base = r.config["repo"]["remote"], r.state().must(core.State.base)
    tip = core.fetch(r.main, remote, base)
    if not tip:
        raise core.Fail(f"cannot fetch {remote}/{base}, so nobody can tell whether the base is stale")
    return look(r.root, "HEAD", tip, f"{remote}/{base}", core.changed_files(r))


def way_out(r: core.Run, moved: Moved) -> str:
    """What the run does about it. `references/deliver.md` says the same, with the reasons."""
    if moved.foreign:
        return (f"this run did not change {', '.join(moved.foreign)}, so the conflict is the owner's to settle: "
                f"`harness wait {r.key} owner \"base conflict in {', '.join(moved.foreign)}\"`")
    return (f"catch up with `git -C \"{r.root}\" merge --no-edit {moved.ref}`, never a rebase. Then review the new "
            "commits, and run `checks`, `prove`, `pr` and `done` again")


def note_problems(moved: Moved, body: str) -> list[str]:
    """The PR says how far the base moved, with this count and no other."""
    want = f"Base moved {moved.commits} commits, no overlap"
    said = re.findall(r"Base moved \d+ commits, no overlap", core.sections(body).get("notes", ""))
    return [] if said and set(said) == {want} else [f"the PR's `## Notes` must say `{want}`"]


def asked(r: core.Run) -> bool:
    """A Hotfix and its Forward-port have base rules of their own."""
    return not hotfix.is_hotfix(r.state())


def done_problems(r: core.Run) -> list[str]:
    moved = fetched(r)
    if moved.stale:
        return [*problems(moved), way_out(r, moved)]
    pr = core.pr_view(r) if moved.commits else None
    return note_problems(moved, pr.get("body") or "") if pr else []  # another gate asks for the PR


# ---------------------------------------------------------------- the Verifier's side

def of_pr(main: Path, key: str, pr: dict, base: str, base_sha: str, ref: str) -> Moved | None:
    """The same for a PR head. None for a PR this is not asked of: a merged one, or a Hotfix onto a release branch.

    What the PR says decides which it is, and not the run's state: a run can write that.
    """
    if pr["state"] != "OPEN" or (pr["headRefName"] == f"hotfix/{key}" and pr["baseRefName"] != base):
        return None
    return look(main, pr["headRefOid"], base_sha, ref)
