#!/usr/bin/env python3
"""The Autopilot: picks up tickets the owner made ready, starts one run each, watches it, cleans up.

  autopilot.py run [--once] [--dry-run] | status [--json] | check | reset <T> | adopt <T> | ticket <T> --contract <file>
  autopilot.py extend <T> --tokens <n> | --hours <n>
  autopilot.py extend --today <n>
  autopilot.py start <T> [--investigate --evidence <dir>]
  autopilot.py answer <T> --question <mark> --via <name> [--gate go|redirect|stop [--words "<theirs>"]]
  autopilot.py answer <T> --question <mark> --via <name> --choice <n> | --words "<theirs>"

Machine config and state live in ~/.harness/autopilot/ (override with $HARNESS_HOME):
config.toml · ledger.json · events.log · autopilot.lock · loop · requests/ · evidence/ · PAUSE. It never decides product questions, never
writes into a run folder, and writes to Jira once per ticket: the move to "In Progress". A run's `done` is only a
claim: the Autopilot runs the Verifier on it, and calls the ticket delivered when the Verification passes. It watches
a delivered PR until the merge, and says when a check fails or the PR conflicts with its base. It sends such a PR back
to its idle run, at most twice without green in between, and then it is the owner's. A run that reaches
its repo's token or hours cap is told to stop and waits on the owner; it is never killed. A repo with no cap set gets
one computed from its Scorecards, for each kind of run; `check` shows the caps in force. `extend` is the owner's: it
raises one ticket's cap.
With `[day] token_ceiling` set, what all runs and the Verifier's reviews use is kept per local day, and `status` shows it.
At that Day ceiling a pass picks up nothing more by itself until the day ends. It stops nothing that is under way, and a
`start` goes through (ADR 0010). `extend --today` is the owner's: a higher ceiling for this day only.
`answer` is the owner's too: a program that carries their answer calls it (ADR 0008), never a run. `start` asks for one
ticket: it leaves a request, and the next pass takes it. It skips the wait for the next look at Jira, and no check.
With --investigate the run starts from the evidence and stops at the Diagnosis gate, which `answer --gate` settles.
A ready ticket whose notes say `- kind: investigate` is never started as an ordinary build: it waits for that `start`.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks"))
import py311  # noqa: E402

py311.reexec()  # before any 3.11-only import (ADR 0004)

import argparse
import fcntl
import json
import math
import re
import shutil
import statistics
import subprocess
import time
import tomllib
from datetime import datetime
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "skills" / "build" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import approval  # noqa: E402
import core  # noqa: E402
import day_use  # noqa: E402
import diagnosis  # noqa: E402
import jira  # noqa: E402
import learn  # noqa: E402
import owner_token  # noqa: E402
import pr_health  # noqa: E402
import session  # noqa: E402
import standing  # noqa: E402
import token_use  # noqa: E402
import trigger  # noqa: E402
import verification  # noqa: E402
import verifier  # noqa: E402
import verifier_reviews  # noqa: E402

HARNESS = PLUGIN / "skills" / "build" / "scripts" / "harness.py"
LIVE = {"claimed", "dispatched", "running", "blocked", "cleaning"}
RETRYABLE = {"failed", "lost"}  # these wait for the owner's `reset`, and only then start again
GRACE_SECONDS = 600
VERIFY_SECONDS = 2 * 60 * 60  # a pass waits for the Verifier, so one that hangs must end
RUN_CAPS = {"tokens": "token_cap", "hours": "hours_cap"}  # each one's key in [repos.<name>], in the order they are told
# The owner's own token cap for a kind of run, which wins over `token_cap`.
KIND_CAPS = {"quick": "token_cap_quick", "full": "token_cap_full", token_use.INVESTIGATION: "token_cap_investigate"}
DEFAULT_TIMES, DEFAULT_HOURS = 2, 4  # a cap nobody set: this many times the median tokens per run, and these hours
DAY_NEAR = 0.8  # the share of the Day ceiling at which the log says so
WARN_AT = 0.7  # the share of its token cap at which a run is told once; `warn_at` in [repos.<name>] moves it, 0 is never
KIND_RUNS, REPO_RUNS = 5, 3  # so many finished runs of the kind, or else of the repo, make a median to go by
OVER = RETRYABLE | {"cleaning", "cleaned"}  # no run is left to work on
STATUS_VERSION = 1  # of `status --json`
LOOK_SECONDS = 3  # how often a loop looks for a new request while it sleeps out its interval
PICKED_UP = ("unstarted", "started", "backlog")  # the state types a ticket is picked up from
UNASKED = ("not-assigned-to-owner", "ticket-closed", "no-ready-marker")  # said only about a ticket that was asked for
JIRA_DOWN = "jira-cannot-be-read"  # what a request waits for then
TOO_LATE = 3  # what `answer` exits with when the question is not open any more; argparse has 2
CI_TURNS = 2  # how often a red or conflicted PR goes back to its run without being green in between
MARKED = f"kind-is-{trigger.INVESTIGATE}"  # why a plain request for a ticket marked for an investigation ends


def home() -> Path:
    return Path(os.environ.get("HARNESS_HOME") or Path.home() / ".harness") / "autopilot"


# ---------------------------------------------------------------- config and ledger

DEFAULTS = {"interval": 300, "global_cap": 3, "owner": "", "repos": {},
            "ai": {"claude": {"cmd": "claude"}}}


def load_config(path: Path | None = None) -> dict:
    path = path or home() / "config.toml"
    cfg = {**DEFAULTS, **(tomllib.loads(path.read_text()) if path.exists() else {})}
    for name, repo in cfg["repos"].items():
        repo.setdefault("cap", 1)
        repo.setdefault("ai", "claude")
        if not repo.get("path"):
            raise SystemExit(f"config: [repos.{name}] needs a path")
    return cfg


def positive(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def shown(value: float) -> str:
    return f"{value:,}".removesuffix(".0")


def finished_runs(deps, repo_path: str) -> tuple[list[tuple[str, int]], str]:
    """(kind, tokens) of the repo's finished runs, to compute the caps its owner did not set, and why there are none."""
    try:
        found = [(kind, n) for kind, n in deps.finished_tokens(repo_path) if positive(n)]
    except Exception as e:  # noqa: BLE001  a Scorecard that cannot be read must not end the loop
        return [], f"its Scorecards cannot be read: {e!r}"
    return found, "" if found else "no finished run has a Scorecard with a token count"


def computed_cap(finished: list[tuple[str, int]], cap: str, kind: str) -> tuple[float, str]:
    """A cap the owner did not set, and whether it comes from the runs of this `kind` or of the `repo`. (0, "") is none.
    `kind` is "" until the run has a Lane."""
    if cap == "hours":
        return (DEFAULT_HOURS, "repo") if finished else (0, "")
    own = [n for of, n in finished if of == kind]
    for runs, least, source in ((own, KIND_RUNS, "kind"), ([n for _, n in finished], REPO_RUNS, "repo")):
        if len(runs) >= least:
            return round(DEFAULT_TIMES * statistics.median(runs)), source
    return 0, ""


def cap_key(repo: dict, cap: str, kind: str) -> str:
    """The key in [repos.<name>] that the owner sets this cap with, for a run of this kind."""
    own = KIND_CAPS.get(kind) if cap == "tokens" else None
    return own if own in repo else RUN_CAPS[cap]


def kind_of(rec: dict) -> str:
    return token_use.INVESTIGATION if rec.get("evidence") else rec.get("kind", "")


def caps_from(cfg: dict, rec: dict, finished) -> dict:
    """The caps this ticket's run has, each with whose it is: {"tokens": (n, source), "hours": (n, source)}, without the
    ones that do not apply. The source is `owner`, `kind`, `repo` or `extended`.

    A cap the owner set for the repo comes first, and 0 is none; `extend` can only raise it for one ticket. A cap they
    did not set is the ticket's own from `extend`, or else computed: `finished(repo)` is asked only then. Once a run was
    stopped at a cap, a median that moves is no higher cap of the owner's, so that value stays.
    """
    repo, kind = cfg["repos"][rec["repo"]], kind_of(rec)
    caps = {}
    for cap in RUN_CAPS:
        key, own, told = cap_key(repo, cap, kind), rec.get("extended", {}).get(cap, 0), rec.get("capped", {}).get(cap)
        if key in repo:
            caps[cap] = (own, "extended") if repo[key] and own > repo[key] else (repo[key], "owner")
        elif own:
            caps[cap] = own, "extended"
        elif told:  # a Ledger from before 0.7.114 does not say, and its caps were computed from the repo
            caps[cap] = told, rec.get("capped_from", {}).get(cap, "repo")
        else:
            caps[cap] = computed_cap(finished(rec["repo"]), cap, kind)
    return {cap: found for cap, found in caps.items() if found[0]}


def run_caps(cfg: dict, rec: dict, finished) -> dict:
    """`caps_from` without whose they are: {"tokens": n, "hours": n}."""
    return {cap: value for cap, (value, _) in caps_from(cfg, rec, finished).items()}


def was_warned(rec: dict, cap: float, source: str) -> bool:
    """Whether the run was told of this token cap already. A higher one is new to it, except when only the median moved."""
    last = rec.get("warned")
    return bool(last) and (cap <= last["tokens"] or
                           {source, last["from"]} <= {"kind", "repo"} and last["kind"] == kind_of(rec))


def keep_kind(rec: dict, s: dict | None) -> None:
    """The kind of run, for its caps: quick, full or investigation. None is known until the run has a Lane."""
    if s and s.get("kind"):
        rec["kind"] = s["kind"]


def keep_raise(rec: dict, s: dict | None) -> None:
    """Half as much again, which the owner gave this run at a token cap: kept as `extend` keeps one. It lowers none."""
    own = rec.get("extended", {})
    if s and s.get("raised", 0) > own.get("tokens", 0):
        rec["extended"] = {**own, "tokens": s["raised"]}


def cap_problems(cfg: dict) -> list[str]:
    def off(value) -> bool:
        return type(value) in (int, float) and value == 0

    problems = []
    for name, repo in cfg["repos"].items():
        problems += [f"[repos.{name}] {key} must be a positive number, or 0 for no cap, not {repo[key]!r}"
                     for key in (*RUN_CAPS.values(), *KIND_CAPS.values())
                     if key in repo and not (positive(repo[key]) or off(repo[key]))]
        at = repo.get("warn_at", WARN_AT)
        if not (positive(at) and at < 1 or off(at)):
            problems.append(f"[repos.{name}] warn_at must be a share of the token cap below 1, as {WARN_AT}, or 0 for no "
                            f"warning, not {at!r}")
    return problems


def day_ceiling(cfg: dict) -> float:
    """The Day ceiling, `[day] token_ceiling`, or 0 when the owner set none. With one, each day's use is counted."""
    value = cfg["day"].get("token_ceiling") if isinstance(cfg.get("day"), dict) else 0
    return value if positive(value) else 0


def day_problems(cfg: dict) -> list[str]:
    day, problems = cfg.get("day", {}), []
    if not isinstance(day, dict):
        return ["[day] must be a table, with token_ceiling and timezone in it"]
    value = day.get("token_ceiling", 0)
    if not (positive(value) or (type(value) in (int, float) and value == 0)):
        problems.append(f"[day] token_ceiling must be a positive number, or 0 for no ceiling, not {value!r}")
    try:
        day_use.zone(day.get("timezone"))
    except ValueError as e:
        problems.append(f"[day] timezone {e}")
    return problems


def day_ceiling_line(cfg: dict, deps) -> str:
    """For `check`: the Day ceiling, or without one what the last days used, for the owner to choose one from."""
    if ceiling := day_ceiling(cfg):
        return f"[day] token_ceiling {shown(ceiling)} (configured)"
    cards, unread = [], []
    for name, repo in cfg["repos"].items():
        try:
            cards += deps.cards(repo["path"])
        except Exception:  # noqa: BLE001  as in `finished_runs`
            unread.append(name)
    found = token_use.days(cards, datetime.now().astimezone().date())
    used = (f"median {found['median']:,}, highest {found['highest']:,} on {found['highest_day']}, of the days that used any"
            if found["highest_day"] else "no tokens are known")
    return (f"[day] token_ceiling none. The last {token_use.DAYS} days: {used}"
            + f" (without {', '.join(unread)}: its Scorecards cannot be read)" * bool(unread))


