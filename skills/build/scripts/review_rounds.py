"""Review rounds: one pass of every required reviewer over one commit.

A review names the commit it started from. The first starts at the run's base.
Each later one starts at the commit that reviewer last covered, so the chain
reaches HEAD with no gap. Only a reviewer's first file may name no start: it read the whole diff.

`harness sync` moves the base. A chain that started at an earlier base still has no gap, so `earlier`
names those, and a reviewer that has not reviewed yet starts at the base as it is now.
"""
from __future__ import annotations

import re
from pathlib import Path

import core

SEVERITIES = ("P1", "P2", "P3")
CAP = 3  # the round that waits on the owner when it ends with a P1 or P2 open
CHAINED = ("code", "fresh", "security")
LANE_REVIEWERS = {"quick": ("fresh",), "full": ("code", "fresh")}


def lane_problem(state: core.State) -> str:
    """Why this run's reviewers cannot be named yet, or ''. An undecided Lane is never read as quick."""
    if state.lane in LANE_REVIEWERS:
        return ""
    return f"no Lane decided: run `harness lane {state.ticket or '<T>'}` first"


def required(state: core.State, *, security: bool = False) -> list[str]:
    """Fresh in the quick Lane. Code and fresh in the full Lane. Security when a trigger fired.

    The stored Lane is the only source. A run with none is refused, not given the shorter list.
    """
    problem = lane_problem(state)
    if problem:
        raise core.Fail(problem)
    kinds = list(LANE_REVIEWERS[state.lane])
    if security:
        kinds.append("security")
    return kinds


def security_triggers(r) -> list[str]:
    """Why a security review is required: a declared Risk area, or a Sensitive path in the diff."""
    import risk
    named = risk.areas(r.dir / "intent.md")
    try:
        paths = risk.sensitive_in(core.changed_files(r), r.config) if r.root.exists() else risk.snapshot(r)
    except (core.Usage, OSError):
        paths = risk.snapshot(r)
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


def is_base(start: str, base: str, earlier=()) -> bool:
    """Whether a reviewer's first review may start here: the base, or one a `sync` has since replaced."""
    return any(same_commit(start, one) for one in (base, *earlier))


def covered_through(reviews: list[dict], kind: str, base: str, earlier=()) -> str:
    """The commit this reviewer's chain has reached. `base` when it has not reviewed.

    A later review that names no start, or starts elsewhere, leaves a gap, so it adds nothing.
    """
    reached, begun = base, False
    for index, review in enumerate(rv for rv in reviews if rv.get("kind") == kind):
        start = str(review.get("from") or "").strip() or ("" if index else base)
        if same_commit(start, reached) or (not begun and is_base(start, base, earlier)):
            reached, begun = str(review.get("head") or "") or reached, True
    return reached


def start_problem(kind: str, data: dict, reviews: list[dict], base: str, earlier=()) -> str | None:
    """Refuse a start that is not the base, or not the last covered commit.

    A reviewer's first review may name none: it read the whole diff. Every later one must.
    """
    if kind not in CHAINED:
        return None
    named = str(data.get("from") or "").strip()
    first = not any(review.get("kind") == kind for review in reviews)
    if first and not named:
        return None
    expected = covered_through(reviews, kind, base, earlier)
    if not named:
        return f"{kind} review names no start: `from` must be {expected[:12]} (the commit it last covered)"
    if same_commit(named, expected) or (same_commit(expected, base) and is_base(named, base, earlier)):
        return None
    if first:
        return f"{kind} review must start at the base {expected[:12]}, not {named[:12]}"
    return (f"{kind} review must start at {expected[:12]} (the commit it last covered), "
            f"not {named[:12]}")


def canon_start(named: str, expected: str) -> str:
    """Keep the longer sha when one is a prefix of the other."""
    if expected.startswith(named) or named.startswith(expected):
        return expected if len(expected) >= len(named) else named
    return named


def behind(reviews: list[dict], kinds: list[str], base: str, head: str, earlier=()) -> list[tuple[str, str]]:
    """Required reviewers whose chain does not reach HEAD, with the commit they must read from."""
    out = []
    for kind in kinds:
        reached = covered_through(reviews, kind, base, earlier)
        if not same_commit(reached, head):
            out.append((kind, reached or base))
    return out


def _trigger_note(kind: str, triggers: tuple[str, ...]) -> str:
    if kind == "security" and triggers:
        return " trigger: " + "; ".join(triggers)
    return ""


def behind_lines(reviews: list[dict], kinds: list[str], base: str, head: str,
                 triggers: tuple[str, ...] = (), earlier=()) -> list[str]:
    return [f"{kind} is behind: {start[:12]}..{head[:12]}{_trigger_note(kind, triggers)}"
            for kind, start in behind(reviews, kinds, base, head, earlier)]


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


