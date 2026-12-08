"""Where an investigate run's fix lands: main, or a Hotfix cut from the deployed commit.

`h` is the harness module, passed in the way `learn` takes it.
"""
from __future__ import annotations

import re

BASES = ("main", "hotfix")
QUESTION = "Which release branch should the Hotfix PR target?"


def is_hotfix(state: dict) -> bool:
    return state.get("base_kind") == "hotfix"


def start_sha(state: dict, base: str) -> str:
    """The commit a fix on this base starts from."""
    if base == "hotfix" and state.get("deployed_sha"):
        return state["deployed_sha"]
    return state.get("main_base_sha") or state["base_sha"]


def move(h, r, base: str) -> None:
    """Put the run's worktree on the confirmed base: `hotfix/<T>` at the deployed sha, or main's start."""
    s = r.state()
    sha = start_sha(s, base)
    if base == (s.get("base_kind") or "main") and sha == s["base_sha"]:
        r.set(base_kind=base)
        return
    old = s["branch"]
    branch = f"hotfix/{r.key}" if base == "hotfix" else r.config["repo"]["branch_prefix"] + r.key.lower()
    if r.dirty() or r.head() != s["base_sha"]:
        raise h.Fail(f"{old} has commits or uncommitted changes, so it cannot move to base {base}: look first")
    if branch != old and h.run(["git", "-C", str(r.main), "rev-parse", "--verify", "--quiet",
                                f"refs/heads/{branch}"]).returncode == 0:
        raise h.Fail(f"a local branch {branch} already exists and this run did not make it: look before removing")
    h.git(r.root, "switch", "--quiet", "--no-track", "-C", branch, sha)
    if branch != old:
        h.git(r.main, "branch", "--quiet", "-D", old)  # checked above: it holds no commit of its own
    r.set(base_kind=base, branch=branch, base_sha=sha, main_base_sha=s.get("main_base_sha") or s["base_sha"],
          base="" if base == "hotfix" else r.config["repo"]["base"])
    r.journal("decided", f"base {base}: {branch} at {sha[:10]}")
    for line in h.prepare_worktree(r.main, r.config, r.root, r.dir / "logs" / "setup.log"):
        print(line)


def check_name(h, r, name: str) -> None:
    if name.startswith("-") or h.run(["git", "-C", str(r.main), "check-ref-format",
                                      f"refs/heads/{name}"]).returncode != 0:
        raise h.Usage(f"--release-branch {name!r} is not a branch name")


def fill(template: str, ref: str) -> str:
    """The template with the deployed ref's name and version, or '' when a slot has no value."""
    ref = re.sub(r"^refs/(?:tags|heads)/", "", ref)
    values = {}
    if ref and not re.fullmatch(r"[0-9a-f]{7,40}", ref):  # a sha's digits are not a version
        values["ref"] = ref
        number = re.search(r"\d+(?:\.\d+)*", ref)
        if number:
            parts = number.group(0).split(".")
            values.update(zip(("major", "minor"), parts), version=number.group(0))
    missing = [slot for slot in re.findall(r"\{(\w*)\}", template) if slot not in values]
    return "" if missing else re.sub(r"\{(\w*)\}", lambda m: values[m.group(1)], template)


def target(h, r) -> tuple[str, str]:
    """(release branch, why it cannot be targeted or ''). Reads the remote; never writes to it."""
    s = r.state()
    name = s.get("release_branch", "")
    if not name:
        template = r.config["release"].get("branch_template", "").strip()
        if not template:
            return "", "[release] branch_template is not set"
        name = fill(template, s.get("deployed_ref", ""))
        if not name:
            return "", f"`{template}` cannot be filled from the deployed ref `{s.get('deployed_ref') or '-'}`"
    remote = r.config["repo"]["remote"]
    git = ["git", "-C", str(r.main)]
    if name == s["branch"]:
        return name, f"`{name}` is the run's own branch"
    if h.run([*git, "check-ref-format", f"refs/heads/{name}"]).returncode != 0:
        return name, f"`{name}` is not a branch name"
    found = h.run([*git, "ls-remote", "--exit-code", remote, f"refs/heads/{name}"]).returncode
    if found == 2:
        return name, f"`{name}` does not exist on {remote}"
    if found or h.run([*git, "fetch", "--quiet", "--no-tags", remote,
                       f"+refs/heads/{name}:refs/remotes/{remote}/{name}"]).returncode:
        return name, f"`{name}` could not be read from {remote}"
    if h.run([*git, "merge-base", "--is-ancestor", s["deployed_sha"],
              f"refs/remotes/{remote}/{name}"]).returncode:
        return name, f"`{name}` does not contain the deployed commit {s['deployed_sha'][:12]}"
    return name, ""


def settle(h, r) -> str:
    """Record the PR's base, or file the blocking question once and return what the run waits on."""
    name, why = target(h, r)
    if not why:
        r.set(base=name)
        return ""
    r.set(base="")
    context = f"{QUESTION} {why}. The run never creates or pushes one."
    asked = [q for q in h.parse_clarify(h.clarify_path(r))
             if q.get("context") == context and q.get("status") != "ANSWERED"]
    qid = asked[-1]["id"] if asked else h.add_question(
        r, context, "name an existing branch / create it yourself", blocking=True, stage="diagnosis")
    return (f"{qid} ({h.clarify_path(r)}): {why}. Ask the owner, record the answer with `harness clarify`, "
            f"then `harness init {r.key} --release-branch <name>` (not needed if they created that branch)")


def set_release_branch(h, r, name: str) -> str:
    """Apply `--release-branch` to a run that exists. Returns what it still waits on, or ''."""
    s = r.state()
    if s.get("pr") and name != s.get("base"):
        raise h.Usage(f"the PR already targets {s.get('base')}: the owner retargets it on the remote")
    r.set(release_branch=name)
    r.journal("decided", f"release branch {name}")
    return settle(h, r) if is_hotfix(s) and s.get("gate") == "go" else ""
