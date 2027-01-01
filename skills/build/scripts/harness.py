#!/usr/bin/env python3
"""harness: run-state and checkers for one-ticket build runs.

Every rule that matters is a subcommand that exits non-zero when the rule is broken.
Run `harness.py <command> --help` for arguments.

Exit codes: 0 ok · 1 rule failed · 2 usage or environment error · 3 waiting on a question, or an answer that came too late.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "hooks"))
import py311  # noqa: E402

py311.reexec()  # before any 3.11-only import (ADR 0004)

import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import re
import shlex
import shutil
import subprocess
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # adapters/ package
try:
    import app_notes
    import approval
    import ci
    import ci_fix
    import control_ref
    import diagnosis
    import docs_pass
    import flaky
    import forward_port
    import hotfix
    import known_red
    import ladder
    import owner_fix
    import owner_token
    import probes
    import replay
    import pull_request
    import questions
    import api_calls
    import core
    import same_command
    import session
    import stale_base
    import suite_count
    import token_use
    import reality
    import recheck
    import review_eval
    import review_rounds
    import risk
    import verification
    import verifier
    import verify_index
    core.all_adapters()  # one that cannot load is said now, not when a command first needs it
except Exception as e:  # an adapter that cannot load is an environment error, not a failed rule
    print(f"ERROR the harness failed to load: {type(e).__name__}: {e}", file=sys.stderr)
    raise SystemExit(2)

TICKET_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*-[0-9]+$")
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+){0,3}$")
# Files the harness itself writes in `verify/`: never evidence for an item.
HARNESS_RECORDS = {"proofs.jsonl", "INDEX.md", "checks.json", "flaky.jsonl", "forward-port.jsonl", "owner-fix.jsonl",
                   "recording.json", "control.jsonl", "tries.jsonl"}
EVIDENCE_METHODS = {"sim", "mock", "tx", "device"}  # a pass needs an evidence file
NEEDS_TAGS = ("[device]", "[product]", "[approval]", "[risk]")

# Words in a contract's goal or acceptance that force the full lane on their own.
CONSEQUENCE_WORDS = {
    "migration": "migration", "schema": "public-schema", "openapi": "public-schema",
    "auth": "auth", "login": "auth", "permission": "auth", "token": "keys", "api key": "keys",
    "secret": "keys", "signing": "keys", "payment": "value-transfer", "transfer": "value-transfer",
    "withdraw": "value-transfer", "deposit": "value-transfer", "balance": "value-transfer",
    "money": "value-transfer", "kyc": "user-data", "personal data": "user-data", "pii": "user-data",
    "cache user": "user-data",
}


REJECTION_REASONS = ("wrong", "intentional", "not-worth-it")


def harness_version() -> str:
    """Protocol version + a hash over executable behavior (scripts, skills, agents, hooks)."""
    h = hashlib.sha256()
    for sub in ("skills", "agents", "hooks"):
        for f in sorted((core.PLUGIN_ROOT / sub).rglob("*")):
            if f.is_file() and f.suffix in {".py", ".md", ".json"} and "test" not in f.name:
                h.update(f.read_bytes())
    manifest = core.PLUGIN_ROOT / ".claude-plugin" / "plugin.json"
    version = json.loads(manifest.read_text()).get("version", "0") if manifest.exists() else "0"
    return f"{version}+{h.hexdigest()[:10]}"


def count_problems(r: core.Run, n: int) -> list[str]:
    problems = []
    if not 2 <= n <= 6:
        problems.append(core.count_problem("intent.md", n))
    c = r.contract()
    if c is not None:
        cn = len(c["acceptance"])
        if not 2 <= cn <= 6:
            problems.append(core.count_problem("contract", cn))
    return problems


def intent_problems(r: core.Run) -> list[str]:
    path = r.dir / "intent.md"
    if not path.exists():
        return [f"missing {path}: write the acceptance items there first (see references/run-files.md)"]
    text = path.read_text()
    areas, problems = core.listed_areas(text)
    try:
        items = core.parse_intent_items(text)
    except (core.Fail, core.Usage) as e:
        return problems + [str(e)]
    problems += count_problems(r, len(items))
    if verify_index.areas_usable(areas, problems):
        problems += verify_index.tag_alignment_problems(areas, items)
    return problems


def cmd_intent(a) -> int:
    r = core.Run(a.key).require()
    problems = diagnosis.build_problems(r) + intent_problems(r)
    if problems:
        print("INTENT INVALID:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    if f"** {token_use.INTENT}" not in (r.dir / "journal.md").read_text():
        r.journal("decided", token_use.INTENT)  # the first time: the Scorecard reads where the planning ended
    print("INTENT OK")
    return 0


def find_contract(r: core.Run, ticket: str, hub_slug: str, explicit: str) -> str:
    if explicit:
        p = Path(explicit).expanduser().resolve()
        if not p.exists():
            raise core.Usage(f"--contract {p} does not exist")
        return str(p)
    tasks = r.config["hub"].get("tasks_dir", "")
    candidates = []
    if hub_slug and tasks:
        candidates.append(Path(tasks).expanduser() / hub_slug / "tickets" / f"{ticket}.md")
    candidates.append(r.main / "tickets" / f"{ticket}.md")
    return next((str(c) for c in candidates if c.exists()), "")


# ---------------------------------------------------------------- commands: run lifecycle

HOLDER_STALE = dt.timedelta(minutes=30)
def holder_name(record: dict) -> str:
    pid = record.get("session_pid") or record.get("pid", "?")
    shell = record.get("pid", "")
    bits = [f"pid {pid}"]
    if shell and shell != str(pid):
        bits.append(f"shell {shell}")
    if record.get("session"):
        bits.append(f"session {record['session']}")
    return " ".join(bits)


def same_holder(record: dict, holder: dict) -> bool:
    """The same shell, or the same session after that one-shot shell has exited."""
    if session.same_process(record.get("pid", ""), record.get("started", ""), holder["pid"], holder["started"]):
        return True
    return session.same_process(record.get("session_pid", ""), record.get("session_started", ""),
                        holder["session_pid"], holder["session_started"])


def recorded_process_reason(pid_s: str, started: str) -> str:
    if not pid_s:
        return "holder pid is gone"
    try:
        pid = int(pid_s)
    except ValueError:
        return "holder pid is not a number"
    current = session.process_started(pid)
    if not current:
        return "holder pid is gone"
    if current != started:
        return "holder start time does not match"
    return ""


def holder_stale_reason(record: dict) -> str:
    """Empty when a recorded process is still that process and the heartbeat is under 30 minutes old."""
    shell_reason = recorded_process_reason(record.get("pid", ""), record.get("started", ""))
    session_pid = record.get("session_pid", "")
    if session_pid:
        session_reason = recorded_process_reason(session_pid, record.get("session_started", ""))
        if shell_reason and session_reason:
            return session_reason
    elif shell_reason:
        return shell_reason
    try:
        when = dt.datetime.fromisoformat(record.get("heartbeat", ""))
    except ValueError:
        return "holder heartbeat is unreadable"
    current = dt.datetime.now().astimezone()
    if when.tzinfo is None:
        when = when.replace(tzinfo=current.tzinfo)
    if current - when > HOLDER_STALE:
        return "heartbeat older than 30 minutes"
    return ""


def holder_text(holder: dict) -> str:
    lines = [
        f"pid: {holder['pid']}", f"started: {holder['started']}",
        f"session_pid: {holder['session_pid']}", f"session_started: {holder['session_started']}",
        f"heartbeat: {core.now()}",
    ]
    if holder.get("session"):
        lines.append(f"session: {holder['session']}")
    return "".join(f"{line}\n" for line in lines)


def write_holder_fd(lock, holder: dict) -> None:
    lock.seek(0)
    lock.write(holder_text(holder))
    lock.truncate()
    lock.flush()


def acquire_run_lock(r: core.Run):
    """Exclusive flock for this init only. The file's contents are the holder, and they outlive the flock."""
    path = r.dir / ".lock"
    path.touch(exist_ok=True)
    lock = path.open("r+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise core.Fail(f"another `init {r.key}` is running right now: one live run per ticket")
    return lock


def settle_holder(r: core.Run, lock, take_over: bool) -> None:
    """On resume: refuse a live holder, journal a handover or a stale replacement, then record us."""
    lock.seek(0)
    record = core.parse_flat(lock.read())
    holder = session.holder_identity()
    if not record.get("pid"):
        write_holder_fd(lock, holder)
        return
    reason = holder_stale_reason(record)
    ours = same_holder(record, holder)
    if not reason and not ours and not take_over:
        raise core.Fail(
            f"{r.key} is held by {holder_name(record)}; heartbeat {record.get('heartbeat', '')}. "
            f"Take over with `harness init {r.key} --take-over`"
        )
    if not ours or reason:
        if not reason:
            r.journal("decided", f"holder {holder_name(record)} handed to {holder_name(holder)} (--take-over)")
        else:
            r.journal("decided",
                      f"stale holder {holder_name(record)} replaced by {holder_name(holder)} ({reason})")
    write_holder_fd(lock, holder)


def touch_holder(key: str) -> bool:
    """Refresh the heartbeat when this command's shell or session is the recorded holder."""
    try:
        r = core.Run(key)
    except core.Usage:
        return False
    path = r.dir / ".lock"
    if not r.exists() or not path.exists():
        return False
    holder = session.holder_identity()
    try:
        lock = path.open("r+")
    except OSError:
        return False
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        lock.seek(0)
        record = core.parse_flat(lock.read())
        if not same_holder(record, holder):
            return False
        write_holder_fd(lock, holder)
        return True
    finally:
        lock.close()


def heartbeat_interval() -> float:
    raw = os.environ.get("HARNESS_HEARTBEAT_SECONDS", "").strip()
    if not raw:
        return 60.0
    try:
        return max(0.0, float(raw))
    except ValueError:
        return 60.0


def start_heartbeat(key: str) -> None:
    """Keep the stamp fresh for the life of this process. A long check must not look abandoned."""
    interval = heartbeat_interval()
    if interval <= 0:
        return

    def beat() -> None:
        while True:
            time.sleep(interval)
            try:
                touch_holder(key)
            except Exception:
                return

    threading.Thread(target=beat, name="harness-heartbeat", daemon=True).start()


def cmd_init(a) -> int:
    if a.adhoc:
        if not SLUG_RE.match(a.adhoc):
            raise core.Usage("--adhoc needs a kebab-case slug of at most 4 words")
        key = f"adhoc-{a.adhoc}"
    elif a.ticket and TICKET_RE.match(a.ticket):
        key = a.ticket.upper()
    else:
        raise core.Usage("give a ticket id like ABC-123, or --adhoc <slug>. Never invent a ticket id.")
    if a.no_reality_check and a.unattended:
        raise core.Usage("--no-reality-check is the owner's override; an unattended run cannot skip the repo reality check")
    if a.take_over and a.unattended:
        raise core.Usage("--take-over needs the owner; an unattended run cannot take a live holder")
    if a.investigate and a.unattended:
        raise core.Usage("--investigate waits on the owner at the diagnosis gate; it cannot run --unattended")
    if a.investigate and a.contract:
        raise core.Usage("--investigate takes no --contract: the Diagnosis writes the run's contract")
    if a.evidence and not a.investigate:
        raise core.Usage("--evidence is what an Incident starts from: it goes with --investigate")
    r = core.Run(key)
    if a.release_branch is not None:
        if not a.investigate and not diagnosis.investigates(r.state()):
            raise core.Usage("--release-branch names where a Hotfix lands: it belongs to an --investigate run")
        hotfix.check_name(r, a.release_branch)
    if a.deployed and not a.investigate and not diagnosis.investigates(r.state()):
        raise core.Usage("--deployed names the broken release: it belongs to an --investigate run")
    if not r.exists() and (refusal := approval.refusal(r.main, r.config)):
        raise core.Fail(f"no run starts here: {refusal}")
    given = Path(a.evidence or "").expanduser()
    # A run that goes on has its evidence already.
    handed = diagnosis.evidence_files(given, r.config["secrets"]["patterns"]) if a.evidence and not r.exists() else []
    core.ensure_excludes(r.main)
    cfg = r.config["repo"]

    r.dir.mkdir(parents=True, exist_ok=True)
    lock = acquire_run_lock(r)  # held until this process exits; the file keeps the holder after that

    if r.exists():
        s = r.state()
        if a.investigate and not diagnosis.investigates(s):
            raise core.Usage(f"{key} is already an ordinary build run; --investigate only starts a new run")
        if a.unattended and diagnosis.investigates(s):
            raise core.Usage(f"{key} is an investigate run; it cannot run --unattended")
        settle_holder(r, lock, bool(a.take_over))
        if a.deployed:
            diagnosis.set_deployed(r, a.deployed)
        blocked = ""
        if a.release_branch:
            blocked = hotfix.set_release_branch(r, a.release_branch)
        s = r.state()
        print(f"RESUME {key} status={s.status} lane={s.lane or '-'}")
        if diagnosis.investigates(s):
            print(f"KIND=investigate gate={s.gate or 'open'}")
        print(f"ROOT={s.worktree}\nRUN={r.dir}")
        for line in app_notes.init_lines(r.main):
            print(line)
        if blocked:
            print(f"BLOCKED by {blocked}")
        return 0

    hub_slug = a.hub or ""
    if hub_slug and not r.config["hub"].get("tasks_dir"):
        raise core.Usage("--hub given but [hub] tasks_dir is empty in .harness/config.toml")
    contract = "" if a.investigate else find_contract(r, key, hub_slug, a.contract or "")
    if not contract and not a.adhoc and not a.investigate:
        raise core.Usage(f"no contract for {key}: pass --contract <file>, put it at tickets/{key}.md, "
                    f"or write one with `autopilot ticket {key} --contract <file>`")

    base, remote = cfg["base"], cfg["remote"]
    branch = cfg["branch_prefix"] + key.lower()
    root = r.main / ".worktrees" / key
    contract_text = Path(contract).read_text() if contract else ""
    if contract and not a.no_reality_check:
        early = reality.reality_problems(contract_text, files=False)
        if early:
            raise core.Fail("; ".join(early))
    has_remote = core.git_run(r.main, "remote", "get-url", remote).returncode == 0
    if has_remote:
        core.git(r.main, "fetch", "--quiet", remote, base)
        start = f"{remote}/{base}"
    else:
        start = base
    if contract and not a.no_reality_check:
        problems = reality.reality_problems(contract_text, r.main, ref=start)
        if problems:
            raise core.Fail("; ".join(problems))
    base_sha = core.git(r.main, "rev-parse", start)
    deployed_sha, no_deployed, deployed_name = (
        diagnosis.deployed_ref(r, a.deployed or "") if a.investigate else ("", "", ""))
    r.dir.mkdir(parents=True, exist_ok=True)
    for sub in ("verify", "reports", "logs", *(["evidence"] if a.investigate else [])):
        (r.dir / sub).mkdir(exist_ok=True)
    if not root.exists():
        core.git(r.main, "worktree", "add", "--quiet", "-b", branch, str(root), start)
        for line in core.prepare_worktree(r.main, r.config, root, r.dir / "logs" / "setup.log"):
            print(line)
    inputs = r.dir / "inputs.md"
    if not inputs.exists():
        head = f"# {key} inputs (verbatim, append-only)\n\n".encode()
        inputs.write_bytes(head + (diagnosis.take_evidence(r, given, handed) if handed else b""))
    if contract and a.contract:
        # The source is often a scratch path. The run keeps its own copy, and state names that copy.
        dest = (r.dir / "contract.md").resolve()
        src = Path(contract).resolve()
        if src != dest:
            shutil.copyfile(src, dest)
        contract = str(dest)
    investigation = {}
    if a.investigate:
        investigation = {"kind": diagnosis.KIND, "lane": "full", "lane_reason": "investigate run",
                         "deployed_sha": deployed_sha, "deployed_ref": deployed_name,
                         "release_branch": a.release_branch or "",
                         "no_reality_check": bool(a.no_reality_check)}
    core.write_state(r.state_path, core.State.of(**{
        "ticket": key, "status": "intake", "lane": "", "lane_reason": "",
        "contract": contract, "hub_slug": hub_slug, "unattended": bool(a.unattended),
        "branch": branch, "worktree": str(root), "base": base, "base_sha": base_sha,
        "waiting": "", "waiting_reason": "", "waiting_since": "", "pr": "",
        "harness_version": harness_version(), "started": core.now(), "claimed": "", "delivered": "",
        **investigation,
    }))
    snapshot_main(r)
    r.journal("started", f"worktree {root} on {branch} from {start}@{base_sha[:10]}")
    if a.no_reality_check:
        r.journal("decided", "repo reality check skipped (--no-reality-check)")
    write_holder_fd(lock, session.holder_identity())
    todo = ("(investigate: write diagnosis.md and contract.md in RUN)" if a.investigate
            else "(adhoc: write intent.md from inputs.md)")
    print(f"NEW {key}\nROOT={root}\nRUN={r.dir}\nCONTRACT={contract or todo}")
    if a.investigate:
        print(f"DEPLOYED={deployed_sha or f'unknown ({no_deployed})'}")
    for line in (*app_notes.init_lines(r.main), *core.adapter(r).init_notes(r)):
        print(line)
    return 0


def watcher_state(s: core.State) -> dict:
    """The stable shape watchers (Autopilot, Tower) read. They never parse state.yaml themselves.

    `done` says the run is over, not that it is delivered: only a passing Verification says that.
    """
    # An owner fix reopens a closed run: its Verdict is not shown again until `done` closes it.
    closed = s.closed_verdict and s.status in ("delivered", "cleaned")
    ended = {"verdict": s.closed_verdict} if closed else {}
    # The Verifier sent this claim back. The time tells one return from the next.
    back = {"returned": s.review_returned_at} if s.review_returned_at and s.status == "work" else {}
    # The owner's stop at the Diagnosis gate: the Verdict they saw. What Autopilot started ends delivered with it.
    stopped = {"stopped": s.verdict} if s.status == "stopped" and s.gate == "stop" and s.verdict else {}
    # Before 0.7.105 a pass left the wait it answered in the file. It asks nothing, and would hide the delivery.
    moot = s.status == "delivered" and verifier.asks_about_it(s) and not s.waiting_cap
    # Autopilot's Run cap goes by the kind of run. No gate here reads a cap.
    kind = token_use.kind_of(s)
    return {
        **({"kind": kind} if kind != token_use.UNKNOWN else {}),
        **ended,
        **back,
        **stopped,
        "status": s.status,
        "waiting": "" if moot else s.waiting,
        "waiting_reason": "" if moot else s.waiting_reason,
        "pr": s.pr,
        "done": s.status in {*core.FINISHED_STATUSES, "cleaned", "stopped"},
    }


def cmd_state(a) -> int:
    r = core.Run(a.key).require()
    if a.set:
        pairs = {}
        for kv in a.set:
            if "=" not in kv:
                raise core.Usage(f"expected KEY=VALUE, got {kv}")
            k, v = kv.split("=", 1)
            # As the file reads it back: a line break would smuggle in a second key.
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", k) or len((v + ".").splitlines()) > 1:
                raise core.Usage(f"expected KEY=VALUE on one line, got {kv!r}")
            pairs[k] = v
        owned = [f"{k} is script-owned: `{core.owning_command(k).replace('<T>', r.key)}` sets it"
                 for k in pairs if core.owning_command(k)]
        if owned:
            raise core.Fail("; ".join(owned))
        with r.hold():
            core.write_state(r.state_path, r.state().put(pairs))
    s = r.state()
    if a.json:
        raised = verification.raised_cap(r.main, r.key, s.started)  # the owner's, so it is not in the run's own state
        print(json.dumps({**watcher_state(s), **({"raised": raised} if raised else {})}, sort_keys=True))
    elif a.get:
        print(s.saved(a.get))
    elif not a.set:
        print("".join(f"{k}: {v}\n" for k, v in s.text.items()), end="")
    return 0


def cmd_note(a) -> int:
    r = core.Run(a.key).require()
    r.journal(a.kind, " ".join(a.text))
    print(f"NOTED {a.kind}")
    return 0


def cmd_wait(a) -> int:
    r = core.Run(a.key).require()
    at_once = a.question is not None
    if at_once and a.who != "clear":
        raise core.Usage("--question goes with `clear`")
    if a.who == "clear":  # the owner's answer to a Retry cap too: its class may run again
        asked = a.question if at_once else owner_token.question(r.state(), owner_token.CLEAR)
        given = (owner_token.use(r, owner_token.CLEAR, {"words": a.reason}, {"question": asked}, at_once)
                 if asked or at_once else contextlib.nullcontext({}))
        with given as said, owner_token.still_asked(r, owner_token.CLEAR, asked, at_once):
            was = r.state()
            words, caps = said.get("words", ""), was.waiting_cap
            r.set(waiting="", waiting_reason="", waiting_since="", waiting_cap=[])
            ladder.allow(r, was, words)  # a costly step the owner was asked for is allowed once
            r.journal("resumed", "waiting cleared" + (f"; {', '.join(caps)} may run again" if caps else "")
                      + (f". Owner: {words}" if words else ""))
            _drop_cap_needs(r, caps)  # here, so that it never drops the line of a cap that opens next
        core.ask_next(r)
        print(f"RESUMED {a.key}")
        return 0
    if not a.reason:
        raise core.Usage("a waiting state needs a reason")
    if a.who == "owner" and a.reason == diagnosis.GATE_WAIT and diagnosis.investigates(r.state()):
        diagnosis.write_result(r)  # before the wait, so whoever sees the gate finds it
    with r.hold():
        s = r.state()
        if a.who != "owner" and s.waiting == "owner":
            raise core.Fail(f"already waiting on the owner: {s.waiting_reason}")
        r.set(waiting=a.who, waiting_reason=a.reason, waiting_since=core.now())  # an open Retry cap stays recorded
    r.journal("blocked", f"waiting on {a.who}: {a.reason}")
    print(f"WAITING-{a.who.upper()} {a.key} {a.reason}")
    return 3


def lane_rank(lane: str, reason: str) -> int:
    """How deep a decided Lane is: undecided, quick, full, then full by escalation."""
    if lane != "full":
        return 1 if lane == "quick" else 0
    return 3 if reason.startswith("escalated") else 2


def settle_lane(r: core.Run, lane: str, reason: str, touched: dict) -> int:
    """Store a Lane decision. A run only raises its Lane: a call that would lower it changes nothing."""
    state = r.state()
    had, why = state.lane, state.lane_reason
    if had == "full" and lane == "quick":
        try:
            with owner_token.use(r, owner_token.LANE, {"lane": lane}) as said:
                reason, why, had = f"lowered by the owner: {said['words']}", "", ""
        except core.Fail as e:
            raise core.Fail(f"the Lane is full ({why}) and only rises within a run: it stays full. {e}")
    if lane_rank(lane, reason) < lane_rank(had, why):
        reason = why  # still full: the escalation stays on record
    raised = f", raised from {had}" if had and had != lane else ""
    r.set(lane=lane, lane_reason=reason, **touched)
    r.journal("decided", f"lane {lane} ({reason}){raised}")
    print(f"LANE {lane} · {reason}{raised}")
    return 0


def cmd_lane(a) -> int:
    r = core.Run(a.key).require()
    touches = a.touches if isinstance(a.touches, list) else [a.touches] if a.touches else []
    categories = [part.strip() for item in touches for part in item.split(",") if part.strip()]
    touched = {}
    if categories or not a.escalate:  # an escalation that names nothing keeps the earlier declaration
        touched = {"lane_touches": categories}
    if a.escalate:
        return settle_lane(r, "full", f"escalated: {a.escalate}", touched)
    if diagnosis.investigates(r.state()):
        return settle_lane(r, "full", "investigate run", touched)
    full_if = set(r.config["lane"]["full_if"])
    reasons = [f"touches {t}" for t in categories if t in full_if]
    c = r.contract()
    text = (c["goal"] + "\n" + "\n".join(c["acceptance"])).lower() if c else ""
    if not c:
        intent = r.dir / "intent.md"
        text = intent.read_text().lower() if intent.exists() else ""
    for word, cat in CONSEQUENCE_WORDS.items():
        if cat in full_if and re.search(rf"\b{re.escape(word)}", text):
            reasons.append(f"mentions '{word}' ({cat})")
    if a.modules > 1:
        reasons.append(f"{a.modules} modules")
    if a.open_questions > 0:
        reasons.append(f"{a.open_questions} open question(s)")
    if c:
        if c["open"].strip().lower().rstrip(".") not in ("", "none"):
            reasons.append("contract ## Open is not 'none'")
        sentences = len([s for s in re.split(r"(?<=[.!?])\s+", c["goal"].strip()) if s])
        if sentences > 3:
            reasons.append(f"goal is {sentences} sentences")
    lane = "full" if reasons else "quick"
    reason = "; ".join(dict.fromkeys(reasons)) or "one module, short goal, no consequence category"
    return settle_lane(r, lane, reason, touched)


# ---------------------------------------------------------------- clarify

def set_clarify_block(path: Path, qid: str, fields: dict) -> None:
    """Replace named fields inside one `## Qn` block. A missing field is appended."""
    text = path.read_text()
    m = re.search(rf"(?ms)^## {re.escape(qid)}\s*$(.*?)(?=^## Q\d+\s*$|\Z)", text)
    if not m:
        raise core.Fail(f"no {qid} in {path}")
    block = m.group(1)
    for key, value in fields.items():
        line = f"{key}: {value}"
        if re.search(rf"(?m)^{key}:", block):
            block = re.sub(rf"(?m)^{key}:.*$", lambda _, line=line: line, block, count=1)
        else:
            block = block.rstrip("\n") + f"\n{line}\n"
    path.write_text(text[:m.start(1)] + block + text[m.end(1):])


def answer_clarify(r: core.Run, path: Path, qs: list[dict], a) -> int:
    """Record one answer. A second answer needs --replace, and the journal keeps the old text.

    In a run Autopilot started, a blocking question takes an Owner token, and so does any other answer in the owner's
    name: the words are then the token's (ADR 0007).
    """
    qid = (a.qid or "").strip()
    if re.fullmatch(r"(?i)q\d+", qid):
        qid = qid.upper()
    text = (a.text or "").strip()
    who = (a.by or "").strip()
    found = next((q for q in qs if q["id"] == qid), {})
    at_once = a.question is not None
    if at_once or found and (found.get("blocking") == "true" or who.lower() == "owner") and core.by_autopilot(r):
        if not found:
            raise core.Fail(f"no {qid} in {path}")
        if at_once and questions.mark(found) != a.question:
            raise owner_token.Closed(f"too late, so nothing was changed: {owner_token.CLOSED}")
        if found.get("status") == "ANSWERED" and not a.replace:
            raise core.Fail(f"{qid} already has an answer; pass --replace to change it")
        now = {"asked": questions.mark(found)}
        with owner_token.use(r, owner_token.ANSWER, {"item": qid, "words": text}, now, at_once) as said:
            return record_answer(r, path, qid, said["words"], "owner", said.get("via") or "owner-token", now["asked"])
    if not (qid and text and who and a.source):
        raise core.Usage('clarify answer needs <Qn> "<text>" --by <who> --source session|jira|telegram')
    if any(c in text + who for c in "\n\r"):
        raise core.Usage("the answer and --by are one line; join line breaks with spaces")
    if not found:
        raise core.Fail(f"no {qid} in {path}")
    if found.get("status") == "ANSWERED" and not a.replace:
        raise core.Fail(f"{qid} already has an answer; pass --replace to change it")
    return record_answer(r, path, qid, text, who, a.source)


def record_answer(r: core.Run, path: Path, qid: str, text: str, who: str, source: str, mark: str = "") -> int:
    """Write the answer, and end the wait for it. With `mark`, only while the question is still the one with that mark."""
    with r.hold():
        found = questions.find(r, qid)
        if mark and questions.mark(found) != mark:
            raise owner_token.Closed(f"too late, so nothing was changed: {owner_token.CLOSED}")
        set_clarify_block(path, qid, {
            "status": "ANSWERED",
            "answer": text,
            "source": source,
            "answered": core.now(),
            "answered_by": who,
        })
        if found.get("status") == "ANSWERED":
            r.journal("decided", f"{qid} replaced by {who} ({source}): {text} (was: {found.get('answer') or ''})")
        else:
            r.journal("decided", f"{qid} answered by {who} ({source}): {text}")
        still_blocking = core.open_questions(r)
        state = r.state()
        if (state.waiting, state.waiting_reason) == ("owner", core.question_wait(found)):
            r.set(**core.wait_ended(state))
            core.ask_next(r)
        if state.waiting == "clarify":
            if not still_blocking:
                r.set(waiting="", waiting_reason="", waiting_since="")
            elif state.waiting_reason.split(" ", 1)[0] not in {q["id"] for q in still_blocking}:
                r.set(waiting_reason=f"{still_blocking[0]['id']} {path}")
    print(f"ANSWERED {qid}")
    return 0


def cmd_clarify(a) -> int:
    r = core.Run(a.key).require()
    path = core.clarify_path(r)
    qs = core.parse_clarify(path)
    if a.action == "answer":
        return answer_clarify(r, path, qs, a)
    if a.action == "ask":
        if not (a.context and a.options):
            raise core.Usage("clarify ask needs --context and --options")
        if not a.blocking and not a.assumed:
            raise core.Usage("a non-blocking question needs --assumed (what the run does meanwhile)")
        if bool(a.earlier) != bool(a.said):
            raise core.Usage("--earlier is what the owner said before, and --said is where: they go together")
        earlier = questions.cite(r, a.earlier, a.said) if a.earlier else ("", "")
        qid = core.add_question(r, a.context, a.options, a.blocking, a.assumed or "", a.stage, earlier)
        if a.blocking and core.by_autopilot(r):
            print(f"WAITING-OWNER {r.key} {core.question_wait(questions.find(r, qid))}\n"
                  "End the turn. The owner answers through the program that carries their answers, or with "
                  f"`{owner_token.question_command(r.key, qid)}` from their own terminal and then `harness clarify {r.key} "
                  f"answer {qid}`. Once they have, `harness clarify {r.key} status` has their answer.")
            return 3
        if a.blocking and r.state().unattended:
            with r.hold():
                if r.state().waiting != "owner":  # answering the question must not end an owner wait
                    r.set(waiting="clarify", waiting_reason=f"{qid} {path}", waiting_since=core.now())
            print(f"WAITING-HUB {r.key} {qid} {path}")
            return 3
        print(f"ASKED {qid} {path}")
        return 0
    # status
    open_blocking = core.open_questions(r)
    for q in qs:
        print(f"{q['id']} {q.get('status', '?')} blocking={q.get('blocking')} answer={q.get('answer') or '-'}")
    if open_blocking:
        print(f"BLOCKED by {', '.join(q['id'] for q in open_blocking)} ({path})")
        return 3
    print(f"CLEAR {len(qs)} question(s)")
    return 0


# ---------------------------------------------------------------- tripwire

def main_dirt(r: core.Run) -> list[str]:
    return sorted(l for l in core.git(r.main, "status", "--porcelain").splitlines() if l.strip())


def snapshot_main(r: core.Run) -> None:
    (r.dir / "tripwire.txt").write_text("\n".join(main_dirt(r)) + "\n")


def tripwire_new(r: core.Run) -> list[str]:
    snap = r.dir / "tripwire.txt"
    before = set(snap.read_text().splitlines()) if snap.exists() else set()
    return [l for l in main_dirt(r) if l not in before]


def cmd_tripwire(a) -> int:
    r = core.Run(a.key).require()
    if a.action == "snapshot":
        snapshot_main(r)
        print("SNAPSHOT main tree")
        return 0
    new = tripwire_new(r)
    if new:
        print("TRIPPED: new changes in the MAIN checkout (an edit missed the worktree):")
        print("\n".join(f"  {l}" for l in new))
        return 1
    print("CLEAN main tree")
    return 0


# ---------------------------------------------------------------- checks (adapter commands)

def scrub_result_cmd(res: dict, scrub) -> dict:
    """Copy of a run_command result with cmd scrubbed for verify JSON (not for re-exec)."""
    if not scrub:
        return res
    return {**res, "cmd": scrub(res["cmd"])}
RETRY_CAP = {"BUILD_FAIL": 2, "TEST_FAIL": 2, "RUNTIME_BROKEN": 2, "ENV_FLAKY": 2}
CHECKS_TEST = "checks test"  # where the flaky record says a `checks` test run failed
CHECK_STEP = {"typecheck": "build", "lint": "lint", "test": "test"}


def failure_evidence(output: str, why: str = "") -> str:
    """Last evidence line of a failed command, skipping a `failure-class:` directive."""
    lines = []
    for raw in (output or "").splitlines():
        line = re.sub(r"\s+", " ", raw.strip())
        if not line or line.lower().startswith("failure-class:"):
            continue
        lines.append(line)
    if not lines:
        return (why or "no output")[:240]
    return lines[-1][:240]


def not_run(r: core.Run, what: str, res: dict) -> str:
    """Journal a check that did not run, and say so. It is no failure: no class, no count (glossary: Did not run)."""
    said = f"the command did not run, tried twice: {res['did_not_run']}"
    r.journal("found", f"{what}: {said}")
    return said


def apply_failure(r: core.Run, klass: str, step: str, evidence: str, blocked_name: str = "") -> tuple[int, str]:
    """Record one failure. Returns `(count, kind)` with kind free, blocked, unverifiable, capped, or record.

    ENV_FLAKY: the first failure and its one retry leave the count unchanged. Later failures
    count, and the third counted one stops. The free retry is per step. A pass resets the
    count and that step's free retry.
    """
    state = r.state()
    key, current = core.State.fail(klass).name, state.fail(klass)
    updates: dict = {core.State.fail_step(step).name: klass}
    if klass == "ENV_BLOCKED":
        updates[key] = current + 1
        if blocked_name:
            updates[core.State.blocked(blocked_name).name] = evidence
        r.set(**updates)
        r.journal("blocked", f"ENV_BLOCKED {blocked_name or step}: {evidence}")
        return current + 1, "blocked"
    if klass == "UNVERIFIABLE":
        updates[key] = current + 1
        r.set(**updates)
        r.journal("failed", f"UNVERIFIABLE {step}: {evidence}")
        return current + 1, "unverifiable"
    phase = state.fail_free(step)
    if klass == "ENV_FLAKY" and phase != "used":
        updates[key] = current
        updates[core.State.fail_free(step).name] = "used" if phase == "pending" else "pending"
        r.set(**updates)
        r.journal("failed", f"ENV_FLAKY {step}: {evidence} (does not count)")
        return current, "free"
    count = current + 1
    updates[key] = count
    r.set(**updates)
    r.journal("failed", f"{klass} {step}: {evidence}")
    cap = RETRY_CAP.get(klass)
    if cap is not None and count > cap:
        return count, "capped"
    return count, "record"


def reset_failure(r: core.Run, step: str) -> None:
    """A pass resets the count of the step's class and of the class it last failed as."""
    state = r.state()
    klasses = []
    for klass in (core.STEP_CLASS[step], state.fail_step(step)):
        if klass and klass not in klasses and state.saved(core.State.fail(klass)).isdigit():
            klasses.append(klass)
    if not klasses:
        return
    updates: dict = {core.State.fail(klass).name: 0 for klass in klasses}
    if "ENV_FLAKY" in klasses:
        updates[core.State.fail_free(step).name] = ""
    r.set(**updates)


def retry_cap_refusal(r: core.Run, steps: list[str]) -> str:
    """Why these steps may not run, or ''. A step is capped with its own class, or the one it last failed as."""
    state = r.state()
    caps = state.waiting_cap
    hit = sorted({k for step in steps for k in (core.STEP_CLASS[step], state.fail_step(step)) if k in caps})
    if not hit:
        return ""
    return (f"WAITING-OWNER {r.key} Retry cap for {', '.join(hit)}: nothing ran. "
            f"The owner answers with `{owner_token.command(r.key, owner_token.CLEAR)}`; then run `harness wait {r.key} clear`")


def _drop_cap_needs(r: core.Run, klasses: list[str]) -> None:
    """Remove the cap's Needs-you lines. An empty section becomes the nothing-needs-you line."""
    path = r.dir / "handoff.md"
    if not path.exists():
        return
    text = path.read_text()
    for klass in klasses:
        text = _remove_cap_line(text, klass)
    path.write_text(text)


def _remove_cap_line(text: str, klass: str) -> str:
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if re.match(r"^##\s+Needs you\s*$", line, re.I)), None)
    if start is None:
        return text
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    kept = []
    for line in lines[start + 1:end]:
        stripped = line.strip()
        if stripped.startswith("- [risk]") and f"{klass} " in stripped and "in a row" in stripped:
            continue
        if stripped:
            kept.append(line)
    body = kept if any(line.strip().startswith("-") for line in kept) else [core.NOTHING_LINE]
    merged = lines[:start + 1] + body + ([""] if end < len(lines) else []) + lines[end:]
    return "\n".join(merged).rstrip() + "\n"


