"""Stale base: the base moved under the run, in its own files or into a conflict.

`done` fetches the base and fails on a Stale base. `sync` merges the base in, never rebasing, so the
checks, Proofs and review belong to an older build and the usual gates make the run redo them.
Hotfix runs keep their own base rules. `h` is the harness module.
"""
from __future__ import annotations

import re

import hotfix

WAIT = "base conflict in "


def _paths(text: str) -> list[str]:
    return [path for path in text.split("\0") if path]


def fetch(h, r) -> str:
    """Fetch the run's base. Returns the ref to compare with, or '' when there is no remote."""
    remote, base = r.config["repo"]["remote"], r.state()["base"]
    if h.run(["git", "-C", str(r.main), "remote", "get-url", remote]).returncode:
        return ""
    p = h.run(["git", "-C", str(r.main), "fetch", "--quiet", remote, base])
    if p.returncode:
        raise h.Fail(f"cannot fetch {remote}/{base}: {p.stderr.strip()}")
    return f"{remote}/{base}"


def _moved(h, r, ref: str) -> tuple[str, int]:
    """(merge base, how many commits the base has beyond it)."""
    since = h.git(r.root, "merge-base", "HEAD", ref, check=False) or r.state()["base_sha"]
    return since, int(h.git(r.root, "rev-list", "--count", f"{since}..{ref}"))


def _conflicts(h, r, ref: str) -> list[str]:
    """The paths a merge of `ref` would leave conflicted. The worktree is not touched."""
    p = h.run(["git", "-C", str(r.root), "merge-tree", "--write-tree", "--name-only", "--no-messages",
               "-z", "HEAD", ref])
    if p.returncode == 0:
        return []
    if p.returncode != 1:
        raise h.Fail(f"cannot try the merge with {ref}: {p.stderr.strip()}")
    return sorted(set(_paths(p.stdout)[1:]))  # the first field is the merged tree


def done_problems(h, r, body: str | None) -> list[str]:
    """`body` is the PR's, or None when there is none to read (that is another gate's failure)."""
    ref = fetch(h, r)
    if not ref:
        return []
    since, n = _moved(h, r, ref)
    if not n:
        return []
    theirs = set(_paths(h.git(r.root, "diff", "--name-only", "--no-renames", "-z", since, ref)))
    overlap = sorted(theirs & set(h.changed_files(r)))
    conflicts = _conflicts(h, r, ref)
    out = []
    if overlap:
        out.append(f"stale base: {ref} changed files this run changed: {', '.join(overlap)}")
    if conflicts:
        out.append(f"stale base: merging {ref} conflicts in {', '.join(conflicts)}")
    if out:
        return [*out, f"`harness sync {r.key}`"]
    line = f"Base moved {n} commits, no overlap"
    notes = h.sections(body or "").get("notes", "")
    if body is not None and not re.search(rf"(?m)^\W*{re.escape(line)}\b", notes):
        return [f"PR `## Notes` must say `{line}`"]
    return []


def applies(state: dict) -> bool:
    return not hotfix.is_hotfix(state)


def merging(h, r) -> bool:
    return not h.run(["git", "-C", str(r.root), "rev-parse", "--verify", "--quiet", "MERGE_HEAD"]).returncode


def settle(h, r) -> None:
    """Record the base a `sync` merged in, once the run has committed a merge it had to resolve."""
    sha = r.state().get("sync_base")
    if not sha or not r.root.exists() or merging(h, r):
        return
    if not h.run(["git", "-C", str(r.root), "merge-base", "--is-ancestor", sha, "HEAD"]).returncode:
        r.set(base_sha=sha)
    r.set(sync_base="")  # an aborted merge leaves the old base


def cmd_sync(a, h) -> int:
    r = h.Run(a.key).require()
    if not applies(r.state()):
        raise h.Usage(f"{r.key} is a Hotfix: it and its Forward-port keep their own base, so `sync` does not apply")
    if merging(h, r):
        raise h.Fail("a merge is in progress: resolve it and commit")
    if r.dirty():
        raise h.Fail("commit the worktree's changes before `sync`")
    settle(h, r)
    ref = fetch(h, r)
    if not ref:
        raise h.Usage("no remote to sync from")
    if r.state().get("waiting_reason", "").startswith(WAIT):
        r.set(waiting="", waiting_reason="", waiting_since="")
    _, n = _moved(h, r, ref)
    if not n:
        print(f"SYNC {r.key} nothing to merge: {ref} has not moved")
        return 0
    old, sha, mine = r.head(), h.git(r.root, "rev-parse", ref), set(h.changed_files(r))
    p = h.run(["git", "-C", str(r.root), "merge", "--no-ff", "--no-edit", sha])
    if not p.returncode:
        r.set(base_sha=sha)
        r.journal("decided", f"merged {ref} ({n} commits) at {sha[:12]}")
        print(f"SYNCED {r.key} {ref} {sha[:12]} ({n} commits)\n"
              f"Checks, proofs and the review are on an older build. Review the delta: git diff {old[:12]} HEAD")
        return 0
    files = _paths(h.git(r.root, "diff", "--name-only", "--no-renames", "--diff-filter=U", "-z"))
    if files and set(files) <= mine:
        r.set(sync_base=sha)
        r.journal("found", f"merge of {ref} conflicts in {', '.join(files)}")
        print(f"CONFLICT {r.key} in files this run changed: {', '.join(files)}\n"
              f"The merge is in progress in {r.root}: resolve, `git commit`, then review and prove again.")
        return 1
    h.run(["git", "-C", str(r.root), "merge", "--abort"])
    if not files:
        raise h.Usage(f"git merge failed: {p.stderr.strip() or p.stdout.strip()}")
    reason = WAIT + ", ".join(sorted(set(files) - mine))
    r.set(waiting="owner", waiting_reason=reason, waiting_since=h.now(), waiting_cap="")
    r.journal("blocked", f"waiting on owner: {reason}")
    print(f"WAITING-OWNER {r.key} {reason}\nThe merge was aborted; the branch is as it was.")
    return 3


def register(sub, h) -> None:
    s = sub.add_parser("sync", help="merge the remote base into the run branch (never a rebase)")
    s.add_argument("key")
    s.set_defaults(fn=lambda a: cmd_sync(a, h))
