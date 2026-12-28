"""Generic stack adapter: detect a repo's typecheck/lint/test commands and how to count tests that ran.

The core calls `detect(root)` (via `harness.py detect`, and later /harness:harness-init). Detection only reads
manifest files; it never runs anything. Every guess is a suggestion the owner can edit in config.toml.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from adapters.protocol import Adapter
from adapters.selectors import selected_tests

# How each runner reports the number of tests that ran, failures included.
# A deleted failing test must move this number. One or more capture groups; empty
# optional groups are skipped. A pattern with no group counts matching lines.
TEST_COUNT = {
    "vitest": r"Tests[^\n]*\((\d+)\)",
    "jest": r"Tests:[^\n]*?(\d+) total",
    "pytest": r"(\d+) (?:passed|failed|errors|error|skipped|xfailed|xpassed)",
    "unittest": r"Ran (\d+) tests?",
    "go": r"(?m)^\s*--- (?:PASS|FAIL|SKIP)",  # needs `go test -v`; each line counts 1
    "cargo": r"test result: \w+\. (\d+) passed(?:; (\d+) failed)?(?:; (\d+) ignored)?",
    "xctest": r"Executed (\d+) tests?",
    "swift": r"Executed (\d+) tests?",
}


def _node(root: Path) -> dict | None:
    pkg = root / "package.json"
    if not pkg.exists():
        return None
    scripts = json.loads(pkg.read_text()).get("scripts", {})
    pm = "pnpm" if (root / "pnpm-lock.yaml").exists() else "yarn" if (root / "yarn.lock").exists() else "npm"
    run = f"{pm} run" if pm == "npm" else pm

    def pick(*names):
        return next((f"{run} {n}" for n in names if n in scripts), "")

    test = pick("test:unit", "test")
    blob = " ".join(scripts.values())
    runner = "vitest" if "vitest" in blob else "jest" if "jest" in blob else ""
    typecheck = pick("typecheck", "type-check", "tsc", "check-types")
    if not typecheck and (root / "tsconfig.json").exists():
        typecheck = f"{'npx' if pm == 'npm' else pm} tsc --noEmit"
    return {"stack": "node", "typecheck": typecheck, "lint": pick("lint"), "test": test, "runner": runner}


def _python(root: Path) -> dict | None:
    py = root / "pyproject.toml"
    if not (py.exists() or (root / "setup.py").exists() or (root / "pytest.ini").exists()):
        return None
    text = py.read_text() if py.exists() else ""
    uv = "uv run " if (root / "uv.lock").exists() else ""
    pytest = "pytest" in text or (root / "pytest.ini").exists() or (root / "tests").is_dir()
    lint = f"{uv}ruff check ." if "ruff" in text else f"{uv}flake8" if "flake8" in text else ""
    typecheck = f"{uv}mypy ." if "mypy" in text else f"{uv}pyright" if "pyright" in text else ""
    # `python -m pytest` puts the repo root on sys.path; the bare `pytest` binary does not.
    if pytest:
        test = f"{uv}pytest -q" if uv else "python3 -m pytest -q"
    else:
        test = f"{uv}python -m unittest" if uv else "python3 -m unittest"
    return {"stack": "python", "typecheck": typecheck, "lint": lint, "test": test,
            "runner": "pytest" if pytest else "unittest"}


def _go(root: Path) -> dict | None:
    if not (root / "go.mod").exists():
        return None
    return {"stack": "go", "typecheck": "go vet ./...", "lint": "", "test": "go test -v ./...", "runner": "go"}


def _rust(root: Path) -> dict | None:
    if not (root / "Cargo.toml").exists():
        return None
    return {"stack": "rust", "typecheck": "cargo check --all-targets", "lint": "cargo clippy --all-targets",
            "test": "cargo test", "runner": "cargo"}


def _swift(root: Path) -> dict | None:
    if not (root / "Package.swift").exists():
        return None
    return {"stack": "swift", "typecheck": "swift build --build-tests", "lint": "", "test": "swift test",
            "runner": "swift"}


def _make(root: Path) -> dict | None:
    mk = root / "Makefile"
    if not mk.exists():
        return None
    targets = set(re.findall(r"(?m)^([A-Za-z][\w-]*):", mk.read_text()))

    def pick(*names):
        return next((f"make {n}" for n in names if n in targets), "")

    return {"stack": "make", "typecheck": pick("typecheck", "check"), "lint": pick("lint"),
            "test": pick("test"), "runner": ""}


def detect(root: Path) -> dict:
    """Best guess at [commands] for this repo. `stack` and `runner` explain the guess."""
    for probe in (_node, _python, _go, _rust, _swift, _make):
        found = probe(root)
        if found and found.get("test"):
            break
    else:
        found = found or {"stack": "unknown", "typecheck": "", "lint": "", "test": "", "runner": ""}
    found["tests_ran_regex"] = TEST_COUNT.get(found.get("runner", ""), "")
    return found


def count_tests(regex: str, output: str) -> int:
    """Tests that ran, per the runner's regex. A regex with no group counts matching lines."""
    if not regex:
        return -1
    found = re.findall(regex, output)
    if not found:
        return 0
    if not re.compile(regex).groups:
        return len(found)
    nums = []
    for item in found:
        parts = item if isinstance(item, tuple) else (item,)
        nums.extend(part for part in parts if part != "")
    return sum(int(x) for x in nums)


def failure_class(step: str, output: str, run=None) -> str | None:
    """Refine the step's failure class. A `failure-class: NAME` line in the command output wins.

    `step` is `build`, `test`, `lint`, or `server`. Return None to keep the step default.
    A stack adapter may give its own instead. The core ignores a name that
    is not a known failure class.
    """
    match = re.search(r"(?m)^failure-class:\s*([A-Z_]+)\s*$", output or "")
    return match.group(1) if match else None


ADAPTER = Adapter(name="generic", detect=detect, count_tests=count_tests, failure_class=failure_class,
                  selected_tests=selected_tests)