def write_needs_you(r: core.Run, klass: str, count: int, evidence: str) -> None:
    """At a retry cap: waiting on the owner, and one Needs-you entry quoting the last evidence line."""
    entry = (f"- [risk] {klass} {count} in a row. Last evidence: {evidence}. "
             f"The run is waiting on you.")
    reason = f"{klass} {count} in a row. Last evidence: {evidence}"
    with r.hold():
        caps = r.state().waiting_cap
        if klass not in caps:
            caps.append(klass)
        r.set(waiting="owner", waiting_reason=reason, waiting_since=core.now(), waiting_cap=caps)
    r.journal("blocked", f"waiting on owner: {reason}")
    path = r.dir / "handoff.md"
    if path.exists():
        path.write_text(core.insert_needs(path.read_text(), entry, klass))
    else:
        path.write_text(
            f"# {r.key} handoff\n\n## Needs you\n{entry}\n\n"
            "## Decided for you\n"
            f"- Stopped at the {klass} retry cap.\n")
    print(f"NEEDS-YOU {entry[2:]}")
    print(f"WAITING-OWNER {r.key} {reason}")


def failure_history_problems(r: core.Run, text: str) -> list[str]:
    """Each recorded class must appear with its current count, including 0 after a pass."""
    missing = []
    state = r.state()
    for klass in core.FAILURE_CLASSES:
        if not state.saved(core.State.fail(klass)).isdigit():
            continue
        count = state.fail(klass)
        if re.search(rf"(?<![A-Za-z_]){klass} {count}(?!\d)", text) is None:
            missing.append(f"{klass} {count}")
    if not missing:
        return []
    return ["handoff must list failure history: " + ", ".join(missing)]


