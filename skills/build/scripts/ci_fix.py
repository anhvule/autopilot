"""`harness ci-fix`: a delivered PR whose CI is red, or that conflicts with its base, is the run's again.

It asks GitHub itself whether there is something to fix. A run that could say so on its own word could file what
the owner reported as a CI fix, and keep its Grade. It opens no gate, so it takes no Owner token: what follows is
the usual route, and the Verifier on the new head. While a Verifier works on the claim it is refused, and none starts
until it is through: otherwise a run could take back a claim that is about to fail, and the failure would not count.

With `--rerun` the failure came from outside the code. The harness finds the line the run names in the failed log and
restarts CI, once for each commit. Whether that line means an outage is for the owner to judge, so it is on record in
the event, the journal and the handoff.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import core
import learn
import pr_health
import review_rounds
import stale_base
import verification
import verifier

ACTIONS_RUN = re.compile(r"/actions/runs/(\d+)")
# `gh run view --log-failed` puts the job, the step and the time before each line, and keeps the colours.
BEFORE_LINE = re.compile(r"^(?:[^\t]*\t[^\t]*\t)?\ufeff?(?:\d{4}-\d\d-\d\dT[\d:.]+Z)?")
COLOUR = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
LINE_LENGTH = 15  # a shorter one, such as `Error`, says nothing the owner could judge


def _recorded(d: Path, head: str, rerun: bool = False) -> list[dict]:
    """The events of this head: the fixes, or the restarts."""
    return [e for e in learn.events(d) if e["kind"] == learn.CI_FIX and e["head"] == head and bool(e.get("rerun")) == rerun]


def _record(r: core.Run, seen: dict, what: str, **more) -> None:
    red = seen["health"] == pr_health.RED
    event = {"kind": learn.CI_FIX, "text": what, "problem": seen["health"], "failing": seen["failing"] if red else [],
             "head": seen["head"], **more, "at": core.now()}
    with (r.dir / "owner-events.jsonl").open("a") as f:
        f.write(json.dumps(event) + "\n")


def _park(r: core.Run, reason: str) -> int:
    reason = " ".join(reason.split())  # a one-line state value, and a check's name can hold a line break
    r.set(waiting="owner", waiting_reason=reason, waiting_since=core.now())
    r.journal("blocked", f"waiting on owner: {reason}")
    print(f"WAITING-OWNER {r.key} {reason}")
    return 3


# ---------------------------------------------------------------- what is refused

def _open_run(key: str) -> core.Run:
    """The run, when it has a PR and nobody is being asked anything."""
    r, d = learn.run_dir(key)
    if d != r.dir or not r.root.exists():
        raise core.Usage(f"{key} was cleaned up: it has no worktree to fix anything in")
    state = r.state()
    if not state.pr:
        raise core.Usage(f"{key} has no PR, so no CI and no conflict to fix")
    waits = stale_base.wait_problems(state)
    if waits:
        raise core.Usage(f"{key} cannot go on: {'; '.join(waits)}")
    return r


def _look(r: core.Run, rerun: bool) -> tuple[dict, str]:
    """What GitHub says is wrong with the PR, and the same in words. Refused when it is nothing, or not this run's."""
    state = r.state()
    seen = pr_health.read(r.root, state.pr)
    if seen is None:
        raise core.Usage(f"cannot read {state.pr} from GitHub, so nothing says that it needs a fix. Try again")
    head, reopened = seen["head"], state.status == "work" and bool(_recorded(r.dir, seen["head"]))
    if state.status not in core.FINISHED_STATUSES and not reopened:
        raise core.Usage(f"{r.key} has not claimed done (status {state.status or '-'}): the PR is still the run's to finish")
    if seen["state"] != "OPEN":
        raise core.Usage(f"{state.pr} is {seen['state'].lower() or 'not open'}")
    if head != r.head() and (rerun or not reopened):
        raise core.Usage(f"the PR head {head[:12] or '(none)'} is not this run's HEAD {r.head()[:12]}")
    if seen["health"] == pr_health.CONFLICTED:
        return seen, f"conflicts with {seen['base']}"
    if seen["health"] == pr_health.RED:
        return seen, " ".join(f"CI red: {', '.join(seen['failing'])}".split())
    raise core.Fail(f"nothing to fix: {state.pr} is {seen['health']} at {head[:12]}")


# ---------------------------------------------------------------- the run's own fix

def _reopen(r: core.Run, seen: dict, what: str) -> int:
    conflicted, head = seen["health"] == pr_health.CONFLICTED, seen["head"]
    if conflicted and not stale_base.asked(r):
        raise core.Usage(f"{r.key} is a Hotfix, which keeps its own base, so its conflict is the owner's to settle: "
                         f"`harness wait {r.key} owner \"the PR {what}\"`")
    new = all(e["text"] != what for e in _recorded(r.dir, head))
    if new:
        _record(r, seen, what)
        r.journal("found", f"ci-fix: the PR {what} at {head[:12]}" if conflicted else f"ci-fix: {what} at {head[:12]}")
    if r.state().status in core.FINISHED_STATUSES:
        # Active again: the guard and `done` apply, and nothing is claimed.
        r.set(status="work", claimed="", delivered="", review_returned="", review_returned_at="")
        # Only a delivery starts the Review rounds over, and the Verifier says what is one: a claim would be a way
        # out of the round cap.
        if new and verification.passing(r.main, r.key, head):
            review_rounds.reset_cap(r, len(core.load_reviews(r)))
    card = learn.write_scorecard(r, r.dir)
    way = (f"Run `harness sync {r.key}`" if conflicted
           else "Reproduce it here if you can, and fix it") + ". Then review the delta, and `checks`, `prove`, `pr` and `done`"
    print(f"CI-FIX {r.key} {what} at {head[:12]}{'' if new else ' (already recorded)'} · grade now {card['grade']}\n{way}.")
    return 0


