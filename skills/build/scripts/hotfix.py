"""Where an investigate run's fix lands: main, or a Hotfix cut from the deployed commit."""
from __future__ import annotations

import re

import core
import questions

BASES = ("main", "hotfix")
QUESTION = "Which release branch should the Hotfix PR target?"


def is_hotfix(state: core.State) -> bool:
    return state.base_kind == "hotfix"


def start_sha(state: core.State, base: str) -> str:
    """The commit a fix on this base starts from."""
    if base == "hotfix" and state.deployed_sha:
        return state.deployed_sha
    return state.main_base_sha or state.must(core.State.base_sha)


def move(r, base: str) -> None:
    """Put the run's worktree on the confirmed base: `hotfix/<T>` at the deployed sha, or main's start."""
    s = r.state()
    sha = start_sha(s, base)
    if base == (s.base_kind or "main") and sha == s.must(core.State.base_sha):
        r.set(base_kind=base)
        return
    old = s.must(core.State.branch)
    branch = f"hotfix/{r.key}" if base == "hotfix" else r.config["repo"]["branch_prefix"] + r.key.lower()
    if r.dirty() or r.head() != s.must(core.State.base_sha):
        raise core.Fail(f"{old} has commits or uncommitted changes, so it cannot move to base {base}: look first")
    if branch != old and core.git_run(r.main, "rev-parse", "--verify", "--quiet",
                                      f"refs/heads/{branch}").returncode == 0:
        raise core.Fail(f"a local branch {branch} already exists and this run did not make it: look before removing")
    core.git(r.root, "switch", "--quiet", "--no-track", "-C", branch, sha)
    if branch != old:
        core.git(r.main, "branch", "--quiet", "-D", old)  # checked above: it holds no commit of its own
    r.set(base_kind=base, branch=branch, base_sha=sha, main_base_sha=s.main_base_sha or s.must(core.State.base_sha),
          base="" if base == "hotfix" else r.config["repo"]["base"])
    r.journal("decided", f"base {base}: {branch} at {sha[:10]}")
    for line in core.prepare_worktree(r.main, r.config, r.root, r.dir / "logs" / "setup.log"):
        print(line)


def check_name(r, name: str) -> None:
    if name.startswith("-") or core.git_run(r.main, "check-ref-format", f"refs/heads/{name}").returncode != 0:
        raise core.Usage(f"--release-branch {name!r} is not a branch name")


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


SLOTS = {"ref": r"\S+", "version": r"\d+(?:\.\d+)*", "major": r"\d+", "minor": r"\d+"}  # what `fill` puts in each


def fits(template: str, name: str) -> bool:
    """Whether `fill` can give this branch name, for some deployed ref. A bare `{ref}` would fit every name: it fits none."""
    parts = re.split(r"\{(\w*)\}", template)  # fixed text, slot, fixed text, …
    fixed, slots = parts[::2], parts[1::2]
    if not template or not set(slots) <= set(SLOTS) or ("ref" in slots and not "".join(fixed)):
        return False
    wanted = re.escape(fixed[0]) + "".join(SLOTS[slot] + re.escape(text) for slot, text in zip(slots, fixed[1:]))
    return re.fullmatch(wanted, name) is not None


def target_problem(config: dict, name: str, where: str) -> str:
    """Why a PR may not be measured from `name`, a branch that is not the base, or ''. `config` is the trusted one,
    from `where`: a run chooses the PR's target, and with it what its reviews would leave out (ADR 0007).
    """
    template = config["release"].get("branch_template", "").strip()
    if fits(template, name):
        return ""
    said = f"is `{template}` in {where}, which does not give that name" if template else f"is not set in {where}"
    return (f"the PR targets {name}, and `[release] branch_template` {said}. A Hotfix is measured only from a branch that key "
            "names: the owner sets it there, or retargets the PR")