def cap_lines(cfg: dict, deps) -> list[str]:
    """For `check`: each repo's caps in force and where they come from, the token cap for each kind of run."""
    def line(repo: dict, cap: str, kind: str) -> str:
        key = cap_key(repo, cap, kind)
        if key in repo:
            return f"{shown(repo[key])} (configured)" if repo[key] else "off (configured as 0)"
        value, source = computed_cap(finished, cap, kind)
        own = sum(of == kind for of, _ in finished)
        few = f"; too few {kind} runs yet: {own} of {KIND_RUNS}" if cap == "tokens" and kind and own < KIND_RUNS else ""
        if not value:
            return ("none: no default can be computed, so no cap applies "
                    f"({why or f'too few finished runs yet: {len(finished)} of {REPO_RUNS}'}{few})")
        how = (f"the default, with {len(finished)} Scorecard{'s' * (len(finished) != 1)}" if cap == "hours" else
               f"{DEFAULT_TIMES} times the median of " + (f"{own} finished {kind} runs" if source == "kind" else
                                                         f"all {len(finished)} finished runs{few}"))
        return f"{shown(value)} (computed: {how}; {key} = 0 switches it off)"

    out = []
    for name, repo in cfg["repos"].items():
        finished, why = ([], "") if all(key in repo for key in RUN_CAPS.values()) else finished_runs(deps, repo["path"])
        if ("token_cap" in repo or not finished) and not any(key in repo for key in KIND_CAPS.values()):
            out.append(f"[repos.{name}] token_cap {line(repo, 'tokens', '')}")  # the same for every run
        else:
            out += [f"[repos.{name}] token_cap {kind or 'before the Lane is set'}: {line(repo, 'tokens', kind)}"
                    for kind in (*KIND_CAPS, "")]
        out.append(f"[repos.{name}] hours_cap {line(repo, 'hours', '')}")
    return out


class Ledger:
    """Every ticket the Autopilot knows, claimed before any terminal opens."""

    def __init__(self, path: Path):
        self.path = path
        self.data = json.loads(path.read_text()) if path.exists() else {}
        self.data.setdefault("tickets", {})
        self.data.setdefault("refusals", {})
        self.data.setdefault("restarts", {})

    @property
    def tickets(self) -> dict:
        return self.data["tickets"]

    @property
    def restarts(self) -> dict:
        """What the next pickup of a ticket may take over from its last try: {"unused", "resume", "since"}.

        `unused`: nothing was typed into its window, so the window may be closed.
        `resume`: its run folder is the Autopilot's own, so the new window goes on from it.
        `since`: when that try was claimed. A run that was used later, with nothing typed, is the owner's.
        """
        return self.data["restarts"]

    def forget(self, ticket: str) -> None:
        """The owner's `reset`: the ticket goes through the ready checks again, and a stopped run may go on."""
        rec = self.tickets.pop(ticket, None)
        self.data["refusals"].pop(ticket, None)
        for notes in ("requests", "answered"):
            self.data.get(notes, {}).pop(ticket, None)
        if rec and (rec["status"] in RETRYABLE or rec["status"] == "claimed" or rec.get("unsure")):
            unused = rec["status"] == "failed" or rec.get("typing") is False
            self.restarts[ticket] = {"unused": unused, "resume": not unused or bool(rec.get("resume")),
                                     "since": rec.get("claimed_at", 0)}
        elif rec:
            self.restarts.pop(ticket, None)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, sort_keys=True))
        os.replace(tmp, self.path)

    def live(self, repo: str | None = None) -> int:
        """A ticket blocked by the PR watch, or by what a finished run asks, does not count: its run is over, as when
        it was delivered."""
        return sum(1 for t in self.tickets.values()
                   if ((t["status"] in LIVE and not (t.get("pr_health") or t.get("asks")))
                       or (t["status"] == "adopted" and t.get("active")))
                   and (repo is None or t["repo"] == repo))


def readable(path: Path) -> Ledger:
    """The Ledger for a command that answers another program. ValueError when what it reads there has another shape."""
    def right(rec) -> bool:
        use = rec.get("usage") or {} if isinstance(rec, dict) else None
        return (isinstance(use, dict) and isinstance(rec.get("status"), str)
                and all(isinstance(rec.get(name), str | None) for name in ("repo", "title", "detail", "pr", "verdict", "kind"))
                and all(isinstance(use[name], int | float) and math.isfinite(use[name])
                        for name in ("tokens", "seconds") if name in use))

    try:
        ledger = Ledger(path)
    except AttributeError:  # valid JSON, and no object
        raise ValueError("it is not a Ledger") from None
    refusals = ledger.data["refusals"]
    if not all(isinstance(part, dict) for part in (ledger.tickets, refusals, ledger.data.get("requests", {}),
                                                 ledger.data.get("answered", {}))):
        raise ValueError("it is not a Ledger")
    if "day_use" in ledger.data and not day_use.right(ledger.data["day_use"]):
        raise ValueError("what it has on the days is not what the Autopilot writes")
    wrong = [tid for tid, rec in ledger.tickets.items() if not right(rec)]
    wrong += [tid for tid, reasons in refusals.items() if not isinstance(reasons, list)]
    if wrong:
        raise ValueError(f"what it has on {wrong[0]} is not what the Autopilot writes")
    return ledger


# ---------------------------------------------------------------- requests

def requests() -> dict[str, dict]:
    """The tickets `start` asked for, oldest first: {ticket: {"asked_at", "stamp"}}.

    The file's name is the request. What is in it only says when, so one that cannot be read has no `asked_at`, and the
    ready checks decide on it as on any other. `stamp` changes when the ticket is asked for again.
    """
    folder, found = home() / "requests", {}
    if not folder.exists():
        return {}
    for path in folder.iterdir():
        if not trigger.TICKET_RE.fullmatch(path.name) or path.name != path.name.upper() or not path.is_file():
            continue
        try:
            asked_at = path.read_text()
            datetime.fromisoformat(asked_at)
        except (OSError, ValueError):
            asked_at = ""
        try:
            found[path.name] = {"asked_at": asked_at, "stamp": path.stat().st_mtime_ns}
        except FileNotFoundError:  # dropped since
            pass
    return dict(sorted(found.items(), key=lambda item: (item[1]["asked_at"], item[0])))


def ask_for(ticket: str) -> None:
    """Leave the request, whole or not at all. One that waits already keeps its place."""
    path = home() / "requests" / ticket
    asked_at = requests().get(ticket, {}).get("asked_at") or core.now()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{ticket}.{os.getpid()}")  # no ticket id, so nobody reads it as a request
    try:
        tmp.write_text(asked_at)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def drop_request(ticket: str, request: dict | None = None) -> None:
    """Take the request away. With `request`, only when the ticket was not asked for again since that was read."""
    if not trigger.TICKET_RE.fullmatch(ticket):  # `reset` takes any text, and this is a file name
        return
    path = home() / "requests" / ticket
    try:
        if request is None or path.stat().st_mtime_ns == request["stamp"]:
            path.unlink()
    except (FileNotFoundError, NotADirectoryError):
        pass
    except OSError as e:
        print(f"cannot remove the request {path}: {e}", file=sys.stderr)


def kept_evidence(ticket: str) -> Path | None:
    """The evidence `start --investigate` left for this ticket, the newest when it did so twice. While it is there, the
    ticket is an investigation, whoever asks for it: an Incident must not go to an unattended build after a refusal."""
    copies = [path for path in (home() / "evidence" / ticket).glob("*") if path.name.isdigit()]
    return max(copies, key=lambda path: int(path.name), default=None)


def held(ticket: str, notes: dict) -> bool:
    """The ticket is marked for an investigation, and nobody has asked for one with evidence. Until then no pass starts
    it and no plain `start` asks for it: an Incident must not go to an unattended build."""
    return trigger.investigates(notes) and not kept_evidence(ticket)


def keep_evidence(ticket: str, source: Path, files: list[str]) -> Path:
    """Copy it, whole or not at all: the caller's folder may be gone when a pass starts the run."""
    folder = home() / "evidence" / ticket
    tmp = folder / f".{os.getpid()}"  # no number, so nobody reads it as evidence
    try:
        diagnosis.copy_evidence(source, files, tmp)
        return tmp.rename(folder / str(time.time_ns()))
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def drop_evidence(ticket: str) -> None:
    if trigger.TICKET_RE.fullmatch(ticket):  # `reset` takes any text, and this is a folder name
        shutil.rmtree(home() / "evidence" / ticket, ignore_errors=True)


def note_loop() -> None:
    """Say that this process loops. `start` reads it: trying the lock could make a `run` that starts just then fail."""
    session.note_process(home() / "loop")


def looping() -> bool:
    return session.noted_process(home() / "loop")


def sleep_until_asked(seconds: float, seen: dict, left: dict) -> None:
    """Sleep out the interval, or until there is a request that the last pass did not see. It asks nobody but the disk.

    A ticket which that pass `left` waiting ends no sleep, also when it is asked for again: it waits for the next one.
    """
    known = {(ticket, request["stamp"]) for ticket, request in seen.items()}
    while seconds > 0:
        time.sleep(min(LOOK_SECONDS, seconds))
        seconds -= LOOK_SECONDS
        try:
            if any(ticket not in left and (ticket, request["stamp"]) not in known for ticket, request in requests().items()):
                return
        except OSError:  # the next pass says so
            pass


# ---------------------------------------------------------------- real dependencies

def _unwrap_wrapped(text: str) -> str:
    """Drop one fence or backtick pair that wraps the whole string.

    A fence is removed only when its first closing line is the end of the text, so a
    description that starts with one sample and ends with another is left intact. The
    opening fence may be longer than three backticks, which is how a fence wraps a sample.
    """
    text = (text or "").strip()
    ticks = re.fullmatch(r"`([^`]+)`", text)
    if ticks:
        return ticks.group(1).strip()
    lines = text.split("\n")
    opener = re.fullmatch(r"(`{3,})[^`]*", lines[0]) if lines else None
    if not opener:
        return text
    closer = re.compile(rf"`{{{len(opener.group(1))},}}[ \t]*")
    for index in range(1, len(lines)):
        if closer.fullmatch(lines[index]):
            if any(line.strip() for line in lines[index + 1:]):
                return text
            return "\n".join(lines[1:index]).strip()
    return text


def contract_text(ticket: dict) -> str:
    """The ticket as a contract file.

    A code fence or backticks wrapping the whole title or description is removed. The description,
    minus the Owner's notes block, is kept when it already has headings, and becomes ``## Goal``
    only when it has none. A rule that sets the notes apart goes with them.
    """
    title = _unwrap_wrapped(ticket.get("title", ""))
    body = _unwrap_wrapped(ticket.get("description", ""))
    starts = [m.start() for m in re.finditer(r"(?im)^(?:[-*_]{3,}\s*\n\s*)?[^\w\n]*owner['\u2019]?s notes\W*$", body)]
    body = (body[:starts[-1]] if starts else body).strip()
    head = f"# {ticket['id']} \u2014 {title}\n\n"
    if body and re.search(r"(?m)^#{1,6} \S", body):
        return head + body + "\n"
    return head + "## Goal\n" + (body or title) + "\n"


class Runs:
    """What a repo's own files tell about its runs. It needs no tmux, no GitHub and no Jira token."""

    def has_folder(self, repo_path: str) -> bool:
        return os.path.isdir(repo_path)

    def config_problem(self, repo_path: str) -> str:
        """Why the Verifier would have no config to check a run of this repo with, and the way out, or ''."""
        main = Path(repo_path)
        try:
            return approval.refusal(main, core.load_config(main))
        except (core.Fail, core.Usage, OSError, ValueError) as e:  # `init` would refuse it too
            return f"its config cannot be used: {e}"

    def harness_state(self, repo_path: str, ticket: str) -> dict | None:
        p = subprocess.run([sys.executable, str(HARNESS), "state", ticket, "--json"], cwd=repo_path,
                           capture_output=True, text=True)
        return json.loads(p.stdout) if p.returncode == 0 and p.stdout.strip() else None

    def run_tokens(self, repo_path: str, ticket: str) -> int | None:
        """Tokens this run has used in all its sessions; None when nobody can say.

        cache_read is left out: it dwarfs the rest and costs a fraction. It reads every transcript of the repo,
        about 0.2 s for 90 MB, so a pass asks once per run. Once a cleanup has archived the run folder, the ticket's id
        still finds them.
        """
        try:
            run = core.Run(ticket, Path(repo_path))
            found = learn.transcript_tokens(run, run.state() if run.exists() else core.State().update(ticket=ticket))
        except Exception:  # noqa: BLE001  a transcript that is gone or odd is unknown, and must not end the loop
            return None
        return token_use.counted(found)

    def review_tokens(self, repo_path: str, ticket: str) -> int | None:
        """Tokens of the Verifier's own reviews of this ticket, without those nobody knows; None when they cannot be read."""
        try:
            return token_use.counted(verifier_reviews.cost(Path(repo_path), ticket)["tokens"]) or 0
        except Exception:  # noqa: BLE001  as in `run_tokens`
            return None

    def cards(self, repo_path: str) -> list[dict]:
        return learn.cards(core.main_root(Path(repo_path)))

    def finished_tokens(self, repo_path: str) -> list[tuple[str, int]]:
        """(kind, tokens) of each finished run, from its Scorecard. Tokens that are unknown or 0 are left out."""
        return [(card["kind"], n) for card in self.cards(repo_path) if learn.finished_at(card) and (n := token_use.counted(card.get("tokens")))]