def old_line_problem(root, since: str, path: str, line) -> str | None:
    """Why a finding may not call `path:line` pre-existing, or None. `root` is at the reviewed commit."""
    rel = Path(path)
    if not path or rel.is_absolute() or ".." in rel.parts or isinstance(line, bool) or not isinstance(line, int):
        return "that line does not exist at HEAD"
    shown = core.git_run(root, "show", f"HEAD:{path}")
    if shown.returncode != 0:
        return "that line does not exist at HEAD"
    if line < 1 or line > len(shown.stdout.splitlines()):
        return "that line does not exist at HEAD"
    diff = core.git(root, "diff", "-U0", "--no-renames", since, "HEAD", "--", path)
    if added_or_changed(diff, line):
        return "the run added or changed that line"
    return None


def read_findings(raw, kind: str, label: str, checks: set[str], old_line, strict: bool = True) -> tuple[list[dict], list[str]]:
    """A reviewer's findings as they are stored, open and named `<label>-F<n>`, and the ids a learned check raised.

    `old_line(path, line)` says why a line is not pre-existing. With `strict` a finding that breaks a rule is
    refused, and the run sends the reviewer again. The Verifier passes False: it takes the severity or the
    origin that blocks. Broken data is refused either way.
    """
    if not isinstance(raw, list):
        raise core.Usage("findings must be a list")
    out, raised = [], []
    for k, f in enumerate(raw, 1):
        if not isinstance(f, dict):
            raise core.Usage(f"finding {k}: must be an object")
        sev = f.get("severity")
        if sev not in SEVERITIES:
            raise core.Usage(f"finding {k}: severity must be one of {SEVERITIES}")
        tags = []
        if "tags" in f:
            raw_tags = f["tags"]
            if not isinstance(raw_tags, list) or any(not isinstance(t, str) or not t.strip() for t in raw_tags):
                raise core.Usage(f"finding {k}: tags must be a list of non-empty strings")
            tags = [t.strip() for t in raw_tags]
            f = {**f, "tags": tags}
        if "data-integrity" in tags and sev == "P3":
            if strict:
                raise core.Fail(f"finding {k} tagged data-integrity is {sev}; "
                                "a wrong amount, date or record is at least P2")
            sev = "P2"
        if kind in CHAINED:
            origin, origin_err = finding_origin(f)
            if origin_err:
                raise core.Usage(f"finding {k}: {origin_err}")
            instances, inst_err = finding_instances(f)
            if inst_err:
                raise core.Usage(f"finding {k}: {inst_err}")
            if origin == "pre-existing":
                spots = [(str(f.get("file") or ""), f.get("line"))]
                spots += [(item["file"], item["line"]) for item in instances or []]
                problem = next(filter(None, (old_line(path, line) for path, line in spots)), None)
                if problem and strict:
                    raise core.Fail(f"finding {k}: {problem}")
                origin = "new" if problem else origin
            f = {**f, "origin": origin}
            if instances is not None:
                f = {**f, "instances": instances}
        else:
            f = {key: value for key, value in f.items() if key not in ("origin", "instances")}
        name = f"{label}-F{k}"
        cited = f.get("check")
        if isinstance(cited, str) and cited in checks and sev == "P3":
            raised.append(name)
            sev = "P2"
        out.append({**f, "id": name, "severity": sev, "status": "open", "raised": name in raised})
    return out, raised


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


def since_reset(reviews: list[dict], state: core.State) -> list[dict]:
    """Reviews that count after an owner `fix` reset the round count."""
    return reviews[state.review_reset_n:]


def free_merge(head: str, state: core.State) -> bool:
    """Whether `head` is a merge `harness sync` made with no conflict: the run put nothing into that commit."""
    return any(same_commit(head, merge) for merge in state.sync_merges)


def counted(reviews: list[dict], state: core.State) -> list[dict]:
    """The reviews a round is counted from: those since the reset, without the ones of a merge `sync` made cleanly.

    Somebody else moved the base, so reading what it brought costs the run no round. `sync` never resets the count.
    """
    return [review for review in since_reset(reviews, state) if not free_merge(str(review.get("head") or ""), state)]


CAP_REASON = "Review round "


def cap_problem(state: core.State) -> str:
    """Why the round cap still holds this run, or ''. Rejecting or fixing a finding does not lift it."""
    if not state.review_cap_head:
        return ""
    number, key = state.review_cap_round or "3", state.ticket or "<T>"
    if state.review_extra:
        return (f"round cap (round {number}): the round the owner allowed has not ended. It ends when every "
                "required reviewer covers HEAD, and lifts the cap when no P1/P2 is open")
    return (f"round cap (round {number}) is open: only the owner's answer lifts it "
            f"(`harness owner-token {key} another-round \"<their words>\"`, then `harness owner {key} another-round`)")


