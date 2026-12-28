"""Score a reviewer on a planted diff. The model program is `HARNESS_CLAUDE`, else `claude`."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import core
import plugin_freshness

RANK = {"P1": 1, "P2": 2, "P3": 3}
WITHIN = 5
# The reviewers that need a saved score. A plan or design reviewer has none.
SCORED = ("code-reviewer", "fresh-eyes-reviewer", "security-reviewer")
SCHEMA = Path("skills") / "build" / "references" / "run-files.md"
# The git commands a reviewer needs. None of these runs another program or changes the repo.
GIT_READS = ("diff", "log", "show", "rev-parse", "blame", "status", "ls-files", "ls-tree", "cat-file", "merge-base")

# What a headless reviewer is told about `limits`. The Verifier says the same.
READ_ONLY = """- Run git only as `git -C <ROOT> …`, one command at a time, to read. Every other command is refused, and so is a file outside ROOT and this folder."""
WRITE_OUT = """- Write OUT even when you find nothing: `"findings": []`. A review without OUT counts as failed."""


class ReviewerError(Exception):
    """The reviewer crashed or wrote nothing that can be scored. Not a miss."""


def _root() -> Path:
    return plugin_freshness.plugin_root()


def _git(repo: Path, *args: str) -> str:
    return core.git_run(repo, "-c", "user.email=eval@harness.local", "-c", "user.name=eval", *args,
                        check=True).stdout.strip()


def build_repo(case: Path) -> tuple[Path, str]:
    """A throwaway repo: one commit of `base/`, then the `change/` overlay."""
    repo = Path(tempfile.mkdtemp(prefix="eval-"))
    _git(repo, "init", "-q", "-b", "main")
    shutil.copytree(case / "base", repo, dirs_exist_ok=True)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    shutil.copytree(case / "change", repo, dirs_exist_ok=True)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "change")
    head = _git(repo, "rev-parse", "HEAD")
    return repo, f"{base}..{head}"


def agent_file(reviewer: str) -> Path:
    return _root() / "agents" / f"{reviewer}.md"


def agent_parts(path: Path) -> tuple[str, str, str]:
    raw = path.read_text()
    model, effort, body = "", "", raw
    if raw.startswith("---"):
        _, front, body = raw.split("---", 2)
        for line in front.splitlines():
            if line.startswith("model:"):
                model = line.split(":", 1)[1].strip()
            elif line.startswith("effort:"):
                effort = line.split(":", 1)[1].strip()
    return model, effort, body.strip()


def case_triggers(case: Path, repo: Path) -> list[str]:
    """The triggers a real run would name for this case: a Risk area, or a Sensitive path in the diff."""
    import risk
    text = (case / "intent.md").read_text() if (case / "intent.md").is_file() else ""
    names = []
    for line in text.splitlines():
        if line.startswith("Risk areas:"):
            names = [part.strip().lower() for part in line.split(":", 1)[1].split(",")
                     if part.strip() and part.strip().lower() != "none"]
            break
    changed = [path for path in _git(repo, "diff", "--name-only", "HEAD~1", "HEAD").splitlines() if path]
    paths = risk.sensitive_in(changed, {})
    out = []
    if names:
        out.append("risk area " + ", ".join(names))
    if paths:
        out.append("sensitive path " + ", ".join(paths))
    return out


def prompt_for(reviewer: str, body: str, repo: Path, range_: str, folder: Path, case: Path) -> str:
    """The same inputs a real run gives this reviewer. Fresh-eyes gets no contract or run folder.

    What it has to read is copied into its folder, because it may read nothing outside that and the repo.
    """
    lines = [body, "", "**Nobody is there to answer a question.**", READ_ONLY, WRITE_OUT,
             "", f"ROOT: {repo}", f"RANGE: {range_}", f"OUT: {folder / 'out.json'}"]
    schema = folder / "run-files.md"
    if reviewer != "fresh-eyes-reviewer":
        shutil.copyfile(_root() / SCHEMA, schema)
    if reviewer == "security-reviewer":
        triggers = "; ".join(case_triggers(case, repo)) or "none"
        lines += [f"TRIGGERS: {triggers}", f"SCHEMA: {schema}"]
    elif reviewer != "fresh-eyes-reviewer":
        run = folder / "run"
        run.mkdir()
        shutil.copyfile(case / "intent.md", run / "intent.md")
        shutil.copyfile(case / "contract.md", run / "contract.md")
        (run / "state.yaml").write_text(f'contract: "{run / "contract.md"}"\n')
        lines += [f"RUN: {run}", f"SCHEMA: {schema}"]
    return "\n".join(lines) + "\n"


def verdict(findings: list, expect: dict) -> str:
    if expect.get("clean"):
        if any(f.get("severity") in ("P1", "P2") for f in findings):
            return "false-alarm"
        return "clean"
    return "caught" if caught(findings, expect) else "missed"


def combine(verdicts: list[str]) -> str:
    """Every repeat has to catch a bug. One false alarm is enough to count."""
    if "false-alarm" in verdicts:
        return "false-alarm"
    if "missed" in verdicts:
        return "missed"
    if "caught" in verdicts:
        return "caught"
    return verdicts[-1]


def caught(findings: list, expect: dict) -> bool:
    want = expect["file"].replace("\\", "/")
    floor = RANK[expect["severity"]]
    for finding in findings:
        path = str(finding.get("file", "")).replace("\\", "/")
        if path != want and not path.endswith("/" + want):
            continue
        if abs(int(finding["line"]) - int(expect["line"])) > WITHIN:
            continue
        if expect.get("origin") and finding.get("origin") != expect["origin"]:
            continue
        if RANK[finding["severity"]] <= floor:
            return True
    return False


def limits(root: Path, folder: Path) -> list[str]:
    """Flags that keep a reviewer to reading ROOT and writing in its folder.

    It starts in that folder, so no settings, hook, MCP server or guide in the PR's tree is loaded.
    """
    return ["--output-format", "json", "--add-dir", str(root), "--setting-sources", "user", "--strict-mcp-config",
            "--permission-mode", "dontAsk", "--tools", "Read,Grep,Glob,Bash,Write",
            "--allowedTools", f"Edit(/{folder}/**)", *(f"Bash(git -C {root} {name}:*)" for name in GIT_READS)]


def failed_inside(stdout: str) -> bool:
    try:
        return json.loads(stdout).get("is_error") is True
    except (ValueError, AttributeError):
        return False


def run_reviewer(program: str, model: str, effort: str, prompt: str, cwd: Path, *flags: str,
                 timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [program, "-p", prompt, "--model", model, "--effort", effort, *flags],
        cwd=cwd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout,
    )


def score_case(reviewer: str, case_name: str) -> str:
    case = _root() / "evals" / "cases" / case_name
    expect = json.loads((case / "expect.json").read_text())
    model, effort, body = agent_parts(agent_file(reviewer))
    repo, range_ = build_repo(case)
    repo = repo.resolve()  # a permission rule holds the real path, and macOS links its temp folder
    folder = Path(tempfile.mkdtemp(prefix="eval-out-")).resolve()
    prompt = prompt_for(reviewer, body, repo, range_, folder, case)
    program = os.environ.get("HARNESS_CLAUDE", "claude")
    try:
        result = run_reviewer(program, model, effort, prompt, folder, *limits(repo, folder))
    except OSError as e:
        raise ReviewerError(f"{reviewer} {case_name}: error: reviewer could not start: {e}")
    log = folder / "reviewer.log"
    log.write_text(result.stdout + result.stderr)
    if result.returncode != 0:
        raise ReviewerError(f"{reviewer} {case_name}: error: reviewer exited {result.returncode}; read {log}")
    if failed_inside(result.stdout):
        raise ReviewerError(f"{reviewer} {case_name}: error: reviewer ended with an error; read {log}")
    try:
        findings = json.loads((folder / "out.json").read_text())["findings"]
        if not isinstance(findings, list):
            raise TypeError
    except (OSError, json.JSONDecodeError, KeyError, TypeError):
        raise ReviewerError(
            f"{reviewer} {case_name}: error: reviewer wrote nothing this command can score; read {log}")
    return verdict(findings, expect)


def case_names() -> list[str]:
    root = _root() / "evals" / "cases"
    return sorted(p.name for p in root.iterdir() if p.is_dir())


def case_files() -> list[Path]:
    root = _root() / "evals" / "cases"
    return sorted(p for p in root.rglob("*") if p.is_file())


def fingerprint(reviewer: str) -> str:
    """Agent file, the findings schema that reviewer is told to follow, and the case set."""
    digest = hashlib.sha256()
    digest.update(agent_file(reviewer).read_bytes())
    if reviewer != "fresh-eyes-reviewer":
        digest.update((_root() / SCHEMA).read_bytes())
    root = _root() / "evals" / "cases"
    for path in case_files():
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def scores_path() -> Path:
    return _root() / "evals" / "scores.json"


def load_scores() -> dict:
    path = scores_path()
    if not path.is_file():
        return {}
    return json.loads(path.read_text())


def save_score(reviewer: str, model: str, rows: list[tuple[str, str]], reason: str = "") -> None:
    scores = load_scores()
    row = {
        "fingerprint": fingerprint(reviewer),
        "model": model,
        "caught": sum(1 for _, verdict_ in rows if verdict_ == "caught"),
        "missed": [name for name, verdict_ in rows if verdict_ == "missed"],
        "false_alarms": [name for name, verdict_ in rows if verdict_ == "false-alarm"],
        "date": dt.date.today().isoformat(),
    }
    if reason:
        row["reason"] = reason
    scores[reviewer] = row
    scores_path().write_text(json.dumps(scores, indent=2) + "\n")


def is_worse(old: dict, rows: list[tuple[str, str]]) -> bool:
    caught = sum(1 for _, verdict_ in rows if verdict_ == "caught")
    missed = {name for name, verdict_ in rows if verdict_ == "missed"}
    alarms = {name for name, verdict_ in rows if verdict_ == "false-alarm"}
    return (caught < old.get("caught", 0)
            or bool(missed - set(old.get("missed") or []))
            or bool(alarms - set(old.get("false_alarms") or [])))


def cmd_check() -> int:
    scores, problems = load_scores(), []
    for reviewer in SCORED:
        if reviewer not in scores:
            problems.append(f"{reviewer} has no saved score: harness eval --reviewer {reviewer}")
        elif scores[reviewer].get("fingerprint") != fingerprint(reviewer):
            problems.append(f"{reviewer} is out of date: harness eval --reviewer {reviewer}")
    if problems:
        raise core.Fail("\n".join(problems))
    return 0


def confirm(reviewer: str, runs: int) -> None:
    """Ask before tokens are spent. With nobody to ask, refuse."""
    model, _, _ = agent_parts(agent_file(reviewer))
    what = f"{runs} reviewer run{'' if runs == 1 else 's'} of {reviewer} on {model}"
    if not sys.stdin or not sys.stdin.isatty():
        raise core.Fail(f"no reviewer was started: this is {what}, it spends tokens, "
                        "and there is no terminal to ask on. Pass --yes to run it")
    print(f"This starts {what}, and spends tokens. Go on? [y/N] ", end="", flush=True)
    if sys.stdin.readline().strip().lower() not in ("y", "yes"):
        raise core.Fail("no reviewer was started")


def cmd_eval(a) -> int:
    if a.action == "check":
        return cmd_check()
    if not a.reviewer:
        raise core.Usage("eval needs --reviewer")
    if a.reviewer not in SCORED:
        raise core.Usage(f"{a.reviewer} is not scored: use one of {', '.join(SCORED)}")
    if a.repeat < 1:
        raise core.Usage("--repeat must be at least 1")
    names = [a.case] if a.case else case_names()
    if a.case and a.case not in case_names():
        raise core.Usage(f"no eval case {a.case}")
    if not a.yes:
        confirm(a.reviewer, len(names) * a.repeat)
    rows = []
    try:
        for name in names:
            verdicts = [score_case(a.reviewer, name) for _ in range(a.repeat)]
            rows.append((name, combine(verdicts)))
    except ReviewerError as e:
        raise core.Fail(str(e))
    for name, verdict_ in rows:
        print(f"{a.reviewer} {name}: {verdict_}")
    if not a.case:
        reason = (a.reason or "").strip()
        old = load_scores().get(a.reviewer)
        if old and is_worse(old, rows) and not reason:
            raise core.Fail(f"{a.reviewer} score is worse than the saved one: pass --reason")
        model, _, _ = agent_parts(agent_file(a.reviewer))
        save_score(a.reviewer, model, rows, reason)
        print(f"saved to {scores_path()}")
    return 0


def register(sub) -> None:
    s = sub.add_parser("eval", help="score a reviewer on a planted diff")
    s.add_argument("action", nargs="?", choices=["check"],
                   help="check fails on a missing or out-of-date score, and does not run a reviewer")
    s.add_argument("--reviewer", help="one of " + ", ".join(SCORED))
    s.add_argument("--case", help="one case directory name under evals/cases")
    s.add_argument("--repeat", type=int, default=1, help="run each case this many times")
    s.add_argument("--yes", action="store_true", help="start the reviewers without asking")
    s.add_argument("--reason", help="why a worse score replaces the saved one")
    s.set_defaults(fn=cmd_eval)