def observe_flaky(r: core.Run, ad, where: str, cmd: str, res: dict, built: core.Run, covers=None) -> None:
    """Feed one test run to the flaky record. `built` holds the build and tree the command ran on."""
    if res.get("did_not_run"):  # no test result
        return
    output, passed = Path(res["log"]).read_text(), res["exit"] == 0
    env = not passed and core.classify_failure(ad, "test", output, r) in ("ENV_FLAKY", "ENV_BLOCKED", "UNVERIFIABLE")
    flaky.observe(r, where, cmd, passed, output, built.build_fingerprint(), built.tree_id(), core.now(),
                  known_red.test_namer(ad), covers, env)


def forget_blocked(r: core.Run, keys: list[str]) -> None:
    """`--retry-blocked`: run an ENV_BLOCKED step again. It can only end in a real result."""
    state = r.state()
    keys = [key for key in keys if state.saved(key)]
    if keys:
        r.set(**{key: "" for key in keys})
        r.journal("resumed", f"retrying after ENV_BLOCKED: {', '.join(k.removeprefix('blocked_') for k in keys)}")


def cmd_checks(a) -> int:
    r = core.Run(a.key).require()
    stale_base.settle(r)
    problem = core.adapter(r).claimed_sim_problem(r)
    if problem:
        raise core.Fail(problem)
    cmds, root, ad = r.config["commands"], r.root, core.adapter(r)
    refused = retry_cap_refusal(r, [step for name, step in CHECK_STEP.items() if (cmds.get(name) or "").strip()])
    if refused:
        print(refused)
        return 3
    scrub = core.adapter_redact(ad, r)
    results = []
    if a.retry_blocked:
        forget_blocked(r, [k for k in r.state().text if k.startswith("blocked_") and not k.startswith("blocked_item_")])
    state = r.state()
    for name in ("typecheck", "lint", "test"):
        cmd = (cmds.get(name) or "").strip()
        if not cmd:
            continue
        blocked = state.blocked(name)
        if blocked:
            results.append({
                "name": name, "cmd": cmd, "exit": 1, "log": "",
                "class": "ENV_BLOCKED", "kind": "blocked", "why": blocked, "skipped": True,
            })
            continue
        files = " ".join(shlex.quote(f) for f in a.files) if a.files else ""
        cmd = cmd.replace("{files}", files)
        # A fresh Run: lint or typecheck may have rewritten files, and the Build fingerprint is cached.
        built = core.Run(r.key)
        if name == "test":
            built.build_fingerprint()
        res = core.run_check(ad, CHECK_STEP[name], r, lambda: core.run_command(
            core.expand(cmd, r), root, r.dir / "logs" / f"check-{name}.log",
            cmds.get("tests_ran_regex", "") if name == "test" else "", ad.count_tests, redact=scrub))
        res = {"name": name, **res}
        if name == "test":
            # A run with no --files covers every earlier `checks` test run, focused ones included.
            observe_flaky(r, ad, CHECKS_TEST, scrub(cmd) if scrub else cmd, res, built,
                          None if a.files else lambda entry: entry["where"] == CHECKS_TEST)
        if res["exit"] == 0:
            reset_failure(r, CHECK_STEP[name])
        results.append(res)
    if not results:
        print("FAIL no check commands configured in .harness/config.toml [commands] (try `harness.py detect`)")
        return 1

    if a.baseline and not a.files:
        baseline_known_red(r, results)

    capped, unrun = [], {}
    for res in results:
        if res["exit"] == 0 or res.get("skipped"):
            continue
        step = CHECK_STEP[res["name"]]
        log = Path(res["log"]) if res.get("log") else None
        output = log.read_text() if log and log.is_file() else ""
        if res.get("known_red"):
            if output:
                r.set(**{core.State.known_red(res["name"]).name: known_red.failure_signature(output, r.root, known_red.test_namer(ad))})
            if res["name"] == "test":
                flaky.excuse(r, CHECKS_TEST)
            reset_failure(r, step)
            continue
        if output and r.state().known_red(res["name"]) == known_red.failure_signature(
                output, r.root, known_red.test_namer(ad)):
            continue
        if res.get("did_not_run"):
            unrun[res["name"]] = not_run(r, res["name"], res)
            continue
        evidence = failure_evidence(output, res.get("why", ""))
        klass = core.classify_failure(ad, step, output, r)
        count, kind = apply_failure(r, klass, step, evidence, res["name"])
        res["class"], res["count"], res["kind"] = klass, count, kind
        if kind == "blocked":
            res["why"] = evidence
        if kind == "capped":
            capped.append((klass, count, evidence))

    ok = all(res["exit"] == 0 or res.get("known_red") for res in results)
    for res in results:
        if res.get("kind") == "blocked" or res.get("skipped"):
            print(f"BLOCKED {res['name']}: {res.get('why', '')}")
            continue
        label = "PASS" if res["exit"] == 0 else "KNOWN-RED" if res.get("known_red") else "FAIL"
        why = f" ({res['why']})" if res.get("why") and label == "FAIL" else ""
        klass = ""
        if label == "FAIL" and res.get("class"):
            klass = f" {res['class']} {res['count']}"
            if res.get("kind") == "free":
                klass += " free"
        elif label == "FAIL" and res["name"] in unrun:
            klass = f": {unrun[res['name']]}"
        tail = f"  → tail -50 {res['log']}" if label == "FAIL" and res.get("log") else ""
        print(f"{label} {res['name']}{why}{klass}{tail}")
        if res["name"] == "test":
            for note in ad.test_notes(Path(res["log"]).read_text()):
                print(f"  {note}")
    if not ok and not a.baseline and any(
            res["exit"] and "why" not in res and "did_not_run" not in res
            and res.get("kind") not in ("blocked",) and not res.get("skipped")
            for res in results):
        print("If these failures also happen on base, re-run with --baseline to prove them known-red.")
    for klass, count, evidence in capped:
        write_needs_you(r, klass, count, evidence)
    if not a.files:
        persisted = [scrub_result_cmd(res, scrub) for res in results]
        (r.dir / "verify" / "checks.json").write_text(json.dumps(
            {"build": r.build_fingerprint(), "at": core.now(), "ok": ok, "results": persisted}, indent=2))
    if capped:
        return 3
    return 0 if ok else 1


