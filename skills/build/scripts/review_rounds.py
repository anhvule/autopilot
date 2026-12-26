"""Review rounds: one pass of every required reviewer over one commit.

A review names the commit it started from. The first starts at the run's base.
Each later one starts at the commit that reviewer last covered, so the chain
reaches HEAD with no gap. A file that names no start is a whole-diff review.
"""
from __future__ import annotations

import re

import core

CHAINED = ("code", "fresh", "security")
LANE_REVIEWERS = {"quick": ("fresh",), "full": ("code", "fresh")}


def lane_problem(state: dict) -> str:
    """Why this run's reviewers cannot be named yet, or ''. An undecided Lane is never read as quick."""
    if state.get("lane") in LANE_REVIEWERS:
        return ""
    return f"no Lane decided: run `harness lane {state.get('ticket') or '<T>'}` first"


def required(state: dict, *, security: bool = False) -> list[str]:
    """Fresh in the quick Lane. Code and fresh in the full Lane. Security when a trigger fired.

    The stored Lane is the only source. A run with none is refused, not given the shorter list.
    """
    problem = lane_problem(state)
    if problem:
        raise core.Fail(problem)
    kinds = list(LANE_REVIEWERS[state["lane"]])
    if security:
        kinds.append("security")
    return kinds


def security_triggers(h, r) -> list[str]:
    """Why a security review is required: a declared Risk area, or a Sensitive path in the diff."""
    import risk
    named = risk.areas(h, r.dir / "intent.md")
    try:
        paths = risk.sensitive_in(h.changed_files(r), r.config) if r.root.exists() else risk.snapshot(h, r)
    except (OSError, getattr(h, "Usage", Exception)):
        paths = risk.snapshot(h, r)
    out = []
    if named:
        out.append("risk area " + ", ".join(named))
    if paths:
        out.append("sensitive path " + ", ".join(paths))
    return out


def same_commit(a: str, b: str) -> bool:
    a, b = (a or "").strip(), (b or "").strip()
    if not a or not b:
        return False
    n = min(len(a), len(b))
    return n >= 7 and a[:n] == b[:n]


def _start_of(review: dict, base: str) -> str:
    named = str(review.get("from") or "").strip()
    return named or base


def covered_through(reviews: list[dict], kind: str, base: str) -> str:
    """The commit this reviewer's chain has reached. `base` when it has not reviewed."""
    reached = base
    for review in reviews:
        if review.get("kind") != kind:
            continue
        end = str(review.get("head") or "")
        if not str(review.get("from") or "").strip():
            reached = end or reached
            continue
        if not same_commit(_start_of(review, base), reached):
            break
        reached = end or reached
    return reached


def start_problem(kind: str, data: dict, reviews: list[dict], base: str) -> str | None:
    """Refuse a named start that is not the base, or not the last covered commit.

    No start at all is a whole-diff review, which keeps an older run folder valid.
    """
    if kind not in CHAINED:
        return None
    named = str(data.get("from") or "").strip() if "from" in data else ""
    if not named:
        return None
    expected = covered_through(reviews, kind, base)
    if same_commit(named, expected):
        return None
    if not any(review.get("kind") == kind for review in reviews):
        return f"{kind} review must start at the base {expected[:12]}, not {named[:12]}"
    return (f"{kind} review must start at {expected[:12]} (the commit it last covered), "
            f"not {named[:12]}")


def canon_start(named: str, expected: str) -> str:
    """Keep the longer sha when one is a prefix of the other."""
    if expected.startswith(named) or named.startswith(expected):
        return expected if len(expected) >= len(named) else named
    return named


def behind(reviews: list[dict], kinds: list[str], base: str, head: str) -> list[tuple[str, str]]:
    """Required reviewers whose chain does not reach HEAD, with the commit they must read from."""
    out = []
    for kind in kinds:
        reached = covered_through(reviews, kind, base)
        if not same_commit(reached, head):
            out.append((kind, reached or base))
    return out


def _trigger_note(kind: str, triggers: tuple[str, ...]) -> str:
    if kind == "security" and triggers:
        return " trigger: " + "; ".join(triggers)
    return ""


def behind_lines(reviews: list[dict], kinds: list[str], base: str, head: str,
                 triggers: tuple[str, ...] = ()) -> list[str]:
    return [f"{kind} is behind: {start[:12]}..{head[:12]}{_trigger_note(kind, triggers)}"
            for kind, start in behind(reviews, kinds, base, head)]


def open_blocking(reviews: list[dict]) -> list[dict]:
    """Open P1 and P2 findings. A pre-existing finding does not block. The round cap and `done` both use this list."""
    return [finding for review in reviews for finding in review.get("findings", [])
            if finding.get("status") == "open" and finding.get("severity") in ("P1", "P2")
            and finding.get("origin") != "pre-existing"]