# ---------------------------------------------------------------- an outage

def _failed(r: core.Run, head: str) -> tuple[list[str], list[str]]:
    """The GitHub Actions runs that failed on this head, and the failed checks of anything else."""
    p = core.gh("pr", "view", r.state().pr, "--json", "headRefOid,statusCheckRollup", cwd=r.root)
    data = json.loads(p.stdout) if p.returncode == 0 else {}
    if data.get("headRefOid") != head:
        raise core.Usage(f"cannot read the checks of {head[:12]} from GitHub. Try again")
    runs, others = [], []
    for check in data.get("statusCheckRollup") or []:
        if pr_health.outcome(check) in pr_health.FAILED:
            found = ACTIONS_RUN.search(check.get("detailsUrl") or "")
            if found:
                runs.append(found.group(1))
            else:
                others.append(check.get("name") or check.get("context") or "check")
    return list(dict.fromkeys(runs)), others


def _check_words(r: core.Run, runs: list[str], lines: list[str]) -> None:
    """Every failed run's log has one of the lines, and every line is in a log. A part of a line does not count: the
    rest of it may say that a test failed."""
    unseen = set(lines)
    for run in runs:
        p = core.gh("run", "view", run, "--log-failed", cwd=r.root)
        if p.returncode:
            raise core.Usage(f"cannot read the failed log of run {run}: {(p.stderr or p.stdout).strip()[:200]}")
        log = {BEFORE_LINE.sub("", COLOUR.sub("", line)).strip() for line in p.stdout.splitlines()}
        found = log.intersection(lines)
        if not found:
            raise core.Fail(f"the failed log of run {run} has none of these lines, so nothing was restarted. Give a whole "
                            "line, without the job, the step and the time before it")
        unseen -= found
    if unseen:
        raise core.Fail(f"no failed log ({', '.join(f'run {run}' for run in runs)}) has {sorted(unseen)[0]!r}, "
                        "so nothing was restarted")


def _tell_owner(r: core.Run, said: str) -> None:
    """One line under `## Decided for you`. A handoff without that heading is not one the owner has yet."""
    path = r.dir / "handoff.md"
    if path.exists():
        path.write_text(re.sub(r"(?im)^##[ \t]+Decided for you[ \t]*$", lambda m: f"{m[0]}\n- {said}", path.read_text(), count=1))


def _restart(r: core.Run, seen: dict, what: str, lines: list[str]) -> int:
    head = seen["head"]
    if seen["health"] != pr_health.RED:
        raise core.Usage(f"the PR {what}, and restarting CI does not change that: run `harness ci-fix {r.key}`")
    if _recorded(r.dir, head, rerun=True):
        return _park(r, f"{what}, and CI was already restarted once at {head[:12]}")
    runs, others = _failed(r, head)
    if others:
        return _park(r, f"{what}. {', '.join(others)} is not GitHub Actions, so the run cannot restart it")
    _check_words(r, runs, lines)
    done, why = [], ""
    for run in runs:
        p = core.gh("run", "rerun", run, "--failed", cwd=r.root)
        if p.returncode:
            why = f"run {run} was not restarted: {' '.join((p.stderr or p.stdout).split())[:200]}"
            break
        done.append(run)
    if not done:
        raise core.Fail(why or "no failed run to restart")
    _record(r, seen, what, rerun=done, log=lines)
    said = (f"Restarted CI once at {head[:12]} ({what}) as an outage, from the failed log: "
            f"{'; '.join(json.dumps(line, ensure_ascii=False) for line in lines)}.")
    r.journal("decided", said)
    _tell_owner(r, said)
    learn.write_scorecard(r, r.dir)
    if why:
        return _park(r, f"{what}. {why}")
    again = f" The tree did not change: `harness done {r.key}` claims it again." if r.state().status == "work" else ""
    print(f"RESTARTED CI of {r.key} at {head[:12]}: {', '.join(f'run {run}' for run in done)}. Not again on this commit.{again}")
    return 0


# ---------------------------------------------------------------- the command

def cmd_ci_fix(a) -> int:
    lines = [line.strip() for line in a.log_line or []]
    if a.rerun != bool(lines):
        raise core.Usage('--rerun and --log-line "<a whole line of the failed log>" go together')
    if any(len(line) < LINE_LENGTH or len(line.splitlines()) > 1 for line in lines):
        raise core.Usage(f"--log-line is one whole line of the failed log, of at least {LINE_LENGTH} characters")
    r = _open_run(a.key)
    with verifier.only_one(verification.folder(r.main, r.key), r.key):
        r = _open_run(a.key)  # again: a Verifier may have ended in between, and left a wait
        seen, what = _look(r, a.rerun)
        return _restart(r, seen, what, lines) if a.rerun else _reopen(r, seen, what)


def register(sub) -> None:
    s = sub.add_parser("ci-fix", help="take a delivered PR back when its CI is red or it conflicts with its base. It lowers "
                                      "no Grade. With --rerun: restart CI after an outage, once for each commit")
    s.add_argument("key", help="run key: the ticket id, or adhoc-<slug>")
    s.add_argument("--rerun", action="store_true", help="the failure came from outside the code: restart the failed "
                                                        "GitHub Actions runs, and leave the run as it is")
    s.add_argument("--log-line", action="append", metavar="TEXT",
                   help="with --rerun: the whole line of the failed log that shows it. Repeat it when several runs failed")
    s.set_defaults(fn=cmd_ci_fix)
