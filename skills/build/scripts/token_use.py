"""Where a run's tokens went, for its Scorecard, and what the scoreboard says about it beside how good the runs were.

A stretch begins where the run's own record says so: the journal, the recorded reviews and the commits they read. What
that cannot place is `other`. It measures and decides nothing: no gate and no cap reads a stretch.
"""
from __future__ import annotations

import bisect
import datetime as dt
import re
import statistics
from pathlib import Path

import core
import diagnosis
import review_rounds
import stale_base
import verification

COUNTS = ("input", "output", "cache_read", "cache_write")
UNKNOWN = "unknown"
DAYS = 14
INTENT = "intent accepted"  # what `harness intent` journals: the planning is over
INVESTIGATION = "investigation"
KINDS = ("quick", "full", INVESTIGATION, UNKNOWN)
BEFORE, PLANNING, BUILDING, PROVING, AFTER, OTHER = "before_lane", "planning", "building", "proving", "after_claim", "other"
# The stretches as the scoreboard adds them up, and in its words.
SAID = {BEFORE: "before the Lane", PLANNING: "planning", BUILDING: "building", "review_rounds": "Review rounds",
        "fix_rounds": "fix rounds", PROVING: "proving", AFTER: "after the claim", OTHER: "other"}


def counted(tokens) -> int | None:
    """What a run cap counts of a token record, a run's or a Scorecard's. None when it is unknown."""
    return tokens["input"] + tokens["output"] + tokens["cache_write"] if isinstance(tokens, dict) else None


def when(text) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(text).astimezone()
    except (TypeError, ValueError):
        return None


def local_day(text) -> str:
    """The machine's local day of this time, or `unknown`."""
    at = when(text)
    return at.date().isoformat() if at else UNKNOWN


def plus(into: dict, key: str, used: dict) -> None:
    """Add these counts to the ones under `key`."""
    row = into.setdefault(key, dict.fromkeys(COUNTS, 0))
    for name in COUNTS:
        row[name] += used[name]


def kind_of(state: core.State) -> str:
    """An investigation is a kind of its own, whatever its Lane."""
    return INVESTIGATION if diagnosis.investigates(state) else state.lane or UNKNOWN


# ---------------------------------------------------------------- the stretches of one run

START = dt.datetime.min.replace(tzinfo=dt.timezone.utc)


def _journal(d: Path) -> list[tuple[dt.datetime, str, str]]:
    path = d / "journal.md"
    found = re.findall(r"(?m)^- (\S+) \*\*([\w-]+)\*\* (.*)$", path.read_text()) if path.exists() else []
    return [(at, kind, text) for stamp, kind, text in found if (at := when(stamp))]


def _committed(main: Path, head: str) -> dt.datetime | None:
    """When this commit was made. None when the repo does not have it any more."""
    shown = core.git_run(main, "show", "-s", "--format=%cI", f"{head}^{{commit}}")
    return when(shown.stdout.strip()) if shown.returncode == 0 else None


def _rounds(reviews: list[dict], state: core.State, until: dt.datetime | None) -> list[list[dict]]:
    """The reviews of each Review round before the claim. A reviewer that reads another commit begins the next one."""
    out: list[list[dict]] = []
    for review in reviews:
        at, head = when(review.get("at")), str(review.get("head") or "")
        if review.get("kind") not in review_rounds.CHAINED or not at or until and at > until:
            continue
        if review_rounds.free_merge(head, state):
            continue
        if not out or any(one["kind"] == review["kind"] and one.get("head") != head for one in out[-1]):
            out.append([])
        out[-1].append(review)
    return out