class Real(Runs):
    def __init__(self, cfg: dict):
        from terminal import Tmux
        self.cfg, self.terminal, self.tracker = cfg, Tmux(), jira.Jira(cfg.get("jira"))

    def candidates(self) -> list[dict]:
        return self.tracker.candidates(self.cfg["owner"])

    def candidate(self, ticket: str) -> dict | None:
        return self.tracker.issue(ticket)

    def existing(self, repo_path: str, ticket: str, skip: frozenset = frozenset()) -> str | None:
        """What shows that somebody already works on this ticket. `skip` names what is known to be the Autopilot's."""
        if "run folder" not in skip and (Path(repo_path) / "task" / ticket / "state.yaml").exists():
            return "run folder"
        if "terminal window" not in skip and self.terminal.status(ticket) != "missing":
            return "terminal window"
        if "open PR" in skip:
            return None
        p = subprocess.run(["gh", "pr", "list", "--state", "open", "--search", ticket, "--json", "number"],
                           cwd=repo_path, capture_output=True, text=True)
        return "open PR" if p.returncode == 0 and json.loads(p.stdout or "[]") else None

    def pr_state(self, repo_path: str, pr: str) -> str:
        p = subprocess.run(["gh", "pr", "view", pr, "--json", "state", "-q", ".state"], cwd=repo_path,
                           capture_output=True, text=True)
        return p.stdout.strip() or "UNKNOWN"

    def pr_head(self, repo_path: str, pr: str) -> str:
        p = subprocess.run(["gh", "pr", "view", pr, "--json", "headRefOid", "-q", ".headRefOid"], cwd=repo_path,
                           capture_output=True, text=True)
        return p.stdout.strip() if p.returncode == 0 else ""

    def pr_health(self, repo_path: str, pr: str) -> dict | None:
        return pr_health.read(Path(repo_path), pr)

    def verification(self, repo_path: str, ticket: str, head: str) -> dict | None:
        return verification.load(Path(repo_path), ticket, head)

    def approve_contract(self, repo_path: str, ticket: str, text: str) -> None:
        """The owner made the last edit to this text and marked it ready: that is the approval."""
        verification.approve_contract(Path(repo_path), ticket, text, "autopilot")

    def new_run(self, repo_path: str, ticket: str) -> None:
        """A run of this ticket starts new. Half as much again, which the owner gave an earlier one, is not this one's."""
        verification.end_raise(Path(repo_path), ticket)

    def verify(self, repo_path: str, ticket: str) -> str:
        """Run the Verifier. The result is the Verification it stores; this returns its last line, for an error."""
        try:
            p = subprocess.run([sys.executable, str(HARNESS), "verify", ticket], cwd=repo_path,
                               capture_output=True, text=True, timeout=VERIFY_SECONDS)
        except subprocess.TimeoutExpired:
            return f"the Verifier ran for {VERIFY_SECONDS // 3600} hours and was stopped"
        return ((p.stdout + p.stderr).strip().splitlines() or ["the Verifier said nothing"])[-1]

    def verifying(self, repo_path: str, ticket: str) -> bool:
        """Whether a Verifier that this pass did not start works on the ticket."""
        return bool(verifier.at_work(Path(repo_path), ticket))

    def wait_on_owner(self, repo_path: str, ticket: str, reason: str) -> str:
        """Record an owner wait on the run, through the harness. '' when it is recorded, or why it was refused."""
        p = subprocess.run([sys.executable, str(HARNESS), "wait", ticket, "owner", reason], cwd=repo_path,
                           capture_output=True, text=True)
        return "" if p.returncode == 3 else ((p.stdout + p.stderr).strip().splitlines() or ["the harness said nothing"])[-1]

    def run_used_at(self, repo_path: str, ticket: str) -> float:
        """When a session last held this run: `init` and the heartbeat both write its lock file."""
        path = Path(repo_path) / "task" / ticket / ".lock"
        return path.stat().st_mtime if path.exists() else 0.0

    def cleaned(self, repo_path: str, ticket: str) -> bool:
        # cleanup moves the whole run folder into the archive, so the folder going away is the signal.
        # (An archive entry can predate this run: a reset and re-run would look cleaned at once.)
        return not (Path(repo_path) / "task" / ticket).exists()

    def notify(self, message: str) -> None:
        subprocess.run(["osascript", "-e", f'display notification {json.dumps(message)} with title "Autopilot"'],
                       capture_output=True)

    def now(self) -> float:
        return time.time()


# ---------------------------------------------------------------- the pass

def build_command(tid: str, rec: dict) -> str:
    hub = f" --hub {rec['hub']}" if rec.get("hub") else ""
    given = f"--evidence {rec['evidence']}" if rec.get("evidence") else f"--contract {rec['contract']}"
    return f"{go_on(tid, rec, given)}{hub}"


def go_on(tid: str, rec: dict, flags: str) -> str:
    """A build command for this ticket's run. An investigation is attended, through whoever answers its gate."""
    return f"/harness:build {tid} {'--investigate' if rec.get('evidence') else '--unattended'} {flags}"


def passed(found: dict | None) -> bool:
    return bool(found) and found["result"] == verification.PASS