def baseline_known_red(r: core.Run, results: list[dict]) -> None:
    """Re-run each failing command on base in a throwaway worktree. Same failure → known-red."""
    failing = [res for res in results if res["exit"] != 0 and "why" not in res]
    if not failing:
        return
    find = known_red.test_namer(core.adapter(r))
    with core.worktree_at(r, r.state().must(core.State.base_sha), "base") as base_root:
        for res in failing:
            log = Path(res["log"]).with_name(Path(res["log"]).stem + "-base.log")
            base = core.run_command(res["cmd"], base_root, log)
            mine = known_red.failure_signature(Path(res["log"]).read_text(), r.root, find)
            theirs = known_red.failure_signature(log.read_text(), base_root, find)
            res["baseline"] = {"exit": base["exit"], "log": str(log), "same_signature": mine == theirs}
            res["known_red"] = base["exit"] != 0 and mine == theirs


def cmd_detect(a) -> int:
    main = core.main_root()
    name = a.adapter or core.load_config(main)["adapter"].get("name", "generic")
    ad = core.load_adapter(name)
    found = ad.detect(main)
    print(f"# detected: stack={found.get('stack')} runner={found.get('runner') or '?'} (adapter {name})")
    print("[commands]")
    for k in ("typecheck", "lint", "test", "tests_ran_regex"):
        print(f"{k} = {json.dumps(found.get(k, ''))}")
    for probe, command in ad.probe_suggestion.items():
        # A comment: it is offered to the owner, and the script is theirs to write.
        print(f"# suggested probe: --set probes.{probe}={json.dumps(command)}")
    return 0


# ---------------------------------------------------------------- proof and verify index

def evidence_file(r: core.Run, given: str) -> str:
    """`--evidence` as a full path: a file under the run's verify folder, written on the current build."""
    path, folder = Path(given).resolve(), (r.dir / "verify").resolve()
    if not path.exists():
        raise core.Usage(f"evidence {given} does not exist")
    if not path.is_file() or not path.is_relative_to(folder):
        raise core.Fail(f"evidence {given} is not a file under {folder}: save what this run produced there")
    if path.parent == folder and path.name in HARNESS_RECORDS:
        raise core.Fail(f"evidence {given} is the harness's own record, not something the item showed")
    written = path.stat()
    if not written.st_size:
        raise core.Fail(f"evidence {given} is empty")
    changed_at, what = build_changed_at(r)
    if written.st_mtime_ns < changed_at:
        raise core.Fail(f"evidence {given} was written before {what}, so it does not show the current build: capture it again")
    return str(path)


def build_changed_at(r: core.Run) -> tuple[int, str]:
    """When the files last became the current build, in ns, and what says so.

    The newest file in the tree, or the folder of a file this run deleted. A row the run recorded on
    another build also dates it, which covers a build that differs by simulator or toolchain.
    """
    latest, what = 0, "this build"
    listed = core.git(r.root, "ls-files", "-co", "--exclude-standard", "-z").split("\0")
    gone = core.git(r.root, "diff", "--name-only", "--no-renames", "--diff-filter=D", "-z", r.state().must(core.State.base_sha)).split("\0")
    for rel in filter(None, listed):
        path = r.root / rel
        if path.is_symlink() or path.is_file():
            at = path.lstat().st_mtime_ns
            if at > latest:
                latest, what = at, f"{rel} last changed"
    for rel in filter(None, gone):
        folder = (r.root / rel).parent
        while not folder.exists():
            folder = folder.parent
        at = folder.stat().st_mtime_ns
        if not (r.root / rel).exists() and at > latest:
            latest, what = at, f"{rel} was deleted"
    build = r.build_fingerprint()
    for row in core.proofs(r):
        if row.get("build") != build and row.get("at"):
            at = int(dt.datetime.fromisoformat(row["at"]).timestamp()) * 10 ** 9
            if at > latest:
                latest, what = at, f"a proof on build {str(row.get('build'))[:12]}"
    return latest, what


