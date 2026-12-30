"""A Stale base: the base moved while the run worked, in files the run changed or into a merge conflict.

`done` asks it of the run's HEAD, and the Verifier of the PR head, because the base can move after `done` too.
Looking merges nothing: the trial merge writes objects only, so no worktree changes.

`harness sync` is how the run catches up. It merges the base in and records it as the run's base. It never
rebases and never pushes. The merge changes the tree, so the checks, Proofs and reviews are of an older build
already, and the usual gates ask for them again.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

import core
import hotfix
import review_rounds

PREFIX = "stale base: "
WAIT = "base conflict in "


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


def changed(root: Path, since: str, head: str) -> list[str]:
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
    mine = changed(root, fork, head) if mine is None else mine
    conflicts = _conflicts(root, head, tip)
    return Moved(ref, commits, sorted(set(mine) & set(changed(root, fork, tip))), conflicts,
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
                f"`harness sync {r.key}` merges nothing and records the wait on the owner")
    return (f"catch up with `harness sync {r.key}`, never a rebase. Then review what the merge brought, and run "
            "`checks`, `prove`, `pr` and `done` again")


def note_problems(moved: Moved, body: str) -> list[str]:
    """The PR says how far the base moved, with this count and no other."""
    want = f"Base moved {moved.commits} commits, no overlap"
    said = re.findall(r"Base moved \d+ commits, no overlap", core.sections(body).get("notes", ""))
    return [] if said and set(said) == {want} else [f"the PR's `## Notes` must say `{want}`"]


def asked(r: core.Run) -> bool:
    """A Hotfix and its Forward-port have base rules of their own."""
    return not hotfix.is_hotfix(r.state())


def done_problems(r: core.Run) -> list[str]:
    settle(r)
    moved = fetched(r)
    if moved.stale:
        return [*problems(moved), way_out(r, moved)]
    pr = core.pr_view(r) if moved.commits else None
    return note_problems(moved, pr.get("body") or "") if pr else []  # another gate asks for the PR


# ---------------------------------------------------------------- catching up: `harness sync`

def merging(r: core.Run) -> bool:
    return core.git_run(r.root, "rev-parse", "--verify", "--quiet", "MERGE_HEAD").returncode == 0


def _within(root, commit: str, head: str = "HEAD") -> bool:
    return core.git_run(root, "merge-base", "--is-ancestor", commit, head).returncode == 0


def _record(r: core.Run, tip: str, **more) -> None:
    """`tip` is the run's base from now on. The one before stays known: a review chain may have started there."""
    state = r.state()
    old = state.must(core.State.base_sha)
    earlier = state.base_was if old == tip or old in state.base_was else [*state.base_was, old]
    r.set(base_sha=tip, base_was=earlier, sync_base="", **more)


def settle(r: core.Run) -> None:
    """Record the base of a merge the run had to resolve, once it has committed it. An aborted one records nothing.

    The run commits with git, so no harness command sees that moment: each one that reads the base asks first.
    """
    tip = r.state().sync_base
    if not tip or not r.root.exists() or merging(r):
        return
    if _within(r.root, tip):
        _record(r, tip)
        r.journal("decided", f"sync: the run committed the merge of the base at {tip[:12]}")
    else:
        r.set(sync_base="")


def wait_problems(state: core.State) -> list[str]:
    """Every wait and cap that is open. `sync` merges nothing under one: it is no way out of a question."""
    out = [problem for problem in [review_rounds.cap_problem(state)] if problem]
    if state.waiting_cap:
        out.append(f"Retry cap for {', '.join(state.waiting_cap)} is open")
    named = state.waiting_reason.startswith((review_rounds.CAP_REASON, "Retry cap"))
    if state.waiting and not (out and named):
        who = "the owner" if state.waiting == "owner" else state.waiting
        out.append(f"waiting on {who}: {state.waiting_reason}")
    return out


def park(r: core.Run, reason: str) -> bool:
    """Wait on the owner for this. False when something else has been asked since the command looked: that stays open."""
    with r.hold():
        waits = wait_problems(r.state())
        if not waits:
            r.set(waiting="owner", waiting_reason=reason, waiting_since=core.now())
    if waits:
        print(f"REFUSED {r.key} the owner was not asked about this: {reason}. First: {'; '.join(waits)}")
        return False
    r.journal("blocked", f"waiting on owner: {reason}")
    print(f"WAITING-OWNER {r.key} {reason}")
    return True