class Pass:
    def __init__(self, cfg: dict, ledger: Ledger, deps, dry_run: bool = False):
        self.cfg, self.ledger, self.d, self.dry = cfg, ledger, deps, dry_run
        self.log = home() / "events.log"
        self.asked: dict[str, dict] = {}  # the requests as this pass found them
        self.waits: dict[str, str] = {}  # what each one that stays waits for
        self.finished: dict[str, list] = {}  # each repo's finished runs, read at most once in a pass
        self.configs: dict[str, str] = {}  # what is wrong with each repo's config, asked at most once in a pass
        self.days: day_use.DayUse | None = None  # only with a Day ceiling
        self.tz = None  # the day's, when the owner named one
        self.read_tokens: dict[str, int | None] = {}  # what each run has used, when this pass counts the day

    def finished_in(self, repo: str) -> list:
        if repo not in self.finished:
            self.finished[repo] = finished_runs(self.d, self.cfg["repos"][repo]["path"])[0]
        return self.finished[repo]

    def caps(self, rec: dict) -> dict:
        return run_caps(self.cfg, rec, self.finished_in)

    def event(self, text: str, notify: bool = False) -> None:
        print(text)
        if self.dry:
            return
        self.log.parent.mkdir(parents=True, exist_ok=True)
        with self.log.open("a") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {text}\n")
        if notify:
            self.d.notify(text)

    def refuse(self, ticket: str, reason: str) -> None:
        answered = self.ledger.data.setdefault("answered", {}) if ticket in self.asked else {}
        if ticket in self.asked and answered.get(ticket) != self.asked[ticket]["stamp"]:
            # The first answer to this request, so it is told also when an older try ended the same way. A request whose
            # file cannot be removed comes back at each pass, and is then told only a new reason.
            answered[ticket] = self.asked[ticket]["stamp"]
            self.ledger.data["refusals"].pop(ticket, None)
        print(f"not picked up {ticket} [{reason}]")
        seen = self.ledger.data["refusals"].setdefault(ticket, [])
        if reason not in seen:
            seen.append(reason)
            self.event(f"not picked up {ticket} [{reason}]", notify=True)
        if ticket in self.asked:
            self.save()  # first the reason, so the request is never gone without one
            self.drop(ticket)

    def drop(self, ticket: str) -> None:
        if not self.dry:
            drop_request(ticket, self.asked[ticket])

    def wait(self, ticket: str, why: str) -> None:
        """The request stays for a later pass. The owner asked for it, so `status --json` says why, and no notice does."""
        self.waits[ticket] = why
        text = f"{ticket} was asked for and waits [{why}]"
        if self.ledger.data.get("requests", {}).get(ticket) == why:
            print(text)
        else:
            self.event(text)

    def route(self, ticket: dict, notes: dict) -> str | None:
        repos = self.cfg["repos"]
        if notes.get("repo") in repos:
            return notes["repo"]
        for name, r in repos.items():
            if ticket.get("team") and ticket["team"] == r.get("team"):
                return name
        for name, r in repos.items():
            if r.get("prefix") and ticket["id"].startswith(r["prefix"] + "-"):
                return name
        return None

    def candidates(self) -> list[dict]:
        """The owner's open tickets. Empty when Jira cannot be read: the runs are watched all the same, and the next
        pass asks again. The owner is told once, until it can be read again."""
        try:
            found = self.d.candidates()
        except Exception as e:  # noqa: BLE001  no network, a refused key, an answer that is no JSON
            text = f"Jira cannot be read, so no new ticket is picked up: {e!r}"
            if self.ledger.data.get("jira_down"):
                print(text)
            else:
                self.ledger.data["jira_down"] = True
                self.event(text, notify=True)
            return []
        if self.ledger.data.pop("jira_down", None):
            self.event("Jira can be read again")
        return found

    def ready(self, t: dict) -> tuple[str, str, dict]:
        """The checks a ticket has to pass before it starts, the same for a pass and for `start`.

        Gives why it may not start ('' when it may), its repo and its notes. The repo's config and the blockers are
        looked at last. When an earlier check fails there is no repo, so nothing there is looked at either.
        """
        repo = self.route(t, trigger.parse_notes(t.get("description", "")))
        ok, reason, notes = trigger.check(t, self.cfg["owner"], files=False)
        if not ok:
            return reason, "", notes
        if t.get("archived"):
            return "ticket-archived", "", notes
        if t["state_type"] not in PICKED_UP:
            return f"state-is-{t['state_type']}", "", notes
        if not repo:
            return "no-repo", "", notes
        path = self.cfg["repos"][repo]["path"]
        if not self.d.has_folder(path):
            return f"no-folder-{repo}", "", notes
        ok, reason, notes = trigger.check(t, self.cfg["owner"], Path(path))
        if not ok:
            return reason, "", notes
        if repo not in self.configs:
            self.configs[repo] = self.d.config_problem(path)
        if self.configs[repo]:
            return self.configs[repo], repo, notes
        blockers = [b["id"] for b in t.get("blocked_by", []) if b["state_type"] != "completed"]
        return f"blocked-by-{blockers[0]}" if blockers else "", repo, notes

    def full(self, repo: str) -> str:
        """The cap that leaves no room for one more run in this repo, or ''."""
        if self.ledger.live(repo) >= self.cfg["repos"][repo]["cap"]:
            return f"repo-cap-{repo}"
        return "global-cap" if self.ledger.live() >= self.cfg["global_cap"] else ""

    def read(self, tid: str) -> tuple[dict | None, str]:
        """The ticket that was asked for, or why there is none. It raises when Jira cannot be read."""
        t = self.d.candidate(tid)
        if not t:
            return None, "no-such-ticket"
        return (t, "") if t["id"].upper() == tid else (None, f"is-now-{t['id']}")  # moved to another project

    def wanted(self):
        """What this pass may pick up: first what was asked for, then the owner's other open tickets.

        One that was asked for and is not among those is read by itself: it always gets its answer.
        """
        found = {t["id"].upper(): t for t in self.candidates()}
        for tid in self.asked:
            if tid in self.ledger.tickets:
                continue
            t, why = found.pop(tid, None), ""
            if not t and self.ledger.data.get("jira_down"):
                self.wait(tid, JIRA_DOWN)
                continue
            try:
                t, why = (t, "") if t else self.read(tid)
            except Exception as e:  # noqa: BLE001  as in `candidates`: this ticket only, and the next pass asks again
                print(f"{tid} cannot be read: {e!r}")
                self.wait(tid, JIRA_DOWN)
                continue
            if t:
                yield t
            else:
                self.refuse(tid, why)
        yield from found.values()

    def pick_up(self) -> None:
        over, waiting = self.day().get("reached"), []
        for t in self.wanted():
            tid = t["id"].upper()
            if tid in self.ledger.tickets:
                continue
            why, repo, notes = self.ready(t)
            if not repo:
                if tid in self.asked or why not in UNASKED:
                    self.refuse(tid, why)
                continue
            rcfg = self.cfg["repos"][repo]
            skip = self.leftovers(tid, rcfg["path"])
            existing = self.d.existing(rcfg["path"], tid, skip)
            if existing:
                self.adopt(tid, repo, existing)
                continue
            if why:
                self.refuse(tid, why)
                continue
            if held(tid, notes):
                if tid in self.asked:  # asked for before it was marked, and every request gets its answer
                    self.refuse(tid, MARKED)
                else:  # expected, so it is no refusal and nobody is told. Before the caps: a full one would be told
                    print(f"{tid} is marked `kind: {trigger.INVESTIGATE}` and waits for `autopilot start {tid} --investigate --evidence <dir>`")
                continue
            if over and tid not in self.asked:  # no refusal. Before the caps: a full one would be told
                waiting.append(tid)
                print(f"{tid} is ready and waits: the day is at its ceiling")
                continue
            if full := self.full(repo):
                (self.wait if tid in self.asked else self.refuse)(tid, full)
                continue
            self.ledger.data["refusals"].pop(tid, None)
            evidence = kept_evidence(tid)
            if self.dry:
                print(f"would pick up {tid} → {repo}{', to investigate' if evidence else ''}")
                continue
            resume = "run folder" in skip
            if not resume:  # only here does a run start new, so a run cannot give itself a second raise
                self.d.new_run(rcfg["path"], tid)
            contract = home() / "contracts" / f"{tid}.md"
            if evidence:  # the Diagnosis writes this run's contract, so the ticket's text is evidence and approves none
                (evidence / contract.name).write_text(contract_text(t))
            elif not resume:  # a run that goes on keeps the contract it started with. 0.7.55 and older did not sign it
                contract.parent.mkdir(parents=True, exist_ok=True)
                contract.write_text(contract_text(t))
                # Signed before the run exists: a run can edit the file, and the Verifier does not read it.
                self.d.approve_contract(rcfg["path"], tid, contract_text(t))
            self.ledger.restarts.pop(tid, None)
            self.ledger.tickets[tid] = {"status": "claimed", "repo": repo, "ai": rcfg["ai"], "tracker": "jira",
                                        "title": t.get("title", ""), "claimed_at": self.d.now(), "typing": False,
                                        "hub": notes.get("mc", ""), "contract": str(contract),
                                        **({"resume": True} if resume else {}),
                                        **({"evidence": str(evidence)} if evidence else {})}
            self.save()
            self.dispatch(tid, close="terminal window" in skip, over=bool(over))
        for tid in self.asked:  # not at the claim: a pass that dies there may release the ticket again
            if tid in self.ledger.tickets:
                self.drop(tid)
        self.tell_day(None if self.ledger.data.get("jira_down") else waiting)

    def day(self) -> dict:
        """The day as `status --json` says it. Empty without a Day ceiling."""
        return day_json(self.ledger, self.cfg, self.d.now()) if self.days else {}

    def tell_day(self, waiting: list[str] | None) -> None:
        """Keep which ready tickets the Day ceiling holds back, and say once that it is reached, or near in the log only.

        `waiting` is None when this pass could not look. `told` in the day's record has the ceiling that was said, so only
        a higher one of the owner's is new. It is saved first: a crash can cost the notice and never repeats it.
        """
        day = self.day()
        if not day or day["used"] < DAY_NEAR * day["token_ceiling"]:
            return
        row, mark = self.days.row(self.today()), "reached" if day["reached"] else "near"
        if day["reached"] and waiting is not None:
            row["waiting"] = waiting
        told = row.setdefault("told", {})
        if told.get(mark, 0) >= day["token_ceiling"]:
            return
        told[mark] = day["token_ceiling"]
        self.save()
        amounts, until = f"{day['used']:,} of {shown(day['token_ceiling'])} tokens", clock_text(day["ends_at"])
        if mark == "near":
            return self.event(f"{DAY_NEAR:.0%} of the Day ceiling or more is used: {amounts}, until {until}")
        self.event(f"the Day ceiling is reached: {amounts}. Nothing more is picked up by itself until {until}, and what is under "
                   f"way goes on{'' if waiting is None else f'. {ready_text(waiting)}'}. For more today: "
                   "`autopilot extend --today <n>`", notify=True)

    def leftovers(self, tid: str, path: str) -> frozenset:
        """What the last try left that this pickup may take over. Anything else means the ticket is adopted.

        A window is taken over when its agent is dead, or when it is idle and nothing was typed into it.
        """
        last = self.ledger.restarts.get(tid)
        if not last:
            return frozenset()
        term, s = self.d.terminal.status(tid), self.d.harness_state(path, tid)
        if term == "busy" or (term == "idle" and not last["unused"]):
            return frozenset()  # somebody works there
        window = frozenset() if term == "missing" else frozenset({"terminal window"})
        if not s:
            return window
        if last["unused"] and self.d.run_used_at(path, tid) > last["since"]:
            return frozenset()
        # The run's own PR, if it got that far, is no reason to leave the run alone.
        return window | {"run folder", "open PR"} if last["resume"] and not s["done"] else frozenset()

    def adopt(self, tid: str, repo: str, existing: str) -> None:
        s = self.d.harness_state(self.cfg["repos"][repo]["path"], tid)
        self.ledger.tickets[tid] = {"status": "adopted", "repo": repo, "adopted_from": existing,
                                    "active": bool(s and not s["done"])}
        self.ledger.restarts.pop(tid, None)
        self.save()
        self.event(f"adopted {tid} ({existing} already exists)")

    def save(self) -> None:
        if not self.dry:
            self.ledger.save()

    def dispatch(self, tid: str, close: bool = False, over: bool = False) -> None:
        """`over`: the day is over its ceiling, and the owner asked for this one. They are told that it is."""
        rec = self.ledger.tickets[tid]
        path = self.cfg["repos"][rec["repo"]]["path"]
        words = " ".join(rec["title"].split()[:4])
        try:
            agent = self.cfg["ai"][rec["ai"]]["cmd"]
            if close:
                self.d.terminal.close(tid)
            self.d.terminal.start(tid, words, path, agent)
            cwd = self.d.terminal.cwd(tid)
            if not cwd or Path(cwd).resolve() != Path(path).resolve():
                raise RuntimeError(f"window cwd is {cwd}, expected {path}")
            if not self.d.terminal.wait_ready(tid):
                raise RuntimeError("agent never showed its prompt: look at its window (a trust or warning dialog?)")
            rec["typing"] = True  # saved first: after a crash, False proves that nothing was sent
            self.save()
            self.d.terminal.send(tid, build_command(tid, rec))
        except Exception as e:  # noqa: BLE001
            return self.set_status(tid, rec, "failed", f"{tid} failed at dispatch: {e}")
        rec["status"] = "dispatched"
        self.save()
        self.event(f"dispatched {tid} → {rec['repo']}{f', as you asked. {over_text(self.day())}' if over else ''}", notify=over)
        self.mark_started(tid)

    def mark_started(self, tid: str) -> None:
        if self.ledger.tickets[tid].get("tracker") != "jira":  # from Linear, before Jira: the same key there is another issue
            return
        try:  # the agent is already running: a Jira failure must not make it untracked
            self.d.tracker.mark_started(tid)
        except Exception as e:  # noqa: BLE001
            self.event(f"{tid} is running but was not moved to In Progress in Jira: {e}", notify=True)

    def recover(self, tid: str, rec: dict) -> None:
        """A ticket still at claimed when a pass starts: the lock is ours, so the pass that claimed it is dead.

        It is released only when no run can exist. When the build command may have been typed, it is never
        typed again: a run folder shows that it was, and without one the owner looks.
        """
        path, term = self.cfg["repos"][rec["repo"]]["path"], self.d.terminal.status(tid)
        s = self.d.harness_state(path, tid)
        if self.arrived(tid, rec, path, s):
            if rec.get("typing") is False:
                return self.adopt(tid, rec["repo"], "run folder")  # nothing was sent: the owner started this one
            self.found_started(tid, rec, s)
            return self.watch_one(tid, rec)
        if term == "missing":
            return self.release(tid, rec, "no window is left and no run started")
        if rec.get("typing") is False and term != "busy":
            return self.release(tid, rec, "nothing was sent to its window", close=True)
        if term == "dead":
            return self.set_status(tid, rec, "lost", f"{tid} lost: Autopilot stopped at dispatch, and the agent is gone")
        if self.d.now() - rec["claimed_at"] > GRACE_SECONDS:
            rec["unsure"] = rec["no_state_notified"] = True
            self.set_status(tid, rec, "blocked", f"{tid}: Autopilot stopped at dispatch and cannot tell whether the build "
                            f"command was sent. Look at its window. If it was not, type `{build_command(tid, rec)}` there, "
                            f"or close the window and run `autopilot.py reset {tid}`", notify=True)

    def arrived(self, tid: str, rec: dict, path: str, s: dict | None) -> bool:
        """The run shows that this claim's build command got there. A run folder from an earlier try is no proof."""
        return bool(s) and (not rec.get("resume") or self.d.run_used_at(path, tid) > rec["claimed_at"])

    def release(self, tid: str, rec: dict, why: str, close: bool = False) -> None:
        """Forget a claim that started nothing. The pickup of this same pass runs the ready checks on it again."""
        if close and not self.dry:
            self.d.terminal.close(tid)
        self.ledger.tickets.pop(tid)
        if rec.get("resume") or self.dry:  # a dry run closed nothing, so its pickup must look past the window
            self.ledger.restarts[tid] = {"unused": self.dry, "resume": bool(rec.get("resume")),
                                         "since": rec["claimed_at"]}
        self.save()
        self.event(f"{'would release' if self.dry else 'released'} {tid}: Autopilot stopped after claiming it, {why}")

    def found_started(self, tid: str, rec: dict, s: dict) -> None:
        """The build command did arrive, but the pass died before it could say so, here or in Jira."""
        rec.pop("unsure", None)
        rec["status"] = "dispatched"
        self.save()
        self.event(f"{tid} was dispatched before Autopilot stopped")
        if not self.dry and not s["done"] and not s["pr"]:
            self.mark_started(tid)

    def tell(self, tid: str, text: str) -> bool:
        """Type into the ticket's window. False when it is gone since this pass looked: nothing was typed, and the next
        pass sees it as missing."""
        try:
            self.d.terminal.send(tid, text)
        except RuntimeError as e:
            self.event(f"{tid}: not typed, {e}")
            return False
        return True

    def no_repo(self, name: str | None) -> str:
        """Why nothing can be asked about a ticket of this repo, or ''."""
        if name not in self.cfg["repos"]:
            return f"its repo {name} is not in config.toml"
        path = self.cfg["repos"][name]["path"]
        return "" if self.d.has_folder(path) else f"the folder of its repo {name} is gone: {path}"

    def today(self) -> str:
        return day_use.day_of(self.d.now(), self.tz)

    def begin_days(self) -> None:
        """Count the day from here on. What the tickets used while no ceiling was set is in no day: no pass saw when."""
        begins, self.tz = not counts_days(self.ledger), day_use.zone(self.cfg["day"].get("timezone"))
        self.days = day_use.DayUse(self.ledger.data.setdefault("day_use", {}))
        for tid, rec in self.ledger.tickets.items() if begins else ():  # also one that is over: after `reset` it goes on
            if not self.no_repo(rec.get("repo")):
                self.days.note(tid, day_use.RUNS, self.tokens_of(tid, rec), self.today())
                self.days.note(tid, day_use.REVIEWS, self.reviews_of(tid, rec), self.today())

    def tokens_of(self, tid: str, rec: dict) -> int | None:
        if tid not in self.read_tokens:
            self.read_tokens[tid] = self.d.run_tokens(self.cfg["repos"][rec["repo"]]["path"], tid)
        return self.read_tokens[tid]

    def reviews_of(self, tid: str, rec: dict) -> int | None:
        return self.d.review_tokens(self.cfg["repos"][rec["repo"]]["path"], tid)

    def count_run(self, tid: str, rec: dict) -> None:
        """Add to the day what the run used since the last pass, whatever its caps and its status."""
        tokens, day = self.tokens_of(tid, rec), self.today()
        self.days.add(tid, day_use.RUNS, tokens, day)
        path = self.cfg["repos"][rec["repo"]]["path"]
        if tokens is None and day_use.day_of(self.d.run_used_at(path, tid), self.tz) == day:
            self.days.missed(tid, day)

    def watch(self) -> None:
        if day_ceiling(self.cfg):
            self.begin_days()
        elif counts_days(self.ledger):  # the owner took the ceiling away: one they set later counts from then on
            del self.ledger.data["day_use"]["counted"]
        for tid, rec in list(self.ledger.tickets.items()):
            if rec["status"] not in LIVE | {"delivered", "adopted"}:
                continue
            if why := self.no_repo(rec.get("repo")):
                if rec["status"] != "adopted" and rec.get("no_repo") != why:
                    rec["no_repo"] = why
                    self.save()
                    self.event(f"{tid} is not watched: {why}. Put it back, or run `autopilot.py reset {tid}`", notify=True)
                continue
            rec.pop("no_repo", None)
            if self.days:
                self.count_run(tid, rec)
            if rec["status"] == "claimed":
                self.recover(tid, rec)
            elif rec["status"] == "adopted":
                self.watch_adopted(tid, rec)
            else:
                self.watch_one(tid, rec)
            if self.days:  # after it, as the Verifier may just have run
                self.days.add(tid, day_use.REVIEWS, self.reviews_of(tid, rec), self.today())
        if self.days:
            self.days.drop_old(self.today())

    def watch_adopted(self, tid: str, rec: dict) -> None:
        """An adopted run is never dispatched or driven, but while it is live it uses up a cap slot."""
        s = self.d.harness_state(self.cfg["repos"][rec["repo"]]["path"], tid)
        active = bool(s and not s["done"])
        self.keep_pr(rec, s)
        keep_kind(rec, s)
        self.count_usage(tid, rec, working=active and not s["waiting"])  # for the board: it is never capped
        if rec.get("active") != active:
            rec["active"] = active
            self.save()
        # The owner started this one by hand. No state means the run folder was archived: keep what was last seen.
        if s and rec.get("verdict") != s.get("verdict"):
            rec["verdict"] = s.get("verdict")
            self.save()
            if rec["verdict"]:
                self.event(f"{tid} delivered · Verdict {rec['verdict']}", notify=True)

    def keep_pr(self, rec: dict, s: dict | None) -> None:
        """For `status --json`, which has the PR also when the run folder is gone. The pass saves it with the rest."""
        if s and s.get("pr"):
            rec["pr"] = s["pr"]

    def watch_one(self, tid: str, rec: dict) -> None:
        path = self.cfg["repos"][rec["repo"]]["path"]
        term = self.d.terminal.status(tid)
        if rec["status"] == "cleaning":
            return self.watch_cleanup(tid, rec, path, term)
        s = self.d.harness_state(path, tid)
        self.keep_pr(rec, s)
        keep_kind(rec, s)
        keep_raise(rec, s)
        if s is None:
            if rec.get("verdict"):  # it ended without a PR, so no merge starts its cleanup: the owner did
                return self.set_status(tid, rec, "cleaned", f"{tid} cleaned")
            if term in ("missing", "dead"):
                return self.set_status(tid, rec, "lost", f"{tid} lost: agent gone before a run folder existed")
            if self.d.now() - rec["claimed_at"] > GRACE_SECONDS and not rec.get("no_state_notified"):
                rec["no_state_notified"] = True
                self.save()
                self.event(f"{tid}: no run state {GRACE_SECONDS // 60} min after dispatch", notify=True)
            return
        if s["done"]:
            rec.pop("window_gone", None)  # it got to its end, with a window or without
            self.count_usage(tid, rec, working=False)
            state = self.d.pr_state(path, s["pr"]) if s["pr"] else ""
            if state == "UNKNOWN":
                return print(f"{tid}: cannot read the state of {s['pr']}; trying again on the next pass")
            if state == "MERGED":
                return self.settle_merged(tid, rec, term)
            if s["waiting"]:
                return self.watch_question(tid, rec, s["waiting_reason"] or s["waiting"])
            rec.pop("asks", None)
            verdict = s.get("verdict") or s.get("stopped")
            if verdict and rec.get("evidence") and not s["pr"]:  # an ordinary run that says so is not believed
                return self.settle_verdict(tid, rec, s, verdict, term)
            return self.settle_claim(tid, rec, path, s["pr"])
        for name in ("verified_head", "verdict", "ending"):  # working again: its next claim is a new one
            rec.pop(name, None)
        if term in ("missing", "dead") and not s["pr"]:
            return self.set_status(tid, rec, "lost", f"{tid} lost: agent gone before a PR")
        if s.get("returned") and term == "idle" and self.d.pr_state(path, s["pr"]) == "MERGED":
            return self.clean_up(tid, rec)  # the owner merged it as it was
        if rec.get("unsure"):
            if not self.arrived(tid, rec, path, s):
                return
            self.found_started(tid, rec, s)
        self.watch_open(tid, rec, s, term)

    def settle_verdict(self, tid: str, rec: dict, s: dict, verdict: str, term: str) -> None:
        """An investigation ended without a PR. There is no head to verify: the owner's answer at the gate closes it.

        After a stop, a run whose Verdict is not `fix` still owes its handoff, so it is told once. `ending` says it was.
        """
        if rec["status"] != "delivered" or rec.get("verdict") != verdict:
            rec["verdict"] = verdict
            self.set_status(tid, rec, "delivered", f"{tid} delivered · Verdict {verdict}", notify=True)
        if s["status"] == "stopped" and verdict != "fix" and term == "idle" and not rec.get("ending"):
            if self.dry:
                return print(f"would tell {tid} to write its handoff")
            if self.tell(tid, go_on(tid, rec, "--answered")):
                rec["ending"] = True
                self.save()

    def watch_question(self, tid: str, rec: dict, reason: str) -> None:
        """A finished run waits on the owner, as after a CI restart that was refused. They are told once, and nothing is
        sent or checked until they answer. `asks` is the question, and `pr_health` stays for the watch to go on from."""
        if rec.get("asks") == reason:
            return
        sent = rec.get("ci_turns", {}).get("sent")  # so the same question after the next turn is a new notice in Tower
        after = f" · after --ci turn {sent} of {CI_TURNS}" if sent else ""
        self.set_status(tid, rec, "blocked", f"{tid} needs you: {reason}{after}", notify=True,
                        health=rec.get("pr_health"), asks=reason)

    def watch_open(self, tid: str, rec: dict, s: dict, term: str) -> None:
        """A run that is not over: it waits on the owner, has a claim back from the Verifier, or is working."""
        if rec.pop("pr_health", None):
            rec["status"] = "delivered"  # blocked by the PR watch: it asked nothing, so this is no answer to it
        working = not s["waiting"] and term in ("busy", "idle")
        self.count_usage(tid, rec, working)
        if s["waiting"]:
            # Also when the run asks something else than what was told: an answer to the gate can open a question at once.
            if rec["status"] != "blocked" or rec.get("window_gone") or s["waiting_reason"] not in rec.get("detail", ""):
                # A run cap stays noted: its message to stop may still be queued in the window when this is answered.
                self.set_status(tid, rec, "blocked", f"{tid} needs you: {s['waiting_reason']}", notify=True,
                                run_cap=rec.get("run_cap", "") if rec["status"] == "blocked" else "")
        elif working and self.stop_at_cap(tid, rec):
            return
        elif s.get("returned") and rec.get("returned") != s["returned"]:
            self.hand_back(tid, rec, s, term)
        elif rec["status"] == "blocked" and term in ("missing", "dead"):
            if self.goes_on_elsewhere(tid, rec, "--answered"):
                self.set_status(tid, rec, "running", f"{tid} running")
        elif rec["status"] != "running":
            # Answered by a tap: nobody has told the run. A busy one was told in its window, but after a run cap
            # the message to stop may still be queued there, and the run would obey it after the answer.
            if rec["status"] == "blocked" and (term == "idle" or term == "busy" and rec.get("run_cap")):
                if self.dry:
                    return print(f"would tell {tid} to go on")
                if not self.tell(tid, go_on(tid, rec, "--answered")):
                    return
            self.set_status(tid, rec, "running", f"{tid} running")
        elif working:  # last, so a pass types one message at most
            self.warn_before_cap(tid, rec)

    def goes_on_elsewhere(self, tid: str, rec: dict, flag: str) -> bool:
        """A blocked run may go on, but its window is gone. True when it was used since: the owner took it up elsewhere.

        The pass that sees this first only notes the time, as `window_gone`. The next one tells the owner, once.
        """
        gone = rec.get("window_gone")
        if not gone:
            rec["window_gone"] = {"since": self.d.now()}
            self.save()
            return False
        if self.d.run_used_at(self.cfg["repos"][rec["repo"]]["path"], tid) > gone["since"]:
            return True
        if not gone.get("told"):
            self.set_status(tid, rec, "blocked", f"{tid} may go on, but its window is gone and nothing works on it. Start an "
                            f"agent in its repo and type `{go_on(tid, rec, flag)}`", notify=True,
                            window_gone={**gone, "told": True})
        return False

    def count_usage(self, tid: str, rec: dict, working: bool) -> None:
        """Keep what the run has used on its record, as `usage`: `tokens`, and the `seconds` it was seen working.

        `seen` is the last pass that saw it working; without one the clock stands still. Of a longer time between two
        passes only two intervals count: Autopilot was off or busy, and nobody can say what the run did.
        With a Day ceiling a run without caps is counted too. It is still never stopped.
        """
        caps = self.caps(rec) if working else {}
        if not (caps or working and self.days):
            rec.get("usage", {}).pop("seen", None)
            return
        now = self.d.now()
        use = rec.setdefault("usage", {"seconds": 0, "seen": rec.get("claimed_at", now)})
        most = 2 * self.cfg.get("interval", DEFAULTS["interval"])
        use["seconds"] += min(max(now - use.get("seen", now), 0), most)
        use["seen"] = now
        if self.days:
            tokens = self.tokens_of(tid, rec)
        else:
            tokens = self.d.run_tokens(self.cfg["repos"][rec["repo"]]["path"], tid) if "tokens" in caps else None
        if tokens is not None:
            use["tokens"] = tokens

    def stop_at_cap(self, tid: str, rec: dict) -> bool:
        """At a run cap: record an owner wait, tell the run once to stop, and tell the owner. True when it did.

        Nothing is closed or interrupted. `capped` keeps the caps it was stopped at, so the owner's answer lets it go
        on past them, and `capped_from` whose they were. A higher cap holds again. The Scorecard reads `capped` too.
        """
        caps, use, told = self.caps(rec), rec.get("usage", {}), rec.get("capped", {})
        used = {"tokens": use.get("tokens", 0), "hours": use.get("seconds", 0) / 3600}
        over = [cap for cap in caps if used[cap] >= caps[cap] > told.get(cap, 0)]
        if not over:
            return False
        reason = f"{core.RUN_CAP}{over[0]}"
        so_far = {"tokens": f"{used['tokens']:,}", "hours": f"{used['hours']:.1f}"}
        amounts = " and ".join(f"{so_far[cap]} of {shown(caps[cap])} {cap}" for cap in over)
        if self.dry:
            print(f"would tell {tid} to stop: {reason} · {amounts}")
            return True
        path = self.cfg["repos"][rec["repo"]]["path"]
        now = self.d.harness_state(path, tid)
        if not now or now["done"] or now["waiting"]:
            return True  # it stopped by itself meanwhile, and its own question must not be overwritten
        refused = self.d.wait_on_owner(path, tid, reason)
        whose = caps_from(self.cfg, rec, self.finished_in)
        rec["capped"] = {**told, **{cap: caps[cap] for cap in over}}
        rec["capped_from"] = {**rec.get("capped_from", {}), **{cap: whose[cap][1] for cap in over}}
        # A window that is gone runs nothing, and the owner is told all the same.
        typed = self.tell(tid, f"Autopilot: {tid} has reached its {reason} ({amounts}). Stop now, start nothing new, and wait "
                          "for the owner. " + ("The harness could not record the wait." if refused else
                                               "The wait is already recorded: do not record or clear one."))
        if refused:  # blocked with no wait would read as answered on the next pass
            self.set_status(tid, rec, "running", f"{tid} {reason} · {amounts}. It was {'' if typed else 'not '}told to stop, and the harness "
                            f"refused to record the wait ({refused}): answer it in its window", notify=True)
        else:
            self.set_status(tid, rec, "blocked", f"{tid} needs you: {reason} · {amounts}", notify=True, run_cap=reason)
        return True

    def warn_before_cap(self, tid: str, rec: dict) -> None:
        """Tell the run once that most of its token cap is used. It is no wait, and the owner is told nothing.

        `warned` keeps the cap it was told of, whose that was and the kind of run. The Scorecard reads it too. It is saved
        before the message is typed, so a crash can cost the warning and never repeats it.
        """
        cap, source = caps_from(self.cfg, rec, self.finished_in).get("tokens", (0, ""))
        used, at = rec.get("usage", {}).get("tokens", 0), self.cfg["repos"][rec["repo"]].get("warn_at", WARN_AT)
        if not (at and cap * at <= used < cap) or was_warned(rec, cap, source):
            return
        amounts = f"{used:,} of the {shown(cap)} tokens"
        if self.dry:
            return print(f"would warn {tid} before its run cap: {amounts}")
        now = self.d.harness_state(self.cfg["repos"][rec["repo"]]["path"], tid)
        if not now or now["done"] or now["waiting"]:
            return  # it ended or asked something meanwhile, and this must not read as the answer
        last = rec.get("warned")
        rec["warned"] = {"tokens": cap, "from": source, "kind": kind_of(rec)}
        self.save()
        if self.tell(tid, f"Autopilot: {tid} has used {amounts} of its Run cap, so {shown(cap - used)} are left. At the cap it is "
                          "stopped and waits for the owner. Finish what the contract asks, start nothing it does not ask for, "
                          "and do not read again what you already know. The Proofs, the reviews and the Verification are the "
                          "same as ever, and every one of them is still asked for. This is not a stop: go on."):
            return self.event(f"{tid} warned before its run cap: {amounts}")
        rec.pop("warned")  # nothing was typed
        if last:
            rec["warned"] = last
        self.save()

    def hand_back(self, tid: str, rec: dict, s: dict, term: str) -> None:
        """Tell the run, once, that its claim failed. The findings are in its run folder."""
        def says() -> dict:
            path = self.cfg["repos"][rec["repo"]]["path"]
            found = self.d.verification(path, tid, self.d.pr_head(path, s["pr"]))
            return standing.not_verified(tid, found, "", sent_back=True) if found else {}

        if term in ("missing", "dead"):
            if rec["status"] != "blocked":
                self.set_status(tid, rec, "blocked", f"{tid} not verified {s['pr']}, and its window is gone", notify=True,
                                says=says(), window_gone={"since": self.d.now(), "told": True})
            elif self.goes_on_elsewhere(tid, rec, "--returned"):
                rec["returned"] = s["returned"]
                self.set_status(tid, rec, "running", f"{tid} running")
            return
        if self.dry:
            return print(f"would send {tid} back to its run")
        if not self.tell(tid, go_on(tid, rec, "--returned")):
            return
        rec["returned"] = s["returned"]
        self.set_status(tid, rec, "running", f"{tid} not verified {s['pr']}: sent back to the run", says=says())

    def settle_merged(self, tid: str, rec: dict, term: str) -> None:
        """The owner has merged it, so nothing is left to decide: the Verifier never runs, whatever the window does.

        A ledger from before 0.7.52 holds delivered tickets that nobody verified, and some were merged long ago.
        """
        if term == "idle":
            self.clean_up(tid, rec)
        elif term in ("missing", "dead") and rec["status"] != "delivered":
            self.adopt(tid, rec["repo"], "merged PR")  # no window to clean up from, and it must not hold a cap slot

    def settle_claim(self, tid: str, rec: dict, path: str, pr: str) -> None:
        """The run claims done. Delivered needs a passing Verification of the PR's head as it is now.

        The Verifier runs once per claim and head. A failure the run can fix sends the claim back, and the run
        is told. Any other one blocks the ticket: the owner can run the Verifier again by hand, and the next
        pass reads the new result.
        """
        if not pr:
            if rec["status"] != "blocked":
                self.set_status(tid, rec, "blocked", f"{tid} ended without a PR: look at its window", notify=True)
            return
        head = self.d.pr_head(path, pr)
        if not head:
            return print(f"{tid}: cannot read the head of {pr}; trying again on the next pass")
        found, said = self.d.verification(path, tid, head), ""
        if not passed(found) and rec.get("verified_head") != head:
            if self.dry:
                return print(f"would verify {tid} at {head[:12]}")
            if self.d.verifying(path, tid):
                return print(f"{tid}: the owner's Verifier is at work on it; looking again on the next pass")
            said = self.d.verify(path, tid)
            found = self.d.verification(path, tid, head)
            if not found and self.d.pr_head(path, pr) != head:
                return  # the head moved while the Verifier worked: the next pass takes the new one
            rec["verified_head"] = head
            self.save()
            now = self.d.harness_state(path, tid)
            if not passed(found) and now and not now["done"]:
                rec.pop("verified_head")
                self.event(f"{tid} not verified {pr}: {'; '.join(found['problems']) if found else said}")
                return self.watch_open(tid, rec, now, self.d.terminal.status(tid))
        if passed(found):
            self.watch_pr(tid, rec, path, pr, head)
        elif said or rec["status"] != "blocked" or rec.get("pr_health"):  # told once
            why = "; ".join(found["problems"]) if found else said or "no Verification"
            self.set_status(tid, rec, "blocked", f"{tid} not verified {pr}: {why}", notify=True,
                            says=standing.not_verified(tid, found, why))
        elif found:  # the owner ran the Verifier again, and it may name something else now
            rec["says"] = standing.not_verified(tid, found, "")

    def watch_pr(self, tid: str, rec: dict, path: str, pr: str, head: str) -> None:
        """A verified PR is delivered, and blocked while a check fails or it conflicts with its base.

        `pr_health` in the record is what the owner was last told, so a restart tells nothing twice: `health` (red or
        conflicted), `failing` (the checks) and `reason` (for the board). It is there only while the PR is so.
        `detail` keeps the notice as it was sent: Tower sends one for each new `detail`.
        `ci_turns` counts what was sent to the run for this PR since it was last green (`send_turn`).
        """
        if rec.get("ci_turns", {}).get("pr") != pr:
            rec.pop("ci_turns", None)
        kept, turns, now = rec.get("pr_health") or {}, rec.get("ci_turns", {}), self.d.pr_health(path, pr)
        known = bool(now) and now["state"] == "OPEN" and now["head"] == head and now["health"] != pr_health.PENDING
        if known and not now["checks"]:  # none listed yet after a push, or none can run on a conflict
            now = {**now, "failing": kept.get("failing", [])}
            known = now["health"] != pr_health.GREEN or not (now["failing"] or turns.get("checks"))
        green = known and now["health"] == pr_health.GREEN
        if green and now["checks"] < turns.get("checks", 0) and turns.get("fewer") != [head, now["checks"]]:
            # GitHub lists the checks of a new head one by one, so a quick one can pass before the others are there.
            # The next pass believes it if no more were added: the repo has fewer checks now.
            turns["fewer"] = [head, now["checks"]]
            known = green = False
        if not kept and turns.get("head") == head and not green:
            # The run took the PR back and claimed the same head again: nothing is fixed, and nothing is new to the owner.
            kept = turns["health"]
            self.set_status(tid, rec, "blocked", turns["detail"], health=kept)
        if known and not green:
            self.watch_bad(tid, rec, path, pr, now, kept)
        elif kept and known:
            self.set_status(tid, rec, "delivered", f"{tid} green again at {head[:12]}: delivered {pr}", notify=True)
        elif not kept and rec["status"] != "delivered":  # it does not wait for checks that still run
            self.set_status(tid, rec, "delivered", f"{tid} delivered {pr}", notify=True)
        if green:
            rec.pop("ci_turns", None)

    def watch_bad(self, tid: str, rec: dict, path: str, pr: str, now: dict, kept: dict) -> None:
        """The PR is red or conflicts. Tell the owner what is new, and send it back to its run while it has turns left.

        A check that still runs may fail too, and GitHub gives no log before a workflow ends. So a red PR is sent, or
        called the owner's, only when every check has ended.
        """
        reason = (f"CI red: {', '.join(now['failing'])}" if now["health"] == pr_health.RED
                  else f"conflicts with {now['base']}")
        health, turns = {"health": now["health"], "failing": now["failing"], "reason": reason}, rec.get("ci_turns", {})
        ended = now["health"] == pr_health.CONFLICTED or not now["running"]
        term, left = self.d.terminal.status(tid), turns.get("sent", 0) < CI_TURNS
        yours = ended and not left and not turns.get("told") and term != "busy"
        if yours or kept.get("health") != now["health"]:
            text = (f"{reason} · {pr} at {now['head'][:12]}" if kept or rec["status"] == "delivered"
                    else f"delivered {pr} but {reason}")
            if yours:
                turns["told"] = True
                text += f" · {CI_TURNS} --ci turns did not make it green, so it is yours now"
            self.set_status(tid, rec, "blocked", f"{tid} {text}", notify=True, health=health)
        elif kept != health:
            rec["pr_health"] = health
            self.save()
        if ended and left and term == "idle":
            self.send_turn(tid, rec, path, pr, now)

    def send_turn(self, tid: str, rec: dict, path: str, pr: str, now: dict) -> None:
        """Type `--ci` to the run. The count is saved first: a crash can cost a turn, and never adds one.

        `ci_turns` outlives `pr_health`, which goes when the run takes the PR back: the `pr`, how many were `sent`, the
        `head` of the last one with its `health` and `detail`, how many `checks` the PR had (`true` before 0.7.84), and
        whether the owner was `told` that it is theirs. `fewer` is a green that `watch_pr` did not believe yet.
        """
        turns, health = rec.get("ci_turns", {}), rec["pr_health"]
        which = f"{health['reason']} · --ci turn {turns.get('sent', 0) + 1} of {CI_TURNS}"
        s = self.d.harness_state(path, tid)
        if not s or s["status"] not in core.FINISHED_STATUSES or s["waiting"]:
            return  # stopped, or it went on or asked something while the Verifier worked
        if self.dry:
            return print(f"would send {tid} back to its run: {which}")
        rec["ci_turns"] = {"pr": pr, "sent": turns.get("sent", 0) + 1, "head": now["head"], "health": health,
                           "detail": rec["detail"], "checks": max(now["checks"], len(now["failing"]))}
        self.save()
        if not self.tell(tid, go_on(tid, rec, "--ci")):
            rec.pop("ci_turns")  # nothing was typed, so it is no turn
            if turns:
                rec["ci_turns"] = turns
            return self.save()
        self.event(f"{tid} sent back to its run: {which}")

    def clean_up(self, tid: str, rec: dict) -> None:
        if self.dry:
            return print(f"would clean up {tid}")
        if self.tell(tid, f"/harness:build-cleanup {tid}"):
            self.set_status(tid, rec, "cleaning", f"{tid} merged: cleaning up")

    def watch_cleanup(self, tid: str, rec: dict, path: str, term: str) -> None:
        if self.d.cleaned(path, tid):
            if self.dry:
                return print(f"would close the window of {tid}: it is cleaned")
            self.d.terminal.close(tid)
            return self.set_status(tid, rec, "cleaned", f"{tid} cleaned")
        if term in ("idle", "dead", "missing"):  # the command returned or the agent is gone, nothing archived
            self.set_status(tid, rec, "blocked", f"{tid} cleanup did not finish: look at its window", notify=True)

    def set_status(self, tid: str, rec: dict, status: str, text: str, notify: bool = False,
                   health: dict | None = None, run_cap: str = "", asks: str = "",
                   window_gone: dict | None = None, says: dict | None = None) -> None:
        """`health`, `run_cap`, `asks` and `window_gone` say why it is blocked, so they go with the next status. So does
        `says`: what `status --json` tells the owner about a claim the Verifier did not pass (`standing.not_verified`)."""
        rec["status"], rec["detail"] = status, text
        for name, why in (("pr_health", health), ("run_cap", run_cap), ("asks", asks), ("window_gone", window_gone),
                          ("says", says)):
            rec.pop(name, None)
            if why:
                rec[name] = why
        if status in OVER:
            rec.pop("ci_turns", None)
        self.save()
        self.event(text, notify=notify or status in ("lost", "failed"))

    def run(self) -> None:
        self.watch()
        try:
            self.asked = requests()
        except OSError as e:
            print(f"the requests cannot be read: {e}")
        if self.dry:
            for tid in self.asked:
                print(f"asked for: {tid}")
        told = self.ledger.data.pop("answered", {})
        if told := {tid: stamp for tid, stamp in told.items() if tid in self.asked}:
            self.ledger.data["answered"] = told
        if not (home() / "PAUSE").exists():
            self.pick_up()
        else:
            for tid in self.asked:
                if tid not in self.ledger.tickets:
                    self.wait(tid, "paused")
            self.tell_day(None)
        self.ledger.data.pop("requests", None)
        if self.waits:
            self.ledger.data["requests"] = self.waits
        self.save()


