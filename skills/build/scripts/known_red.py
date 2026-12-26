"""What makes two failures the same one: the signature a Known-red is compared by."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import flaky

# What differs between two runs of the same failure. Every other digit belongs to a name or a value.
_ADDRESS = re.compile(r"\b0x[0-9a-fA-F]+\b|(?<=\blocalhost:)\d+|\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b")
_VARIES = (
    _ADDRESS,
    re.compile(r"\b\d{4}-\d\d-\d\d[T ](?=\d\d:)|\b\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?\b"),  # a clock time
    re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?:\s*\(\d+(?:\.\d+)?\))?\s*"  # a duration
               r"(?:ms|s|m|secs?|seconds?|mins?|minutes?)\b"),
    re.compile(r"(?<=\.)(\w+)(?::\d+(?::\d+)?|\(\d+(?:,\d+)?\))(?!\w)"),  # a line: `a.py:12`, `a.ts:3:7`, `a.ts(3,7)`
    re.compile(r"(?i)\blines?\s+\d+(?:-\d+)?"),
    re.compile(r"^(\s*[^\s:]+):\d+(?::\d+)?(?=:)"),  # `Makefile:12: …`
    re.compile(r"(?<=failed on )'[^']*'|(?<=\w)\[\d+:\d+\]"),  # Xcode: a simulator clone with its pid, `App[12:345]`
    re.compile(r"^\s*\d+:\d+(?=\s)"),  # eslint: `  12:5  error …`
    # How many tests did not fail. It grows with every test the run adds, and hides no failure.
    re.compile(r"\b\d+(?=\s+(?:passed|passing|skipped|total|ignored|filtered out|measured|warnings?|tests?(?!\s+fail))\b)"),
    re.compile(r"((?:# (?:passed|skipped)|\d failed) )\(\d+\)"),  # vitest: `1 failed | 5 passed (6)`
)


def failure_signature(text: str, root: Path, find=flaky.failed_tests) -> str:
    """The failing tests by name, and the failing lines without what varies between two runs.

    The same failure on base and branch compares equal. Another test, or one more failure, does not.
    """
    text = text.replace(str(root), "ROOT")
    lines = [l for l in text.splitlines() if re.search(r"(?i)\b(fail|failed|error|assert)", l)]
    norm = []
    for line in lines or text.splitlines()[-30:]:
        for pattern in _VARIES:
            line = pattern.sub(lambda m: f"{m[1]}#" if m.re.groups else "#", line)
        norm.append(line.strip())
    names = [_ADDRESS.sub("#", name) for name in find(text)]
    return hashlib.sha256("\n".join([*sorted(names), "", *sorted(norm)]).encode()).hexdigest()[:16]


def test_namer(ad):
    """The adapter's `failed_tests(output)` hook, or the shared runner patterns."""
    return getattr(ad, "failed_tests", flaky.failed_tests)
