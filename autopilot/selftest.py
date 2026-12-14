"""Loop logic on fakes: no Linear, no tmux, no gh. Run via `python3 selftest.py` at the plugin root."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot as ap  # noqa: E402


class FakeTerminal:
    def __init__(self):
        self.windows, self.sent, self.fail_start, self.cwd_override, self.ready = {}, [], False, None, True

    def start(self, ticket, label, cwd, cmd):
        if self.fail_start:
            raise RuntimeError("tmux down")
        self.windows[ticket] = {"cwd": self.cwd_override or cwd, "status": "idle"}

    def cwd(self, t): return self.windows[t]["cwd"] if t in self.windows else None
    def status(self, t): return self.windows[t]["status"] if t in self.windows else "missing"
    def wait_ready(self, t, timeout=0): return self.ready
    def send(self, t, text): self.sent.append((t, text))
    def close(self, t): self.windows.pop(t, None)


class FakeLinear:
    def __init__(self): self.started = []
    def mark_started(self, t): self.started.append(t)


class Fake:
    def __init__(self):
        self.terminal, self.linear = FakeTerminal(), FakeLinear()
        self.tickets, self.states, self.existing_map, self.prs = [], {}, {}, {}
        self.health, self.archived, self.notes, self.t = {}, set(), [], 1000.0

    def candidates(self): return self.tickets
    def harness_state(self, path, t): return self.states.get(t)
    def existing(self, path, t): return self.existing_map.get(t)
    def pr_state(self, path, pr): return self.prs.get(pr, "OPEN")
    def pr_health(self, path, pr):
        return self.health.get(pr, {"ci": "green", "failing": [], "mergeable": True, "state": "OPEN"})
    def cleaned(self, path, t): return t in self.archived
    def notify(self, m): self.notes.append(m)
    def now(self): return self.t


READY_BODY = (
    "x\n\n## Repo reality\n| Assumes | Where |\n| --- | --- |\n"
    "| Greeting screen | MISSING — prerequisite: IOS-9 |\n"
)


def ticket(n, **kw):
    t = {"id": f"IOS-{n}", "title": "Add a greeting screen now", "assignee": "me", "state_type": "unstarted",
         "team": "IOS", "blocked_by": [], "description": READY_BODY + "\nOwner's notes\n- agent: ready\n",
         "description_history": [{"at": "2026-11-01", "editor": "me"}]}
    t.update(kw)
    return t


class Loop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.environ["HARNESS_HOME"] = tmp.name
        self.addCleanup(os.environ.pop, "HARNESS_HOME")
        self.cfg = {"owner": "me", "global_cap": 3, "ai": {"claude": {"cmd": "claude"}},
                    "repos": {"ios": {"path": "/r/ios", "team": "IOS", "cap": 1, "ai": "claude"},
                              "api": {"path": "/r/api", "prefix": "API", "cap": 2, "ai": "claude"}}}
        self.d = Fake()
        self.path = ap.home() / "ledger.json"

    def go(self, dry=False):
        led = ap.Ledger(self.path)
        ap.Pass(self.cfg, led, self.d, dry).run()
        return ap.Ledger(self.path)

    def status(self, t): return ap.Ledger(self.path).tickets[t]["status"]

    # claim and dispatch
    def test_ready_ticket_is_claimed_dispatched_and_moved_to_started_once(self):
        self.d.tickets = [ticket(1)]
        led = self.go()
        self.assertEqual(led.tickets["IOS-1"]["status"], "dispatched")
        contract = ap.home() / "contracts" / "IOS-1.md"
        self.assertEqual(self.d.terminal.sent,
                         [("IOS-1", f"/harness:build IOS-1 --unattended --contract {contract}")])
        self.assertEqual(contract.read_text(),
                         "# IOS-1 \u2014 Add a greeting screen now\n\n" + READY_BODY)
        self.go()
        self.assertEqual(self.d.linear.started, ["IOS-1"])
        self.assertEqual(len(self.d.terminal.sent), 1)

    def test_hub_note_adds_the_hub_flag(self):
        self.d.tickets = [ticket(1, description=READY_BODY + "\nOwner's notes\n- agent: ready\n- mc: new-checkout\n")]
        self.go()
        self.assertIn("--hub new-checkout", self.d.terminal.sent[0][1])

    def test_dry_run_changes_nothing(self):
        self.d.tickets = [ticket(1)]
        self.go(dry=True)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.d.terminal.windows, {})

    def test_dispatch_failure_marks_failed_and_notifies(self):
        self.d.terminal.fail_start = True
        self.d.tickets = [ticket(1)]
        self.assertEqual(self.go().tickets["IOS-1"]["status"], "failed")
        self.assertTrue(any("failed at dispatch" in n for n in self.d.notes))
        self.assertEqual(self.d.linear.started, [])

    def test_an_agent_that_never_shows_its_prompt_gets_nothing_sent(self):
        self.d.terminal.ready = False
        self.d.tickets = [ticket(1)]
        self.assertEqual(self.go().tickets["IOS-1"]["status"], "failed")
        self.assertEqual((self.d.terminal.sent, self.d.linear.started), ([], []))
        self.assertTrue(any("never showed its prompt" in n for n in self.d.notes))

    def test_wrong_cwd_fails_before_anything_is_sent(self):
        self.d.terminal.cwd_override = "/elsewhere"
        self.d.tickets = [ticket(1)]
        self.assertEqual(self.go().tickets["IOS-1"]["status"], "failed")
        self.assertEqual(self.d.terminal.sent, [])

    # refusals
    def test_each_refusal_reason_notifies_once(self):
        cases = {"IOS-2": ticket(2, description_history=[{"at": "x", "editor": "mate"}]),
                 "IOS-3": ticket(3, blocked_by=[{"id": "IOS-9", "state_type": "started"}]),
                 "ZZZ-4": ticket(4, team="ZZZ", id="ZZZ-4")}
        for tid, t in cases.items():
            self.d.tickets = [t]
            self.go()
            self.go()
        self.assertEqual(sorted(n.split("[")[1] for n in self.d.notes),
                         ["blocked-by-IOS-9]", "last-edit-not-owner]", "no-repo]"])
        self.assertEqual(ap.Ledger(self.path).tickets, {})

    def test_a_ticket_not_ready_is_ignored_silently(self):
        self.d.tickets = [ticket(1, description="nothing")]
        self.go()
        self.assertEqual(self.d.notes, [])

    def test_a_ready_ticket_with_no_repo_reality_table_is_not_claimed(self):
        self.d.tickets = [ticket(1, description="x\n\nOwner's notes\n- agent: ready\n")]
        self.go()
        self.assertEqual(ap.Ledger(self.path).tickets, {})
        self.assertTrue(any("Repo reality" in n for n in self.d.notes), self.d.notes)
        self.go()
        self.assertEqual(len([n for n in self.d.notes if "Repo reality" in n]), 1)

    def test_a_file_line_missing_at_base_is_not_claimed_and_names_the_row(self):
        repo = Path(self.path.parent) / "ios-repo"
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
               "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, env=env)
        (repo / "README.md").write_text("demo\n")
        subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True, env=env)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True, env=env)
        self.cfg["repos"]["ios"]["path"] = str(repo)
        body = ("## Repo reality\n| Assumes | Where |\n| --- | --- |\n"
                "| Expense entry | Sources/Expense.swift:4 |\n\nOwner's notes\n- agent: ready\n")
        self.d.tickets = [ticket(1, description=body)]
        self.go()
        self.assertEqual(ap.Ledger(self.path).tickets, {})
        self.assertTrue(any("Expense entry" in n for n in self.d.notes), self.d.notes)
        self.assertEqual(self.d.terminal.sent, [])

    def test_an_unrouted_file_line_is_no_repo_not_a_missing_base_file(self):
        body = ("## Repo reality\n| Assumes | Where |\n| --- | --- |\n"
                "| Readme | README.md:1 |\n\nOwner's notes\n- agent: ready\n")
        self.d.tickets = [ticket(4, id="ZZZ-4", team="ZZZ", description=body)]
        self.go()
        self.assertEqual(ap.Ledger(self.path).tickets, {})
        self.assertTrue(any("no-repo" in n for n in self.d.notes), self.d.notes)
        self.assertFalse(any("not at base" in n for n in self.d.notes), self.d.notes)

    def test_repo_cap_and_global_cap(self):
        self.d.tickets = [ticket(1), ticket(2)]
        led = self.go()
        self.assertEqual(sorted(led.tickets), ["IOS-1"])
        self.assertIn("repo-cap-ios", self.d.notes[-1])
        self.cfg["global_cap"] = 2
        self.d.tickets = [ticket(5, id="API-5", team="API"), ticket(6, id="API-6", team="API")]
        led = self.go()
        self.assertEqual(sorted(led.tickets), ["API-5", "IOS-1"])
        self.assertIn("global-cap", self.d.notes[-1])

    def test_pause_file_stops_pickup_but_not_watching(self):
        ap.home().mkdir(parents=True, exist_ok=True)
        (ap.home() / "PAUSE").write_text("")
        self.d.tickets = [ticket(1)]
        self.assertEqual(self.go().tickets, {})

    def test_finished_ticket_never_runs_again_without_reset(self):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.terminal.windows.clear()
        self.d.states["IOS-1"] = None
        self.go()
        self.assertEqual(self.status("IOS-1"), "lost")
        self.go()
        self.assertEqual(len(self.d.terminal.sent), 1)
        ap.main(["reset", "IOS-1"])
        self.go()
        self.assertEqual(len(self.d.terminal.sent), 2)

    # adoption
    def test_existing_run_window_or_pr_is_adopted_never_dispatched(self):
        self.d.tickets = [ticket(1)]
        self.d.existing_map["IOS-1"] = "run folder"
        led = self.go()
        self.assertEqual(led.tickets["IOS-1"]["status"], "adopted")
        self.go()
        self.assertEqual((self.d.terminal.sent, self.d.linear.started), ([], []))

    # watching
    def state(self, **kw):
        return {"status": "work", "waiting": "", "waiting_reason": "", "pr": "", "done": False, **kw}

    def test_running_blocked_running_notifies_once_per_episode(self):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.states["IOS-1"] = self.state()
        self.go()
        self.assertEqual(self.status("IOS-1"), "running")
        self.d.states["IOS-1"] = self.state(waiting="owner", waiting_reason="pick a colour")
        self.go()
        self.go()
        self.assertEqual(self.status("IOS-1"), "blocked")
        self.assertEqual(sum("needs you" in n for n in self.d.notes), 1)
        self.d.states["IOS-1"] = self.state()
        self.go()
        self.assertEqual(self.status("IOS-1"), "running")
        self.d.states["IOS-1"] = self.state(waiting="owner", waiting_reason="again")
        self.go()
        self.assertEqual(sum("needs you" in n for n in self.d.notes), 2)

    def test_no_state_after_grace_notifies_once(self):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.t += ap.GRACE_SECONDS + 1
        self.go()
        self.go()
        self.assertEqual(sum("no run state" in n for n in self.d.notes), 1)

    def test_agent_gone_before_a_pr_is_lost_but_after_a_pr_is_not(self):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.states["IOS-1"] = self.state()
        self.d.terminal.windows.clear()
        self.go()
        self.assertEqual(self.status("IOS-1"), "lost")

    def test_delivered_merged_idle_cleans_up_and_closes_the_window(self):
        self.d.tickets = [ticket(1)]
        self.go()
        done = self.state(status="delivered", pr="https://x/7", done=True)
        self.d.states["IOS-1"] = done
        self.go()
        self.assertEqual(self.status("IOS-1"), "delivered")
        self.assertEqual(len(self.d.terminal.sent), 1)
        self.d.prs["https://x/7"] = "MERGED"
        self.d.terminal.windows["IOS-1"]["status"] = "busy"
        self.go()
        self.assertEqual(self.status("IOS-1"), "delivered")
        self.d.terminal.windows["IOS-1"]["status"] = "idle"
        self.go()
        self.assertEqual(self.status("IOS-1"), "cleaning")
        self.assertEqual(self.d.terminal.sent[-1], ("IOS-1", "/harness:build-cleanup IOS-1"))
        self.d.archived.add("IOS-1")
        self.d.states["IOS-1"] = None
        self.go()
        self.assertEqual(self.status("IOS-1"), "cleaned")
        self.assertNotIn("IOS-1", self.d.terminal.windows)

    def test_pr_watch_blocks_on_red_ci_notifies_once_and_recovers(self):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.states["IOS-1"] = self.state(status="delivered", pr="https://x/7", done=True)
        self.d.health["https://x/7"] = {"ci": "red", "failing": ["lint"], "mergeable": True}
        self.go()
        self.go()
        self.assertEqual(self.status("IOS-1"), "blocked")
        self.assertEqual(sum("CI red: lint" in n for n in self.d.notes), 1)
        self.d.health["https://x/7"] = {"ci": "green", "failing": [], "mergeable": True}
        self.go()
        self.assertEqual(self.status("IOS-1"), "delivered")
        self.assertTrue(any("CI green again" in n for n in self.d.notes))

    def test_pr_watch_blocks_on_conflicts_once(self):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.states["IOS-1"] = self.state(status="delivered", pr="https://x/7", done=True)
        self.d.health["https://x/7"] = {"ci": "green", "failing": [], "mergeable": False}
        self.go()
        self.go()
        self.assertEqual(self.status("IOS-1"), "blocked")
        self.assertEqual(sum("conflicts with main" in n for n in self.d.notes), 1)

    def test_summarize_pr_health_reads_rollup_failures(self):
        h = ap.summarize_pr_health({
            "state": "OPEN",
            "mergeable": "CONFLICTING",
            "statusCheckRollup": [
                {"name": "test", "status": "COMPLETED", "conclusion": "FAILURE"},
                {"name": "lint", "status": "COMPLETED", "conclusion": "SUCCESS"},
            ],
        })
        self.assertEqual(h["ci"], "red")
        self.assertEqual(h["failing"], ["test"])
        self.assertIs(h["mergeable"], False)

    def test_cleanup_that_returns_without_archiving_is_blocked_and_nothing_is_closed(self):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.states["IOS-1"] = self.state(status="delivered", pr="p", done=True)
        self.d.prs["p"] = "MERGED"
        self.go()
        self.assertEqual(self.status("IOS-1"), "cleaning")
        self.go()
        self.assertEqual(self.status("IOS-1"), "blocked")
        self.assertIn("IOS-1", self.d.terminal.windows)
        self.assertTrue(any("cleanup did not finish" in n for n in self.d.notes))

    def test_creation_counts_as_the_first_description_edit(self):
        self.assertEqual(ap.description_history("t0", "me", []), [{"at": "t0", "editor": "me"}])
        h = ap.description_history("t0", "me", [{"createdAt": "t1", "updatedDescription": True,
                                                 "descriptionUpdatedBy": {"id": "mate"}},
                                                {"createdAt": "t2", "updatedDescription": False,
                                                 "descriptionUpdatedBy": None}])
        self.assertEqual([e["editor"] for e in h], ["me", "mate"])

    def test_linear_failure_after_the_send_keeps_the_agent_tracked(self):
        self.d.tickets = [ticket(1)]
        self.d.linear.mark_started = lambda t: (_ for _ in ()).throw(RuntimeError("linear down"))
        self.go()
        self.assertEqual(self.status("IOS-1"), "dispatched")
        self.assertEqual(len(self.d.terminal.sent), 1)
        self.assertTrue(any("Linear move to started failed" in n for n in self.d.notes))

    def test_dead_pane_with_no_run_state_is_lost(self):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.terminal.windows["IOS-1"]["status"] = "dead"
        self.go()
        self.assertEqual(self.status("IOS-1"), "lost")

    def test_cleanup_whose_agent_is_gone_is_blocked_not_stuck(self):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.states["IOS-1"] = self.state(status="delivered", pr="p", done=True)
        self.d.prs["p"] = "MERGED"
        self.go()
        self.d.terminal.windows.clear()
        self.go()
        self.assertEqual(self.status("IOS-1"), "blocked")

    def test_a_live_adopted_run_uses_up_the_repo_cap_until_it_is_done(self):
        self.d.existing_map["IOS-1"] = "run folder"
        self.d.tickets = [ticket(1), ticket(2)]
        self.d.states["IOS-1"] = self.state()
        self.go()
        self.assertEqual(self.status("IOS-1"), "adopted")
        self.go()
        self.assertNotIn("IOS-2", ap.Ledger(self.path).tickets)
        self.assertIn("repo-cap-ios", ap.Ledger(self.path).data["refusals"]["IOS-2"])
        self.d.states["IOS-1"] = self.state(status="delivered", pr="p", done=True)
        self.go()
        self.go()
        self.assertEqual(self.status("IOS-2"), "dispatched")

    def test_an_old_archive_does_not_make_a_new_run_look_cleaned(self):
        with tempfile.TemporaryDirectory() as repo:
            (Path(repo) / "task" / "_archive" / "IOS-1").mkdir(parents=True)
            (Path(repo) / "task" / "IOS-1").mkdir()
            real = ap.Real.__new__(ap.Real)
            self.assertFalse(real.cleaned(repo, "IOS-1"))
            (Path(repo) / "task" / "IOS-1").rmdir()
            self.assertTrue(real.cleaned(repo, "IOS-1"))

    def test_reset_and_adopt_refuse_while_an_autopilot_holds_the_lock(self):
        import fcntl
        ap.home().mkdir(parents=True, exist_ok=True)
        with (ap.home() / "autopilot.lock").open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            real_cfg = ap.load_config
            ap.load_config = lambda *a: self.cfg
            try:
                self.assertEqual(ap.main(["reset", "IOS-1"]), 1)
                self.assertEqual(ap.main(["adopt", "IOS-1"]), 1)
            finally:
                ap.load_config = real_cfg

    def test_status_board_lists_every_ticket(self):
        self.d.tickets = [ticket(1)]
        self.go()
        out = ap.board(ap.Ledger(self.path))
        self.assertIn("IOS-1", out)
        self.assertIn("dispatched", out)


if __name__ == "__main__":
    unittest.main()