# ---------------------------------------------------------------- CLI

def usage_text(use: dict) -> str:
    return " · ".join([f"{use['tokens']:,} tokens"] * ("tokens" in use) + [f"{use['seconds'] / 3600:.1f} h"]) if use else "-"


def status_text(rec: dict) -> str:
    return f"delivered ({rec['verdict']})" if rec.get("verdict") else rec["status"]


def board(ledger: Ledger) -> str:
    rows = [("ticket", "repo", "ai", "status", "usage")]
    for t, r in sorted(ledger.tickets.items()):
        cap = r.get("run_cap", "")  # still noted while a question that came after it is open
        why = r.get("asks") or (r["pr_health"]["reason"] if r.get("pr_health") else cap if cap in (r.get("detail") or cap) else "")
        status = f"{r['status']} ({why})" if why and not r.get("verdict") else status_text(r)
        if r.get("pr_health") and (turns := r.get("ci_turns")):
            status += (f" · yours now, after {turns['sent']} --ci turns" if turns.get("told")
                       else f" · --ci turn {turns['sent']} of {CI_TURNS}")
        rows.append((t, r["repo"], r.get("ai", "-"), status, usage_text(r.get("usage", {}))))
    if all(r[4] == "-" for r in rows[1:]):  # usage is counted only in a repo with a cap, or with a Day ceiling
        rows = [r[:4] for r in rows]
    fmt = "  ".join(f"{{:<{max(len(str(cell)) for cell in column)}}}" for column in zip(*rows))
    return "\n".join(fmt.format(*r) for r in rows)


