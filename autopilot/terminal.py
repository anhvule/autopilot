#!/usr/bin/env python3
"""The terminal interface the Autopilot drives: start · status · send · read · close.

A window is addressed by its ticket id (its name starts with `<T> `), never by index, so a human
reordering windows cannot redirect a send. tmux is the first backend; the interface stays small
so another backend can replace it. `close` removes the window, which ends the idle agent in it; it is only called after a clean `build-cleanup`.
"""
from __future__ import annotations

import re
import subprocess
import time

SESSION = "autopilot"
BUSY = re.compile(r"esc to interrupt", re.I)
READY = re.compile(r"bypass permissions on|\? for shortcuts|accept edits on|plan mode on|auto mode on", re.I)


class Tmux:
    def __init__(self, session: str = SESSION, tmux: str = "tmux"):
        self.session, self.tmux = session, tmux

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([self.tmux, *args], capture_output=True, text=True)

    def _windows(self) -> list[dict]:
        p = self._run("list-windows", "-t", self.session, "-F",
                      "#{window_id}\t#{window_name}\t#{pane_current_path}\t#{pane_dead}")
        if p.returncode:
            return []
        rows = [l.split("\t") for l in p.stdout.splitlines()]
        return [{"id": i, "name": n, "cwd": c, "dead": d == "1"} for i, n, c, d in rows]

    def _find(self, ticket: str) -> dict | None:
        return next((w for w in self._windows() if w["name"].split(" ")[0] == ticket), None)

    def start(self, ticket: str, label: str, cwd: str, cmd: str) -> str:
        """Open a window named `<T> · label` in `cwd` running `cmd`. Returns the window name."""
        name = f"{ticket} · {label}"[:60]
        if self._find(ticket):
            raise RuntimeError(f"a window for {ticket} already exists")
        if self._run("has-session", "-t", self.session).returncode:
            p = self._run("new-session", "-d", "-s", self.session, "-n", name, "-c", cwd, cmd)
        else:
            p = self._run("new-window", "-t", self.session, "-n", name, "-c", cwd, cmd)
        if p.returncode:
            raise RuntimeError(p.stderr.strip())
        self._run("set-option", "-t", self.session, "remain-on-exit", "on")
        return name

    def cwd(self, ticket: str) -> str | None:
        w = self._find(ticket)
        return w["cwd"] if w else None

    def status(self, ticket: str) -> str:
        """missing | dead | busy | idle"""
        w = self._find(ticket)
        if not w:
            return "missing"
        if w["dead"]:
            return "dead"
        return "busy" if BUSY.search(self.read(ticket, 15)) else "idle"

    def wait_ready(self, ticket: str, timeout: float = 90) -> bool:
        """True once the agent shows its input prompt. A trust or warning dialog is not ready: the owner answers those."""
        end = time.time() + timeout
        while time.time() < end:
            if READY.search(self.read(ticket, 15)) and not re.search(r"Enter to confirm", self.read(ticket, 15)):
                return True
            time.sleep(1)
        return False

    def send(self, ticket: str, text: str) -> None:
        w = self._find(ticket)
        if not w:
            raise RuntimeError(f"no window for {ticket}")
        self._run("send-keys", "-t", w["id"], "-l", text)
        self._run("send-keys", "-t", w["id"], "Enter")

    def read(self, ticket: str, lines: int = 80) -> str:
        w = self._find(ticket)
        return self._run("capture-pane", "-t", w["id"], "-p", "-S", f"-{lines}").stdout if w else ""

    def close(self, ticket: str) -> None:
        w = self._find(ticket)
        if w:
            self._run("kill-window", "-t", w["id"])
