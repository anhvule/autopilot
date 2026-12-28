"""Flaky tests: a failure that passes when retried on the same build is recorded, not absorbed.

A failing test run leaves its test names in `logs/flaky-pending.json`, under its command. Only a
pass of that command, or of one that covers it, settles them. On the same build, or on a tree
whose changes cannot explain the pass, they move to `verify/flaky.jsonl` and the journal. On a
tree with other changes the pass is a fix. A named failure nothing has settled blocks `done`.
"""
from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath

import core

PROSE = (".md", ".markdown", ".rst", ".adoc")
_PATH = r"[^\s>:]+\.[cm]?[jt]sx?"
_UNITTEST = re.compile(r"(?m)^(?:FAIL|ERROR): (\w+) \(([\w.]+)\)")
_NAME_PATTERNS = (
    re.compile(r"(?m)^(?:FAILED|ERROR) (\S+\.py(?:::.+?)?)(?: - .*)?$"),         # pytest
    re.compile(r"(?m)^\s*--- FAIL: (\S+)"),                                     # go
    re.compile(r"(?m)^test (\S+) \.\.\. FAILED"),                               # cargo
    re.compile(r"Test Case '-\[([\w.]+ \w+)\]' failed"),                        # XCTest
    re.compile(r"Test case '([^']+)' failed"),                                  # Xcode 27
    re.compile(r'(?m)^\W*Test (?!Case\b|case\b|run\b)(\w+\(.*?\)|".+?") (?:failed|recorded)'),  # Swift Testing
    re.compile(rf"(?m)^\s*(?:FAIL|[×✗])\s+({_PATH} > .+?)(?:\s+\d+\s*m?s)?$"),  # vitest
)
_JEST_FILE = re.compile(rf"^\s*FAIL\s+({_PATH})\s*$")
_JEST_TEST = re.compile(r"^\s*● (.+ › .+?)\s*$")
_RETRY_PASS = re.compile(r"(?m)^\s*[✓√]\s+(.+?)\s*\(retry\s*x?\d+\)", re.I)


def failed_tests(output: str) -> list[str]:
    """Names of the failing tests in a runner's output, in the order first seen."""
    names = [f"{m[2]}" if m[2].endswith(f".{m[1]}") else f"{m[2]}.{m[1]}"
             for m in _UNITTEST.finditer(output)]
    for pattern in _NAME_PATTERNS:
        names += pattern.findall(output)
    current = ""
    for line in output.splitlines():
        if m := _JEST_FILE.match(line):
            current = m[1]
        elif current and (m := _JEST_TEST.match(line)):
            names.append(f"{current} > {m[1]}")
    return list(dict.fromkeys(n.strip() for n in names))


def retry_passes(output: str) -> list[str]:
    """Tests the runner itself retried into a pass (vitest `--retry`)."""
    return list(dict.fromkeys(_RETRY_PASS.findall(output)))


def rows(run_dir: Path) -> list[dict]:
    path = run_dir / "verify" / "flaky.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def names(run_dir: Path) -> list[str]:
    return list(dict.fromkeys(row["test"] for row in rows(run_dir) if row["test"]))


def nameless(run_dir: Path) -> list[dict]:
    """The retry-passes whose failing output named no test, less those the owner accepted: nobody can say what is flaky."""
    return [row for row in rows(run_dir) if not row["test"] and not row.get("accepted")]


def accepted(run_dir: Path) -> list[str]:
    """The commands of the retry-passes the owner accepted."""
    return list(dict.fromkeys(row["cmd"] for row in rows(run_dir) if row.get("accepted")))


def nameless_row(run_dir: Path, cmd: str, build: str) -> int:
    """Which row of `verify/flaky.jsonl` the owner may accept: the oldest one of this command and build still open."""
    if len(build) < 7:
        raise core.Usage("--build needs at least 7 characters of the build `done` names")
    here = [(n, row) for n, row in enumerate(rows(run_dir)) if row["build"].startswith(build)]
    open_rows = [n for n, row in here if not row["test"] and not row.get("accepted") and _same(row.get("cmd", ""), cmd)]
    if open_rows:
        return open_rows[0]
    named = [row["test"] for _, row in here if row["test"] and cmd and any(
        _same(row.get(k, ""), cmd) for k in ("cmd", "where", "test"))]
    if named:
        raise core.Usage(f"that retry-pass names a test, {named[0]}: name it in the handoff and the PR body, or fix it")
    raise core.Usage(f"no open retry-pass without a test name for `{cmd}` on build {build}")