def counts_days(ledger: Ledger) -> bool:
    """A pass has begun to count the days, and the ceiling was not taken away since."""
    return "counted" in ledger.data.get("day_use", {})


def clock_text(at: str) -> str:
    return f"{datetime.fromisoformat(at):%Y-%m-%d %H:%M}"


def ready_text(waiting: list[str]) -> str:
    return f"{len(waiting) or 'no'} ready ticket{'s wait' if len(waiting) > 1 else ' waits'}"


def over_text(day: dict) -> str:
    return f"The day is over its ceiling ({day['used']:,} of {shown(day['token_ceiling'])} tokens), and this is counted too"


def day_json(ledger: Ledger, cfg: dict, at: float) -> dict:
    """What `status --json` says of the day at this time. Empty without a Day ceiling, and until a pass has counted."""
    if not day_ceiling(cfg) or day_problems(cfg) or not counts_days(ledger):
        return {}
    tz = day_use.zone(cfg["day"].get("timezone"))
    day = day_use.day_of(at, tz)
    row = ledger.data["day_use"]["days"].get(day) or day_use.new_row()
    used, ceiling = day_use.used(row), max(day_ceiling(cfg), row.get("ceiling", 0))
    return {"used": used, "used_by_reviews": row[day_use.REVIEWS],
            "uncounted_runs": len(row["uncounted"]), "ends_at": day_use.ends_at(day, tz),
            "token_ceiling": int(ceiling) if float(ceiling).is_integer() else ceiling, "reached": used >= ceiling,
            "waiting": [tid for tid in row.get("waiting", []) if used >= ceiling and tid not in ledger.tickets]}


def day_line(day: dict) -> str:
    if not day:
        return "today: nothing is counted yet, the next pass of an `autopilot run` started with this config begins"
    missed, waiting = day["uncounted_runs"], day["waiting"]
    return (f"today: {day['used']:,} tokens, {day['used_by_reviews']:,} of them by the Verifier's reviews"
            + f" · {missed} run{'s' * (missed != 1)} could not be counted" * bool(missed)
            + f" · the Day ceiling of {shown(day['token_ceiling'])} is "
            + (f"reached, {ready_text(waiting)}" + f" ({', '.join(waiting)})" * bool(waiting) if day["reached"] else "not reached")
            + f" · until {clock_text(day['ends_at'])}")