def starts(r, d: Path, state: core.State, reviews: list[dict]) -> list[tuple[dt.datetime, str]]:
    """(when, stretch) in order of time: each stretch lasts until the next one.

    A Review round begins with the commit it reads and ends with its last recorded review. After the first claim
    everything is `after_claim`, later Review rounds too.
    """
    journal = _journal(d)

    def first(kind: str, pattern: str) -> dt.datetime | None:
        return next((at for at, k, text in journal if k == kind and re.match(pattern, text)), None)

    claim = first("shipped", "done checker passed") or when(state.claimed) or when(state.delivered)
    # `init` sets an investigation's Lane, and its Diagnosis is planning.
    lane = when(state.started) if diagnosis.investigates(state) else first("decided", r"lane (quick|full) \(")
    rounds = _rounds(reviews, state, claim)
    ends = when(rounds[0][0]["at"]) if rounds else claim
    planned = [at for at in (first("decided", INTENT), *(when(rv.get("at")) for rv in reviews if rv.get("kind") == "plan"))
               if at and not (ends and at > ends)]
    out = [(START, BEFORE if lane or not state.lane else OTHER)]
    if lane:
        # With no word of when the planning ended, it cannot be told from the building.
        out.append((lane, PLANNING if planned or state.closed_verdict else OTHER))
    if planned:
        out.append((max(planned), BUILDING))
    for n, group in enumerate(rounds, 1):
        before, began, recorded = out[-1][0], _committed(r.main, str(group[0].get("head"))), when(group[0]["at"])
        if began:
            out.append((min(max(began, before), recorded), f"review_{n}"))
        else:
            out += [(before, OTHER), (recorded, f"review_{n}")]
        fixing = n < len(rounds) or review_rounds.open_blocking(group)
        out.append((when(group[-1]["at"]), f"fix_{n}" if fixing else PROVING))
    return [one for one in out if not claim or one[0] < claim] + ([(claim, AFTER)] if claim else [])


class Parts:
    """The tokens of a run by stretch, by model and by local day. Each of the three adds up to the run's total."""

    def __init__(self, begins: list[tuple[dt.datetime, str]]):
        self.times, self.names = [at for at, _ in begins], [name for _, name in begins]
        self.stretches: dict = {}
        self.models: dict = {}
        self.days: dict = {}

    def add(self, row: dict, used: dict, aside: bool) -> None:
        """One message of a transcript. `aside`: a subagent of the run said it, not its own session."""
        if not any(used.values()):
            return
        at = when(row.get("timestamp"))
        plus(self.stretches, self.names[bisect.bisect_right(self.times, at) - 1] if at else OTHER, used)
        plus(self.models.setdefault(row["message"].get("model") or UNKNOWN, {}), "subagents" if aside else "session", used)
        plus(self.days, at.date().isoformat() if at else UNKNOWN, used)

    def found(self) -> dict:
        order = list(dict.fromkeys([*self.names, OTHER]))
        return {"by_stretch": {name: self.stretches[name] for name in order if name in self.stretches},
                "by_model": self.models, "by_day": dict(sorted(self.days.items()))}


# ---------------------------------------------------------------- what else a Scorecard says for the comparison

def claims(history: list[dict]) -> dict:
    """How many claimed heads the Verifier judged, and how many of them it passed.

    From the signed Verifications, one for each head, so a run cannot write it. A Stale base and a reviewer that crashed
    say nothing about the claim. A head that passed once the owner had dismissed a finding was right the first time.
    """
    def about_it(problem: str) -> bool:
        return not problem.startswith(stale_base.PREFIX) and not re.match(r"the \w+ review failed: ", problem)
    judged = [row for row in history if row["result"] == verification.PASS or any(map(about_it, row["problems"]))]
    return {"checked": len(judged), "verified_first": sum(row["result"] == verification.PASS for row in judged)}


def cap_notes(main: Path, key: str) -> dict:
    """Whether Autopilot warned this run before its Run cap, and stopped it at one. Only what its Ledger says is there:
    `warned` and `capped` on the ticket."""
    try:
        rec = core.autopilot_record(main, key)
    except ValueError:
        return {}
    return {name: True for name, noted in (("cap_warned", "warned"), ("cap_stopped", "capped")) if rec.get(noted)}


# ---------------------------------------------------------------- the scoreboard's blocks

def spent(card: dict) -> int | None:
    """A Scorecard's tokens. A count of 0 is a session nobody could read, so it is not known either."""
    return counted(card.get("tokens")) or None


def touches(card: dict) -> int:
    return sum(card["owner"].values()) + sum(card.get("needs_you", {}).values())