def accept(run, index: int, cmd: str, build: str, words: str, at: str) -> None:
    """Mark one row accepted. The row stays, and a later retry-pass of the same command gets its own."""
    found = rows(run.dir)
    row = found[index] if index < len(found) else {}
    if row.get("test") or row.get("accepted") or not _same(row.get("cmd", ""), cmd) or not row["build"].startswith(build):
        raise core.Fail("verify/flaky.jsonl has changed since the owner looked: nothing was accepted")
    row.update(accepted=words, accepted_at=at)
    (run.dir / "verify" / "flaky.jsonl").write_text("".join(json.dumps(one) + "\n" for one in found))


def _same(one: str, other: str) -> bool:
    return " ".join(one.split()) == " ".join(other.split())


def unnamed_commands(text: str, commands: list[str]) -> list[str]:
    """The accepted retry-passes whose command this text never names."""
    text = " ".join(text.split())
    return [cmd for cmd in commands if " ".join(cmd.split()) not in text]


def unnamed(text: str, tests: list[str]) -> list[str]:
    """The flaky tests this text never names."""
    return [t for t in tests if not re.search(rf"(?<!\w){re.escape(t)}(?!\w)", text)]


def record(run, where: str, tests: list[str], build: str, at: str) -> None:
    path = run.dir / "verify" / "flaky.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        for test in tests:
            f.write(json.dumps({"test": test, "where": where, "build": build, "at": at}) + "\n")
    for test in tests:
        run.journal("flaky", f"{where}: {test} failed, then passed on retry")
        print(f"FLAKY {test} ({where})")


def record_nameless(run, where: str, cmd: str, build: str, at: str) -> None:
    path = run.dir / "verify" / "flaky.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps({"test": "", "where": where, "cmd": cmd, "build": build, "at": at}) + "\n")
    run.journal("flaky", f"{where}: passed on retry; the failing output named no test")
    print(f"WARN {where} passed on retry, but the failing output named no test: `done` refuses that")


def _pending_path(run) -> Path:
    return run.dir / "logs" / "flaky-pending.json"


def _pending(run) -> dict:
    path = _pending_path(run)
    saved = json.loads(path.read_text()) if path.is_file() else {}
    return {key: entry for key, entry in saved.items() if entry.get("tree")}  # older entries name no tree


def _save(run, pending: dict) -> None:
    path = _pending_path(run)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pending))


def _changed(root: Path, old: str, new: str) -> list[str] | None:
    """Files that differ between two trees. None when git no longer has one of them."""
    p = core.git_run(root, "diff", "--name-only", "--no-renames", "-z", old, new)
    return None if p.returncode else [rel for rel in p.stdout.split("\0") if rel]


def _cannot_explain(root: Path, old: str, new: str) -> bool:
    """Whether the changes between two trees cannot be why a test went from red to green.

    Only prose that no other file names is known to reach no test. Any other file might be
    code the test runs, so changing it counts as a fix.
    """
    changed = _changed(root, old, new)
    if not changed:  # the same files on another build: the simulator or toolchain changed
        return False
    if any(PurePosixPath(rel).suffix.lower() not in PROSE for rel in changed):
        return False
    others = [f":(exclude,icase)*{suffix}" for suffix in PROSE]
    return not any(core.git_run(root, "grep", "-qIF", "-e", PurePosixPath(rel).name,
                                new, "--", ".", *others).returncode == 0 for rel in changed)


def _untouched(tests: list[str], root: Path, old: str, new: str) -> list[str]:
    """The tests whose own file is the same in both trees."""
    texts = [(rel, core.git_run(root, "show", f"{tree}:{rel}").stdout)
             for rel in _changed(root, old, new) or [] for tree in (old, new)]
    return [test for test in tests if not any(text and in_file(test, rel, text) for rel, text in texts)]


