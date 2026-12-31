"""Which process and session a command runs in: who holds a run, and whether a caller is inside it."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import core

SESSION_ENVS = ("HARNESS_SESSION", "HARNESS_API_SESSION", "CLAUDE_SESSION_ID")
SHELLS = {"bash", "zsh", "sh", "dash", "ksh", "fish", "ash"}


def session_id() -> str:
    """A session id when the environment has one. The holder is still pid plus start time."""
    for name in SESSION_ENVS:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def process_started(pid: int) -> str:
    """Process start time, so a reused pid is not the same holder. Empty when the pid is gone.

    ``LC_ALL=C`` keeps the text stable across the holder's later commands.
    """
    if not pid_alive(pid):
        return ""
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    proc = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def note_process(path: Path) -> None:
    """Say in this file that the current process is at work."""
    path.write_text(f"{os.getpid()} {process_started(os.getpid())}")


def noted_process(path: Path) -> bool:
    """Whether the process that left this note still runs. One that was killed leaves its note, and its pid may be another
    process by now, so the start time counts."""
    try:
        pid, _, started = path.read_text().partition(" ")
        return bool(started) and process_started(int(pid)) == started
    except (OSError, ValueError):
        return False


def ps_field(pid: int, field: str) -> str:
    if pid <= 0:
        return ""
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    proc = subprocess.run(["ps", "-o", f"{field}=", "-p", str(pid)], capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def is_shell(pid: int) -> bool:
    return Path(ps_field(pid, "comm")).name.lstrip("-") in SHELLS


def parent_pid(pid: int) -> int:
    text = ps_field(pid, "ppid")
    return int(text) if text.isdigit() else 0


def session_process(shell_pid: int) -> tuple[int, str]:
    """The process that outlives a one-shot shell: its parent, and not pid 1.

    A direct invoke (the parent is not a shell) is its own session. One step up is the
    session; walking further would land on a supervisor shared by every session.
    """
    started = process_started(shell_pid)
    if not is_shell(shell_pid):
        return shell_pid, started
    parent = parent_pid(shell_pid)
    if parent <= 1:
        return shell_pid, started
    parent_started = process_started(parent)
    if not parent_started:
        return shell_pid, started
    return parent, parent_started


def holder_identity() -> dict:
    shell = os.getppid()
    session_pid, session_started = session_process(shell)
    override = os.environ.get("CLAUDE_PID", "").strip()
    if override.isdigit():
        opid = int(override)
        ostarted = process_started(opid)
        if ostarted and opid > 1:
            session_pid, session_started = opid, ostarted
    return {
        "pid": str(shell), "started": process_started(shell),
        "session_pid": str(session_pid), "session_started": session_started,
        "session": session_id(),
    }


def same_process(record_pid: str, record_started: str, pid: str, started: str) -> bool:
    return bool(started) and bool(record_started) and record_pid == pid and record_started == started


# What a coding agent sets in the environment of every command it runs.
AGENT_ENVS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID")


def ancestors(pid: int) -> list[int]:
    """`pid` and every process above it, nearest first."""
    out = []
    while pid > 1 and pid not in out:
        out.append(pid)
        pid = parent_pid(pid)
    return out


def inside_run(r: core.Run) -> str:
    """Why this command counts as started by the run, or by some other agent. '' when it was not.

    It stops a fallible run. A run that hides its environment and its parent gets past it, and gains
    nothing: the Verifier reads the PR head and the base, not the caller (ADR 0007).
    """
    return by_agent() or by_holder(r.dir)


def inside_any_run(main: Path) -> str:
    """The same for a command about the whole repo: started by an agent, or by whoever holds any of its runs.

    Like the store's key, it stops a fallible run and not one that hides (ADR 0007).
    """
    return by_agent() or next(filter(None, (by_holder(path.parent) for path in sorted(main.glob("task/*/.lock")))), "")


def by_agent() -> str:
    for name in AGENT_ENVS:
        if os.environ.get(name, "").strip():
            return f"${name} is set, so an agent session started this"
    return ""


def by_holder(run_dir: Path) -> str:
    path, key = run_dir / ".lock", run_dir.name
    record = core.read_flat(path) if path.is_file() else {}
    if record.get("session") and record["session"] == session_id():
        return f"this is session {record['session']}, which holds {key}"
    holders = {(record.get(f"{who}pid", ""), record.get(f"{who}started", "")) for who in ("", "session_")}
    for pid in ancestors(os.getppid()):
        if any(same_process(held, started, str(pid), process_started(pid)) for held, started in holders):
            return f"process {pid}, which holds {key}, started this"
    return ""
