"""Run lock with an owner and --take-over (JAC-6 gap closure ticket 11)."""
import datetime as dt
import json
import os
import shlex
import subprocess
import sys
import time
import unittest

from support import CONFIG, HARNESS, Repo

SESSION_ENVS = ("HARNESS_SESSION", "HARNESS_API_SESSION", "CLAUDE_SESSION_ID", "CLAUDE_PID")


class ShellSession:
    """A long-lived stand-in for a session. Each command is a bash that exits."""

    def __init__(self, cwd, env):
        script = (
            "import subprocess, sys\n"
            "while True:\n"
            "    line = sys.stdin.readline()\n"
            "    if not line:\n"
            "        break\n"
            "    line = line.rstrip('\\n')\n"
            "    if line == 'QUIT':\n"
            "        break\n"
            "    proc = subprocess.run(['bash', '-c', line])\n"
            "    print(f'__EXIT__ {proc.returncode}', flush=True)\n"
        )
        self.proc = subprocess.Popen(
            [sys.executable, "-c", script],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, cwd=cwd, env=env,
        )

    def run(self, command: str) -> tuple[int, str]:
        # `; exit` keeps bash as the parent. A lone command would be exec'd, and the
        # session process would become the shell pid that this test needs to see die.
        self.proc.stdin.write(command + "; exit $?\n")
        self.proc.stdin.flush()
        chunks = []
        while True:
            line = self.proc.stdout.readline()
            if line.startswith("__EXIT__ "):
                return int(line.split()[1]), "".join(chunks)
            if not line:
                raise AssertionError(f"session died: {''.join(chunks)}")
            chunks.append(line)

    def close(self):
        if self.proc.poll() is None:
            try:
                self.proc.stdin.write("QUIT\n")
                self.proc.stdin.flush()
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()
                self.proc.wait()
        for stream in (self.proc.stdin, self.proc.stdout):
            if stream is not None:
                stream.close()


def process_started(pid: int) -> str:
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    proc = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, env=env)
    return proc.stdout.strip()


def iso_minutes_ago(minutes: int) -> str:
    return (dt.datetime.now().astimezone() - dt.timedelta(minutes=minutes)).isoformat(timespec="seconds")


