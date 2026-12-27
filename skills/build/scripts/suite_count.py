"""I6, the test count: how many tests a command ran, and whether the ticket contract covers a drop.

The run's own `done` and the Verifier both decide this gate, from different trees and different contracts.
"""
from __future__ import annotations

import re

import core

SECTION = "removed tests"
UNCOUNTED = "adapter cannot count tests"


def removal_has_reason(line: str) -> bool:
    """A `## Removed tests` line is `<count or name>: <reason>`, both sides set."""
    subject, sep, reason = line.partition(":")
    return bool(sep) and bool(subject.strip()) and bool(reason.strip())


def removal_covers(line: str) -> int:
    """How many removed tests one declaration line accounts for.

    A bare integer is that many. Any other subject is one name, or several
    names separated by commas.
    """
    subject = line.split(":", 1)[0].strip()
    if subject.isdigit():
        return int(subject)
    return len([name for name in subject.split(",") if name.strip()])


def declared(text: str) -> tuple[list[str], list[str]]:
    """The removals a contract declares: (with a reason, without one)."""
    lines = core.contract_section_lines(text, SECTION)
    return [line for line in lines if removal_has_reason(line)], [line for line in lines if not removal_has_reason(line)]


def usable(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def on_base(res: dict, regex: str, logged: str) -> int | None:
    """What a finished test command counted on the base, or None when that is no count.

    A crash, or a zero printed by a command that already failed, is not a real zero: a fake base of zero would let
    every head pass. A clean exit that prints zero is an empty suite. A positive count is trusted even if the
    command failed, because those tests did run.
    """
    count = usable(res.get("tests_ran"))
    if count is None or (count == 0 and (not re.findall(regex, logged) or res.get("raw_exit", 0) != 0)):
        return None
    return count


def drop_problem(head: int, base: int, lines: list[str]) -> str:
    """Why `head` tests are too few, given the removals declared with a reason. '' when they are enough."""
    covered = sum(removal_covers(line) for line in lines)
    if base - head <= covered or head >= base:
        return ""
    return f"test count {head} is below base {base}" + (f"; declared removal covers {covered}" if lines else "")
