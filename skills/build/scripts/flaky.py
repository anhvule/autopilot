"""Flaky tests: a failure that passes when retried on the same build is recorded, not absorbed.

A failing test run leaves its test names in `logs/flaky-pending.json`. A pass of the same
command on the same build moves them to `verify/flaky.jsonl` and the journal. A pass on a
changed tree is a fix, so the pending names are dropped.
"""
from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath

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
    return list(dict.fromkeys(row["test"] for row in rows(run_dir)))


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


def observe(run, where: str, cmd: str, passed: bool, output: str, build: str, at: str,
            find=failed_tests) -> None:
    """Note one test run. A pass after a failure of the same command and build records flakes."""
    path = run.dir / "logs" / "flaky-pending.json"
    pending = json.loads(path.read_text()) if path.is_file() else {}
    key = f"{where}\n{cmd}"  # a narrower command that passes must not clear the wider one's failure
    last = pending.pop(key, None)
    same = bool(last) and last["build"] == build
    if not passed:
        seen = (last["tests"] if same else []) + find(output)
        pending[key] = {"build": build, "tests": list(dict.fromkeys(seen))}
    elif same:
        if last["tests"]:
            record(run, where, last["tests"], build, at)
        else:
            run.journal("flaky", f"{where}: passed on retry; the failing output named no test")
            print(f"WARN {where} passed on retry, but the failing output named no test")
    elif not last:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pending))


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