def end_cap_wait(r, **values) -> None:
    """The owner answered the round cap. A wait for something else stays open."""
    r.set(**values)
    if r.state().waiting_reason.startswith(CAP_REASON):
        core.release_wait(r)


def open_cap(r, number: int, head: str, what: str, more: str = "", by: str = "") -> int:
    """Round 3 or later ended with a P1/P2 open: one Needs-you entry, then wait. `by` names the Verifier."""
    what = " ".join(what.split())  # it goes into a one-line state value
    entry = f"- [risk] {CAP_REASON}{number} {what}. {more}The run is waiting on you."
    reason = f"{CAP_REASON}{number} {what}"
    r.set(waiting="owner", waiting_reason=reason, waiting_since=core.now(),
          review_cap_head=head, review_cap_round=str(number), review_cap_by=by, review_extra=False)
    r.journal("blocked", f"waiting on owner: {reason}")
    path = r.dir / "handoff.md"
    if path.exists():
        text = "\n".join(line for line in path.read_text().splitlines()
                         if not line.strip().startswith(f"- [risk] {CAP_REASON}")) + "\n"
        path.write_text(core.insert_needs(text, entry, "Review round"))
    else:
        path.write_text(f"# {r.key} handoff\n\n## Needs you\n{entry}\n\n"
                        "## Decided for you\n- Stopped at the review round cap.\n")
    print(f"NEEDS-YOU {entry[2:]}")
    print(f"WAITING-OWNER {r.key} {reason}")
    return 3


def lift_cap(r, **values) -> None:
    end_cap_wait(r, review_cap_head="", review_cap_round="", review_cap_by="", review_extra=False, **values)


def allow_round(r) -> None:
    """`another-round`: exactly one more round. Clearing the wait does not allow one.

    When the Verifier opened the cap, that round is the next Verification. The count stands, so a failure
    opens the cap again.
    """
    if r.state().review_cap_by:
        lift_cap(r)
    else:
        end_cap_wait(r, review_extra=True)


def reset_cap(r, review_count: int) -> None:
    """An owner `fix` starts the round count over. Nothing else does: a `harness sync` leaves it as it is."""
    lift_cap(r, review_reset_n=str(review_count), review_returns="", review_returned="", review_returned_at="")


def cap_refusal(state: core.State, reviews: list[dict], kind: str, head: str) -> str:
    """Why this required reviewer may not cover `head` past the round cap, or ''."""
    cap_head = state.review_cap_head
    if not cap_head or same_commit(head, cap_head):
        return ""
    if not state.review_extra:
        return "round cap: the owner has not allowed another round"
    after = covered_heads(counted([*reviews, {"kind": kind, "head": head}], state), kind)
    if len(after) + state.review_returns > int(state.review_cap_round or 3) + 1:
        return f"round cap: the owner allowed one more round, and {kind} has already reviewed in it"
    return ""


def covered_heads(reviews: list[dict], kind: str) -> set[str]:
    """The distinct commits this reviewer has covered."""
    return {str(review["head"]) for review in reviews if review.get("kind") == kind and review.get("head")}


def round_count(reviews: list[dict], kinds: list[str]) -> int:
    """The largest number of distinct commits any one required reviewer has covered.

    One full-lane pass is 1. Committing between two reviewers does not hold the count back.
    """
    return max((len(covered_heads(reviews, kind)) for kind in kinds), default=0)


def round_ended(reviews: list[dict], kinds: list[str], head: str) -> bool:
    """Every required reviewer has covered HEAD, or has covered as many commits as the others."""
    covered = [covered_heads(reviews, kind) for kind in kinds]
    if not covered or not all(covered):
        return False
    return (all(any(same_commit(one, head) for one in heads) for heads in covered)
            or len({len(heads) for heads in covered}) == 1)


def status_lines(reviews: list[dict], kinds: list[str], base: str, head: str,
                 triggers: tuple[str, ...] = (), sent_back: int = 0, earlier=(), free=()) -> list[str]:
    """The round in progress, and the range each reviewer still has to read.

    `sent_back` is how many claims the Verifier returned: each was a round too. `free` names the merges
    `sync` made cleanly: reading one starts no round.
    """
    at_free = any(same_commit(head, merge) for merge in free)
    done = round_count([review for review in reviews
                        if not any(same_commit(str(review.get("head") or ""), merge) for merge in free)], kinds)
    late = behind(reviews, kinds, base, head, earlier)
    started = at_free or any(same_commit(one, head) for kind in kinds for one in covered_heads(reviews, kind))
    number = max(done, 1) if started else done + 1
    lines = [f"ROUND {number + sent_back}"]
    lines += [f"{kind} {start[:12]}..{head[:12]}{_trigger_note(kind, triggers)}" for kind, start in late]
    if "security" in kinds and not any(kind == "security" for kind, _start in late):
        lines.append("security covers HEAD" + _trigger_note("security", triggers))
    return lines