def cited_lines(root: Path, note: str) -> list[dict]:
    """Every `path:line` in a static proof's note, with that line's text from the built tree."""
    cites, missing = core.find_citations(root, note)
    if missing:
        raise core.Fail(f"not in this build: {', '.join(missing)} (cite paths from the repo root)")
    if not cites:
        raise core.Fail("a [static] pass needs --note citing what you read as path:line")
    return cites


def cmd_prove(a) -> int:
    r = core.Run(a.key).require()
    stale_base.settle(r)
    problem = core.adapter(r).claimed_sim_problem(r)
    if problem:
        raise core.Fail(problem)
    refused = retry_cap_refusal(r, [core.METHOD_STEP.get(a.method.split(":")[0], "test")]) if a.cmd else ""
    if refused:
        print(refused)
        return 3
    if a.good is not None:
        return control_ref.prove(r, a)
    if a.forward_port:
        return forward_port.prove(a)
    items = {i["id"]: i for i in core.parse_intent(r.dir / "intent.md")}
    if a.item not in items:
        raise core.Usage(f"{a.item} is not an acceptance item in intent.md ({', '.join(items)})")
    if a.owner_fix is not None or (a.reproduction and not diagnosis.investigates(r.state())):
        return owner_fix.prove(r, a, observe_flaky)
    planned = items[a.item]["method"]
    companion = bool(getattr(a, "companion", False))
    base_planned = planned.split(":")[0]
    base_method = a.method.split(":")[0]
    if companion:
        if base_method != "e2e":
            raise core.Usage("--companion records an e2e proof; pass --method e2e")
        if not a.cmd:
            raise core.Usage("a companion is recorded by running it: use --cmd \"<the e2e test>\"")
        if base_planned != "device":
            raise core.Fail(f"{a.item} is planned as [{planned}]; --companion is only for a device item")
    elif a.method != planned and a.result != "not-verified":
        raise core.Fail(f"{a.item} is planned as [{planned}]; a [{a.method}] proof would relabel it. "
                   f"Prove it as {planned}, or record --result not-verified with the reason.")
    if a.result == "not-verified" and not a.note:
        raise core.Usage("not-verified needs --note with the reason")
    given = evidence_file(r, a.evidence) if a.evidence else ""
    if a.reproduction:
        diagnosis.check_reproduction_args(r, a, base_method)
    build = r.build_fingerprint()
    result, evidence = a.result, given
    ad = core.adapter(r)
    redact = core.adapter_redact(ad, r)
    scrub = redact or (lambda text: text)
    stored_cmd = a.cmd or ""
    class_note, capped, unrun = "", None, ""
    cites, calls = [], None
    deployed, unseen = None, ""
    if a.reproduction and diagnosis.by_recording(a, base_method):
        deployed = diagnosis.recorded_on_deployed(r)
    # With --cmd the run may turn into a pass, so its citations are checked before it starts.
    if base_method == "static" and (a.cmd or result == "pass"):
        cites = cited_lines(r.root, a.note or "")
    if a.cmd:
        if result == "not-verified":
            raise core.Usage("--cmd decides the result itself; drop --result not-verified")
        if a.retry_blocked:
            forget_blocked(r, [core.State.blocked_item(a.item).name])
        blocked = r.state().blocked_item(a.item)
        if blocked:
            print(f"BLOCKED {a.item}: {blocked}")
            return 1
        regex = r.config["commands"].get("tests_ran_regex", "") if base_method in ("unit", "e2e") else ""
        name = f"{a.item}-companion-{build[:12]}.log" if companion else f"{a.item}-{build[:12]}.log"
        log = r.dir / "verify" / name
        expanded = core.expand(a.cmd, r)
        twin = same_command.item_with_same_selection(r, a.item, scrub(expanded), verify_index.proofs_on_build(r), ad)
        if twin:
            raise core.Fail(f"{twin} is already proven by this command on build {build[:12]}; "
                       f"give {a.item} a command that selects its own test")
        if a.reproduction:  # deployed first, so a simulator is left holding this run's build
            before = r.dir / "verify" / f"{a.item}-deployed-on-{build[:12]}.log"
            deployed, unseen = diagnosis.run_on_deployed(
                r, a, before, regex, ad, core.METHOD_STEP[base_method], redact)
        step = core.METHOD_STEP.get(base_method, "test")
        if base_method == "api":
            def call() -> dict:
                nonlocal calls
                ran, calls = api_calls.run(r, a.cmd, r.root, log, ad, redact)
                return ran
            res = core.run_check(ad, step, r, call)
            why = api_calls.problem(calls)
            if why and res["exit"] == 0:
                raise core.Fail(f"{a.item}: {why} (output: {log})")
        else:
            res = core.run_check(ad, step, r, lambda: core.run_command(
                expanded, r.root, log, regex, ad.count_tests, redact=redact))
        evidence = str(log)
        stored_cmd = scrub(res["cmd"])
        if base_method in ("unit", "e2e"):
            where = f"{a.item} companion" if companion else a.item
            observe_flaky(r, ad, where, scrub(a.cmd), res, r)
        if res["exit"] == 0:
            result = "pass"
            reset_failure(r, step)
        elif res.get("did_not_run"):
            result, unrun = "fail", res["did_not_run"]  # the item is still not proven
            a.note = (f"{res['why']}: " if res.get("why", unrun) != unrun else "") + not_run(r, a.item, res)
        else:
            output = log.read_text()
            line = failure_evidence(output, res.get("why", ""))
            klass = core.classify_failure(ad, step, output, r)
            blocked_name = f"item_{a.item}" if klass == "ENV_BLOCKED" else ""
            count, kind = apply_failure(r, klass, step, line, blocked_name)
            class_note = f"{klass} {count}" + (" free" if kind == "free" else "")
            if klass == "UNVERIFIABLE":
                result = "not-verified"
                a.note = line
            else:
                result = "fail"
                if "why" in res:
                    a.note = res["why"]
                elif not a.note:
                    a.note = line
            if kind == "capped":
                capped = (klass, count, line)
    elif result is None:
        raise core.Usage("give --cmd (the run decides pass/fail) or --result")
    elif result == "pass":
        if base_method in core.CMD_METHODS:
            raise core.Fail(f"a [{base_method}] pass is recorded by running it: use --cmd \"<the test or call>\"")
        if base_method in EVIDENCE_METHODS and not evidence:
            raise core.Fail(f"a [{base_method}] pass needs --evidence (screenshot, UI dump, or log)")
    if unseen and result == "pass":
        result, a.note = "not-verified", unseen
    note = scrub(a.note) if a.note else ""
    row = {"item": a.item, "method": a.method, "result": result, "build": build,
           "evidence": evidence, "note": note, "cmd": stored_cmd, "at": core.now()}
    if a.cmd:
        row["replay"] = scrub(replay.template(r, a.cmd))
    if unrun:
        row["did_not_run"] = unrun
    if companion:
        row["companion"] = True
    if a.reproduction:
        row["reproduction"] = True
    if deployed:
        row["deployed"] = deployed
    if calls is not None:
        row["calls"] = calls
    if cites:
        row["cites"] = [{**c, "text": scrub(c["text"])} for c in cites]
    with (r.dir / "verify" / "proofs.jsonl").open("a") as f:
        f.write(json.dumps(row) + "\n")
    if a.reproduction:
        diagnosis.write_result(r)
    shown = f"{a.item} companion {result}" if companion else f"{a.item} {result}"
    print(f"PROOF {shown} [{a.method}] on {build[:12]}{' · ' + note if note else ''}"
          f"{' · ' + class_note if class_note else ''}{' → ' + evidence if evidence else ''}")
    attested = verify_index.why_not_replayed(row, r.config, ad) if result == "pass" else ""
    if attested:
        print(f"RUN-ATTESTED {a.item}: {attested}. The PR's `## Proof` line has to say Run-attested")
    if calls:
        listed = [f"{call['method']} {call['url']} {call['status']}" for call in calls]
        more = f" and {len(listed) - 5} more" if len(listed) > 5 else ""
        print(f"CALLS {', '.join(listed[:5])}{more}")
    if deployed:
        carried = f" with {', '.join(deployed['carried'])}" if deployed["carried"] else ""
        seen = failure_evidence(Path(deployed["log"]).read_text())
        how = "recorded" if "recording" in deployed else f"exit {deployed['exit']}"
        print(f"DEPLOYED {deployed['sha'][:12]} {how}{carried} · {seen} → {deployed['log']}")
    if capped:
        write_needs_you(r, *capped)
        return 3
    return 0 if result != "fail" else 1