def _park(r: core.Run, paths: list[str]) -> int:
    """A conflict in a file this run did not change is the owner's. Nothing was merged."""
    if not park(r, WAIT + ", ".join(paths)):
        return 3
    print(f"This run did not change {', '.join(paths)}, so nothing was merged and the branch is as it was. The owner "
          f"settles it on the base, then answers with `harness owner-token {r.key} clear \"<their words>\"` and "
          f"`harness wait {r.key} clear`. Then run `harness sync {r.key}` again. Never choose a side yourself.")
    return 3


def cmd_sync(a) -> int:
    r = core.Run(a.key).require()
    if not asked(r):
        raise core.Usage(f"{r.key} is a Hotfix: it and its Forward-port keep their own base, so `sync` is not for them")
    if not r.root.exists():
        raise core.Usage(f"{r.key} has no worktree to merge into")
    if merging(r):
        raise core.Fail(f"a merge is in progress in {r.root}: resolve it and `git commit`, or `git merge --abort`")
    settle(r)
    state = r.state()
    waits = wait_problems(state)
    if waits:
        print(f"REFUSED {r.key} nothing was merged: " + "; ".join(waits))
        return 3
    if r.dirty():
        raise core.Fail("commit the worktree's changes before `sync`: it merges into what is committed")
    moved = fetched(r)
    remote, base = r.config["repo"]["remote"], state.must(core.State.base)
    tip, old = core.git(r.main, "rev-parse", f"refs/remotes/{remote}/{base}"), r.head()
    if not moved.commits:
        if r.state().must(core.State.base_sha) != tip and _within(r.root, tip):  # the run merged it by hand
            _record(r, tip)
            r.journal("decided", f"sync: {moved.ref} at {tip[:12]} was merged already, and is the base now")
            print(f"SYNC {r.key} nothing to merge: {moved.ref} at {tip[:12]} is in the branch already, "
                  "and is recorded as the base")
        else:
            print(f"SYNC {r.key} nothing to merge: {moved.ref} has not moved")
        return 0
    if moved.foreign:
        return _park(r, moved.foreign)
    said = f"Merge {moved.ref} into {state.branch or r.key}"
    merged = core.git_run(r.root, "merge", "--no-ff", "--no-edit", "-m", said, tip)
    if merged.returncode == 0:
        _record(r, tip, sync_merges=[*r.state().sync_merges, r.head()])
        r.journal("decided", f"sync: merged {moved.ref} at {tip[:12]} ({count(moved.commits)})")
        print(f"SYNCED {r.key} {moved.ref} {tip[:12]} ({count(moved.commits)})\n"
              f"The checks, Proofs and reviews are of an older build. `harness review {r.key} status` prints the range "
              "each reviewer reads; then run `checks`, `prove`, `pr` and `done` again.")
        return 0
    unmerged = _paths(core.git(r.root, "diff", "--name-only", "--no-renames", "--diff-filter=U", "-z"))
    if not unmerged or not set(unmerged) <= set(moved.conflicts):  # not the merge the trial showed: nobody's to resolve
        core.git_run(r.root, "merge", "--abort")
        left = "" if r.head() == old and not r.dirty() else f", and the worktree is not as it was: look at {r.root}"
        raise core.Fail(f"git could not merge {moved.ref}{left}: {(merged.stderr or merged.stdout).strip()[:300]}")
    r.set(sync_base=tip)
    r.journal("found", f"sync: merging {moved.ref} conflicts in {', '.join(unmerged)}")
    print(f"CONFLICT {r.key} in files this run changed: {', '.join(unmerged)}\n"
          f"The merge is in progress in {r.root}. Resolve those files, `git add` them and `git commit --no-edit`. "
          f"Then `harness review {r.key} status`, and `checks`, `prove`, `pr` and `done` again. "
          "`git merge --abort` gives it up.")
    return 1


def register(sub) -> None:
    s = sub.add_parser("sync", help="merge the remote base into the run's branch and record it as the base. "
                                    "Never a rebase, never a push")
    s.add_argument("key", help="run key: the ticket id, or adhoc-<slug>")
    s.set_defaults(fn=cmd_sync)


# ---------------------------------------------------------------- the Verifier's side

def of_pr(main: Path, key: str, pr: dict, base: str, base_sha: str, ref: str) -> Moved | None:
    """The same for a PR head. None for a PR this is not asked of: a merged one, or a Hotfix onto a release branch.

    What the PR says decides which it is, and not the run's state: a run can write that.
    """
    if pr["state"] != "OPEN" or (pr["headRefName"] == f"hotfix/{key}" and pr["baseRefName"] != base):
        return None
    return look(main, pr["headRefOid"], base_sha, ref)