def target(r) -> tuple[str, str]:
    """(release branch, why it cannot be targeted or ''). Reads the remote; never writes to it."""
    s = r.state()
    name = s.release_branch
    if not name:
        template = r.config["release"].get("branch_template", "").strip()
        if not template:
            return "", "[release] branch_template is not set"
        name = fill(template, s.deployed_ref)
        if not name:
            return "", f"`{template}` cannot be filled from the deployed ref `{s.deployed_ref or '-'}`"
    return name, problem(r, name)


def problem(r, name: str) -> str:
    """Why this branch cannot be targeted, or ''."""
    s, remote = r.state(), r.config["repo"]["remote"]
    if name == s.must(core.State.branch):
        return f"`{name}` is the run's own branch"
    if core.git_run(r.main, "check-ref-format", f"refs/heads/{name}").returncode != 0:
        return f"`{name}` is not a branch name"
    found = core.git_run(r.main, "ls-remote", "--exit-code", remote, f"refs/heads/{name}").returncode
    if found == 2:
        return f"`{name}` does not exist on {remote}"
    if found or core.git_run(r.main, "fetch", "--quiet", "--no-tags", remote,
                             f"+refs/heads/{name}:refs/remotes/{remote}/{name}").returncode:
        return f"`{name}` could not be read from {remote}"
    if core.git_run(r.main, "merge-base", "--is-ancestor", s.must(core.State.deployed_sha),
                    f"refs/remotes/{remote}/{name}").returncode:
        return f"`{name}` does not contain the deployed commit {s.must(core.State.deployed_sha)[:12]}"
    return ""


def said_before(r) -> tuple[str, str]:
    """(a release branch the owner named in another run, where they said so), or ('', ''). Only one that can be targeted
    now, and that `[release] branch_template` can give when it is set: the Verifier refuses any other."""
    template, repo = r.config["release"].get("branch_template", "").strip(), r.config["repo"]
    listed = core.git_run(r.main, "ls-remote", "--heads", repo["remote"]).stdout
    heads = [head for head in re.findall(r"(?m)\srefs/heads/(\S+)$", listed)
             if head != repo["base"] and (not template or fits(template, head))]
    for where, text, question in questions.owner_lines(r):
        about = question.startswith(QUESTION) or re.search(r"(?i)\bbranch\b|\bhotfix", text)
        for head in heads if about and not where.startswith(f"task/{r.key}/") else ():
            if questions.names(text, head) and not problem(r, head):
                return head, questions.quoted(where, text)
    return "", ""


def settle(r) -> str:
    """Record the PR's base, or file the blocking question once and return what the run waits on."""
    name, why = target(r)
    if not why:
        r.set(base=name)
        return ""
    r.set(base="")
    context = f"{QUESTION} {why}. The run never creates or pushes one."
    asked = [q for q in core.parse_clarify(core.clarify_path(r))
             if q.get("context") == context and q.get("status") != "ANSWERED"]
    qid = asked[-1]["id"] if asked else core.add_question(
        r, context, "the name of an existing branch, or of one you create", blocking=True, stage="diagnosis",
        earlier=said_before(r) if core.by_autopilot(r) else ("", ""))
    core.ask_next(r)  # one that was asked before Autopilot drove this run
    if core.by_autopilot(r):
        return (f"{qid}: {context} It waits on the owner: end the turn. Once they have answered, `harness clarify {r.key} status` "
                f"has their answer. Then `harness init {r.key} --release-branch <name>`")
    return (f"{qid} ({core.clarify_path(r)}): {why}. Ask the owner, record the answer with `harness clarify`, "
            f"then `harness init {r.key} --release-branch <name>` (not needed if they created that branch)")


def set_release_branch(r, name: str) -> str:
    """Apply `--release-branch` to a run that exists. Returns what it still waits on, or ''."""
    s = r.state()
    if s.pr and name != s.base:
        raise core.Usage(f"the PR already targets {s.base}: the owner retargets it on the remote")
    r.set(release_branch=name)
    r.journal("decided", f"release branch {name}")
    return settle(r) if is_hotfix(s) and s.gate == "go" else ""