def cmd_verify_index(a) -> int:
    r = core.Run(a.key).require()
    problems, lines, _ = verify_index.verify_problems(r)
    (r.dir / "verify" / "INDEX.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    if problems:
        print("\nNOT COMPLETE:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    print("\nCOMPLETE")
    return 0


# ---------------------------------------------------------------- review

def recorded_exemptions(r: core.Run, raw, kind: str) -> list[dict]:
    """Plan-review reasons that no simulator test can drive a device item."""
    if not isinstance(raw, list):
        raise core.Usage("exemptions must be a list")
    if kind != "plan":
        raise core.Usage("exemptions belong on a plan review")
    items = {it["id"]: it for it in core.parse_intent(r.dir / "intent.md")}
    kept = []
    for k, ex in enumerate(raw, 1):
        if not isinstance(ex, dict):
            raise core.Usage(f"exemption {k}: needs an item and a reason")
        item = ex.get("item")
        shown = item.strip() if isinstance(item, str) else ""
        if not shown or shown not in items:
            raise core.Usage(f"{shown or f'exemption {k}'} is not an acceptance item")
        if items[shown]["method"].split(":")[0] != "device":
            raise core.Usage(f"{shown} is not a device item; an exemption is only for a device item "
                        "no simulator test can drive")
        reason = ex.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise core.Usage(f"exemption {k}: reason must say why no simulator test can drive {shown}")
        kept.append({"item": shown, "reason": reason.strip()})
    return kept


def simulator_exemptions(r: core.Run) -> dict[str, str]:
    """Item id → why no simulator test can drive it, from the latest plan review.

    An earlier exemption does not survive a later plan review that drops it.
    """
    plans = [rv for rv in core.load_reviews(r) if rv.get("kind") == "plan"]
    if not plans:
        return {}
    raw = plans[-1].get("exemptions") or []
    if not isinstance(raw, list):
        return {}
    found = {}
    for ex in raw:
        if not isinstance(ex, dict):
            continue
        item = ex.get("item") if isinstance(ex.get("item"), str) else ""
        reason = ex.get("reason") if isinstance(ex.get("reason"), str) else ""
        if item and reason.strip():
            found[item] = reason.strip()
    return found


def companion_problems(r: core.Run) -> list[str]:
    """A not-verified device item needs a passing e2e companion, or a recorded exemption."""
    latest, companions = verify_index.proofs_on_build(r)
    exempt = simulator_exemptions(r)
    problems = []
    for it in core.parse_intent(r.dir / "intent.md"):
        if it["method"].split(":")[0] != "device":
            continue
        proof = latest.get(it["id"])
        if not proof or proof.get("result") != "not-verified":
            continue
        comp = companions.get(it["id"])
        if comp and comp.get("result") == "pass":
            continue
        if exempt.get(it["id"]):
            continue
        problems.append(
            f"{it['id']}: a device item not verified needs a passing e2e companion "
            "(prove --method e2e --companion), or a plan-review exemption that no simulator test can drive it")
    return problems


def migration_problems(r: core.Run) -> list[str]:
    """A run that touches migration proves the upgrade path by test, or says why it could not."""
    if "migration" not in r.state().lane_touches:
        return []
    tagged = [it for it in core.parse_intent(r.dir / "intent.md") if it["migration"]]
    if not tagged:
        return ["the lane touches migration: tag the item that proves the upgrade path "
                "`migration`, as in `[unit, migration]`"]
    latest, _ = verify_index.proofs_on_build(r)
    problems = []
    for it in tagged:
        proof = latest.get(it["id"])
        if proof and proof["result"] == "not-verified" and proof.get("note", "").strip():
            continue
        if proof and proof["result"] == "pass" and proof["method"] in ("unit", "e2e"):
            continue
        got = f"{proof['method']} {proof['result']}" if proof else "no proof"
        problems.append(f"{it['id']}: a migration item needs a passing unit or e2e proof of the upgrade "
                        f"path, or not-verified with the reason (got {got})")
    return problems


def cmd_review(a) -> int:
    r = core.Run(a.key).require()
    stale_base.settle(r)
    undecided = review_rounds.lane_problem(r.state())
    if undecided and a.action != "resolve":
        raise core.Fail(undecided)
    action = {"record": review_record, "resolve": review_resolve}.get(a.action, review_status)
    return action(r, a, core.load_reviews(r))


def review_record(r: core.Run, a, reviews: list[dict]) -> int:
    data = json.loads(Path(a.file).read_text())
    head = refuse_review(r, data, reviews)
    kind, state = data["kind"], r.state()
    kinds = review_rounds.required(state, security=bool(review_rounds.security_triggers(r)))
    capped = review_rounds.cap_refusal(state, reviews, kind, head) if kind in kinds else ""
    if capped:
        raise core.Fail(capped)
    entry, raised = review_entry(r, a, data, reviews, head)
    reviews.append(entry)
    core.reviews_path(r).write_text(json.dumps(reviews, indent=2))
    counts = {s: sum(f["severity"] == s for f in entry["findings"]) for s in review_rounds.SEVERITIES}
    r.journal("found", f"review R{entry['n']} ({kind}) P1={counts['P1']} P2={counts['P2']} P3={counts['P3']}")
    print(f"RECORDED R{entry['n']} {kind} " + " ".join(f"{s}={c}" for s, c in counts.items()))
    for ex in entry.get("exemptions") or []:
        print(f"EXEMPT {ex['item']}: {ex['reason']}")
    if raised:
        print(f"REVIEW CHECK raised to P2: {', '.join(raised)}")
    return end_round(r, reviews, kinds, head) if kind in kinds else 0


def refuse_review(r: core.Run, data: dict, reviews: list[dict]) -> str:
    """Raise when this review cannot be recorded: its kind, the commit it covers, or where it starts. Returns HEAD."""
    kind = data.get("kind")
    if kind not in ("plan", "diagnosis", "code", "fresh", "security"):
        raise core.Usage("review kind must be plan | diagnosis | code | fresh | security")
    if kind == "diagnosis" and not (diagnosis.investigates(r.state()) and (r.dir / "diagnosis.md").exists()):
        raise core.Usage("a diagnosis review needs an investigate run with a diagnosis.md")
    head = r.head()
    if kind in review_rounds.CHAINED and data.get("head") != head:
        raise core.Fail(f"review covers {str(data.get('head'))[:12]}, but HEAD is {head[:12]}: re-review HEAD")
    start_problem = review_rounds.start_problem(kind, data, reviews, r.state().base_sha, r.state().base_was)
    if start_problem:
        raise core.Fail(start_problem)
    return head


def review_entry(r: core.Run, a, data: dict, reviews: list[dict], head: str) -> tuple[dict, list[str]]:
    """The review as it is stored, and the ids of the findings a Review check raised."""
    kind, n = data["kind"], len(reviews) + 1
    exemptions = recorded_exemptions(r, data["exemptions"], kind) if "exemptions" in data else None
    findings, raised = review_rounds.read_findings(
        data.get("findings", []), kind, f"R{n}", core.known_checks(r.main),
        lambda path, line: old_line_problem(r, path, line))
    entry = {"n": n, "kind": kind, "head": data.get("head", head), "at": core.now(),
             "file": str(Path(a.file).resolve()), "findings": findings}
    named = str(data.get("from") or "").strip() if kind in review_rounds.CHAINED and "from" in data else ""
    if named:
        covered = review_rounds.covered_through(reviews, kind, r.state().base_sha, r.state().base_was)
        entry["from"] = review_rounds.canon_start(named, covered)
    if exemptions is not None:
        entry["exemptions"] = exemptions
    if kind == "diagnosis":
        entry["diagnosis"] = diagnosis.fingerprint(r)
    return entry, raised


def end_round(r: core.Run, reviews: list[dict], kinds: list[str], head: str) -> int:
    """When this review ended a round: open the round cap, or lift it after the extra round. Returns the exit code."""
    state = r.state()
    counted = review_rounds.counted(reviews, state)
    if not review_rounds.round_ended(counted, kinds, head):
        return 0
    number = review_rounds.round_count(counted, kinds) + state.review_returns
    opened = review_rounds.open_blocking(reviews)
    if number >= review_rounds.CAP and opened:
        listed = ", ".join(f"{f['id']} ({f['severity']}) {f.get('file', '')}".rstrip() for f in opened)
        files = ", ".join(review_rounds.repeat_files(reviews)) or "none"
        return review_rounds.open_cap(r, number, head, f"ended with open findings: {listed}",
                                      f"Files flagged in more than one round: {files}. ")
    if state.review_extra:
        with r.hold():
            if owner_token.question(r.state(), "another-round") == owner_token.question(state, "another-round"):
                r.set(review_cap_head="", review_cap_round="", review_extra=False)
    return 0


def review_resolve(r: core.Run, a, reviews: list[dict]) -> int:
    if a.how == "fixed" and a.reason:
        raise core.Usage("marking a finding fixed takes no --reason")
    if a.how == "rejected" and not a.note:
        raise core.Usage("rejecting a finding needs --note with the reason")
    if a.how == "rejected" and a.reason not in REJECTION_REASONS:
        raise core.Usage("rejecting a finding needs --reason wrong, intentional or not-worth-it")
    found = next((f for rv in reviews for f in rv["findings"] if f["id"] == a.finding), None)
    if found is None:
        raise core.Usage(f"no finding {a.finding}")
    found["status"], found["resolution"] = a.how, a.note or ""
    if a.how == "rejected":
        found["reason"] = a.reason
    core.reviews_path(r).write_text(json.dumps(reviews, indent=2))
    r.journal("fixed" if a.how == "fixed" else "decided",
              f"{a.finding} {a.how} {a.reason or ''} {a.note or ''}".strip())
    print(f"{a.finding} {a.how}" + (f" {a.reason}" if a.reason else ""))
    return 0


def review_status(r: core.Run, a, reviews: list[dict]) -> int:
    state = r.state()
    capped = review_rounds.cap_problem(state)
    problems = review_problems(r, reviews) + ([capped] if capped else [])
    triggers = review_rounds.security_triggers(r)
    for line in review_rounds.status_lines(
            reviews, review_rounds.required(state, security=bool(triggers)),
            state.base_sha, r.head(), triggers, state.review_returns, state.base_was, state.sync_merges):
        print(line)
    for rv in reviews:
        shown = []
        for f in rv["findings"]:
            if f["status"] == "open":
                also = "".join(f" {i['file']}:{i['line']}" for i in f.get("instances") or [])
                shown.append(f"{f['id']}({f['severity']}){also}")
        print(f"R{rv['n']} {rv['kind']} @{rv['head'][:12]} open: " + (", ".join(shown) or "none"))
    if problems:
        print("NOT CLEAR:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    print("CLEAR")
    return 0


def old_line_problem(r: core.Run, path: str, line) -> str | None:
    """Why a finding may not call this line pre-existing, or None when it was there before the run."""
    base = f"{r.config['repo']['remote']}/{r.state().saved(core.State.base, 'main')}"
    since = core.git(r.root, "merge-base", "HEAD", base, check=False) or r.state().base_sha
    return review_rounds.old_line_problem(r.root, since, path, line)


def review_problems(r: core.Run, reviews: list[dict] | None = None) -> list[str]:
    reviews = core.load_reviews(r) if reviews is None else reviews
    state = r.state()
    undecided = review_rounds.lane_problem(state)
    if undecided:
        return [undecided]
    lane, head, problems = state.lane, r.head(), []
    base = state.base_sha
    code = [rv for rv in reviews if rv["kind"] in ("code", "fresh")]
    if not any(rv["head"] == head for rv in code):
        problems.append(f"no code review covers HEAD {head[:12]}")
    triggers = review_rounds.security_triggers(r)
    problems += review_rounds.behind_lines(
        reviews, review_rounds.required(state, security=bool(triggers)), base, head, triggers, state.base_was)
    if lane == "full":
        for kind in ("plan", "code", "fresh"):
            if not any(rv["kind"] == kind for rv in reviews):
                problems.append(f"full lane needs a {kind} review")
    for f in review_rounds.open_blocking(reviews):
        problems.append(f"{f['id']} {f['severity']} open: {f.get('summary', '')}")
    return problems


# ---------------------------------------------------------------- handoff

def handoff_problems(r: core.Run) -> list[str]:
    path = r.dir / "handoff.md"
    if not path.exists():
        return [f"missing {path}"]
    sec = core.sections(path.read_text())
    problems = []
    if "needs you" not in sec:
        problems.append("missing `## Needs you`")
    if "decided for you" not in sec:
        problems.append("missing `## Decided for you`")
    needs = [l.strip() for l in sec.get("needs you", "").splitlines() if l.strip()]
    state = r.state()
    # A run that claimed before the sentence changed keeps the one it was asked for.
    nothing = core.NOTHING_LINES if state.claimed or state.delivered else (core.NOTHING_LINE,)
    if len(needs) == 1 and needs[0] in nothing:
        pass
    elif not needs:
        problems.append(f"`## Needs you` is empty: write the items, or exactly '{core.NOTHING_LINE}'")
    else:
        for l in needs:
            body = l.lstrip("-*0123456789. ").strip()
            if l in core.NOTHING_LINES:
                problems.append("'Nothing needs you' cannot sit beside items" if len(needs) > 1 else
                                f"with no items, `## Needs you` is exactly '{core.NOTHING_LINE}'")
            elif not body.startswith(NEEDS_TAGS):
                problems.append(f"Needs-you item without a {'/'.join(NEEDS_TAGS)} tag: {l[:60]}")
            elif re.search(r"confirm (my|the|this) recommendation|do you agree|let me know", body, re.I):
                problems.append(f"'confirm my recommendation' is not a Needs-you item; decide it: {l[:60]}")
            elif len(body) < 25:
                problems.append(f"Needs-you item too short to carry its context: {l[:60]}")
    for l in sec.get("decided for you", "").splitlines():
        if l.strip().endswith("?"):
            problems.append(f"Decided-for-you holds statements, not questions: {l.strip()[:60]}")
    if r.state().size_counted > 1000:
        decided = sec.get("decided for you", "")
        if not re.search(r"over 1,?000 lines", decided, re.I) or "split" not in decided.lower():
            problems.append("## Decided for you must say the PR is over 1,000 lines and why it was not split")
    text = path.read_text()
    checks = r.dir / "verify" / "checks.json"
    if checks.exists():
        red = [c["name"] for c in json.loads(checks.read_text())["results"] if c.get("known_red")]
        disclosed = [l for l in text.splitlines() if "known-red" in l.lower()]
        problems += [f"the {name} check passed as known-red: name it in the handoff on a line that says "
                     f"`known-red`, as in `- known-red: {name} — <what also fails on base>`"
                     for name in red if not any(re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", l) for l in disclosed)]
    try:
        _, _, rows = verify_index.verify_problems(r)
        for row in rows:
            if row["state"] == "WAIVED":
                id_lines = [line for line in text.splitlines() if re.search(rf"\b{row['id']}\b", line)]
                if not any(re.search(r"\bWAIVED\b", line) for line in id_lines):
                    problems.append(f"{row['id']} is waived: the handoff must show it as WAIVED, not PASS")
                if any(verify_index.line_says_pass(line) for line in id_lines):
                    problems.append(f"{row['id']} is waived: the handoff shows PASS; a waiver is WAIVED")
            elif row["state"].startswith("not verified"):
                if row["id"] not in text:
                    problems.append(f"{row['id']} is not verified but the handoff never mentions it")
                reason = " ".join(row["proof"].get("note", "").split()).rstrip(".")
                if row["migration"] and reason not in " ".join(text.split()):
                    problems.append(f"{row['id']} is a migration item: the handoff must give its reason: {reason}")
    except (core.Fail, core.Usage):
        pass
    problems += [f"flaky test missing from handoff: {t}"
                 for t in flaky.unnamed(text, flaky.names(r.dir))]
    problems += [f"the retry-pass the owner accepted is missing from the handoff: {cmd}"
                 for cmd in flaky.unnamed_commands(text, flaky.accepted(r.dir))]
    problems += failure_history_problems(r, text)
    needs = sec.get("needs you", "")
    for finding in review_rounds.pre_existing_of(core.load_reviews(r), ("P1", "P2")):
        named = [line for line in needs.splitlines() if finding["id"] in line]
        if not any("[risk]" in line for line in named):
            problems.append(
                f"{finding['id']} is pre-existing: name it under ## Needs you as a [risk] item")
    problems += diagnosis.disclosure_problems(r, text)
    problems += control_ref.disclosure_problems(r, text)
    problems += owner_fix.disclosure_problems(r, text)
    problems += forward_port.disclosure_problems(r, text)
    problems += probes.cap_disclosure_problems(r, text)
    problems += probes.pasted_problems(r, text, "the handoff")
    draft = r.dir / diagnosis.DRAFT
    if draft.exists():
        problems += probes.pasted_problems(r, draft.read_text(), diagnosis.DRAFT)
    return problems


def cmd_handoff_check(a) -> int:
    r = core.Run(a.key).require()
    problems = handoff_problems(r)
    if problems:
        print("HANDOFF INVALID:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    print("HANDOFF OK")
    return 0


# ---------------------------------------------------------------- PR

# ---------------------------------------------------------------- done

def final_test_count(r: core.Run) -> tuple[int | None, str]:
    """Count recorded by `checks` on this fingerprint, or a problem string."""
    path = r.dir / "verify" / "checks.json"
    if not path.is_file():
        return None, "no test count for the final build"
    data = json.loads(path.read_text())
    if data.get("build") != r.build_fingerprint():
        return None, "no test count for the final build"
    for res in data.get("results", []):
        if res.get("name") != "test":
            continue
        count = suite_count.usable(res.get("tests_ran"))
        if count is None:
            return None, suite_count.UNCOUNTED
        return count, ""
    return None, suite_count.UNCOUNTED


def base_test_count(r: core.Run) -> tuple[int | None, str]:
    """Run typecheck, then the test command, at the base commit and count it.

    iOS tests are `xcodebuild test-without-building`, so the count is only real
    after the typecheck build, the same order `checks` uses.
    """
    cmds = r.config["commands"]
    cmd = (cmds.get("test") or "").strip()
    regex = (cmds.get("tests_ran_regex") or "").strip()
    ad = core.adapter(r)
    if not cmd or not regex:
        return None, suite_count.UNCOUNTED
    with core.worktree_at(r, r.state().must(core.State.base_sha), "count-base") as base_root:
        scrub = core.adapter_redact(ad, r)
        typecheck = (cmds.get("typecheck") or "").strip()
        if typecheck:
            core.run_command(
                core._expand_at(typecheck, r, base_root), base_root,
                r.dir / "logs" / "check-typecheck-base.log", redact=scrub)
        log = r.dir / "logs" / "check-test-base.log"
        res = core.run_command(
            core._expand_at(cmd, r, base_root), base_root, log, regex, ad.count_tests, redact=scrub)
        count = suite_count.on_base(res, regex, log.read_text())
    return (None, suite_count.UNCOUNTED) if count is None else (count, "")


def test_count_problems(r: core.Run) -> list[str]:
    """I6: the final build's test count must be at least the base commit's.

    A lower count passes only when `## Removed tests` lines, each with a reason
    and quoted in the handoff, cover the drop: a bare integer covers that many,
    a name covers one. An adapter that cannot count does not pass.
    """
    text = (r.contract() or {}).get("text") or ""
    valid, unreasoned = suite_count.declared(text)
    problems = [f"removed tests declared without a reason: {line}" for line in unreasoned]
    handoff_path = r.dir / "handoff.md"
    handoff = handoff_path.read_text() if handoff_path.is_file() else ""
    problems += [
        f"declared test removal missing from handoff: {line}"
        for line in core.handoff_omits(handoff, valid)
    ]
    head, problem = final_test_count(r)
    if problem:
        return problems + [problem]
    base, problem = base_test_count(r)
    if problem:
        return problems + [problem]
    drop = suite_count.drop_problem(head, base, valid)
    if drop:
        problems.append(drop)
    elif head >= base:
        for line in valid:
            print(f"WARN declared test removal but count did not drop: {line}")
    return problems


def unapproved_declarations(r: core.Run) -> list[str]:
    """What this run's contract says it removes or breaks, and no contract the Verifier trusts does."""
    own = (r.contract() or {}).get("text") or ""
    trusted = recheck.owner_contracts(r)
    return [line for section in (suite_count.SECTION, "breaking changes")
            for line in core.contract_section_lines(own, section)
            if all(line not in core.contract_section_lines(text, section) for text in trusted)]


def accept_line(r: core.Run, row: dict) -> str:
    """The two commands that accept this retry-pass: the owner's, then the run's."""
    which = f"{owner_token.ACCEPT} {shlex.quote(row.get('cmd', ''))} --build {row['build'][:12]}"
    return f"`harness owner-token {r.key} {which} --note \"<their words>\"`, then `harness owner {r.key} {which}`"


def flaky_problems(r: core.Run) -> list[str]:
    """A named flaky test blocks only when this run added or changed its file.

    A retry-pass that named no test always blocks, and so does a failure no pass has settled.
    """
    tests = flaky.names(r.dir)
    out = [f"{row['where']}: `{row.get('cmd', '')}` failed, then passed on the same build, and its output named no "
           f"test. Nobody can say what is flaky, so only the owner can accept it: {accept_line(r, row)}"
           for row in flaky.nameless(r.dir)]
    out += [f"{', '.join(entry['tests'])} failed in {entry['where']} under `{entry['cmd']}`, and that command has not "
            "passed since: run it again" for entry in flaky.unsettled(r)]
    if not tests:
        return out
    return out + [f"{test} is flaky and this run changed {path}: fix it"
            for test, path in flaky.changed_by_run(tests, r.root, core.changed_files(r))]


def owner_wait_problems(r: core.Run) -> list[str]:
    """Every question to the owner this run has not had answered: a wait, a Retry cap or a round cap."""
    s = r.state()
    round_cap, caps, reason = review_rounds.cap_problem(s), s.waiting_cap, s.waiting_reason
    out = [round_cap] if round_cap else []
    if caps:
        out.append(f"Retry cap for {', '.join(caps)} is open")
    named = (round_cap and reason.startswith(review_rounds.CAP_REASON)) or (caps and reason.startswith(("Retry cap", *caps)))
    if s.waiting == "owner" and not named:
        out.append(f"waiting on the owner: {reason}")
    return out


def report_gates(gates: list[tuple[str, list[str]]]) -> bool:
    """Print PASS/FAIL per gate. True when any failed."""
    for name, problems in gates:
        print(f"{'PASS' if not problems else 'FAIL'} {name}")
        for p in problems:
            print(f"     - {p}")
    return any(problems for _, problems in gates)


def close_run(r: core.Run, note: str, status: str) -> dict:
    """Record that the run is over, as `status`, and return its scorecard."""
    if r.state().status != status:
        at = core.now()
        r.set(status=status, claimed=at, delivered=at if status == "delivered" else "")
        with r.hold():
            if r.state().waiting != "owner":  # its questions are answered; an owner wait is never wiped here
                core.release_wait(r)
        r.journal("shipped", note)
    import learn
    return learn.write_scorecard(r, r.dir)


def finish_without_pr(r: core.Run, verdict: str, gate, gates: list, tree, questions) -> int:
    """`done` for an investigate run whose Verdict builds nothing: no checks, proofs or PR."""
    gate("diagnosis answered", lambda: diagnosis.answer_problems(r))
    gate("tree clean", tree)
    gate("no change in this repo", lambda: diagnosis.unchanged_problems(r))
    gate("no blocking question open", questions)
    gate("no owner wait open", lambda: owner_wait_problems(r))
    gate("handoff", lambda: handoff_problems(r) + diagnosis.ending_handoff_problems(r, verdict))
    if report_gates(gates):
        print("NOT DONE")
        return 1
    r.set(closed_verdict=verdict)
    # No PR, so there is no head to verify: the owner's answer at the gate is what closes this run.
    card = close_run(r, f"done checker passed: Verdict {verdict}, no PR", "delivered")
    print(f"DONE {r.key} no PR · Verdict {verdict} · scorecard grade {card['grade']}")
    return 0


def cmd_done(a) -> int:
    r = core.Run(a.key).require()
    stale_base.settle(r)
    gates: list[tuple[str, list[str]]] = []

    def gate(name, fn):
        try:
            gates.append((name, fn()))
        except (core.Fail, core.Usage) as e:
            gates.append((name, [str(e)]))

    def tree():
        out = [f"uncommitted: {l}" for l in r.dirty()]
        return out + [f"main checkout dirt: {l}" for l in tripwire_new(r)]

    def checks():
        p = r.dir / "verify" / "checks.json"
        if not p.exists():
            return ["no full `checks` run recorded"]
        c = json.loads(p.read_text())
        if c["build"] != r.build_fingerprint():
            return [f"checks ran on {c['build'][:12]}, not the final tree {r.build_fingerprint()[:12]}"]
        return [] if c["ok"] else ["checks failed on the final tree"]

    def verify():
        return verify_index.verify_problems(r)[0]

    def questions():
        qs = core.parse_clarify(core.clarify_path(r))
        return [f"{q['id']} blocking and {q.get('status')}" for q in qs
                if q.get("blocking") == "true" and q.get("status") != "ANSWERED"]

    def extra():
        out = []
        for cmd in r.config["done"].get("extra", []):
            p = subprocess.run(cmd, shell=True, cwd=r.root, capture_output=True, text=True)
            if p.returncode != 0:
                out.append(f"`{cmd}` exited {p.returncode}: {(p.stdout + p.stderr).strip()[-200:]}")
        return out

    def pr():
        v = core.pr_view(r)
        if not v:
            return ["no draft PR recorded (`harness.py pr`)"]
        out = [] if v.get("isDraft") else ["PR is not a draft"]
        if v.get("headRefOid") and v["headRefOid"] != r.head():
            out.append("PR head is not the final HEAD: push it")
        out += probes.pasted_problems(r, v.get("body", ""), "the PR body")
        return out + pull_request.pr_body_problems(r, v.get("body", ""))

    ended = diagnosis.ending(r)
    if ended:
        return finish_without_pr(r, ended, gate, gates, tree, questions)
    # First, because it fetches the base that the other gates compare with.
    if stale_base.asked(r):
        gate("base is not stale", lambda: stale_base.done_problems(r))
    if diagnosis.investigates(r.state()):
        gate("diagnosis gate", lambda: diagnosis.build_problems(r))
        gate("Reproduction", lambda: diagnosis.reproduction_problems(r))
    fixes = owner_fix.open_fixes(r)
    if fixes:
        gate("owner fix reproduced", lambda: owner_fix.problems(r))
    gate("tree clean", tree)
    gate("checks on final tree", checks)
    gate("test count", lambda: test_count_problems(r))
    gate("every item proven", verify)
    gate("no flaky test from this run", lambda: flaky_problems(r))
    gate("device companion", lambda: companion_problems(r))
    gate("migration upgrade proof", lambda: migration_problems(r))
    gate("review covers HEAD, no open P1/P2", lambda: review_problems(r))
    gate("no blocking question open", questions)
    gate("no owner wait open", lambda: owner_wait_problems(r))
    gate("adapter done gates", extra)
    adapter_gates = core.adapter(r).gates
    if adapter_gates:
        gate(f"{r.config['adapter']['name']} adapter gates", lambda: [p for g in adapter_gates for p in g.done(r)])
    gate("draft PR with ## Proof", pr)
    if docs_pass.watch(r.config) != {}:
        gate("docs moved with the code", lambda: docs_pass.run_problems(r, (core.pr_view(r) or {}).get("body") or ""))
    if forward_port.owed(r.state()):
        gate("Forward-port", lambda: forward_port.done_problems(r))
    gate("handoff shape", lambda: handoff_problems(r))

    for test in flaky.names(r.dir):
        print(f"FLAKY {test}")
    failed = report_gates(gates)
    import learn
    draft = learn.draft_check(r.dir)
    if draft:
        print(f"RC DRAFT {r.dir / 'reports' / learn.RC_DRAFT} (owner decides: harness rc accept {r.key}, "
              f"or harness rc reject {r.key} --reason \"…\")\n{draft.rstrip()}")
    if failed:
        print("NOT DONE")
        return 1
    # A pass from before the owner reported a fix says nothing about the fix.
    verified = None if fixes else verification.passing(r.main, r.key, r.head())
    card = close_run(r, "done checker passed: claimed done", "delivered" if verified else core.CLAIMED)
    print(f"DONE {r.key} {r.state().pr} · scorecard grade {card['grade']}")
    for line in unapproved_declarations(r):
        print(f"UNAPPROVED {line}: the Verifier counts it only from a contract on the base, or from a copy the owner "
              f"approved with `harness approve-contract {r.key}`")
    if not verified:
        print(f"CLAIM only: `harness verify {r.key}`, started outside this session, decides whether it is delivered")
    owed = learn.device_owed(r, r.dir)
    if owed:
        print(f"OWED device result from the owner: {', '.join(owed)} "
              f"({owner_token.command(r.key, 'device-result')}, then harness owner {r.key} device-result <item> pass|fail)")
    due = learn.retro_due_line(r.main)
    if due:
        print(due)
    return 0


# ---------------------------------------------------------------- cleanup

def cmd_cleanup(a) -> int:
    r = core.Run(a.key).require()
    s = r.state()
    v = core.pr_view(r)
    pr_state = (v or {}).get("state", "NONE")
    # An investigate run without a PR has nothing to merge. It must be over, with nothing committed:
    # delivered, or stopped on a Verdict that owes no handoff (`fix`, or none yet).
    ended_without_pr = (
        diagnosis.investigates(s) and not s.pr
        and (s.status == "delivered" or (s.status == "stopped" and diagnosis.ending(r) in ("", "fix")))
        and not diagnosis.unchanged_problems(r))
    if not ended_without_pr and pr_state != "MERGED" and not (a.closed and pr_state == "CLOSED"):
        raise core.Fail(f"PR state is {pr_state}: cleanup runs after merge (or pass --closed for a closed PR)")
    port_problems = forward_port.cleanup_problems(r, a.closed)
    if port_problems:
        raise core.Fail("; ".join(port_problems))
    root = Path(s.must(core.State.worktree))
    for line in core.adapter(r).cleanup(r):
        print(line)
    if root.exists():
        if r.dirty():
            raise core.Fail(f"worktree {root} has uncommitted changes: look before removing")
        core.git(r.main, "worktree", "remove", str(root))
    core.git(r.main, "branch", "-D", s.must(core.State.branch), check=False)
    forward_port.cleanup(r)
    core.git(r.main, "worktree", "prune")
    r.set(status="cleaned")
    r.journal("cleaned", f"PR {pr_state}; worktree and branch removed")
    import learn
    learn.write_scorecard(r, r.dir)
    archive = r.main / "task" / "_archive" / r.key
    archive.parent.mkdir(parents=True, exist_ok=True)
    if archive.exists():
        archive = archive.with_name(f"{r.key}-{dt.datetime.now():%Y%m%d%H%M%S}")
    shutil.move(str(r.dir), str(archive))
    print(f"CLEANED {r.key} → {archive}")
    return 0


# ---------------------------------------------------------------- CLI

def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="harness.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="create (or resume) the run folder and worktree")
    s.add_argument("ticket", nargs="?")
    s.add_argument("--adhoc", help="kebab-case slug for work without a ticket")
    s.add_argument("--hub", help="hub task slug whose spec this run reads")
    s.add_argument("--contract", help="path to the ticket contract file")
    s.add_argument("--unattended", action="store_true")
    s.add_argument("--evidence", metavar="DIR",
                   help="with --investigate: a folder of evidence to copy into the run, unchanged")
    s.add_argument("--investigate", action="store_true",
                   help="start from an Incident: phase 0 writes a Diagnosis, then the owner says go")
    s.add_argument("--deployed", metavar="REF",
                   help="investigate runs: the ref deployed to production (wins over [release] deployed_ref_cmd)")
    s.add_argument("--release-branch", metavar="BRANCH",
                   help="with an investigate run: the existing remote branch a Hotfix PR targets")
    s.add_argument("--no-reality-check", action="store_true",
                   help="skip the ## Repo reality check and record the override in the journal")
    s.add_argument("--take-over", action="store_true",
                   help="replace a live holder and record the handover in the journal")
    s.set_defaults(fn=cmd_init)

    def keyed(name, fn, help_):
        s = sub.add_parser(name, help=help_)
        s.add_argument("key", help="run key: the ticket id, or adhoc-<slug>")
        s.set_defaults(fn=fn)
        return s

    s = keyed("state", cmd_state, "print state.yaml values, or set one no script owns")
    s.add_argument("--get")
    s.add_argument("--json", action="store_true", help="status, waiting, waiting_reason, pr, done as one JSON line")
    s.add_argument("--set", nargs="+", metavar="KEY=VALUE")

    s = keyed("note", cmd_note, "append a dated journal entry")
    s.add_argument("kind", choices=["found", "decided", "blocked", "fixed", "shipped"])
    s.add_argument("text", nargs="+")

    s = keyed("wait", cmd_wait, "record a stop for the owner or the hub (exit 3), or clear it "
                                 "(an owner's wait needs an Owner token)")
    s.add_argument("who", choices=["owner", "clarify", "clear"])
    s.add_argument("reason", nargs="?")
    s.add_argument("--question", metavar="MARK", help=owner_token.QUESTION_HELP)

    keyed("intent", cmd_intent, "check intent.md: risk areas, tags, and 2-6 acceptance items")

    s = keyed("lane", cmd_lane, "consequence test: decide quick or full")
    s.add_argument("--touches", nargs="+", metavar="CATEGORY",
                   help="consequence categories, as a comma list or as separate words; put the run key before this flag")
    s.add_argument("--modules", type=int, default=1, help="how many modules the change spans")
    s.add_argument("--open-questions", type=int, default=0)
    s.add_argument("--escalate", help="move a quick run to full, with the reason")

    s = keyed("clarify", cmd_clarify, "park a question, record an answer, or check for blocking ones (exit 3)")
    s.add_argument("action", choices=["ask", "status", "answer"])
    s.add_argument("qid", nargs="?", help="question id for answer, such as Q1")
    s.add_argument("text", nargs="?", help="the answer, one line")
    s.add_argument("--context")
    s.add_argument("--options")
    s.add_argument("--blocking", action="store_true")
    s.add_argument("--assumed")
    s.add_argument("--stage", default="work")
    s.add_argument("--earlier", help="for ask: what the owner answered before, in their words. It is their first choice")
    s.add_argument("--said", metavar="WHERE", help="for --earlier: `task/<T>/inputs.md:<line>` or `task/<T>/clarify.md <Qn>`")
    s.add_argument("--by", help="who answered")
    s.add_argument("--question", metavar="MARK", help=owner_token.QUESTION_HELP)
    s.add_argument("--source", choices=questions.TYPED,
                   help="where the answer came from; `linear` is from before Jira")
    s.add_argument("--replace", action="store_true",
                   help="replace an answer; the journal keeps the old text")

    s = keyed("tripwire", cmd_tripwire, "snapshot or check the main checkout for stray edits")
    s.add_argument("action", choices=["snapshot", "check"])

    s = keyed("checks", cmd_checks, "run the adapter's typecheck/lint/test in the worktree")
    s.add_argument("--files", nargs="*", help="focused run on these files (not recorded as final)")
    s.add_argument("--baseline", action="store_true",
                   help="re-run failing commands on base; identical failures count as known-red")
    s.add_argument("--retry-blocked", action="store_true",
                   help="run a step that stopped as ENV_BLOCKED again, once its cause is gone")

    s = sub.add_parser("detect", help="suggest [commands] for this repo from its manifests")
    s.add_argument("--adapter", help="adapter to detect with (default: config, else generic)")
    s.set_defaults(fn=cmd_detect)

    s = keyed("prove", cmd_prove, "record one proof for one acceptance item on the current build")
    s.add_argument("item")
    s.add_argument("--method", required=True)
    s.add_argument("--companion", action="store_true",
                   help="record an e2e companion on a device item, separate from its device result")
    s.add_argument("--cmd", help="run this in ROOT; its exit code decides pass/fail (required for unit/e2e/api passes)")
    s.add_argument("--forward-port", action="store_true",
                   help="with --reproduction: prove it on a Hotfix's Forward-port, red on main before it")
    s.add_argument("--reproduction", action="store_true",
                   help="--cmd must fail on the deployed ref (an Incident) or on the PR head before an owner fix, "
                        "and pass on this tree")
    s.add_argument("--good", metavar="REF",
                   help="with --reproduction, before the diagnosis gate: --cmd must fail on the deployed ref and pass "
                        "on this ref, which is believed good")
    s.add_argument("--owner-fix", type=int, metavar="N",
                   help="with --reproduction: which open owner fix (default: the oldest with no Reproduction)")
    s.add_argument("--retry-blocked", action="store_true",
                   help="run an item that stopped as ENV_BLOCKED again, once its cause is gone")
    s.add_argument("--result", choices=["pass", "fail", "not-verified"])
    s.add_argument("--evidence")
    s.add_argument("--note")

    keyed("verify-index", cmd_verify_index, "render verify/INDEX.md; exit 1 until every item is proven")

    s = keyed("review", cmd_review, "record a review, resolve a finding, or check review status")
    s.add_argument("action", choices=["record", "resolve", "status"])
    s.add_argument("finding", nargs="?")
    s.add_argument("--file", help="findings JSON written by the reviewer (record)")
    s.add_argument("--how", choices=["fixed", "rejected"])
    s.add_argument("--reason", choices=REJECTION_REASONS,
                   help="why a rejected finding is not a fix: wrong, intentional or not-worth-it")
    s.add_argument("--note")

    keyed("handoff-check", cmd_handoff_check, "validate handoff.md")

    s = keyed("pr", pull_request.cmd_pr, "push the branch and open (or update) the draft PR")
    s.add_argument("--title", required=True)
    s.add_argument("--body-file", required=True)
    s.add_argument("--forward-port", action="store_true",
                   help="open the second draft PR, from a Hotfix's Forward-port onto main")

    keyed("done", cmd_done, "the done checker: exit 0 only when the run is finished")

    import bootstrap
    import learn
    bootstrap.register(sub)
    for ad in core.all_adapters():
        ad.register(sub)
    learn.register(sub)
    diagnosis.register(sub)
    forward_port.register(sub)
    probes.register(sub)
    ladder.register(sub)
    verifier.register(sub)
    stale_base.register(sub)
    approval.register(sub)
    ci.register(sub)
    ci_fix.register(sub)
    owner_token.register(sub)
    review_eval.register(sub)
    risk.register(sub)

    s = keyed("cleanup", cmd_cleanup, "after merge: remove worktree and branch, archive the run folder")
    s.add_argument("--closed", action="store_true", help="also clean up when the PR was closed unmerged")
    return p


def main(argv: list[str] | None = None) -> int:
    a = parser().parse_args(argv)
    if getattr(a, "key", None) and TICKET_RE.match(a.key):
        a.key = a.key.upper()
    if a.cmd == "review":
        if a.action == "record" and not a.file:
            raise SystemExit("review record needs --file")
        if a.action == "resolve" and not (a.finding and a.how):
            raise SystemExit("review resolve needs <finding> and --how")
    try:
        holder_key = getattr(a, "key", None)
        if holder_key and touch_holder(holder_key):
            start_heartbeat(holder_key)
        try:
            return a.fn(a)
        finally:
            if holder_key:
                touch_holder(holder_key)
    except owner_token.Closed as e:
        print(f"REFUSED {e}")
        return owner_token.LATE
    except core.Fail as e:
        print(f"FAIL {e}")
        return 1
    except core.Usage as e:
        print(f"ERROR {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