def finding_origin(finding: dict) -> tuple[str | None, str | None]:
    """(origin, error). A missing origin is `new`. Anything else is refused."""
    if "origin" not in finding or finding.get("origin") in (None, ""):
        return "new", None
    origin = finding.get("origin")
    if origin not in ("new", "pre-existing"):
        return None, "origin must be new or pre-existing"
    return origin, None


def finding_instances(finding: dict) -> tuple[list | None, str | None]:
    """Other places the same bug appears. None when the finding lists none."""
    if "instances" not in finding:
        return None, None
    raw = finding.get("instances")
    if not isinstance(raw, list):
        return None, "instances must be a list of {file, line}"
    out = []
    for item in raw:
        line = item.get("line") if isinstance(item, dict) else None
        path = str(item.get("file") or "").strip() if isinstance(item, dict) else ""
        if not path or isinstance(line, bool) or not isinstance(line, int) or line < 1:
            return None, "an instance needs a file and a line"
        out.append({"file": path, "line": line})
    return out, None


def added_or_changed(diff: str, line: int) -> bool:
    """True when `line` in the new file sits in a hunk, so the run added or changed it."""
    for match in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.M):
        start = int(match.group(1))
        count = int(match.group(2)) if match.group(2) is not None else 1
        if count and start <= line <= start + count - 1:
            return True
    return False


def pre_existing_of(reviews: list[dict], severities: tuple[str, ...]) -> list[dict]:
    return [finding for review in reviews for finding in review.get("findings", [])
            if finding.get("origin") == "pre-existing" and finding.get("severity") in severities]


def pre_existing_counts(reviews: list[dict]) -> dict:
    """How many pre-existing findings each reviewer kind filed."""
    out: dict[str, int] = {}
    for review in reviews:
        kind = str(review.get("kind") or "")
        out.setdefault(kind, 0)
        out[kind] += sum(finding.get("origin") == "pre-existing" for finding in review.get("findings", []))
    return out


def repeat_files(reviews: list[dict]) -> list[str]:
    """Files named by findings on more than one commit."""
    seen: dict[str, set[str]] = {}
    for review in reviews:
        head = str(review.get("head") or "")
        for finding in review.get("findings", []):
            path = str(finding.get("file") or "")
            if path:
                seen.setdefault(path, set()).add(head)
    return sorted(path for path, heads in seen.items() if len(heads) > 1)


def since_reset(reviews: list[dict], state: dict) -> list[dict]:
    """Reviews that count after an owner `fix` reset the round count."""
    raw = (state or {}).get("review_reset_n") or "0"
    try:
        cut = int(raw)
    except (TypeError, ValueError):
        cut = 0
    return reviews[max(cut, 0):]


def reset_cap(r, review_count: int) -> None:
    """An owner `fix` starts the round count over. A later `harness sync` calls this too."""
    r.set(review_cap_head="", review_cap_round="", review_extra="",
          review_reset_n=str(review_count))


def round_complete(reviews: list[dict], kinds: list[str], head: str) -> bool:
    return bool(kinds) and all(
        any(review.get("kind") == kind and same_commit(str(review.get("head") or ""), head)
            for review in reviews)
        for kind in kinds)


def covered_heads(reviews: list[dict], kind: str, base: str = "") -> set[str]:
    """Commits this reviewer has covered.

    A security review that names no start, or starts at the base, read the whole diff,
    so it also covers the commits reviewed before it. A later review covers its own head.
    """
    heads: set[str] = set()
    for index, review in enumerate(reviews):
        if review.get("kind") != kind:
            continue
        head = str(review.get("head") or "")
        if not head:
            continue
        start = str(review.get("from") or "").strip()
        whole = kind == "security" and (not start or (bool(base) and same_commit(start, base)))
        heads.add(head)
        if whole:
            for earlier in reviews[:index]:
                earlier_head = str(earlier.get("head") or "")
                if earlier_head:
                    heads.add(earlier_head)
    return heads


def round_count(reviews: list[dict], kinds: list[str], base: str = "") -> int:
    """Commits every required reviewer has a review of. One full-lane pass is 1."""
    if not kinds:
        return 0
    sets = [covered_heads(reviews, kind, base) for kind in kinds]
    if any(not heads for heads in sets):
        return 0
    return len(set.intersection(*sets))


def status_lines(reviews: list[dict], kinds: list[str], base: str, head: str,
                 triggers: tuple[str, ...] = ()) -> list[str]:
    """The round in progress, and the range each reviewer still has to read."""
    done = round_count(reviews, kinds, base)
    late = behind(reviews, kinds, base, head)
    number = done + 1 if late else max(done, 1)
    lines = [f"ROUND {number}"]
    lines += [f"{kind} {start[:12]}..{head[:12]}{_trigger_note(kind, triggers)}" for kind, start in late]
    if "security" in kinds and not any(kind == "security" for kind, _start in late):
        lines.append("security covers HEAD" + _trigger_note("security", triggers))
    return lines