class RunLock(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        for name in SESSION_ENVS:
            self.r.env.pop(name, None)
        self.holders = []
        self.sessions = []

    def tearDown(self):
        for proc in self.holders:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        for session in self.sessions:
            session.close()

    def session(self, env=None) -> ShellSession:
        live = ShellSession(self.r.main, env or self.r.env)
        self.sessions.append(live)
        return live

    def command(self, *args: str) -> str:
        return " ".join(shlex.quote(part) for part in [sys.executable, str(HARNESS), *args])

    def field(self, text: str, name: str) -> str:
        prefix = f"{name}: "
        return next(line[len(prefix):] for line in text.splitlines() if line.startswith(prefix))

    def start(self):
        code, out = self.r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        return out

    def live_pid(self) -> tuple[subprocess.Popen, str]:
        proc = subprocess.Popen(["sleep", "120"])
        self.holders.append(proc)
        return proc, process_started(proc.pid)

    def plant(self, pid: int, started: str, heartbeat: str, session: str = "") -> None:
        lines = [f"pid: {pid}", f"started: {started}", f"heartbeat: {heartbeat}"]
        if session:
            lines.append(f"session: {session}")
        (self.r.run_dir / ".lock").write_text("\n".join(lines) + "\n")

    def lock_text(self) -> str:
        return (self.r.run_dir / ".lock").read_text()

    def journal(self) -> str:
        return (self.r.run_dir / "journal.md").read_text()

    def test_second_init_names_the_live_holder(self):
        self.start()
        proc, started = self.live_pid()
        self.plant(proc.pid, started, iso_minutes_ago(1), session="other-session")
        before = self.lock_text()
        code, out = self.r.h("init", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn(str(proc.pid), out)
        self.assertIn("other-session", out)
        self.assertIn("--take-over", out)
        self.assertNotIn(str(proc.pid), self.journal())
        self.assertEqual(self.lock_text(), before)

    def test_heartbeat_under_30_minutes_is_still_live(self):
        self.start()
        proc, started = self.live_pid()
        self.plant(proc.pid, started, iso_minutes_ago(29))
        code, out = self.r.h("init", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn(str(proc.pid), out)
        self.assertIn("--take-over", out)

    def test_take_over_journals_old_and_new_holder(self):
        self.start()
        proc, started = self.live_pid()
        self.plant(proc.pid, started, iso_minutes_ago(1), session="other-session")
        code, out = self.r.h("init", "ABC-1", "--take-over")
        self.assertEqual(code, 0, out)
        self.assertIn("RESUME ABC-1", out)
        journal = self.journal()
        self.assertIn(f"pid {proc.pid}", journal)
        self.assertIn(f"pid {os.getpid()}", journal)
        self.assertIn("--take-over", journal)
        text = self.lock_text()
        self.assertIn(f"pid: {os.getpid()}", text)
        self.assertIn(process_started(os.getpid()), text)
        self.assertNotIn("other-session", text)

    def test_dead_pid_is_replaced_and_journaled(self):
        self.start()
        proc = subprocess.Popen(["sleep", "120"])
        pid, started = proc.pid, process_started(proc.pid)
        proc.kill()
        proc.wait()
        self.plant(pid, started, iso_minutes_ago(1))
        code, out = self.r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("RESUME ABC-1", out)
        journal = self.journal()
        self.assertIn(f"pid {pid}", journal)
        self.assertIn(f"pid {os.getpid()}", journal)
        self.assertIn("stale", journal)
        self.assertIn(f"pid: {os.getpid()}", self.lock_text())

    def test_old_heartbeat_is_replaced_and_journaled(self):
        self.start()
        proc, started = self.live_pid()
        self.plant(proc.pid, started, iso_minutes_ago(31))
        code, out = self.r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        journal = self.journal()
        self.assertIn(f"pid {proc.pid}", journal)
        self.assertIn(f"pid {os.getpid()}", journal)
        self.assertIn("heartbeat older than 30 minutes", journal)
        self.assertIn(f"pid: {os.getpid()}", self.lock_text())

    def test_different_start_time_is_replaced_and_journaled(self):
        self.start()
        proc, _started = self.live_pid()
        self.plant(proc.pid, "not-this-process", iso_minutes_ago(1))
        code, out = self.r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        journal = self.journal()
        self.assertIn(f"pid {proc.pid}", journal)
        self.assertIn(f"pid {os.getpid()}", journal)
        self.assertIn("stale", journal)

    def test_holder_is_pid_and_start_time_without_a_session_id(self):
        self.start()
        text = self.lock_text()
        self.assertIn(f"pid: {os.getpid()}", text)
        self.assertIn(f"started: {process_started(os.getpid())}", text)
        self.assertIn("heartbeat:", text)
        self.assertNotIn("session:", text)
        code, out = self.r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("RESUME ABC-1", out)

    def test_session_id_is_recorded_when_present(self):
        self.r.env["HARNESS_SESSION"] = "desk-1"
        self.start()
        self.assertIn("session: desk-1", self.lock_text())
        self.assertIn(f"pid: {os.getpid()}", self.lock_text())
        self.r.env.pop("HARNESS_SESSION")
        self.r.env["CLAUDE_SESSION_ID"] = "claude-9"
        code, out = self.r.h("state", "ABC-1")
        self.assertEqual(code, 0, out)
        text = self.lock_text()
        self.assertIn("session: claude-9", text)
        self.assertNotIn("desk-1", text)

    def test_holder_command_refreshes_the_heartbeat(self):
        self.start()
        old = iso_minutes_ago(5)
        text = self.lock_text()
        self.assertIn("heartbeat:", text)
        updated = []
        for line in text.splitlines():
            updated.append(f"heartbeat: {old}" if line.startswith("heartbeat:") else line)
        (self.r.run_dir / ".lock").write_text("\n".join(updated) + "\n")
        code, out = self.r.h("state", "ABC-1")
        self.assertEqual(code, 0, out)
        heartbeat = next(line for line in self.lock_text().splitlines() if line.startswith("heartbeat:"))
        self.assertNotEqual(heartbeat, f"heartbeat: {old}")
        self.assertIn(f"pid: {os.getpid()}", self.lock_text())

    def test_other_holder_command_does_not_refresh_the_heartbeat(self):
        self.start()
        proc, started = self.live_pid()
        old = iso_minutes_ago(5)
        self.plant(proc.pid, started, old, session="other-session")
        code, out = self.r.h("note", "ABC-1", "found", "looked around")
        self.assertEqual(code, 0, out)
        text = self.lock_text()
        self.assertIn(f"pid: {proc.pid}", text)
        self.assertIn(f"heartbeat: {old}", text)
        self.assertIn("session: other-session", text)

    def test_take_over_is_refused_on_an_unattended_run(self):
        self.start()
        proc, started = self.live_pid()
        self.plant(proc.pid, started, iso_minutes_ago(1))
        before, journal = self.lock_text(), self.journal()
        code, out = self.r.h("init", "ABC-1", "--take-over", "--unattended")
        self.assertEqual(code, 2, out)
        self.assertIn("unattended", out)
        self.assertEqual(self.lock_text(), before)
        self.assertEqual(self.journal(), journal)

    def test_exited_shell_keeps_the_session_and_a_second_session_is_refused(self):
        session = self.session()
        code, out = session.run(self.command("init", "ABC-1"))
        self.assertEqual(code, 0, out)
        self.assertIn("NEW ABC-1", out)
        text = self.lock_text()
        self.assertIn(f"session_pid: {session.proc.pid}", text)
        shell = int(self.field(text, "pid"))
        self.assertNotEqual(shell, session.proc.pid)
        self.assertEqual(process_started(shell), "")
        code, out = session.run(self.command("init", "ABC-1"))
        self.assertEqual(code, 0, out)
        self.assertIn("RESUME ABC-1", out)
        self.assertNotIn("stale", self.journal())
        other = self.session()
        code, out = other.run(self.command("init", "ABC-1"))
        self.assertEqual(code, 1, out)
        self.assertIn(str(session.proc.pid), out)
        self.assertIn("--take-over", out)
        self.assertNotIn("stale", self.journal())

    def test_dead_session_is_replaced_and_journaled(self):
        session = self.session()
        code, out = session.run(self.command("init", "ABC-1"))
        self.assertEqual(code, 0, out)
        pid = session.proc.pid
        session.proc.kill()
        session.proc.wait()
        other = self.session()
        code, out = other.run(self.command("init", "ABC-1"))
        self.assertEqual(code, 0, out)
        self.assertIn("RESUME ABC-1", out)
        journal = self.journal()
        self.assertIn("stale", journal)
        self.assertIn(f"pid {pid}", journal)
        self.assertIn(f"session_pid: {other.proc.pid}", self.lock_text())

    def test_claude_pid_is_the_session_when_it_is_set(self):
        proc, _started = self.live_pid()
        env = {**self.r.env, "CLAUDE_PID": str(proc.pid)}
        session = self.session(env)
        code, out = session.run(self.command("init", "ABC-1"))
        self.assertEqual(code, 0, out)
        text = self.lock_text()
        self.assertIn(f"session_pid: {proc.pid}", text)
        self.assertNotIn(f"session_pid: {session.proc.pid}", text)
        other = self.session()
        code, out = other.run(self.command("init", "ABC-1"))
        self.assertEqual(code, 1, out)
        self.assertIn(str(proc.pid), out)

    def test_a_long_command_refreshes_the_heartbeat_while_it_runs(self):
        self.start()
        old = iso_minutes_ago(31)
        marker = self.r.run_dir / "beat-marker"
        lock = str(self.r.run_dir / ".lock")
        script = (
            "from pathlib import Path\n"
            f"p = Path({lock!r})\n"
            "lines = []\n"
            "for line in p.read_text().splitlines():\n"
            f"    lines.append('heartbeat: {old}' if line.startswith('heartbeat:') else line)\n"
            "p.write_text('\\n'.join(lines) + '\\n')\n"
            f"Path({str(marker)!r}).write_text('ready')\n"
            "import time\n"
            "time.sleep(8)\n"
            "print('Ran 1 tests')\n"
        )
        cmd = "python3 -c " + shlex.quote(script)
        (self.r.main / ".harness" / "config.toml").write_text(CONFIG.replace("{test}", json.dumps(cmd)))
        env = {**self.r.env, "HARNESS_HEARTBEAT_SECONDS": "1"}
        proc = subprocess.Popen(
            [sys.executable, str(HARNESS), "checks", "ABC-1"],
            cwd=self.r.main, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        self.holders.append(proc)
        deadline = time.time() + 10
        while time.time() < deadline and not marker.exists():
            if proc.poll() is not None:
                out = proc.stdout.read()
                self.fail(f"checks ended before the marker: {out}")
            time.sleep(0.05)
        self.assertTrue(marker.exists(), "the check never rewrote the heartbeat")
        fresh = False
        deadline = time.time() + 8
        while time.time() < deadline:
            if f"heartbeat: {old}" not in self.lock_text():
                fresh = True
                break
            self.assertIsNone(proc.poll(), "checks ended before the heartbeat moved")
            time.sleep(0.1)
        self.assertTrue(fresh, self.lock_text())
        self.assertIsNone(proc.poll())
        out, _ = proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 0, out)
        self.assertNotIn(f"heartbeat: {old}", self.lock_text())
