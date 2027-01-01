"""What was used on each local day: by the runs, and by the Verifier's own reviews. The Ledger keeps it as `day_use`.

It is there only once a Day ceiling was set. `counted` has what is in some day already of each ticket, so a pass adds only
what is new since the last one, also after a restart or a `reset`. A day can also have `ceiling`, the owner's higher one for
that day, `waiting`, the ready tickets it holds back, and `told`, the ceilings the owner was told of.
"""
from __future__ import annotations

import zoneinfo
from datetime import date, datetime, timedelta
from datetime import time as clock

RUNS, REVIEWS = "runs", "reviews"
KEPT_DAYS = 30


def zone(name: str | None) -> zoneinfo.ZoneInfo | None:
    """The timezone of this IANA name. None is the machine's own. ValueError when there is no such one."""
    if name is None:
        return None
    try:
        return zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError, TypeError, AttributeError, OSError):
        raise ValueError(f"{name!r} is no timezone, as in \"Asia/Singapore\"") from None


def day_of(at: float, tz: zoneinfo.ZoneInfo | None) -> str:
    return datetime.fromtimestamp(at, tz).date().isoformat()


def ends_at(day: str, tz: zoneinfo.ZoneInfo | None) -> str:
    midnight = datetime.combine(date.fromisoformat(day) + timedelta(days=1), clock.min, tz)
    return (midnight if tz else midnight.astimezone()).isoformat()


def new_row() -> dict:
    return {RUNS: 0, REVIEWS: 0, "uncounted": []}


def used(row: dict) -> int:
    return row[RUNS] + row[REVIEWS]


def right(kept) -> bool:
    """It has the shape that the Autopilot writes."""
    days = kept.get("days") if isinstance(kept, dict) else None
    return isinstance(days, dict) and all(
        isinstance(row, dict) and type(row.get(RUNS)) is type(row.get(REVIEWS)) is int and isinstance(row.get("uncounted"), list)
        and isinstance(row.get("waiting", []), list) and type(row.get("ceiling", 0)) in (int, float)
        for row in days.values())


class DayUse:
    def __init__(self, kept: dict):
        self.days: dict = kept.setdefault("days", {})
        self.counted: dict = kept.setdefault("counted", {})

    def row(self, day: str) -> dict:
        return self.days.setdefault(day, new_row())

    def note(self, ticket: str, part: str, total: int | None, day: str) -> int:
        """Keep that this much of the ticket is counted, and give what of it is new. An unknown total changes nothing."""
        if total is None:
            return 0
        mark = self.counted.setdefault(ticket, {})
        new = total - mark.get(part, 0)  # below 0 when a transcript is gone: what it used is in its day already
        mark.update({part: total, "seen": day})
        return max(new, 0)

    def add(self, ticket: str, part: str, total: int | None, day: str) -> None:
        if new := self.note(ticket, part, total, day):
            self.row(day)[part] += new
        if part == RUNS and total is not None and ticket in self.days.get(day, {}).get("uncounted", []):
            self.days[day]["uncounted"].remove(ticket)

    def missed(self, ticket: str, day: str) -> None:
        """This run was worked on that day, and nobody can say what it used."""
        if ticket not in self.row(day)["uncounted"]:
            self.days[day]["uncounted"].append(ticket)

    def drop_old(self, day: str) -> None:
        first = (date.fromisoformat(day) - timedelta(days=KEPT_DAYS)).isoformat()
        for old in [name for name in self.days if name < first]:
            del self.days[old]
        for ticket in [ticket for ticket, mark in self.counted.items() if mark["seen"] < first]:
            del self.counted[ticket]