def investigation(tid: str, rec: dict, repos: dict) -> dict:
    """What `status --json` adds for an investigate run, from its run folder. Empty for any other ticket."""
    r, state = owner_token.waiting_run(tid, rec, repos)
    if not r or not diagnosis.investigates(state):
        return {}
    waiting, found, mark = diagnosis.at_gate(state), {}, ""
    try:
        found = diagnosis.saved_result(r)
        if rec["status"] == "blocked" and state.waiting_reason in (rec.get("detail") or ""):  # as `open_question` has it
            mark = owner_token.gate_question(r)
    except (core.Fail, core.Usage, OSError, ValueError):  # a file that is gone or no text costs only what it says
        pass
    return {"gate": "waiting" if waiting else "answered" if state.gate else "", "gate_mark": mark if waiting else "",
            "result": str(r.dir / diagnosis.RESULT) if found else "",
            "verdict": rec.get("verdict") or found.get("verdict")}


def stands(tid: str, rec: dict, repos: dict) -> dict:
    """What `status --json` tells the owner about a ticket beside its `detail`: `happened`, `evidence`, `command`, the
    `question` with what its tap means, at a token cap all the `questions`, and `verifying`."""
    r, state = owner_token.waiting_run(tid, rec, repos)
    since = verifier.at_work(r.main, tid) if r else ""
    says = rec.get("says") or {}
    told, asked, _ = owner_token.told(tid, rec, repos)
    if told:
        try:
            says = standing.waits(told, asked, rec)
        except (core.Fail, core.Usage, OSError, ValueError, KeyError):  # a file that is spoiled costs only what it says
            pass
    if rec["status"] in RETRYABLE:
        says = {"command": f"autopilot reset {tid}"}
    question = owner_token.open_question(tid, rec, repos)
    return {**says, **({"command": ""} if since else {}),  # somebody checks it right now, so there is nothing to run
            "question": question and {**question, "means": standing.tap(state, question["verb"])},
            "questions": [{**{name: one[name] for name in ("mark", "verb", "label")}, "means": standing.tap(state, one["verb"], one)}
                          for one in owner_token.cap_questions(tid, rec, repos)],
            "verifying": since and {"since": since}}


def caps_json(ledger: Ledger, cfg: dict, deps) -> dict:
    """What `status --json` says of each ticket's Run cap, by ticket: {"tokens", "hours", "from"}. `from` is whose number
    `tokens` is, or `hours` when there is no token cap. A run that is over, or adopted, has none."""
    out, read = {}, {}
    if cap_problems(cfg):  # `check` names them, and no pass runs
        return out

    def finished(repo: str) -> list:
        if repo not in read:
            read[repo] = finished_runs(deps, cfg["repos"][repo]["path"])[0]
        return read[repo]

    for tid, rec in ledger.tickets.items():
        if rec["status"] in OVER | {"adopted"} or rec.get("verdict") or rec.get("repo") not in cfg["repos"]:
            continue
        if found := caps_from(cfg, rec, finished):
            values = {cap: int(n) if float(n).is_integer() else n for cap, (n, _) in found.items()}
            out[tid] = {**values, "from": next(iter(found.values()))[1]}
    return out


def status_json(ledger: Ledger, repos: dict, asked: dict, day: dict | None = None, caps: dict | None = None) -> dict:
    """Where every ticket stands, for another program (ADR 0008). `skills/autopilot/SKILL.md` describes the fields.

    A field with no value is left out. A change that breaks a reader needs a new STATUS_VERSION.
    A new field also goes into `docs/status-for-programs.md` and the fake state of `tests/test_status_for_programs.py`.
    """
    tickets = []
    for tid, rec in sorted(ledger.tickets.items()):
        use = rec.get("usage") or {}
        repo, cap = rec.get("repo"), (caps or {}).get(tid) or {}
        fields = {"id": tid, "repo": None if repo == "-" else repo,  # "-": the owner adopted it by hand
                  "title": rec.get("title"),
                  "status": "delivered" if rec.get("verdict") else rec["status"],  # as on the board
                  "detail": rec.get("detail"), "pr": rec.get("pr"), "verdict": rec.get("verdict"),
                  "usage": {name: round(use[name]) for name in ("tokens", "seconds") if name in use},
                  "cap": cap, "warned": "tokens" in cap and was_warned(rec, cap["tokens"], cap["from"]),
                  **stands(tid, rec, repos),
                  "blocking_question": owner_token.blocking_question(tid, rec, repos),
                  **investigation(tid, rec, repos)}
        tickets.append({name: value for name, value in fields.items() if value})
    waiting, paused, answered = [], (home() / "PAUSE").exists(), ledger.data.get("answered", {})
    loops = looping()
    asked = {tid: request for tid, request in asked.items() if answered.get(tid) != request["stamp"]}
    for tid, request in asked.items():
        if tid not in ledger.tickets:  # a pass has it, and drops the request
            fields = {"id": tid, "asked_at": request["asked_at"],
                      "waits_for": "paused" if paused else ledger.data.get("requests", {}).get(tid),
                      "waits_for_loop": not loops}
            waiting.append({name: value for name, value in fields.items() if value})
    # One adopted since keeps its old refusal in the Ledger, and so does one that was asked for again.
    refusals = [{"id": tid, "reasons": reasons} for tid, reasons in sorted(ledger.data["refusals"].items())
                if tid not in ledger.tickets and tid not in asked]
    return {"version": STATUS_VERSION, "looping": loops, "tickets": tickets, "refusals": refusals,
            **({"requests": waiting} if waiting else {}), **({"day": day} if day else {})}


def cmd_extend(cfg: dict, ledger: Ledger, deps, tid: str, asked: dict) -> int:
    """Raise this ticket's own caps to new totals, in the Ledger only. When one is refused, none is raised."""
    rec, state, problems, new, before = ledger.tickets.get(tid), None, [], {}, {}
    if not rec:
        problems = [f"the Ledger does not know {tid}"]
    elif rec["status"] == "adopted":
        problems = [f"{tid} is adopted: it is yours, and has no run cap"]
    elif rec["repo"] not in cfg["repos"]:
        problems = [f"the repo of {tid}, {rec['repo']}, is not in config.toml"]
    elif not Path(cfg["repos"][rec["repo"]]["path"]).is_dir():
        problems = [f"the folder of {rec['repo']} is gone: {cfg['repos'][rec['repo']]['path']}"]
    else:
        path = cfg["repos"][rec["repo"]]["path"]
        state = deps.harness_state(path, tid)
        if rec["status"] in OVER or (state["done"] if state else rec["status"] == "delivered" or rec.get("pr_health")):
            problems = [f"the run of {tid} is over ({state['status'] if state else rec['status']})"]
    if not problems:
        keep_kind(rec, state)  # the Lane may be newer than the last pass, and so may a raise
        keep_raise(rec, state)
        before = run_caps(cfg, rec, lambda repo: finished_runs(deps, path)[0])
        use = rec.get("usage", {})
        # Counted again: a run that was told to stop may have gone on, and the next pass would stop it at once.
        counted_now = (deps.run_tokens(path, tid) or 0) if state and "tokens" in asked else 0
        used = {"tokens": max(use.get("tokens", 0), counted_now), "hours": use.get("seconds", 0) / 3600}
        for cap, text in asked.items():
            try:
                value = float(text)
            except ValueError:
                value = 0.0  # a float: an int has no is_integer before Python 3.12
            if not positive(value):
                problems.append(f"--{cap} must be a positive number, not {text!r}")
            elif cap not in before:
                problems.append(f"{tid} has no {RUN_CAPS[cap].replace('_', ' ')} to raise")
            elif value <= before[cap]:
                problems.append(f"--{cap} is the new total, and the cap in force is {shown(before[cap])} already")
            elif value <= used[cap]:
                problems.append(f"--{cap} is the new total, and {tid} has used {shown(round(used[cap], 1))} already")
            new[cap] = int(value) if value.is_integer() else value
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    rec["extended"] = {**rec.get("extended", {}), **new}
    ledger.save()
    for cap in new:
        print(f"{tid}: {RUN_CAPS[cap]} {shown(new[cap])}, was {shown(before[cap])}")
    if not (state and state["waiting"]):
        print("The next pass uses it.")
    elif state["waiting_reason"].startswith(core.RUN_CAP):
        print(f"It still waits on you. To let it go on, tap \"Clear the wait\" in Roci or Tower, or run\n"
              f"  harness owner-token {tid} clear\n  harness wait {tid} clear\nin its repo, from your own terminal.")
    else:
        print(f"It still waits on you for something else: {state['waiting_reason']}")
    return 0


def cmd_extend_today(cfg: dict, ledger: Ledger, at: float, text: str) -> int:
    """A higher Day ceiling for the day it is now, in the Ledger only. The config's holds again after midnight."""
    def refused(why: str) -> int:
        print(why, file=sys.stderr)
        return 1

    if inside := next(filter(None, (session.by_agent(), *(session.inside_any_run(Path(repo["path"])) for repo in cfg["repos"].values()))), ""):
        return refused(f"only the owner raises the Day ceiling, from their own terminal: {inside}")
    if problems := day_problems(cfg):
        return refused("\n".join(problems))
    if not day_ceiling(cfg):
        return refused("there is no Day ceiling to raise: [day] token_ceiling is not set, or 0")
    try:
        value = float(text)
    except ValueError:
        value = 0.0
    if not positive(value):
        return refused(f"--today must be a positive number, not {text!r}")
    tz = day_use.zone(cfg["day"].get("timezone"))
    day = day_use.day_of(at, tz)
    # Not through `DayUse`: without its `counted` the next pass still knows that no pass has counted yet.
    days = ledger.data.setdefault("day_use", {}).setdefault("days", {})
    row = days.get(day) or day_use.new_row()
    used, before = day_use.used(row), max(day_ceiling(cfg), row.get("ceiling", 0))
    for name, so_far in (("the day has used", used), ("the ceiling in force is", before)):
        if value <= so_far:
            return refused(f"--today is the new total for the day, and {name} {shown(so_far)} already")
    days[day] = {**row, "ceiling": int(value) if value.is_integer() else value}
    ledger.save()
    print(f"[day] token_ceiling {shown(value)} until {clock_text(day_use.ends_at(day, tz))}, was {shown(before)}. "
          f"{used:,} were used at the last pass. The next `autopilot run` uses it.")
    return 0


def marked(mark: str) -> str:
    if not mark.strip():
        raise argparse.ArgumentTypeError("an empty mark names no question")
    return mark