def median(numbers) -> int | str:
    return round(statistics.median(numbers)) if numbers else UNKNOWN


def quality(cards: list[dict]) -> dict:
    told = [card["claims"] for card in cards if "claims" in card]
    found = [card.get("findings") or {} for card in cards]
    return {"claims_checked": sum(c["checked"] for c in told), "verified_first": sum(c["verified_first"] for c in told),
            "claims_unknown": len(cards) - len(told), "P1": sum(f.get("P1", 0) for f in found),
            "P2": sum(f.get("P2", 0) for f in found), "escapes": sum(len(card["escapes"]) for card in cards),
            "owner_touches": sum(map(touches, cards))}


def _grouped(stretches: dict) -> dict:
    """One run's stretches, with its Review rounds and its fix rounds added up."""
    out: dict = {}
    for name, used in stretches.items():
        name = re.sub(r"^(review|fix)_\d+$", r"\1_rounds", name)
        out[name] = out.get(name, 0) + counted(used)
    return out


def of_kind(cards: list[dict]) -> dict:
    """The cost of these runs beside how good they were. A run whose tokens are unknown is in no sum and no median."""
    known = [(card, n) for card in cards if (n := spent(card))]
    parts = [card["tokens"]["by_stretch"] for card, _ in known if "by_stretch" in card["tokens"]]
    grouped = [_grouped(part) for part in parts]
    rounds = [counted(used) for part in parts for name, used in part.items() if name.startswith("review_")]
    verified = sum(card.get("evidence") == "verification" for card, _ in known)
    numbers = [n for _, n in known]
    return {"runs": len(cards), "tokens_unknown": len(cards) - len(known), "parts_unknown": len(known) - len(parts),
            "median": median(numbers), "highest": max(numbers, default=UNKNOWN),
            "stretches": {name: median([row.get(name, 0) for row in grouped]) for name in SAID
                          if any(name in row for row in grouped)},
            "review_rounds": len(rounds), "per_review_round": median(rounds),
            "verified": verified, "per_verified_delivery": round(sum(numbers) / verified) if verified else UNKNOWN,
            "quality": quality(cards)}


def run_cap(cards: list[dict]) -> dict:
    """The runs that were warned before a Run cap or stopped at one, against the rest."""
    def told(card: dict) -> bool:
        return bool(card.get("cap_warned") or card.get("cap_stopped"))
    sides = {"warned_or_stopped": [c for c in cards if told(c)], "rest": [c for c in cards if not told(c)]}
    out = {name: {"runs": len(side), "quality": quality(side)} for name, side in sides.items()}
    rates = [q["verified_first"] / q["claims_checked"] for side in out.values() if (q := side["quality"])["claims_checked"]]
    return {**out, "less_often": len(rates) == 2 and rates[0] < rates[1]}


def days(cards: list[dict], today: dt.date) -> dict:
    """The tokens of each of the last 14 local days, from every Scorecard. The median is of the days that used any."""
    names = [(today - dt.timedelta(days=n)).isoformat() for n in reversed(range(DAYS))]
    rows = {name: {"day": name, "runs": 0, "verifier_reviews": 0} for name in names}
    unplaced, uncounted = [], 0
    for card in cards:
        tokens, reviews = card.get("tokens"), card.get("verifier_reviews") or {}
        by_day = tokens.get("by_day") if isinstance(tokens, dict) else None
        if by_day is None and local_day(card.get("claimed") or card.get("delivered")) in rows:
            unplaced.append(card["ticket"])
        for key, found in (("runs", by_day or {}), ("verifier_reviews", reviews.get("by_day") or {})):
            for day in rows.keys() & found.keys():
                rows[day][key] += counted(found[day])
                uncounted += found[day].get("uncounted", 0)
    totals = {day: n for day, row in rows.items() if (n := row["runs"] + row["verifier_reviews"])}
    return {"days": list(rows.values()), "median": median(list(totals.values())),
            "highest": max(totals.values(), default=UNKNOWN), "highest_day": max(totals, key=totals.get, default=""),
            "runs_not_placed": unplaced, "reviews_not_counted": uncounted}


