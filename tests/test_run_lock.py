"""Run lock with an owner and --take-over (JAC-6 gap closure ticket 11)."""
import datetime as dt
import os
import subprocess
import unittest

from support import Repo

SESSION_ENVS = ("HARNESS_SESSION", "HARNESS_API_SESSION", "CLAUDE_SESSION_ID")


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

    def tearDown(self):
        for proc in self.holders:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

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
        code, out = self.r.h("init", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn(str(proc.pid), out)
        self.assertIn("other-session", out)
        self.assertIn("--take-over", out)
        self.assertNotIn(str(proc.pid), self.journal())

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