def channel(name: str) -> str:
    """The name after `--via`. The token and the journal keep it, so it never says that the answer came another way."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,19}", name):
        raise argparse.ArgumentTypeError("a short plain name: letters, digits and dashes, at most 20")
    if name.lower() in ("tower", "owner"):  # who made the token of a tap in Tower, and of `harness owner-token`
        raise argparse.ArgumentTypeError(f"{name!r} is the name of another way to answer")
    return name


def cmd_answer(ledger: Ledger, repos: dict, tid: str, mark: str, via: str, gate: str = "", words: str = "",
               choice: int | None = None) -> int:
    """The owner's answer to a question `status --json` shows with this mark. It writes no Ledger: the next pass sees
    that the run goes on. With `gate` it is their go, redirect or stop, and the mark is the `gate_mark`. To a
    `blocking_question` it is the number of one of its choices, or their words. The one about a Forward-port needs the
    choice, and may have their words beside it."""
    def refused(why, code: int = 1) -> int:
        print(f"{tid}: {owner_token.squash(why)}", file=sys.stderr)
        return code

    rec = ledger.tickets.get(tid)
    if rec is None:
        return refused("the Autopilot has no such ticket")
    r, state = owner_token.waiting_run(tid, rec, repos)
    if inside := session.inside_run(r) if r else session.by_agent():
        return refused(f"a run cannot answer for the owner: {inside}")
    asked = next((one for one in owner_token.cap_questions(tid, rec, repos) if one["mark"] == mark),
                 owner_token.open_question(tid, rec, repos))
    at_gate = investigation(tid, rec, repos).get("gate_mark")
    blocking = owner_token.blocking_question(tid, rec, repos)
    if blocking.get("mark") == mark:
        choices = [found["text"] for found in blocking.get("choices", [])]
        port = blocking["id"] == owner_token.PORT
        if gate or choice is None and (port or not words):
            return refused(f"{blocking['id']} takes --choice <n>{', with or without' if port else ' or'} --words \"<theirs>\"")
        if words and choice is not None and not port:
            return refused("--choice goes without --words for a question of the clarify file", 2)
        if choice is not None and not 1 <= choice <= len(choices):
            return refused(f"{blocking['id']} has {len(choices)} choices, and no {choice}")
    elif not gate and (words or choice is not None) and mark in (asked.get("mark"), at_gate):
        return refused("--choice and --words answer a blocking question, and --words goes with --gate too", 2)
    if not gate and at_gate == mark:
        return refused("the Diagnosis gate takes --gate go, redirect or stop")
    if (at_gate if gate else blocking.get("mark") or asked.get("mark")) != mark:
        if not r and rec["status"] == "blocked":
            return refused("its run folder cannot be read")
        waits = state.waiting == "owner"
        if waits and mark in (owner_token.question(state, verb) for verb in (owner_token.CLEAR, "another-round")):
            return refused("`status --json` shows no question for what it waits on, so it is not answered here. It may need "
                           f"the owner's own words, from their terminal: {state.waiting_reason}")
        now = f". It now waits on: {state.waiting_reason}" if waits else ""
        return refused(f"too late, already answered or no longer open{now}", TOO_LATE)
    by = f"answered through {via}"
    try:
        if gate:
            did = owner_token.squash(owner_token.answer_gate(
                r, gate, mark, f"{owner_token.squash(words)} ({by})" if words else by, via, HARNESS))
        elif blocking and blocking["id"] == owner_token.PORT:
            did = owner_token.answer_port(r, mark, choice, words, via, HARNESS)
        elif blocking:
            did = owner_token.answer_question(r, mark, words or choices[choice - 1], via, HARNESS)
        else:
            did = owner_token.answer(r, asked["verb"], mark, by, via, HARNESS)
        print(f"{tid}: {did}")
    except owner_token.Closed as e:
        return refused(f"too late, {e}", TOO_LATE)
    except (core.Fail, core.Usage, OSError, ValueError) as e:
        return refused(f"not answered: {e}")
    return 0


def ticket_id(text: str) -> str:
    if not trigger.TICKET_RE.fullmatch(text):
        raise argparse.ArgumentTypeError(f"{text!r} is no ticket id, as in ABC-12")
    return text.upper()


def cmd_start(cfg: dict, ledger: Ledger, deps, tid: str, evidence: str = "") -> int:
    """Ask for this ticket: leave a request for the next pass, or say why it will not start. With `evidence`, a folder,
    the run investigates that.

    It takes no lock and writes no Ledger, because a loop has both. The pass checks again before it starts anything.
    """
    def refused(why) -> int:
        print(f"{tid}: {owner_token.squash(why)}", file=sys.stderr)
        return 1

    def ordinary(rec: dict) -> bool:
        """A run is there, or on its way, and it is no investigation."""
        r, state = owner_token.waiting_run(tid, rec, cfg["repos"])
        return not diagnosis.investigates(state) if r else "status" in rec and not rec.get("evidence")

    if rec := ledger.tickets.get(tid):
        last = f"{status_text(rec)}{' · ' * bool(rec.get('detail'))}{rec.get('detail') or ''}"
        if rec["status"] in RETRYABLE:
            return refused(f"not started again, it is {last}. The owner's `autopilot reset {tid}` comes first")
        if evidence and ordinary(rec):
            return refused(f"not investigated, the Autopilot has it already as an ordinary run, {last}")
        print(f"{tid}: the Autopilot has it already, {owner_token.squash(last)}"
              + (". The evidence given now is not added to it" if evidence else ""))
        return 0
    try:
        look = Pass(cfg, ledger, deps or Real(cfg))
        t, why = look.read(tid)
    except Exception as e:  # noqa: BLE001  as in `Pass.candidates`
        return refused(f"not asked for, Jira cannot be read: {e!r}")
    repo, how = "", ""
    if t:
        why, repo, notes = look.ready(t)
        if not why and not evidence and held(tid, notes):
            why, how = MARKED, f": its Owner's notes say `kind: {trigger.INVESTIGATE}`, so ask with `autopilot start {tid} --investigate --evidence <dir>`"
    try:
        if why:  # the pass answers an older request, in the Ledger, where whoever made it looks
            older = "" if tid not in requests() else ". The next pass ends the earlier request, and `status --json` then says why"
            return refused(f"will not start [{why}]{how}{older}")
        if evidence:
            if ordinary({"repo": repo}):
                return refused(f"not investigated, {repo} has a run folder of an ordinary run on it: clean that up first")
            source, added = Path(evidence).expanduser(), None
            try:
                files = diagnosis.evidence_files(source, core.Run(tid, Path(cfg["repos"][repo]["path"])).config["secrets"]["patterns"])
                if f"{tid}.md" in files:
                    return refused(f"not asked for, the evidence has a {tid}.md: that name is for the ticket's own text")
                added = keep_evidence(tid, source, files)
            except (core.Fail, core.Usage, OSError, ValueError) as e:
                return refused(f"not asked for: {e}")
        try:
            ask_for(tid)
        except OSError:
            if evidence:
                shutil.rmtree(added, ignore_errors=True)
            raise
    except OSError as e:
        return refused(f"not asked for, {home() / 'requests'} cannot be used: {e}")
    day = day_json(ledger, cfg, deps.now() if deps else time.time())
    over = f". {over_text(day)}" if day.get("reached") else ""
    paused, full, left = (home() / "PAUSE").exists(), look.full(repo), ledger.data.get("requests", {}).get(tid)
    waits = [text for text, so in (("the Autopilot is paused", paused),
                                   ("no `autopilot run` is looping", not looping()),
                                   (f"there is no room now [{full}]", full),
                                   (f"the last pass left it [{left}], and the next one looks again", left and not paused and not full)) if so]
    print(f"{tid}: asked for{', as an investigation' if kept_evidence(tid) else ''}" + (f", and it waits: {', and '.join(waits)}" if waits else ". A pass takes it within seconds") + over)
    return 0


def cmd_ticket(ticket: str, dest: str, client) -> int:
    """Read one issue and write its contract. The harness stays tracker-free."""
    ident = ticket.strip().upper()
    try:
        issue = client.issue(ident)
    except (RuntimeError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    if not issue:
        print(f"no Jira issue {ident}", file=sys.stderr)
        return 1
    path = Path(dest).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contract_text(issue))
    print(path)
    return 0


def main(argv: list[str] | None = None, deps=None) -> int:
    p = argparse.ArgumentParser(prog="autopilot.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("run")
    s.add_argument("--once", action="store_true")
    s.add_argument("--dry-run", action="store_true")
    s = sub.add_parser("status")
    s.add_argument("--json", action="store_true", help="one JSON object for another program, instead of the board")
    sub.add_parser("check")
    for name in ("reset", "adopt"):
        sub.add_parser(name).add_argument("ticket")
    s = sub.add_parser("extend", help="raise one ticket's run cap, or the Day ceiling for today (the owner's call)")
    s.add_argument("ticket", nargs="?")
    s.add_argument("--today", metavar="<n>", help="without a ticket: the new total of tokens for this day, before nothing more is picked up")
    for cap in RUN_CAPS:
        s.add_argument(f"--{cap}", metavar="<n>", help=f"the new total of {cap} this run may use, not an addition")
    s = sub.add_parser("answer", help="give the owner's answer to the question `status --json` shows (never a run's call)")
    s.add_argument("ticket")
    s.add_argument("--question", required=True, type=marked, metavar="<mark>", help="the question's `mark`")
    s.add_argument("--via", required=True, type=channel, metavar="<name>", help="what carried the answer, as in `roci`")
    s.add_argument("--gate", choices=diagnosis.ANSWERS, help="at the Diagnosis gate: their answer. --question is then the `gate_mark`")
    s.add_argument("--choice", type=int, metavar="<n>", help="to a `blocking_question`: which of its `choices`, from 1")
    s.add_argument("--words", default="", help="to a `blocking_question`: their own words, or for `forward-port` beside --choice. With --gate: what they said, and a "
                                               "redirect needs it")
    s = sub.add_parser("start", help="ask for one ticket: the next pass picks it up, or this says why not (never a run's call)")
    s.add_argument("ticket", type=ticket_id)
    s.add_argument("--investigate", action="store_true", help="find the cause of an Incident first, and wait at the Diagnosis gate")
    s.add_argument("--evidence", default="", metavar="<dir>", help="with --investigate: the folder of evidence it starts from")
    s = sub.add_parser("ticket", help="read one Jira issue and write a contract file")
    s.add_argument("ticket")
    s.add_argument("--contract", required=True, help="file to write")
    a = p.parse_args(argv)
    asked = {cap: getattr(a, cap) for cap in RUN_CAPS if getattr(a, cap, None) is not None}
    if a.cmd == "extend" and ((a.ticket or asked) if a.today is not None else not (a.ticket and asked)):
        p.error("extend needs a ticket with --tokens <n>, --hours <n> or both, or --today <n> alone")
    if a.cmd == "start" and a.investigate != bool(a.evidence):
        p.error("--investigate and --evidence <dir> go together")
    if a.cmd == "answer" and a.gate == "redirect" and not a.words.strip():
        p.error("a redirect needs the owner's words")
    if a.cmd == "answer" and a.choice is not None and a.gate:
        p.error("--choice goes without --gate")
    try:
        cfg = load_config()
    except (OSError, ValueError) as e:
        print(f"cannot read {home() / 'config.toml'}: {e}", file=sys.stderr)
        return 1
    if a.cmd == "ticket":
        return cmd_ticket(a.ticket, a.contract, deps.tracker if deps is not None else jira.Jira(cfg.get("jira")))
    ledger_path = home() / "ledger.json"

    if a.cmd in ("answer", "start") or a.cmd == "status" and a.json:
        try:
            asked_for = requests() if a.cmd == "status" else {}  # before the Ledger: a pass writes there first, then drops
            ledger = readable(ledger_path)
        except (OSError, ValueError) as e:  # never "no tickets"
            print(f"cannot read {ledger_path} or the requests beside it: {e}", file=sys.stderr)
            return 1
        if a.cmd == "answer":
            return cmd_answer(ledger, cfg["repos"], a.ticket.upper(), a.question, a.via, a.gate or "", a.words.strip(), a.choice)
        if a.cmd == "start":
            return cmd_start(cfg, ledger, deps, a.ticket, a.evidence)
        day = day_json(ledger, cfg, deps.now() if deps else time.time())
        caps = caps_json(ledger, cfg, deps or Runs())
        print(json.dumps(status_json(ledger, cfg["repos"], asked_for, day, caps), indent=2))
        return 0
    if a.cmd == "status":
        ledger = Ledger(ledger_path)
        print(board(ledger))
        if day_ceiling(cfg):
            print(day_line(day_json(ledger, cfg, deps.now() if deps else time.time())))
        return 0
    if a.cmd == "check":
        problems = [f"[repos.{n}] path {r['path']} is not a git checkout" for n, r in cfg["repos"].items()
                    if not (Path(r["path"]) / ".git").exists()]
        bad = cap_problems(cfg)
        if not bad:
            print("".join(f"{line}\n" for line in cap_lines(cfg, deps or Runs())), end="")
        bad_day = day_problems(cfg)
        if not bad_day:
            print(day_ceiling_line(cfg, deps or Runs()))
        problems += bad + bad_day
        problems += [f"[repos.{n}] no run starts here: {why}" for n, r in cfg["repos"].items()
                     if (why := (deps or Runs()).config_problem(r["path"]))]
        problems += [] if cfg["owner"] else ["config: owner (Jira account id) is empty"]
        site = cfg["jira"] if isinstance(cfg.get("jira"), dict) else {}
        problems += [f"config: [jira] {name} is missing, as in {like}" for name, like in
                     (("site", "acme.atlassian.net"), ("email", "you@example.com, the account of the API token")) if not site.get(name)]
        problems += [] if cfg["repos"] else ["config: no [repos.*] defined"]
        print("\n".join(problems) or "OK")
        return 1 if problems else 0
    if a.cmd == "extend" and a.ticket and (problems := cap_problems(cfg)):
        print("\n".join(problems), file=sys.stderr)
        return 1
    if a.cmd in ("reset", "adopt", "extend"):
        home().mkdir(parents=True, exist_ok=True)
        with (home() / "autopilot.lock").open("w") as lock:  # a running pass would save its own copy over ours
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                print("another autopilot is running: stop it (or wait for --once to finish) before changing the ledger",
                      file=sys.stderr)
                return 1
            ledger = Ledger(ledger_path)
            if a.cmd == "extend" and a.today is not None:
                return cmd_extend_today(cfg, ledger, deps.now() if deps else time.time(), a.today)
            t = a.ticket.upper()
            if a.cmd == "extend":
                return cmd_extend(cfg, ledger, deps or Runs(), t, asked)
            if a.cmd == "reset":
                known = t in ledger.tickets
                ledger.forget(t)
                if not (known and t in ledger.restarts):  # one that may start again is still an investigation
                    drop_evidence(t)
            else:
                ledger.restarts.pop(t, None)
                ledger.tickets[t] = {"status": "adopted", "repo": "-", "adopted_from": "by hand"}
            ledger.save()
            drop_request(t)
            print(f"{a.cmd} {t}")
            return 0

    if problems := cap_problems(cfg) + day_problems(cfg):
        print("\n".join(problems), file=sys.stderr)
        return 1
    home().mkdir(parents=True, exist_ok=True)
    with (home() / "autopilot.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("another autopilot is running", file=sys.stderr)
            return 1
        deps = deps or Real(cfg)
        if a.once or a.dry_run:
            Pass(cfg, Ledger(ledger_path), deps, a.dry_run).run()
            return 0
        note_loop()
        try:
            while True:
                now = Pass(cfg, Ledger(ledger_path), deps)
                now.run()
                sleep_until_asked(cfg["interval"], now.asked, now.waits)
        finally:
            (home() / "loop").unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
