"""Secrets every adapter's repo may have: auth headers in a text, and secret files in the repo root."""
from __future__ import annotations

import os
import re
from pathlib import Path

import core

# Scrub auth material from verify logs/evidence before it hits disk. `Bearer $TOKEN` names a variable and
# holds no secret, so it stays: a Proof's command has to run again on the PR head.
_VARIABLE = r"\$(?:\w+|\{\w+\})(?=[\s'\"\\]|$)"
_AUTH_PATTERNS = (
    (re.compile(rf"(?i)(Authorization:\s*Bearer\s+)(?!{_VARIABLE})\S+"), r"\1***"),
    (re.compile(rf"(?i)(Authorization:\s+)(?!(?:Bearer\s+)?{_VARIABLE})\S+"), r"\1***"),
    (re.compile(rf"(?i)\b(Bearer\s+)(?!{_VARIABLE})[^\s'\"\\]+"), r"\1***"),
)


def _pattern_list(value) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value]


def secret_patterns(main: Path) -> list[str]:
    """Same extra globs the guard passes to is_secret."""
    return _pattern_list(core.load_config(main).get("secrets", {}).get("patterns"))


def _tracked_root(main: Path) -> set[str]:
    p = core.git_run(main, "ls-files")
    if p.returncode != 0:
        return set()
    return {line.strip() for line in p.stdout.splitlines() if line.strip() and "/" not in line}


def root_secret_files(main: Path) -> list[str]:
    """Untracked root secret filenames, including [secrets] patterns (for worktree.copy / doctor)."""
    extra = secret_patterns(main)
    tracked = _tracked_root(main)
    return sorted(
        f for f in os.listdir(main)
        if (main / f).is_file() and f not in tracked and core.is_secret(f, extra)
    )


def redact_auth(text: str, secrets: list[str] | tuple[str, ...] = ()) -> str:
    """Replace bearer/Authorization material and configured secret values with ***."""
    for pat, repl in _AUTH_PATTERNS:
        text = pat.sub(repl, text)
    for secret in secrets:
        if len(secret) >= 4 and secret in text:
            text = text.replace(secret, "***")
    return text
