"""The workflow that runs the Verifier's model-free part in CI, and how it gets into a repo.

It names the harness by commit, so what CI runs changes only when the owner merges a new pin. `bootstrap --ci` writes
the file. The owner commits it.
"""
from __future__ import annotations

import re
from pathlib import Path

import core
import plugin_freshness

PATH = ".github/workflows/harness-verify.yml"
JOB = "harness-verify"
TEMPLATE = core.PLUGIN_ROOT / "templates" / "harness-verify.yml"
_PIN = re.compile(r"(?m)^(\s*repository: )\S+(\s*# the harness\n\s*ref: )\S+$")


def on_base(r: core.Run) -> bool:
    """Whether the base has the workflow, as far as this checkout has fetched it."""
    remote, base = r.config["repo"]["remote"], r.state().get("base") or r.config["repo"]["base"]
    return core.git_run(r.main, "cat-file", "-e", f"{remote}/{base}:{PATH}").returncode == 0


def slug(url: str) -> tuple[str, str]:
    """(host, owner/repo) of a remote's URL, or two empty strings."""
    m = re.fullmatch(r"(?:https?://(?:[^/@]*@)?|ssh://(?:[^/@]*@)?|[^/@:]*@)([\w.-]+)(?::\d+)?[/:]([\w.-]+/[\w.-]+?)(?:\.git)?/?",
                     url.strip())
    return (m[1], m[2]) if m else ("", "")


def installed() -> tuple[str, str]:
    """This harness as (owner/repo, commit). CI has to be able to fetch that very commit."""
    root = plugin_freshness.plugin_root()
    how = "name one with `--ci <owner>/<repo>@<40-digit commit>`"
    if Path(core.git(root, "rev-parse", "--show-toplevel", check=False) or "/").resolve() != root:
        raise core.Fail(f"this harness is not a git checkout, so its commit is not known: {how}")
    host, repo = slug(core.git(root, "config", "--get", "remote.origin.url", check=False))
    if host != "github.com":
        raise core.Fail(f"this harness was not cloned from GitHub: {how}")
    if core.git(root, "status", "--porcelain", "--", "skills", "hooks", "agents"):
        raise core.Fail(f"this harness has uncommitted changes, which CI cannot fetch: {how}")
    sha = core.git(root, "rev-parse", "HEAD")
    if not core.git(root, "branch", "-r", "--contains", sha):
        raise core.Fail(f"this harness is at {sha[:12]}, which is not pushed: {how}")
    return repo, sha


def pin(given: str, main: Path) -> tuple[str, str]:
    """The harness CI will run: this one, or the one the caller names."""
    if given == "installed":
        repo, sha = installed()
    else:
        m = re.fullmatch(r"([\w.-]+/[\w.-]+)@([0-9a-f]{40})", given)
        if not m:
            raise core.Usage(f"--ci takes <owner>/<repo>@<40-digit commit>, not {given}")
        repo, sha = m[1], m[2]
    seen = core.gh("api", f"repos/{repo}", "--jq", ".private", cwd=main)
    if seen.returncode == 0 and seen.stdout.strip() == "true":
        raise core.Fail(f"{repo} is private, so CI could fetch it only with a secret, and this workflow has none")
    if seen.returncode:
        print(f"WARN cannot see whether {repo} is public. CI fetches it without a secret, so it has to be")
    return repo, sha


def refuse(main: Path, cfg: dict) -> None:
    """Say no before anything is written, where CI could check nothing."""
    remote, base = cfg["repo"]["remote"], cfg["repo"]["base"]
    if cfg["repo"].get("policy") != "solo" and core.git_run(
            main, "cat-file", "-e", f"{remote}/{base}:{core.CONFIG_PATH}").returncode:
        raise core.Fail(f"no CI workflow for this repo: {core.CONFIG_PATH} is not committed on {base}, so CI cannot know "
                        "the checks you approved. `harness verify` on your machine does them")
    needs = [name for name in ("typecheck", "lint", "test") if "{sim}" in (cfg["commands"].get(name) or "")]
    if needs:
        raise core.Fail(f"no CI workflow for this repo: {', '.join(needs)} needs {{sim}}, a simulator only a run on your "
                        "machine claims")
    if not re.fullmatch(r"[\w./-]+", cfg["repo"]["branch_prefix"]):
        raise core.Usage(f"[repo] branch_prefix {cfg['repo']['branch_prefix']!r} cannot go into a workflow")


def write(main: Path, cfg: dict, repo: str, sha: str) -> None:
    """Write the workflow. In one that is there already only the pin changes, so added steps stay."""
    path = main / PATH
    if path.exists():
        text, n = _PIN.subn(rf"\g<1>{repo}\g<2>{sha}", path.read_text())
        if n != 1:
            raise core.Fail(f"{PATH} has no harness pin to update: remove the file and run this again")
        print(f"PINNED {PATH} to {repo}@{sha[:12]}")
    else:
        values = {"PREFIX": cfg["repo"]["branch_prefix"], "HARNESS": repo, "COMMIT": sha,
                  "RUNNER": "macos-latest" if core.adapter_name(cfg) == "ios" else "ubuntu-latest"}
        text = re.sub(r"__([A-Z]+)__", lambda m: values[m[1]], TEMPLATE.read_text())
        print(f"WROTE {PATH} (the harness at {repo}@{sha[:12]})")
        print("NEXT add the steps that install this repo's tools where the file says so. It counts once it is on the base")
        copied = cfg["worktree"].get("copy", [])
        if copied:
            print(f"WARN CI does not have {', '.join(copied)}: a check that needs one fails there, and the Verifier then "
                  "runs everything itself")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