def observe(run, where: str, cmd: str, passed: bool, output: str, build: str, tree: str, at: str,
            find=failed_tests, covers=None, env_failure: bool = False) -> None:
    """Note one test run of `cmd` on `build`, whose files are `tree`.

    `covers(entry)` says that this command also runs what an earlier, different one ran. A pass
    of any other command settles nothing: it may not have run the failing test.
    """
    pending = _pending(run)
    key = " ".join(cmd.split())
    if not passed:
        last, found = pending.pop(key, None), find(output)
        if env_failure and not found and not last:  # the environment failed, so no test did
            return
        kept = last["tests"] if last and (last["build"] == build or _cannot_explain(run.root, last["tree"], tree)) else []
        pending[key] = {"where": where, "cmd": key, "build": build, "tree": tree,
                        "tests": list(dict.fromkeys([*kept, *found]))}
        return _save(run, pending)
    settled = [k for k, entry in pending.items() if k == key or (covers and covers(entry))]
    for k in settled:
        entry = pending.pop(k)
        if entry["build"] != build and not _cannot_explain(run.root, entry["tree"], tree):
            continue  # a fix
        if entry["tests"]:
            record(run, where, entry["tests"], build, at)
        elif k == key:
            record_nameless(run, where, key, build, at)
    if settled:
        _save(run, pending)


def excuse(run, where: str) -> None:
    """These failures are Known-red: they need no pass before `done`. A later pass still shows a flake."""
    pending = _pending(run)
    for entry in pending.values():
        if entry["where"] == where:
            entry["known_red"] = True
    _save(run, pending)


def unsettled(run) -> list[dict]:
    """Named failures that no pass has settled, less the tests whose own file has changed since."""
    out = []
    for entry in _pending(run).values():
        tests = [] if entry.get("known_red") else _untouched(entry["tests"], run.root, entry["tree"], run.tree_id())
        if tests:
            out.append({**entry, "tests": tests})
    return out


def _declares(text: str, keyword: str, name: str) -> bool:
    return re.search(rf"\b(?:{keyword})\s+(?:\([^)]*\)\s*)?{re.escape(name)}\b", text) is not None


def in_file(test: str, rel: str, text: str) -> bool:
    """Whether `test` lives in the repo file `rel` with contents `text`."""
    head = re.split(r"::| > ", test)[0]
    if "." in head and ("::" in test or " > " in test):
        # The name starts with a path, which may be relative to a package directory.
        return rel == head or rel.endswith(f"/{head}")
    if " > " in test or " › " in test:
        title = re.split(r" > | › ", test)[-1]
        return any(f"{q}{title}{q}" in text for q in "\"'`")
    if test.startswith('"'):
        return test in text
    parts = [p for p in re.split(r"::|[. ]", test.split("(")[0].split("/")[0]) if p]
    if not parts:
        return False
    func, owners = parts[-1], parts[:-1]
    if rel.endswith(".py") and len(owners) >= 2:
        module = ".".join(owners[:-1])
        dotted = ".".join(PurePosixPath(rel).with_suffix("").parts)
        if dotted == module or dotted.endswith(f".{module}"):
            return True
    if not _declares(text, "def|func|fn", func):
        # A title that is no function name (vitest without a file path).
        return " " in test and any(f"{q}{test}{q}" in text for q in "\"'`")
    if not owners or rel.endswith((".rs", ".go")):
        return True
    owner = owners[-1]
    return PurePosixPath(rel).stem == owner or _declares(text, "class|struct|extension|enum|actor", owner)


def changed_by_run(tests: list[str], root: Path, changed: list[str]) -> list[tuple[str, str]]:
    """(test, file) for each flaky test whose file the run added or changed."""
    texts = {}
    for rel in changed:
        path = root / rel
        if path.is_file():
            texts[rel] = path.read_text(errors="replace")
    out = []
    for test in tests:
        hit = next((rel for rel, text in texts.items() if in_file(test, rel, text)), "")
        if hit:
            out.append((test, hit))
    return out