def totals(cards: list[dict], every: list[dict]) -> dict:
    """The scoreboard's numbers: `cards` are the finished runs it is about, `every` also the others, for the days."""
    kinds: dict = {kind: [] for kind in KINDS}
    for card in cards:
        kinds[card["kind"] if card["kind"] in kinds else UNKNOWN].append(card)
    return {"kinds": {kind: of_kind(group) for kind, group in kinds.items() if group}, "run_cap": run_cap(cards),
            "days": days(every, dt.datetime.now().astimezone().date())}


# ---------------------------------------------------------------- the same in words

def _n(value) -> str:
    return value if isinstance(value, str) else f"{value:,}"


def _runs(n: int) -> str:
    return f"{n} run{'s' * (n != 1)}"


def _quality_line(q: dict) -> str:
    unknown = f" ({_runs(q['claims_unknown'])} unknown)" if q["claims_unknown"] else ""
    return (f"verified the first time {q['verified_first']} of {q['claims_checked']} claims{unknown} · P1 {q['P1']} · "
            f"P2 {q['P2']} · escapes {q['escapes']} · owner touches {q['owner_touches']}")


def _kind_lines(kind: str, block: dict) -> list[str]:
    missing = [f" · {what} unknown in {_runs(block[f'{what}_unknown'])}" for what in ("tokens", "parts") if block[f"{what}_unknown"]]
    out = [f"   {kind} · {_runs(block['runs'])} · median {_n(block['median'])} · highest {_n(block['highest'])}{''.join(missing)}"]
    if block["stretches"]:
        out.append("      medians: " + " · ".join(f"{SAID[name]} {_n(n)}" for name, n in block["stretches"].items()))
    if block["review_rounds"]:
        rounds = block["review_rounds"]
        out.append(f"      a Review round {_n(block['per_review_round'])} ({rounds} round{'s' * (rounds != 1)})")
    counted_runs = block["runs"] - block["tokens_unknown"]
    if block["verified"]:
        out.append(f"      a verified delivery cost {_n(block['per_verified_delivery'])} tokens "
                   f"({_runs(counted_runs)}, {block['verified']} verified)")
    elif counted_runs:
        out.append("      a verified delivery cost unknown: none of them was verified")
    return [*out, f"      {_quality_line(block['quality'])}"]


def lines(found: dict) -> list[str]:
    """`totals` as the scoreboard prints it."""
    out = []
    if found["kinds"]:
        out.append("\n## tokens per kind of run (input, output and cache writes)")
        for kind, block in found["kinds"].items():
            out += _kind_lines(kind, block)
    held, rest = found["run_cap"]["warned_or_stopped"], found["run_cap"]["rest"]
    if held["runs"]:
        out += ["\n## runs warned before a Run cap or stopped at one",
                f"   warned or stopped · {_runs(held['runs'])} · {_quality_line(held['quality'])}",
                f"   the rest · {_runs(rest['runs'])} · {_quality_line(rest['quality'])}"]
        if found["run_cap"]["less_often"]:
            out.append("   Warned or stopped runs are verified the first time less often than the rest.")
    week = found["days"]
    out.append(f"\n## tokens in the last {DAYS} days")
    out += [f"   {row['day']} runs {_n(row['runs'])} · Verifier reviews {_n(row['verifier_reviews'])}"
            for row in week["days"] if row["runs"] or row["verifier_reviews"]]
    used = sum(bool(row["runs"] or row["verifier_reviews"]) for row in week["days"])
    out.append(f"   the last {DAYS} days: median {_n(week['median'])} of the {used} with any · highest {_n(week['highest'])} on "
               f"{week['highest_day']}" if used else f"   the last {DAYS} days: no tokens are known")
    if week["runs_not_placed"]:
        out.append(f"   not in these days, as their Scorecards do not say when: {', '.join(week['runs_not_placed'])}")
    if week["reviews_not_counted"]:
        out.append(f"   Verifier reviews with no known tokens: {week['reviews_not_counted']}")
    return out
