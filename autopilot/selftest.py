"""Loop logic on fakes: no Jira, no tmux, no gh. Run via `python3 selftest.py` at the plugin root."""
import contextlib
import gc
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import time
import urllib.error
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot as ap  # noqa: E402
import owner_token  # noqa: E402
import verification  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import fake_jira as fj  # noqa: E402
import test_verifier_reviews as reviews  # noqa: E402
from support import AGENT_ENVS, Repo, asks_again, racing  # noqa: E402
from test_investigate import BUG, CONTRACT, DIAGNOSIS, ENDINGS  # noqa: E402


class Killed(BaseException):
    """Ends a pass as a dead process would: nothing after it runs, and no `except Exception` sees it."""


class FakeTerminal:
    def __init__(self):
        self.windows, self.sent, self.fail_start, self.cwd_override, self.ready = {}, [], False, None, True
        self.started, self.closed, self.die_at = [], [], None  # die_at: the pass is killed before or after a send
        self.goes_at_send = False  # the window is closed after the pass has seen it, and before it types

    def start(self, ticket, label, cwd, cmd):
        if self.fail_start:
            raise RuntimeError("tmux down")
        if ticket in self.windows:
            raise RuntimeError(f"a window for {ticket} already exists")
        self.started.append(ticket)
        self.windows[ticket] = {"cwd": self.cwd_override or cwd, "status": "idle"}

    def cwd(self, t): return self.windows[t]["cwd"] if t in self.windows else None
    def status(self, t): return self.windows[t]["status"] if t in self.windows else "missing"
    def wait_ready(self, t, timeout=0):
        if self.die_at == "prompt":
            raise Killed
        return self.ready

    def send(self, t, text):
        if self.die_at == "before send":
            raise Killed
        if self.goes_at_send:
            self.windows.pop(t, None)
        if t not in self.windows:  # as the real one does
            raise RuntimeError(f"no window for {t}")
        self.sent.append((t, text))
        if self.die_at == "after send":
            raise Killed

    def close(self, t):
        self.closed.append(t)
        self.windows.pop(t, None)


class FakeTracker:
    def __init__(self): self.started = []
    def mark_started(self, t): self.started.append(t)


class Fake:
    def __init__(self):
        self.terminal, self.tracker = FakeTerminal(), FakeTracker()
        self.tickets, self.states, self.existing_map, self.prs = [], {}, {}, {}
        self.others, self.tracker_reads = [], []  # tickets a pass's own query does not list; what the tracker was asked
        self.archived, self.notes, self.t = set(), [], 1000.0
        self.heads, self.found, self.verified = {}, {}, []  # PR heads, stored Verifications, Verifier runs
        self.verdict = {"result": "pass", "problems": []}   # what the next Verifier run stores; None stores nothing
        self.approved = {}  # contracts signed at pickup: (repo, text, what terminals had been sent by then)
        self.new_runs = []  # (repo, ticket) of each claim for a run that starts new, with what was sent by then
        self.used = {}  # when a session last held the run
        self.sends_back = {}  # what a failing Verifier run writes into the run's own state
        self.health, self.health_reads = {}, []  # what differs from a green PR; None: GitHub cannot be read
        self.tokens, self.token_reads = {}, []  # what each run has used; none here is "unknown"
        self.reviewed, self.verify_costs = {}, 0  # what the Verifier's reviews of each ticket used; what its next run adds
        self.waits, self.refuses_wait = [], ""  # owner waits recorded through the harness, and why it refuses one
        self.asks_meanwhile = {}  # what the run writes into its own state while its tokens are counted
        self.tracker_fails, self.no_folder = None, set()  # what reading the tracker raises; repo paths that are not there
        self.config_problems, self.config_reads = {}, []  # why the Verifier would refuse a repo's config; what was asked
        # The finished runs with a Scorecard, as (kind, tokens) or as tokens of no known kind, or why they cannot be read.
        self.finished, self.card_reads = [], []
        self.scorecards = {}  # every Scorecard of a repo, by the name of its folder, or why they cannot be read

    def candidates(self):
        self.tracker_reads.append("all")
        if self.tracker_fails:
            raise self.tracker_fails
        return self.tickets

    def candidate(self, t):
        self.tracker_reads.append(t)
        if self.tracker_fails:
            raise self.tracker_fails
        return next((found for found in self.tickets + self.others if found["id"] == t), None)

    def has_folder(self, path): return path not in self.no_folder

    def config_problem(self, path):
        self.config_reads.append(path)
        return self.config_problems.get(path, "")

    def harness_state(self, path, t):
        if path in self.no_folder:  # as a command does whose working folder is not there
            raise FileNotFoundError(path)
        return self.states.get(t)

    def run_used_at(self, path, t): return self.used.get(t, 0)
    def existing(self, path, t, skip=frozenset()):
        found = [self.existing_map.get(t), "run folder" if self.states.get(t) else None,
                 "terminal window" if self.terminal.status(t) != "missing" else None]
        return next((f for f in found if f and f not in skip), None)

    def pr_state(self, path, pr): return self.prs.get(pr, "OPEN")
    def pr_head(self, path, pr): return self.heads.get(pr, "a" * 40)
    def verification(self, path, t, head): return self.found.get((t, head))

    def pr_health(self, path, pr):
        self.health_reads.append(pr)
        return None if self.health is None else {
            "health": "green", "failing": [], "state": self.pr_state(path, pr), "head": self.pr_head(path, pr),
            "base": "main", "checks": 3, "running": 0, **self.health}

    def run_tokens(self, path, t):
        self.token_reads.append(t)
        if self.asks_meanwhile:
            self.states[t] = {**self.states[t], **self.asks_meanwhile}
        return self.tokens.get(t)

    def review_tokens(self, path, t): return self.reviewed.get(t, 0)

    def finished_tokens(self, path):
        self.card_reads.append(path)
        if isinstance(self.finished, Exception):
            raise self.finished
        return [run if isinstance(run, tuple) else ("unknown", run) for run in self.finished]

    def cards(self, path):
        found = self.scorecards.get(Path(path).name, [])
        if isinstance(found, Exception):
            raise found
        return found

    def wait_on_owner(self, path, t, reason):
        self.waits.append((t, reason))
        if not self.refuses_wait:
            self.states[t] = {**self.states[t], "waiting": "owner", "waiting_reason": reason}
        return self.refuses_wait

    def approve_contract(self, path, t, text): self.approved[t] = (path, text, list(self.terminal.sent))
    def new_run(self, path, t): self.new_runs.append((path, t, list(self.terminal.sent)))

    def verifying(self, path, t): return False

    def verify(self, path, t):
        head = self.pr_head(path, self.states[t]["pr"])
        self.verified.append((t, head))
        self.reviewed[t] = self.reviewed.get(t, 0) + self.verify_costs
        if self.verdict:
            self.found[t, head] = self.verdict
        self.states[t] = {**self.states[t], **self.sends_back}
        return "ERROR gh is down"

    def cleaned(self, path, t): return t in self.archived
    def notify(self, m): self.notes.append(m)
    def now(self): return self.t


# Every status the code gives a ticket, read from the source, so a new one cannot stay private.
STATUSES = set(re.findall(r'"status": "([a-z]+)"|\["status"\] = "([a-z]+)"|set_status\(tid, rec, "([a-z]+)"',
                          Path(ap.__file__).read_text()))
STATUSES = {s for found in STATUSES for s in found if s} | ap.LIVE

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
        self.addCleanup(os.environ.pop, "HARNESS_HOME", None)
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
        # The same text is approved for the Verifier before anything is typed to the run.
        self.assertEqual(self.d.approved, {"IOS-1": ("/r/ios", contract.read_text(), [])})
        # It is a new run of the ticket: what the owner gave an earlier one, half as much again, ends here.
        self.assertEqual(self.d.new_runs, [("/r/ios", "IOS-1", [])])
        self.go()
        self.assertEqual(self.d.tracker.started, ["IOS-1"])
        self.assertEqual(len(self.d.terminal.sent), 1)

    def test_hub_note_adds_the_hub_flag(self):
        self.d.tickets = [ticket(1, description=READY_BODY + "\nOwner's notes\n- agent: ready\n- mc: new-checkout\n")]
        self.go()
        self.assertIn("--hub new-checkout", self.d.terminal.sent[0][1])

    def test_dry_run_changes_nothing(self):
        self.d.tickets = [ticket(1)]
        self.go(dry=True)
        self.assertFalse(self.path.exists())
        self.assertEqual((self.d.terminal.windows, self.d.approved, self.d.new_runs), ({}, {}, []))

    def test_dispatch_failure_marks_failed_and_notifies(self):
        self.d.terminal.fail_start = True
        self.d.tickets = [ticket(1)]
        self.assertEqual(self.go().tickets["IOS-1"]["status"], "failed")
        self.assertTrue(any("failed at dispatch" in n for n in self.d.notes))
        self.assertEqual(self.d.tracker.started, [])

    def test_an_agent_that_never_shows_its_prompt_gets_nothing_sent(self):
        self.d.terminal.ready = False
        self.d.tickets = [ticket(1)]
        self.assertEqual(self.go().tickets["IOS-1"]["status"], "failed")
        self.assertEqual((self.d.terminal.sent, self.d.tracker.started), ([], []))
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
        self.assertEqual((self.d.terminal.sent, self.d.tracker.started), ([], []))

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

    def test_a_run_answered_from_tower_is_told_once_to_go_on(self):
        self.d.tickets = [ticket(1)]
        self.go()
        for answered, told in (("idle", 1), ("busy", 0)):  # a busy one was told in its own window
            with self.subTest(answered):
                self.d.terminal.sent.clear()
                self.d.states["IOS-1"] = self.state(waiting="owner", waiting_reason="pick a colour")
                self.go()
                self.d.states["IOS-1"] = self.state()
                self.d.terminal.windows["IOS-1"]["status"] = answered
                self.go()
                self.go()
                self.assertEqual(self.d.terminal.sent, [("IOS-1", "/harness:build IOS-1 --unattended --answered")] * told)
                self.assertEqual(self.status("IOS-1"), "running")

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
        done = self.state(status="claimed-done", pr="https://x/7", done=True)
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

    # the claim and its Verification
    FAILED = {"result": "fail", "problems": ["test failed on the PR head: exit 1"]}

    def claim(self, **kw):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.states["IOS-1"] = self.state(**{"status": "claimed-done", "pr": "https://x/7", "done": True, **kw})

    def test_a_claim_is_verified_once_and_a_pass_delivers_it(self):
        self.claim()
        self.go()
        self.go()
        self.assertEqual(self.status("IOS-1"), "delivered")
        self.assertEqual(self.d.verified, [("IOS-1", "a" * 40)])
        self.assertEqual([n for n in self.d.notes if "delivered" in n], ["IOS-1 delivered https://x/7"])

    def test_a_run_that_set_its_own_status_is_not_delivered(self):
        self.d.verdict = self.FAILED
        self.claim(status="delivered")
        self.go()
        self.go()
        led = ap.Ledger(self.path)
        self.assertEqual(led.tickets["IOS-1"]["status"], "blocked")
        self.assertIn("test failed on the PR head", led.tickets["IOS-1"]["detail"])
        self.assertEqual(len(self.d.verified), 1)
        self.assertEqual(sum("not verified" in n for n in self.d.notes), 1)

    def test_a_pass_the_owner_got_by_hand_delivers_without_another_verifier_run(self):
        self.d.verdict = self.FAILED
        self.claim()
        self.go()
        self.d.found["IOS-1", "a" * 40] = {"result": "pass", "problems": []}
        self.go()
        self.assertEqual(self.status("IOS-1"), "delivered")
        self.assertEqual(len(self.d.verified), 1)

    def test_a_push_after_delivery_is_verified_again(self):
        self.claim()
        self.go()
        self.d.heads["https://x/7"], self.d.verdict = "b" * 40, self.FAILED
        self.go()
        self.assertEqual(self.status("IOS-1"), "blocked")
        self.assertEqual(self.d.verified[-1], ("IOS-1", "b" * 40))

    def test_a_run_that_worked_again_gets_a_new_verification_on_the_same_head(self):
        self.d.verdict = self.FAILED
        self.claim()
        self.go()
        self.d.states["IOS-1"].update(status="work", done=False)
        self.go()
        self.assertEqual(self.status("IOS-1"), "running")
        self.d.states["IOS-1"].update(status="claimed-done", done=True)
        self.d.verdict = {"result": "pass", "problems": []}
        self.go()
        self.assertEqual(self.status("IOS-1"), "delivered")

    BACK = {"status": "work", "done": False, "returned": "2026-12-27T10:00:00+00:00"}
    TOLD = ("IOS-1", "/harness:build IOS-1 --unattended --returned")

    def test_a_claim_the_verifier_sent_back_is_told_to_the_run_once(self):
        self.d.verdict, self.d.sends_back = self.FAILED, self.BACK
        self.claim()
        self.go()
        self.assertEqual((self.status("IOS-1"), self.d.terminal.sent[1:]), ("running", [self.TOLD]))
        self.go()
        self.assertEqual(self.d.terminal.sent[1:], [self.TOLD])
        # The next claim is on the same head, fails again, and is told again.
        self.d.states["IOS-1"].update(status="claimed-done", done=True)
        self.d.sends_back = {**self.BACK, "returned": "2026-12-27T11:00:00+00:00"}
        self.go()
        self.assertEqual((len(self.d.verified), self.d.terminal.sent[1:]), (2, [self.TOLD] * 2))

    def test_a_claim_sent_back_at_the_round_cap_waits_and_is_told_after_the_answer(self):
        self.d.verdict = self.FAILED
        self.d.sends_back = {**self.BACK, "waiting": "owner", "waiting_reason": "Review round 3 ended"}
        self.claim()
        self.go()
        self.assertEqual((self.status("IOS-1"), self.d.terminal.sent[1:]), ("blocked", []))
        self.assertTrue(any("needs you: Review round 3 ended" in n for n in self.d.notes))
        self.d.states["IOS-1"].update(waiting="", waiting_reason="")
        self.go()
        self.assertEqual((self.status("IOS-1"), self.d.terminal.sent[1:]), ("running", [self.TOLD]))

    def test_a_claim_sent_back_to_a_window_that_is_gone_is_blocked_until_it_is_back(self):
        self.d.verdict, self.d.sends_back = self.FAILED, self.BACK
        self.claim()
        window = self.d.terminal.windows.pop("IOS-1")
        self.go()
        self.go()
        self.assertEqual((self.status("IOS-1"), self.d.terminal.sent[1:]), ("blocked", []))
        self.assertEqual(sum("its window is gone" in n for n in self.d.notes), 1)
        self.d.terminal.windows["IOS-1"] = window
        self.go()
        self.assertEqual((self.status("IOS-1"), self.d.terminal.sent[1:]), ("running", [self.TOLD]))

    def test_a_claim_sent_back_whose_pr_the_owner_merged_is_cleaned_up(self):
        self.d.verdict, self.d.sends_back = self.FAILED, self.BACK
        self.claim()
        self.go()
        self.d.prs["https://x/7"] = "MERGED"
        self.go()
        self.assertEqual(self.status("IOS-1"), "cleaning")

    def test_a_merged_pr_is_never_verified_whatever_its_window_does(self):
        """0.7.51 and older called a ticket delivered with no Verification, and its ledger may hold merged ones."""
        for window in ("busy", "dead", "missing"):
            for had, now in (("delivered", "delivered"), ("running", None)):
                with self.subTest(window=window, had=had):
                    self.setUp()
                    self.claim()
                    led = ap.Ledger(self.path)
                    led.tickets["IOS-1"]["status"] = had
                    led.save()
                    self.d.prs["https://x/7"] = "MERGED"
                    if window == "missing":
                        self.d.terminal.windows.clear()
                    else:
                        self.d.terminal.windows["IOS-1"]["status"] = window
                    self.go()
                    self.go()
                    self.assertEqual(self.d.verified, [])
                    # A window that is still busy is cleaned up later. With none, the ticket gives its cap slot back.
                    self.assertEqual(self.status("IOS-1"), now or ("running" if window == "busy" else "adopted"))
                    self.assertEqual(ap.Ledger(self.path).live("ios"), int(not now and window == "busy"))

    def test_an_unreadable_pr_state_starts_no_verifier(self):
        self.claim()
        self.d.prs["https://x/7"] = "UNKNOWN"
        self.go()
        self.assertEqual((self.status("IOS-1"), self.d.verified), ("dispatched", []))
        self.d.prs["https://x/7"] = "OPEN"
        self.go()
        self.assertEqual(self.status("IOS-1"), "delivered")

    def test_a_verifier_that_stores_nothing_blocks_with_its_last_line(self):
        self.d.verdict = None
        self.claim()
        self.go()
        self.assertEqual(self.status("IOS-1"), "blocked")
        self.assertIn("gh is down", ap.Ledger(self.path).tickets["IOS-1"]["detail"])

    def test_an_unreadable_head_waits_for_the_next_pass(self):
        self.claim()
        self.d.heads["https://x/7"] = ""
        self.go()
        self.assertEqual((self.status("IOS-1"), self.d.verified), ("dispatched", []))

    def test_a_dry_run_starts_no_verifier(self):
        self.claim()
        self.go(dry=True)
        self.assertEqual((self.status("IOS-1"), self.d.verified), ("dispatched", []))

    def test_done_without_a_pr_is_never_delivered(self):
        self.claim(pr="", verdict="not-code")
        self.go()
        self.assertEqual((self.status("IOS-1"), self.d.verified), ("blocked", []))

    # PR watch: the checks and the mergeability of a delivered PR
    RED = {"health": "red", "failing": ["unit"]}
    CONFLICT = {"health": "conflicted", "failing": []}
    PENDING = {"health": "pending", "failing": []}
    CI = ("IOS-1", "/harness:build IOS-1 --unattended --ci")  # what a red or conflicted PR sends to an idle run

    def deliver(self):
        self.claim()
        self.go()
        self.assertEqual(self.status("IOS-1"), "delivered")
        self.d.notes.clear()

    def turn(self, health):
        """One whole pass, on a Ledger read again from disk. Gives the status and what the owner was told in it."""
        told = len(self.d.notes)
        self.d.health = health
        self.go()
        return self.status("IOS-1"), self.d.notes[told:]

    def record(self): return ap.Ledger(self.path).tickets["IOS-1"]

    def test_a_delivered_pr_that_goes_red_is_blocked_and_told_once_until_it_is_green(self):
        self.deliver()
        status, told = self.turn({"health": "red", "failing": ["lint", "unit"]})
        self.assertEqual((status, len(told)), ("blocked", 1))
        self.assertIn("CI red: lint, unit", told[0])
        self.assertIn("https://x/7", told[0])
        self.assertEqual(self.turn({"health": "red", "failing": ["lint", "unit"]}), ("blocked", []))
        status, told = self.turn({})
        self.assertEqual((status, len(told)), ("delivered", 1))
        self.assertIn("delivered https://x/7", told[0])
        self.assertNotIn("pr_health", self.record())
        self.assertEqual(self.turn({}), ("delivered", []))
        self.assertEqual((len(self.d.verified), self.d.terminal.sent[1:]), (1, [self.CI] * 2))  # one for each red pass

    def test_a_delivered_pr_that_conflicts_is_blocked_with_its_base_named(self):
        self.deliver()
        status, told = self.turn({**self.CONFLICT, "base": "develop"})
        self.assertEqual((status, len(told)), ("blocked", 1))
        self.assertIn("conflicts with develop", told[0])
        self.assertEqual(self.turn({**self.CONFLICT, "base": "develop"}), ("blocked", []))
        self.assertEqual(self.turn({})[0], "delivered")

    def test_red_to_conflicted_and_back_is_told_each_time(self):
        self.deliver()
        for health, said in ((self.RED, "CI red: unit"), (self.CONFLICT, "conflicts with main"), (self.RED, "CI red: unit")):
            status, told = self.turn(health)
            self.assertEqual((status, len(told)), ("blocked", 1), health)
            self.assertIn(said, told[0])

    def test_other_failing_names_change_the_board_and_tell_nobody(self):
        self.deliver()
        self.turn(self.RED)
        detail = self.record()["detail"]
        self.assertEqual(self.turn({"health": "red", "failing": ["docs", "lint"]}), ("blocked", []))
        board = ap.board(ap.Ledger(self.path))
        self.assertIn("blocked (CI red: docs, lint)", board)
        self.assertNotIn("unit", board)
        self.assertEqual(self.record()["detail"], detail)  # Tower sends a new `detail` as a new notice

    def test_pending_or_unreadable_changes_nothing_and_says_nothing(self):
        other_head, closed = {**self.RED, "head": "c" * 40}, {**self.RED, "state": "CLOSED"}
        for before, want in (({}, "delivered"), (self.RED, "blocked"), (self.CONFLICT, "blocked")):
            for unknown in (self.PENDING, None, other_head, closed, {"head": "c" * 40}):
                with self.subTest(before=before, unknown=unknown):
                    self.setUp()
                    self.deliver()
                    self.turn(before)
                    had = self.record()
                    self.assertEqual(self.turn(unknown), (want, []))
                    self.assertEqual(self.record(), had)
                    self.assertEqual(self.turn(before), (want, []))

    def test_a_first_delivery_waits_for_no_check(self):
        for unknown in (self.PENDING, None, {"checks": 0}):
            with self.subTest(unknown):
                self.setUp()
                self.claim()
                self.assertEqual(self.turn(unknown), ("delivered", ["IOS-1 delivered https://x/7"]))

    def test_a_first_delivery_that_is_red_or_conflicts_says_both_in_one_notice(self):
        for health, said in ((self.RED, "CI red: unit"), (self.CONFLICT, "conflicts with main")):
            with self.subTest(said):
                self.setUp()
                self.claim()
                status, told = self.turn(health)
                self.assertEqual((status, len(told)), ("blocked", 1))
                self.assertIn("IOS-1 delivered https://x/7", told[0])
                self.assertIn(said, told[0])
                self.assertEqual(self.turn(health), ("blocked", []))

    def test_no_checks_yet_after_a_push_does_not_end_a_red(self):
        for path in ((self.RED,), ({**self.CONFLICT, "failing": ["unit"]},),
                     (self.RED, {**self.CONFLICT, "checks": 0})):  # GitHub runs no check on a conflict
            with self.subTest(path):
                self.setUp()
                self.deliver()
                for health in path:
                    self.turn(health)
                self.d.heads["https://x/7"] = "b" * 40
                self.assertEqual(self.turn({"checks": 0}), ("blocked", []))
                self.assertEqual(self.turn(self.PENDING), ("blocked", []))
                status, told = self.turn({})
                self.assertEqual((status, len(told)), ("delivered", 1))

    def test_a_repo_with_no_ci_is_green_as_ever(self):
        self.deliver()
        self.assertEqual(self.turn({"checks": 0}), ("delivered", []))
        self.turn({**self.CONFLICT, "checks": 0})
        self.assertEqual(self.turn({"checks": 0})[0], "delivered")

    def test_a_failed_verification_comes_before_the_health_and_is_told(self):
        self.deliver()
        self.turn(self.RED)
        self.d.heads["https://x/7"], self.d.verdict = "b" * 40, self.FAILED
        reads = len(self.d.health_reads)
        status, told = self.turn(self.RED)
        self.assertEqual((status, len(told)), ("blocked", 1))
        self.assertIn("test failed on the PR head", told[0])
        self.assertNotIn("CI red", told[0])
        self.assertNotIn("pr_health", self.record())
        self.assertEqual(self.turn({}), ("blocked", []))
        self.assertEqual(len(self.d.health_reads), reads)

    def test_a_verification_the_owner_ran_again_that_fails_on_the_same_head_is_told(self):
        self.deliver()
        self.turn(self.RED)
        self.d.found["IOS-1", "a" * 40] = self.FAILED
        status, told = self.turn(self.RED)
        self.assertEqual((status, len(told)), ("blocked", 1))
        self.assertIn("test failed on the PR head", told[0])
        self.assertEqual(self.turn(self.RED), ("blocked", []))

    def test_a_run_the_owner_reopens_while_ci_is_red_is_never_told_it_was_answered(self):
        for window in ("idle", "busy"):
            for health in (self.RED, self.CONFLICT):
                with self.subTest(window=window, health=health):
                    self.setUp()
                    self.deliver()
                    self.turn(health)
                    self.d.states["IOS-1"].update(status="work", done=False)  # the owner's `--fix`
                    self.d.terminal.windows["IOS-1"]["status"] = window
                    self.assertEqual(self.turn(health), ("running", []))
                    self.assertEqual(self.d.terminal.sent[1:], [self.CI])
                    self.assertNotIn("pr_health", self.record())
                    self.d.states["IOS-1"].update(status="claimed-done", done=True)
                    self.assertEqual(self.turn({}), ("delivered", ["IOS-1 delivered https://x/7"]))

    def test_a_reopened_run_that_asks_the_owner_something_is_told_as_any_other(self):
        self.deliver()
        self.turn(self.RED)
        self.d.states["IOS-1"].update(status="work", done=False, waiting="owner", waiting_reason="pick a colour")
        status, told = self.turn(self.RED)
        self.assertEqual((status, told), ("blocked", ["IOS-1 needs you: pick a colour"]))
        self.assertNotIn("pr_health", self.record())
        self.d.states["IOS-1"].update(waiting="", waiting_reason="")
        self.go()  # this one was an answer
        self.assertEqual(self.d.terminal.sent[1:], [self.CI, ("IOS-1", "/harness:build IOS-1 --unattended --answered")])

    def test_a_claim_sent_back_while_ci_is_red_gets_its_own_notice_or_command(self):
        for waiting in ("", "owner"):
            with self.subTest(waiting):
                self.setUp()
                self.deliver()
                self.turn(self.RED)
                self.d.heads["https://x/7"], self.d.verdict = "b" * 40, self.FAILED
                self.d.sends_back = {**self.BACK, "waiting": waiting, "waiting_reason": "Review round 3 ended"}
                status, told = self.turn(self.RED)
                self.assertEqual(self.d.terminal.sent[1], self.CI)
                self.assertEqual((status, told, self.d.terminal.sent[2:]),
                                 ("blocked", ["IOS-1 needs you: Review round 3 ended"], []) if waiting else
                                 ("running", [], [self.TOLD]))
                self.assertNotIn("pr_health", self.record())

    def test_a_merged_pr_that_was_red_is_cleaned_up_as_before(self):
        self.deliver()
        self.turn(self.RED)
        reads = len(self.d.health_reads)
        self.d.prs["https://x/7"] = "MERGED"
        self.d.terminal.windows["IOS-1"]["status"] = "busy"
        self.assertEqual(self.turn(self.RED), ("blocked", []))
        self.d.terminal.windows["IOS-1"]["status"] = "idle"
        self.assertEqual(self.turn(self.RED), ("cleaning", []))
        self.assertEqual(self.d.terminal.sent[-1], ("IOS-1", "/harness:build-cleanup IOS-1"))
        self.assertNotIn("pr_health", self.record())
        self.assertEqual(len(self.d.health_reads), reads)

    def test_a_merged_pr_that_was_red_and_has_no_window_ends(self):
        self.deliver()
        self.turn(self.RED)
        self.d.prs["https://x/7"] = "MERGED"
        self.d.terminal.windows.clear()
        self.assertEqual(self.turn(self.RED), ("adopted", []))
        self.assertNotIn("pr_health", self.record())

    def test_only_a_verified_claim_of_its_own_is_watched_and_once_per_pass(self):
        self.d.existing_map["IOS-1"] = "open PR"
        self.claim()
        self.go()
        self.assertEqual((self.status("IOS-1"), self.d.health_reads), ("adopted", []))
        self.setUp()
        self.d.verdict = self.FAILED
        self.claim()
        self.go()
        self.assertEqual((self.status("IOS-1"), self.d.health_reads), ("blocked", []))
        self.setUp()
        self.deliver()
        for health in ({}, self.RED, self.CONFLICT, {}):
            self.d.health_reads.clear()
            self.turn(health)
            self.assertEqual(self.d.health_reads, ["https://x/7"])

    def test_a_red_pr_holds_no_cap_slot(self):
        """Its run is over, as with any delivered ticket, so a red PR stops no other ticket."""
        self.deliver()
        self.turn(self.RED)
        self.assertEqual(ap.Ledger(self.path).live("ios"), 0)
        self.d.states["IOS-1"].update(status="work", done=False)
        self.go()
        self.assertEqual(ap.Ledger(self.path).live("ios"), 1)

    def test_a_dry_run_reads_the_health_and_changes_nothing(self):
        for before, health in (({}, self.RED), (self.RED, {}), (self.RED, self.CONFLICT),
                               (self.RED, {"health": "red", "failing": ["docs"]})):
            with self.subTest(before=before, health=health):
                self.setUp()
                self.deliver()
                self.turn(before)
                files = {p: p.read_bytes() for p in ap.home().rglob("*") if p.is_file()}
                told, sent, self.d.health = list(self.d.notes), list(self.d.terminal.sent), health
                self.go(dry=True)
                self.assertEqual({p: p.read_bytes() for p in ap.home().rglob("*") if p.is_file()}, files)
                self.assertEqual((self.d.notes, self.d.terminal.sent), (told, sent))

    def test_the_real_health_is_read_by_the_shared_reader(self):
        real = ap.Real.__new__(ap.Real)
        with mock.patch.object(ap.pr_health, "read", return_value={"health": "green"}) as read:
            self.assertEqual(real.pr_health("/r/ios", "https://x/7"), {"health": "green"})
        read.assert_called_once_with(Path("/r/ios"), "https://x/7")

    def test_a_red_pr_that_did_not_change_is_not_saved_again(self):
        self.deliver()
        self.d.terminal.windows["IOS-1"]["status"] = "busy"  # so no --ci turn is sent, and its count not saved
        self.turn(self.RED)
        with mock.patch.object(ap.Ledger, "save", autospec=True, side_effect=ap.Ledger.save) as save:
            self.turn(self.RED)
            same = save.call_count
            self.turn({"health": "red", "failing": ["docs"]})
        self.assertEqual((same, save.call_count - same), (1, 2))  # every pass saves once at its end

    # --ci turns: a red or conflicted PR goes back to its idle run, twice for each PR without green in between
    def window(self, status):
        self.d.terminal.windows["IOS-1"]["status"] = status

    def turns(self):
        """The --ci turns typed so far."""
        self.assertEqual({text for text in self.d.terminal.sent[1:]} - {self.CI}, set())
        return len(self.d.terminal.sent) - 1

    def works(self, head="", **state):
        """The run takes its PR back, as `ci-fix` does, and is seen working. Then it claims done, on a new head or the same."""
        self.d.states["IOS-1"].update(status="work", done=False)
        self.window("busy")
        self.assertEqual(self.turn(self.RED), ("running", []))
        self.d.states["IOS-1"].update({"status": "claimed-done", "done": True, **state})
        self.window("idle")
        if head:
            self.d.heads["https://x/7"] = head * 40

    def test_an_idle_run_gets_one_turn_per_pass_for_red_or_a_conflict(self):
        for health in (self.RED, self.CONFLICT):
            with self.subTest(health):
                self.setUp()
                self.deliver()
                status, told = self.turn(health)
                self.assertEqual((status, len(told), self.d.terminal.sent[1:]), ("blocked", 1, [self.CI]))
                self.window("busy")
                self.assertEqual((self.turn(health), self.turns()), (("blocked", []), 1))

    def test_a_first_delivery_that_is_red_gets_its_turn_in_the_same_pass(self):
        self.claim()
        status, told = self.turn(self.RED)
        self.assertEqual((status, len(told), self.turns()), ("blocked", 1, 1))

    def test_a_busy_missing_or_dead_window_gets_nothing_and_costs_no_turn(self):
        for window in ("busy", "dead", "missing"):
            with self.subTest(window):
                self.setUp()
                self.deliver()
                had = self.d.terminal.windows["IOS-1"]
                if window == "missing":
                    self.d.terminal.windows.clear()
                else:
                    self.window(window)
                self.assertEqual(self.turn(self.RED)[0], "blocked")
                self.assertEqual((self.turn(self.RED), self.turns()), (("blocked", []), 0))
                self.d.terminal.windows["IOS-1"] = {**had, "status": "idle"}
                self.turn(self.RED)
                self.turn(self.RED)
                self.assertEqual(self.turns(), 2)

    def test_nothing_is_sent_while_other_checks_still_run(self):
        """They may fail too, and GitHub gives no log of a workflow that has not ended."""
        self.deliver()
        status, told = self.turn({**self.RED, "running": 1})
        self.assertEqual((status, len(told), self.turns()), ("blocked", 1, 0))
        self.turn(self.RED)
        self.turn({**self.RED, "running": 2})
        self.assertEqual(self.turns(), 1)
        self.turn(self.RED)
        self.assertEqual(self.turns(), 2)
        self.assertEqual(self.turn({**self.RED, "running": 1}), ("blocked", []))  # nor is it the owner's yet

    def test_a_conflict_waits_for_no_check(self):
        self.deliver()
        self.turn({**self.CONFLICT, "running": 1})
        self.assertEqual(self.turns(), 1)

    def test_after_two_turns_it_is_the_owners_and_they_are_told_once(self):
        self.deliver()
        self.turn(self.RED)
        self.assertNotIn("yours", ap.board(ap.Ledger(self.path)))
        self.turn(self.RED)
        self.window("busy")  # still at its second turn
        self.assertEqual(self.turn(self.RED), ("blocked", []))
        self.window("idle")
        status, told = self.turn(self.RED)
        self.assertEqual((status, len(told)), ("blocked", 1))
        for text in ("CI red: unit", "https://x/7", "yours"):
            self.assertIn(text, told[0])
        self.assertEqual(self.record()["detail"], told[0])  # what Tower sends
        for health in (self.RED, self.PENDING, None, self.RED):
            self.assertEqual(self.turn(health), ("blocked", []))
        self.assertEqual(self.turns(), 2)
        self.assertRegex(ap.board(ap.Ledger(self.path)), r"blocked \(CI red: unit\) · yours now, after 2 --ci turns")

    def test_the_owner_is_told_too_when_the_window_is_gone_after_the_last_turn(self):
        self.deliver()
        self.turn(self.RED)
        self.turn(self.RED)
        self.d.terminal.windows.clear()
        status, told = self.turn(self.RED)
        self.assertEqual((status, len(told)), ("blocked", 1))
        self.assertIn("yours", told[0])
        self.assertEqual(self.turn(self.RED), ("blocked", []))

    def test_two_turns_that_push_a_fix_that_does_not_help(self):
        self.deliver()
        self.turn(self.RED)
        self.works(head="b")
        status, told = self.turn(self.RED)  # verified, and red again
        self.assertEqual((status, len(told), self.turns()), ("blocked", 1, 2))
        self.assertNotIn("yours", told[0])
        self.works(head="c")
        status, told = self.turn(self.RED)
        self.assertEqual((status, len(told), self.turns()), ("blocked", 1, 2))  # red again and yours, in one notice
        self.assertIn("CI red: unit", told[0])
        self.assertIn("yours", told[0])
        self.assertEqual(self.turn(self.RED), ("blocked", []))
        self.assertEqual(self.d.verified, [("IOS-1", head * 40) for head in "abc"])

    def test_a_turn_that_changed_nothing_is_not_called_delivered(self):
        """`done` with no new commit: its Verification still stands, and the head is as red as it was."""
        for health in (self.RED, self.PENDING, None):
            with self.subTest(health):
                self.setUp()
                self.deliver()
                self.turn(self.RED)
                self.works()
                self.assertEqual(self.turn(health), ("blocked", []))
                self.assertIn("blocked (CI red: unit", ap.board(ap.Ledger(self.path)))
                self.assertEqual((self.turns(), len(self.d.verified)), (2 if health == self.RED else 1, 1))

    def test_ci_that_was_restarted_and_is_pending_costs_no_turn(self):
        self.deliver()
        self.turn(self.RED)
        for _ in range(3):
            self.assertEqual(self.turn(self.PENDING), ("blocked", []))
        self.assertEqual(self.turns(), 1)
        self.turn(self.RED)  # it failed again
        self.assertEqual(self.turns(), 2)

    def test_green_clears_the_count_and_a_later_red_has_two_turns_again(self):
        self.deliver()
        self.turn(self.RED)
        self.turn(self.RED)
        self.turn(self.RED)
        self.assertEqual(self.turn({})[0], "delivered")
        self.assertNotIn("ci_turns", self.record())
        status, told = self.turn(self.RED)
        self.assertEqual((status, len(told), self.turns()), ("blocked", 1, 3))
        self.assertNotIn("yours", told[0])
        self.turn(self.RED)
        self.assertEqual(self.turns(), 4)
        self.assertIn("yours", self.turn(self.RED)[1][0])

    def test_green_after_a_fix_was_pushed_clears_the_count_too(self):
        self.deliver()
        self.turn(self.RED)
        self.works(head="b")
        self.assertEqual(self.turn(self.PENDING), ("delivered", ["IOS-1 delivered https://x/7"]))
        self.assertIn("ci_turns", self.record())  # not green yet
        self.assertEqual(self.turn({"checks": 0}), ("delivered", []))  # nor is a push whose checks are not listed yet
        self.assertIn("ci_turns", self.record())
        self.assertEqual(self.turn({}), ("delivered", []))
        self.assertNotIn("ci_turns", self.record())

    def test_a_conflict_in_a_repo_with_no_ci_is_green_once_it_merges(self):
        self.deliver()
        self.turn({**self.CONFLICT, "checks": 0})
        self.assertIn("ci_turns", self.record())
        self.works(head="b")
        self.assertEqual(self.turn({"checks": 0})[0], "delivered")
        self.assertNotIn("ci_turns", self.record())

    def test_a_conflict_and_a_red_check_share_the_two_turns(self):
        self.deliver()
        self.turn(self.CONFLICT)
        self.works(head="b")
        self.turn(self.RED)
        self.works(head="c")
        self.assertIn("yours", self.turn(self.CONFLICT)[1][0])
        self.assertEqual(self.turns(), 2)

    def test_the_count_is_saved_before_the_command_is_typed(self):
        """A crash can cost a turn, and never adds one."""
        for die_at, typed in (("before send", 1), ("after send", 2)):
            with self.subTest(die_at):
                self.setUp()
                self.deliver()
                self.d.terminal.die_at = die_at
                with self.assertRaises(Killed):
                    self.turn(self.RED)
                self.d.terminal.die_at = None
                self.turn(self.RED)
                self.assertEqual(self.turns(), typed)
                self.assertIn("yours", self.turn(self.RED)[1][0])
                self.turn(self.RED)
                self.assertEqual(self.turns(), typed)

    def test_another_pr_of_the_ticket_has_its_own_count(self):
        self.deliver()
        self.turn(self.RED)
        self.turn(self.RED)
        self.works(head="", pr="https://x/8")
        self.d.heads["https://x/8"] = "d" * 40
        status, told = self.turn(self.RED)
        self.assertEqual((status, self.turns()), ("blocked", 3))
        self.assertNotIn("yours", told[0])

    def test_the_end_of_the_ticket_ends_the_count(self):
        self.deliver()
        self.turn(self.RED)
        self.assertIn("ci_turns", self.record())
        self.d.prs["https://x/7"] = "MERGED"
        self.assertEqual(self.turn(self.RED)[0], "cleaning")
        self.assertNotIn("ci_turns", self.record())

    def test_a_failed_verification_after_a_turn_goes_back_as_any_other(self):
        self.deliver()
        self.turn(self.RED)
        self.works(head="b")
        self.d.verdict, self.d.sends_back = self.FAILED, self.BACK
        self.assertEqual(self.turn(self.RED), ("running", []))
        self.assertEqual(self.d.terminal.sent[1:], [self.CI, self.TOLD])
        self.d.states["IOS-1"].update(status="claimed-done", done=True)
        self.d.verdict, self.d.sends_back = {"result": "pass", "problems": []}, {}
        self.turn(self.RED)
        self.assertEqual(self.d.terminal.sent[1:], [self.CI, self.TOLD, self.CI])

    WAITS = {"waiting": "owner", "waiting_reason": "CI red: unit, and CI was already restarted once"}

    def test_a_finished_run_that_waits_on_the_owner_is_told_once_and_sent_nothing(self):
        for status in ("claimed-done", "delivered"):
            with self.subTest(status):
                self.setUp()
                self.deliver()
                self.turn(self.RED)
                self.d.states["IOS-1"].update(status=status, **self.WAITS)
                now, told = self.turn(self.RED)
                self.assertEqual((now, len(told)), ("blocked", 1))
                self.assertIn("IOS-1 needs you: " + self.WAITS["waiting_reason"], told[0])
                self.assertEqual(self.record()["detail"], told[0])  # Tower ties its button to the reason in it
                self.assertIn("already restarted once", ap.board(ap.Ledger(self.path)))
                self.assertEqual(ap.Ledger(self.path).live("ios"), 0)  # its run is over
                for health in (self.RED, {}, self.CONFLICT):
                    self.assertEqual(self.turn(health), ("blocked", []))
                self.assertEqual(self.turns(), 1)

    def test_the_owners_answer_to_that_wait_lets_the_watch_go_on(self):
        self.deliver()
        self.turn(self.RED)
        self.d.states["IOS-1"].update(self.WAITS)
        self.turn(self.RED)
        self.clear()
        self.assertEqual((self.turn(self.RED), self.turns()), (("blocked", []), 2))
        self.d.states["IOS-1"].update(self.WAITS)  # the same question after the second turn is a new one
        self.assertEqual(len(self.turn(self.RED)[1]), 1)
        self.clear()
        self.assertIn("yours", self.turn(self.RED)[1][0])
        self.assertEqual(self.turns(), 2)
        self.d.states["IOS-1"].update(self.WAITS)
        self.turn(self.RED)
        self.clear()
        self.assertEqual(self.turn({})[0], "delivered")

    def test_a_wait_on_a_delivered_run_that_is_green_is_told_too(self):
        self.deliver()
        self.d.states["IOS-1"].update(self.WAITS)
        status, told = self.turn({})
        self.assertEqual((status, len(told)), ("blocked", 1))
        self.clear()
        self.assertEqual(self.turn({}), ("delivered", ["IOS-1 delivered https://x/7"]))

    def test_a_merged_pr_whose_run_waits_is_cleaned_up(self):
        self.deliver()
        self.d.states["IOS-1"].update(self.WAITS)
        self.turn(self.RED)
        self.d.prs["https://x/7"] = "MERGED"
        self.assertEqual(self.turn(self.RED), ("cleaning", []))

    def test_a_run_that_starts_to_wait_during_the_pass_is_sent_nothing(self):
        self.claim()
        self.d.sends_back = self.WAITS  # written while the Verifier worked
        self.assertEqual(self.turn(self.RED)[0], "blocked")
        self.assertEqual(self.turns(), 0)
        self.assertIn("needs you", self.turn(self.RED)[1][0])

    def test_a_stopped_run_is_sent_nothing(self):
        self.deliver()
        self.d.states["IOS-1"]["status"] = "stopped"
        self.assertEqual(self.turn(self.RED)[0], "blocked")
        self.assertEqual((self.turn(self.RED)[0], self.turns()), ("blocked", 0))

    def test_an_adopted_ticket_is_sent_nothing(self):
        self.deliver()
        self.turn(self.RED)
        self.assertEqual(ap.main(["adopt", "IOS-1"]), 0)
        for health in (self.RED, self.CONFLICT):
            self.assertEqual(self.turn(health), ("adopted", []))
        self.assertEqual(self.turns(), 1)
        self.assertNotIn("ci_turns", self.record())

    def test_a_dry_run_says_what_it_would_send(self):
        self.deliver()
        for turn in (1, 2):
            self.d.health, before, out = self.RED, self.path.read_bytes(), io.StringIO()
            told = len(self.d.notes)
            with contextlib.redirect_stdout(out):
                self.go(dry=True)
            self.assertRegex(out.getvalue(), rf"would send IOS-1 .*--ci.*turn {turn} of 2")
            self.assertEqual((self.path.read_bytes(), self.turns(), len(self.d.notes)), (before, turn - 1, told))
            self.turn(self.RED)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.go(dry=True)
        self.assertNotIn("would send", out.getvalue())

    def test_a_run_cap_holds_for_a_run_that_a_turn_put_back_to_work(self):
        self.work(token_cap=1000)
        self.d.states["IOS-1"].update(status="claimed-done", pr="https://x/7", done=True)
        self.d.health = self.RED
        self.later(5)
        self.assertEqual(self.d.terminal.sent, [self.CI])
        self.d.states["IOS-1"].update(status="work", done=False)
        self.d.tokens["IOS-1"] = 1500
        self.d.terminal.sent.clear()
        self.assert_stopped(self.later(10), "run cap: tokens")
        self.clear()
        self.later(5)
        self.assertEqual((self.status("IOS-1"), self.d.terminal.sent[1:]), ("running", [self.ANSWERED]))

    # run caps: a run that has used too much is told to stop, and waits on the owner
    ANSWERED = ("IOS-1", "/harness:build IOS-1 --unattended --answered")

    def work(self, **caps):
        """A run that is working, in a repo with these caps, 5 minutes after its dispatch."""
        self.cfg["interval"] = 300
        self.cfg["repos"]["ios"].update(caps)
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.states["IOS-1"] = self.state()
        self.later(5)
        self.assertEqual(self.status("IOS-1"), "running")
        self.d.terminal.sent.clear()

    def later(self, minutes):
        """A pass every 5 minutes, each on a Ledger read again from disk. Gives what the owner was told."""
        told = len(self.d.notes)
        for _ in range(minutes // 5):
            self.d.t += 300
            self.go()
        return self.d.notes[told:]

    def clear(self):
        """The owner's answer, by a tap or a token."""
        self.d.states["IOS-1"].update(waiting="", waiting_reason="")

    def assert_stopped(self, told, *said):
        """Blocked, told once, and one message in the window, which is still there."""
        self.assertEqual((self.status("IOS-1"), len(told), len(self.d.terminal.sent)), ("blocked", 1, 1), told)
        for text in said:
            self.assertIn(text, told[0])
        self.assertIn("IOS-1", self.d.terminal.windows)
        self.assertEqual((self.d.terminal.closed, self.d.terminal.started), ([], ["IOS-1"]))

    def test_at_the_token_cap_the_run_is_told_to_stop_and_waits_on_the_owner(self):
        self.work(token_cap=1_000_000)
        self.d.tokens["IOS-1"] = 999_999
        self.assertEqual(self.later(5), [])
        self.d.terminal.sent.clear()  # the warning before the cap
        self.d.tokens["IOS-1"] = 1_200_000
        told = self.later(30)  # five more passes say and type nothing more
        self.assert_stopped(told, "IOS-1 needs you: run cap: tokens", "1,200,000 of 1,000,000 tokens")
        self.assertEqual(self.d.waits, [("IOS-1", "run cap: tokens")])
        message = self.d.terminal.sent[0][1]
        for text in ("1,200,000 of 1,000,000 tokens", "Stop now", "start nothing new", "wait for the owner"):
            self.assertIn(text, message)
        self.assertNotIn("\n", message)  # a line break would send half of it
        self.assertIn("blocked (run cap: tokens)", ap.board(ap.Ledger(self.path)))
        self.assertIn("run cap: tokens", self.record()["detail"])  # Tower ties its button to the reason in it
        self.assertEqual(ap.Ledger(self.path).live("ios"), 1)  # it is not over, so it keeps its slot

    def test_at_the_hours_cap_the_same_happens_with_its_own_reason(self):
        self.work(hours_cap=2)
        self.assertEqual(self.later(110), [])
        self.assert_stopped(self.later(30), "IOS-1 needs you: run cap: hours", "2.0 of 2 hours")
        self.assertEqual((self.d.waits, self.d.token_reads), ([("IOS-1", "run cap: hours")], []))

    def test_both_caps_at_once_are_one_notice_and_one_answer(self):
        self.work(token_cap=1000, hours_cap=2)
        self.later(110)
        self.d.tokens["IOS-1"] = 1500
        told = self.later(15)
        self.assert_stopped(told, "run cap: tokens", "1,500 of 1,000 tokens", "2.0 of 2 hours")
        self.assertEqual(self.d.waits, [("IOS-1", "run cap: tokens")])
        self.clear()
        self.assertEqual(self.later(60), [])
        self.assertEqual((self.status("IOS-1"), len(self.d.waits)), ("running", 1))

    def test_with_no_cap_nothing_is_read_or_kept(self):
        self.work()
        self.d.tokens["IOS-1"] = 10 ** 12
        before = self.record()
        self.assertEqual(self.later(600), [])
        self.assertEqual((self.record(), self.d.token_reads, self.d.waits, self.d.terminal.sent), (before, [], [], []))

    def test_unknown_tokens_are_never_a_cap_reached(self):
        self.work(token_cap=1)
        self.assertEqual(self.later(60), [])
        self.assertEqual((self.status("IOS-1"), self.d.waits), ("running", []))
        self.assertTrue(self.d.token_reads)

    def test_tokens_are_read_once_per_pass_and_only_of_a_run_that_works(self):
        self.work(token_cap=1000)
        self.d.token_reads.clear()
        self.later(5)
        self.assertEqual(self.d.token_reads, ["IOS-1"])
        self.d.states["IOS-1"].update(waiting="owner", waiting_reason="pick a colour")
        self.later(10)
        self.d.states["IOS-1"].update(waiting="", waiting_reason="", status="claimed-done", pr="https://x/7", done=True)
        self.later(10)
        self.assertEqual((self.status("IOS-1"), self.d.token_reads), ("delivered", ["IOS-1"]))

    def test_an_adopted_run_is_counted_on_the_board_and_never_capped(self):
        self.cfg["repos"]["ios"].update(token_cap=1000, hours_cap=1)
        self.d.existing_map["IOS-1"] = "run folder"
        self.d.tickets, self.d.states["IOS-1"], self.d.tokens["IOS-1"] = [ticket(1)], self.state(), 5000
        self.assertEqual([n for n in self.later(125) if "cap" in n], [])
        self.assertEqual((self.status("IOS-1"), self.d.waits, self.d.terminal.sent), ("adopted", [], []))
        self.assertIn("5,000 tokens · 1.9 h", ap.board(ap.Ledger(self.path)))

    def test_time_spent_waiting_on_the_owner_or_delivered_is_not_run_time(self):
        self.work(hours_cap=2)
        self.later(55)  # one hour of work
        self.d.states["IOS-1"].update(waiting="owner", waiting_reason="pick a colour")
        self.later(600)
        self.clear()
        self.later(30)
        self.d.states["IOS-1"].update(status="claimed-done", pr="https://x/7", done=True)
        self.later(600)
        self.d.states["IOS-1"].update(status="work", done=False)  # the owner's `--fix`, or `--ci`
        self.assertEqual(self.later(20), [])
        self.assertEqual((self.status("IOS-1"), self.d.waits), ("running", []))
        self.d.terminal.sent.clear()
        self.assert_stopped(self.later(60), "run cap: hours")

    def test_time_when_autopilot_was_off_hardly_counts(self):
        """Nobody can say what the run did then, so it never caps a run: at most two passes' worth is counted."""
        self.work(hours_cap=2)
        self.d.t += 20 * 3600
        self.assertEqual(self.later(5), [])
        self.assertAlmostEqual(self.record()["usage"]["seconds"], 300 + 600)
        self.d.t -= 3600  # a clock set back takes nothing away
        self.assertEqual(self.later(5), [])
        self.assertAlmostEqual(self.record()["usage"]["seconds"], 300 + 600)

    def test_a_run_that_waits_already_is_not_capped_until_it_goes_on(self):
        self.work(token_cap=1000)
        self.d.states["IOS-1"].update(waiting="owner", waiting_reason="pick a colour")
        self.d.tokens["IOS-1"] = 5000
        self.assertEqual(self.later(10), ["IOS-1 needs you: pick a colour"])
        self.assertEqual((self.d.waits, self.d.terminal.sent), ([], []))
        self.clear()
        self.assert_stopped(self.later(10), "run cap: tokens")  # and it was not told to go on first

    def test_a_question_the_run_asks_meanwhile_is_not_overwritten(self):
        self.work(token_cap=1000)
        self.d.tokens["IOS-1"] = 5000
        self.d.asks_meanwhile = {"waiting": "owner", "waiting_reason": "pick a colour"}
        self.assertEqual(self.later(10), ["IOS-1 needs you: pick a colour"])
        self.assertEqual((self.d.waits, self.d.terminal.sent), ([], []))

    def test_the_owners_answer_lets_the_run_go_on_past_this_cap_and_the_other_still_holds(self):
        self.work(token_cap=1000, hours_cap=2)
        self.d.tokens["IOS-1"] = 1500
        self.later(5)
        self.d.terminal.sent.clear()
        self.clear()
        self.assertEqual(self.later(100), [])
        self.assertEqual((self.status("IOS-1"), self.d.terminal.sent), ("running", [self.ANSWERED]))
        self.assertNotIn("run cap", ap.board(ap.Ledger(self.path)))
        self.d.terminal.sent.clear()
        self.assert_stopped(self.later(30), "run cap: hours")
        self.assertEqual(self.d.waits, [("IOS-1", "run cap: tokens"), ("IOS-1", "run cap: hours")])

    def test_a_higher_cap_set_after_the_answer_holds_again(self):
        self.work(token_cap=1000)
        self.d.tokens["IOS-1"] = 1500
        self.later(5)
        self.clear()
        self.cfg["repos"]["ios"]["token_cap"] = 2000
        self.assertEqual(self.later(10), [])
        self.d.terminal.sent.clear()
        self.d.tokens["IOS-1"] = 2000
        self.assert_stopped(self.later(5), "2,000 of 2,000 tokens")

    def test_a_busy_window_gets_the_same_one_message_and_hears_the_answer(self):
        self.work(token_cap=1000)
        self.d.terminal.windows["IOS-1"]["status"] = "busy"
        self.d.tokens["IOS-1"] = 1500
        self.assert_stopped(self.later(10), "run cap: tokens")
        self.clear()  # answered before it read the message: that one is still queued, and would stop it for good
        self.later(10)
        self.assertEqual((self.status("IOS-1"), self.d.terminal.sent[1:]), ("running", [self.ANSWERED]))

    def test_an_answer_when_the_window_is_gone_types_nothing_and_the_loop_goes_on(self):
        for window in ("dead", "missing"):
            with self.subTest(window):
                self.setUp()
                self.work(token_cap=1000)
                self.d.states["IOS-1"]["pr"], self.d.tokens["IOS-1"] = "https://x/7", 1500
                self.later(5)
                self.d.terminal.sent.clear()
                if window == "dead":
                    self.d.terminal.windows["IOS-1"]["status"] = window
                else:
                    self.d.terminal.windows.clear()
                self.assertEqual((self.later(10), self.status("IOS-1")), ([], "blocked"))
                self.clear()
                [note] = self.later(20)
                self.assertIn("its window is gone", note)
                self.assertIn("/harness:build IOS-1 --unattended --answered", note)
                self.assertEqual((self.status("IOS-1"), self.d.terminal.sent), ("blocked", []))

    def test_a_run_whose_agent_is_gone_is_not_capped(self):
        for window in ("dead", "missing"):
            with self.subTest(window):
                self.setUp()
                self.work(token_cap=1000, hours_cap=1)
                self.d.states["IOS-1"]["pr"], self.d.tokens["IOS-1"] = "https://x/7", 5000
                if window == "dead":
                    self.d.terminal.windows["IOS-1"]["status"] = window
                else:
                    self.d.terminal.windows.clear()
                self.assertEqual(self.later(120), [])
                self.assertEqual((self.d.waits, self.d.terminal.sent), ([], []))

    def test_a_harness_that_refuses_the_wait_is_named_once_and_not_asked_again(self):
        self.work(token_cap=1000)
        self.d.refuses_wait, self.d.tokens["IOS-1"] = "ERROR no run folder", 1500
        told = self.later(30)
        self.assertEqual((len(told), len(self.d.waits), len(self.d.terminal.sent)), (1, 1, 1))
        for text in ("run cap: tokens", "ERROR no run folder", "its window"):
            self.assertIn(text, told[0])
        # Blocked with no wait would read as answered on the next pass, and the run would be told to go on.
        self.assertEqual((self.status("IOS-1"), self.d.terminal.closed), ("running", []))

    def test_a_claim_sent_back_over_the_cap_stops_first_and_is_told_after_the_answer(self):
        self.work(token_cap=1000)
        self.d.verdict, self.d.sends_back, self.d.tokens["IOS-1"] = self.FAILED, self.BACK, 1500
        self.d.states["IOS-1"].update(status="claimed-done", pr="https://x/7", done=True)
        self.assert_stopped(self.later(5), "run cap: tokens")
        self.clear()
        self.later(10)
        self.assertEqual((self.status("IOS-1"), self.d.terminal.sent[1:]), ("running", [self.TOLD]))

    def test_a_dry_run_says_what_a_cap_would_do_and_changes_nothing(self):
        self.work(token_cap=1000, hours_cap=1)
        self.d.tokens["IOS-1"] = 1500
        files = {p: p.read_bytes() for p in ap.home().rglob("*") if p.is_file()}
        told, out = list(self.d.notes), io.StringIO()
        with contextlib.redirect_stdout(out):
            self.go(dry=True)
        self.assertIn("would tell IOS-1 to stop: run cap: tokens", out.getvalue())
        self.assertEqual({p: p.read_bytes() for p in ap.home().rglob("*") if p.is_file()}, files)
        self.assertEqual((self.d.notes, self.d.waits, self.d.terminal.sent), (told, [], []))

    JIRA = '[jira]\nsite = "acme.atlassian.net"\nemail = "owner@example.com"\n'

    def configured(self, lines, *argv):
        """`autopilot.py <argv>` on a config file whose one repo has these lines. Gives (exit, output)."""
        repo = ap.home().parent / "repo"
        (repo / ".git").mkdir(parents=True, exist_ok=True)
        ap.home().mkdir(parents=True, exist_ok=True)
        (ap.home() / "config.toml").write_text(f'owner = "me"\n[repos.ios]\npath = "{repo}"\nteam = "IOS"\n{lines}\n{self.JIRA}')
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return ap.main(list(argv), self.d), out.getvalue()

    def test_a_cap_that_is_no_positive_number_is_named_and_nothing_starts(self):
        """0 is not in the list: it switches a cap off, which it has to since a repo with none set gets defaults."""
        self.d.tickets = [ticket(1)]
        for name in ("token_cap", "token_cap_quick", "token_cap_full", "token_cap_investigate", "hours_cap"):
            for value in ("-1", '"4"', "true", "nan", "inf", "[4]"):
                for command in (["check"], ["run", "--once"], ["run", "--dry-run"]):
                    with self.subTest(name=name, value=value, command=command):
                        code, said = self.configured(f"{name} = {value}", *command)
                        self.assertEqual(code, 1)
                        self.assertIn(f"[repos.ios] {name}", said)
        self.assertEqual((self.path.exists(), self.d.terminal.started), (False, []))
        code, said = self.configured("token_cap = 2_000_000\nhours_cap = 0.5", "check")
        self.assertEqual((code, said.splitlines()[-1]), (0, "OK"))  # the caps in force come before it
        self.assertEqual(self.configured("token_cap = 2e6", "run", "--once")[0], 0)
        self.assertEqual(self.d.terminal.started, ["IOS-1"])

    # one bad case must not end the loop: every other ticket would go unwatched
    def test_a_repo_taken_out_of_the_config_is_told_once_and_the_other_tickets_are_watched(self):
        for status in ("claimed", "dispatched", "running", "blocked", "delivered", "cleaning"):
            with self.subTest(status):
                self.setUp()
                self.deliver()
                led = ap.Ledger(self.path)
                gone = {"status": status, "repo": "old", "ai": "claude", "title": "", "claimed_at": 0}
                led.data["tickets"] = {"OLD-1": gone, **led.tickets}
                led.save()
                status_now, told = self.turn(self.RED)
                self.assertEqual((status_now, len(told)), ("blocked", 2))  # the other ticket was watched
                [note] = [note for note in told if "OLD-1" in note]
                for text in ("old", "config.toml", "reset OLD-1"):
                    self.assertIn(text, note)
                self.window("busy")
                self.assertEqual(self.turn(self.RED), ("blocked", []))
                self.assertEqual(ap.Ledger(self.path).tickets["OLD-1"]["status"], status)

    def test_a_repo_that_is_back_in_the_config_is_watched_again(self):
        self.deliver()
        repo = self.cfg["repos"].pop("ios")
        self.assertEqual(len(self.turn(self.RED)[1]), 1)
        self.cfg["repos"]["ios"] = repo
        self.assertIn("CI red: unit", self.turn(self.RED)[1][0])
        del self.cfg["repos"]["ios"]
        self.assertEqual(len(self.turn(self.RED)[1]), 1)  # taken out again, so told again

    def test_a_repo_whose_folder_is_gone_is_told_once_and_the_other_tickets_are_watched(self):
        for status in ("claimed", "dispatched", "running", "blocked", "delivered", "cleaning"):
            with self.subTest(status):
                self.setUp()
                self.deliver()
                led = ap.Ledger(self.path)
                gone = {"status": status, "repo": "api", "ai": "claude", "title": "", "claimed_at": 0}
                led.data["tickets"] = {"API-1": gone, **led.tickets}
                led.save()
                self.d.no_folder.add("/r/api")
                status_now, told = self.turn(self.RED)
                self.assertEqual((status_now, len(told)), ("blocked", 2))  # the other ticket was watched
                [note] = [note for note in told if "API-1" in note]
                for text in ("/r/api", "reset API-1"):
                    self.assertIn(text, note)
                self.window("busy")
                self.assertEqual(self.turn(self.RED), ("blocked", []))
                self.assertEqual(ap.Ledger(self.path).tickets["API-1"]["status"], status)

    def test_a_folder_that_is_back_is_watched_again_and_another_reason_is_told(self):
        self.deliver()
        self.d.no_folder.add("/r/ios")
        self.assertEqual(len(self.turn(self.RED)[1]), 1)
        repo = self.cfg["repos"].pop("ios")
        self.assertIn("config.toml", self.turn(self.RED)[1][0])
        self.cfg["repos"]["ios"] = repo
        self.d.no_folder.clear()
        self.assertIn("CI red: unit", self.turn(self.RED)[1][0])

    def test_an_adopted_ticket_whose_folder_is_gone_ends_nothing(self):
        self.d.tickets, self.d.existing_map["IOS-1"] = [ticket(1)], "open PR"
        self.go()
        self.d.no_folder.add("/r/ios")
        self.assertEqual(self.turn({}), ("adopted", []))

    def test_a_ready_ticket_whose_repo_folder_is_gone_is_refused_once_and_picked_up_when_it_is_back(self):
        self.d.tickets = [ticket(1), ticket(2, id="API-2", team="")]
        self.d.no_folder.add("/r/ios")
        self.go()
        self.go()
        self.assertEqual(self.d.notes, ["not picked up IOS-1 [no-folder-ios]"])
        self.assertEqual(self.d.terminal.started, ["API-2"])
        self.d.no_folder.clear()
        self.go()
        self.assertEqual(self.d.terminal.started, ["API-2", "IOS-1"])

    def test_the_real_folder_check(self):
        real = ap.Runs()
        self.assertTrue(real.has_folder(str(ap.home().parent)))
        self.assertFalse(real.has_folder(str(ap.home().parent / "gone")))

    # a repo whose config the Verifier would refuse (live trial 1, rows 18 and 19)
    def test_a_ticket_of_a_repo_the_verifier_would_refuse_is_told_once_and_not_started(self):
        why = "this Solo repo has no committed config"
        self.d.config_problems["/r/ios"] = why
        self.d.tickets = [ticket(1), ticket(2), ticket(2, id="API-2", team="API")]
        self.go()
        self.assertEqual(self.d.config_reads, ["/r/ios", "/r/api"])  # once a pass for each repo, however many tickets
        self.go()
        self.assertEqual(self.d.notes, [f"not picked up IOS-1 [{why}]", f"not picked up IOS-2 [{why}]"])
        self.assertEqual((self.d.terminal.started, list(self.d.approved)), (["API-2"], ["API-2"]))
        led = ap.Ledger(self.path)
        self.assertEqual(ap.status_json(led, self.cfg["repos"], {})["refusals"],
                         [{"id": "IOS-1", "reasons": [why]}, {"id": "IOS-2", "reasons": [why]}])
        self.d.config_problems.clear()
        self.assertEqual(self.go().data["refusals"], {"IOS-2": [why, "repo-cap-ios"]})
        self.assertEqual(self.d.terminal.started, ["API-2", "IOS-1"])

    def test_a_run_somebody_started_there_is_adopted_all_the_same(self):
        self.d.config_problems["/r/ios"] = "no config"
        self.d.tickets, self.d.existing_map["IOS-1"] = [ticket(1)], "run folder"
        self.go()
        self.assertEqual(self.status("IOS-1"), "adopted")

    def test_the_real_config_check_and_what_check_and_start_say(self):
        r = Repo()
        self.addCleanup(r.close)
        for name in AGENT_ENVS:
            r.env.pop(name, None)
        config = r.main / ".harness" / "config.toml"
        plain, real = config.read_text(), ap.Runs()

        def policy(name):
            config.write_text(plain.replace("[repo]\n", f'[repo]\npolicy = "{name}"\n'))

        def check():
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                return ap.main(["check"], self.d), out.getvalue()

        with mock.patch.dict(os.environ, {"HARNESS_HOME": r.env["HARNESS_HOME"], "PATH": r.env["PATH"]}):
            ap.home().mkdir(parents=True)
            (ap.home() / "config.toml").write_text(f'owner = "me"\n[repos.ios]\npath = "{r.main}"\nteam = "IOS"\n{self.JIRA}')
            self.d.config_problem, self.d.others = real.config_problem, [ticket(1)]
            policy("solo")
            self.assertEqual((real.config_problem(str(r.main)), check()[0]), ("", 0))
            r.sh("git", "rm", "-rq", "--cached", ".harness")
            r.sh("git", "commit", "-q", "-m", "no harness files")
            r.sh("git", "push", "-q", "origin", "main")
            for name, words in (("solo", ("Solo repo", "commit")), ("team", ("is approved", "harness approve-config"))):
                with self.subTest(name):
                    policy(name)
                    code, said = check()
                    self.assertEqual(code, 1, said)
                    [line] = [line for line in said.splitlines() if line.startswith("[repos.ios] ") and "_cap " not in line]
                    err = io.StringIO()
                    with contextlib.redirect_stderr(err):
                        self.assertEqual(ap.main(["start", "IOS-1"], self.d), 1)
                    for word in words:
                        self.assertIn(word, line)
                        self.assertIn(word, err.getvalue())
                    self.assertEqual(ap.requests(), {})
            self.assertEqual(r.h("approve-config")[0], 0)
            self.assertEqual((real.config_problem(str(r.main)), check()[0]), ("", 0))
            config.write_text("[repo\n")
            self.assertIn("not valid TOML", real.config_problem(str(r.main)))  # and it does not end the loop

    def test_a_jira_that_cannot_be_read_is_told_once_and_the_runs_are_watched(self):
        for error in (urllib.error.URLError("network is unreachable"), TimeoutError("timed out"),
                      RuntimeError("Authentication required"), ValueError("not JSON"), KeyError("data")):
            with self.subTest(error=error):
                self.setUp()
                self.deliver()
                self.d.tracker_fails = error
                status, told = self.turn(self.RED)
                self.assertEqual((status, len(told)), ("blocked", 2))  # the PR watch went on
                [note] = [note for note in told if "Jira" in note]
                self.assertIn(repr(error), note)
                self.window("busy")
                self.assertEqual(self.turn(self.RED), ("blocked", []))
                self.d.tracker_fails, self.d.tickets = None, [ticket(2, id="API-2", team="")]
                self.assertEqual(self.turn(self.RED), ("blocked", []))
                self.assertEqual(self.d.terminal.started, ["IOS-1", "API-2"])
                self.d.tracker_fails = error
                self.assertEqual(len(self.turn(self.RED)[1]), 1)  # down again, so told again

    def test_a_dry_run_with_no_jira_says_so_and_keeps_nothing(self):
        self.d.tracker_fails = urllib.error.URLError("network is unreachable")
        for _ in range(2):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.go(dry=True)
            self.assertIn("network is unreachable", out.getvalue())
        self.assertEqual((self.path.exists(), self.d.notes), (False, []))

    def test_a_window_that_goes_before_a_turn_is_typed_costs_no_turn(self):
        self.deliver()
        window = self.d.terminal.windows["IOS-1"]
        self.d.terminal.goes_at_send = True
        self.assertEqual(self.turn(self.RED)[0], "blocked")
        self.assertNotIn("ci_turns", self.record())
        self.assertEqual((self.turn(self.RED), self.turns()), (("blocked", []), 0))
        self.d.terminal.goes_at_send, self.d.terminal.windows["IOS-1"] = False, window
        self.turn(self.RED)
        self.d.terminal.goes_at_send = True
        self.turn(self.RED)
        self.assertEqual((self.record()["ci_turns"]["sent"], self.turns()), (1, 1))

    def test_a_window_that_goes_before_the_answer_is_typed(self):
        self.work()
        self.d.states["IOS-1"].update(waiting="owner", waiting_reason="pick a colour", pr="https://x/7")
        self.later(5)
        self.clear()
        self.d.terminal.goes_at_send = True
        [note] = self.later(20)
        self.assertIn("its window is gone", note)
        self.assertEqual((self.status("IOS-1"), self.d.terminal.sent), ("blocked", []))

    def answered_with_no_window(self):
        """The owner has answered a run with a PR whose window is gone, and one pass has seen that."""
        self.work()
        self.d.states["IOS-1"].update(waiting="owner", waiting_reason="pick a colour", pr="https://x/7")
        self.later(5)
        window = self.d.terminal.windows.pop("IOS-1")
        self.clear()
        self.assertEqual((self.later(5), self.status("IOS-1")), ([], "blocked"))
        return window

    def test_an_answered_run_that_goes_on_in_another_window_is_running_and_nobody_is_told(self):
        self.answered_with_no_window()
        self.d.used["IOS-1"] = self.d.t + 60
        self.assertEqual((self.later(10), self.status("IOS-1")), ([], "running"))

    def test_an_answered_run_that_goes_on_after_the_notice_is_running(self):
        self.answered_with_no_window()
        self.assertEqual(len(self.later(10)), 1)
        self.d.used["IOS-1"] = self.d.t + 60
        self.assertEqual((self.later(10), self.status("IOS-1")), ([], "running"))
        self.assertNotIn("window_gone", self.record())

    def test_an_answered_run_whose_window_is_back_is_told_the_answer(self):
        window = self.answered_with_no_window()
        self.later(5)
        self.d.terminal.windows["IOS-1"] = window
        self.assertEqual((self.later(10), self.status("IOS-1")), ([], "running"))
        self.assertEqual(self.d.terminal.sent, [("IOS-1", "/harness:build IOS-1 --unattended --answered")])

    def test_a_new_question_after_an_answer_with_no_window_is_told(self):
        for passes in (0, 1):  # before and after the notice that the window is gone
            with self.subTest(passes):
                self.setUp()
                self.answered_with_no_window()
                self.later(5 * passes)
                self.d.states["IOS-1"].update(waiting="owner", waiting_reason="pick a size")
                [note] = self.later(10)
                self.assertIn("pick a size", note)

    def test_an_answered_claim_that_was_sent_back_with_no_window_is_told_too(self):
        """At review round 3 it is blocked already when the owner answers, so the old notice says nothing of the window."""
        self.d.verdict = self.FAILED
        self.d.sends_back = {**self.BACK, "waiting": "owner", "waiting_reason": "Review round 3 ended"}
        self.claim()
        self.later(5)
        self.d.terminal.windows.clear()
        self.clear()
        [note] = self.later(20)
        self.assertIn("its window is gone", note)
        self.assertIn("--unattended --returned", note)
        self.assertEqual(self.status("IOS-1"), "blocked")
        self.d.used["IOS-1"] = self.d.t + 60
        self.assertEqual((self.later(15), self.status("IOS-1")), ([], "running"))

    def test_a_window_that_goes_before_a_cap_is_typed_still_waits_on_the_owner(self):
        self.work(token_cap=1000)
        self.d.states["IOS-1"]["pr"], self.d.tokens["IOS-1"] = "https://x/7", 1500
        self.d.terminal.goes_at_send = True
        told = self.later(10)
        self.assertEqual((self.status("IOS-1"), len(told), self.d.terminal.sent), ("blocked", 1, []))
        self.assertIn("run cap: tokens", told[0])

    def test_a_window_that_goes_before_a_claim_is_sent_back(self):
        self.claim()
        self.d.verdict, self.d.sends_back = self.FAILED, self.BACK
        self.d.terminal.goes_at_send = True
        self.go()
        self.d.notes.clear()
        self.go()
        self.assertEqual((self.status("IOS-1"), len(self.d.notes)), ("blocked", 1))
        self.assertIn("its window is gone", self.d.notes[0])

    def test_a_window_that_goes_before_the_cleanup_is_typed(self):
        self.deliver()
        self.d.prs["https://x/7"] = "MERGED"
        self.d.terminal.goes_at_send = True
        self.assertEqual(self.turn({}), ("delivered", []))
        self.assertEqual(self.turn({}), ("delivered", []))

    def test_green_with_only_the_first_checks_listed_does_not_start_the_turns_over(self):
        """GitHub lists the checks of a new head one by one, and a quick one can pass before the others are there."""
        self.deliver()
        self.turn(self.RED)  # 3 checks
        self.works(head="b")
        self.turn({"checks": 1})
        self.assertEqual(self.record()["ci_turns"]["sent"], 1)
        self.turn({"checks": 2})  # still growing
        self.assertEqual(self.record()["ci_turns"]["sent"], 1)
        self.turn(self.RED)
        self.assertEqual((self.record()["ci_turns"]["sent"], self.turns()), (2, 2))
        self.assertIn("yours", self.turn(self.RED)[1][0])

    def test_green_with_fewer_checks_counts_once_no_more_are_added(self):
        self.deliver()
        self.turn(self.RED)
        self.works(head="b")
        self.turn({"checks": 2})
        self.assertIn("ci_turns", self.record())
        self.assertEqual(self.turn({"checks": 2})[0], "delivered")
        self.assertNotIn("ci_turns", self.record())
        self.turn(self.RED)  # and a blocked ticket is not left red for good either
        self.d.heads["https://x/7"] = "c" * 40
        self.assertEqual(self.turn({"checks": 2})[0], "blocked")
        self.assertEqual(self.turn({"checks": 2})[0], "delivered")

    def test_a_ledger_that_kept_only_whether_there_are_checks_still_reads(self):
        self.deliver()
        self.turn(self.RED)
        led = ap.Ledger(self.path)
        led.tickets["IOS-1"]["ci_turns"]["checks"] = True
        led.save()
        self.assertEqual(self.turn({})[0], "delivered")
        self.assertNotIn("ci_turns", self.record())

    # caps computed from the Scorecards of finished runs
    def test_with_no_cap_set_a_run_stops_at_two_times_the_median(self):
        for finished, cap in (([100, 900, 200], 400), ([400, 100, 200, 300], 500), ([662_000, 803_000, 1_285_000], 1_606_000)):
            with self.subTest(finished):
                self.setUp()
                self.d.finished = finished
                self.work()
                self.d.tokens["IOS-1"] = cap - 1
                self.assertEqual(self.later(10), [])
                self.d.terminal.sent.clear()  # the warning before the cap
                self.d.tokens["IOS-1"] = cap
                self.assert_stopped(self.later(10), "run cap: tokens", f"{cap:,} of {cap:,} tokens")

    QUICK, FULL = [("quick", 100_000)] * 5, [("full", 600_000)] * 5

    def cap_of(self, finished, kind="", **rec):
        """The token cap of a run of this kind in `ios`, with these finished runs there. 0: none."""
        self.d.finished = finished
        rec = {"repo": "ios", **({"kind": kind} if kind else {}), **rec}
        return ap.Pass(self.cfg, ap.Ledger(self.path), self.d).caps(rec).get("tokens", 0)

    def test_a_kind_with_five_finished_runs_has_a_cap_of_its_own(self):
        both = self.QUICK + self.FULL
        self.assertEqual([self.cap_of(both, kind) for kind in ("quick", "full")], [200_000, 1_200_000])
        self.assertEqual(self.cap_of(both), 700_000)  # before its Lane is set: from all of them
        self.assertEqual(self.cap_of(both, "investigation"), 700_000)  # none of its own yet
        self.assertEqual(self.cap_of(both[1:], "quick"), 1_200_000)  # four are too few

    def test_a_repo_with_three_finished_runs_has_one_cap_and_with_two_none(self):
        finished = [("full", 662_000), ("quick", 803_000), ("full", 1_285_000)]
        for kind in ("", "quick", "full", "investigation"):
            with self.subTest(kind):
                self.assertEqual(self.cap_of(finished, kind), 1_606_000)
                self.assertEqual(self.cap_of(finished[:2], kind), 0)

    def test_an_investigation_is_capped_from_investigations_only(self):
        mixed = self.FULL + [("investigation", 50_000)] * 5
        self.assertEqual(self.cap_of(mixed, "investigation"), 100_000)
        self.assertEqual(self.cap_of(mixed, evidence="/e"), 100_000)  # before it has a run folder
        self.assertEqual(self.cap_of(mixed, "full"), 1_200_000)

    def test_the_cap_follows_the_lane_and_what_was_used_before_counts(self):
        self.d.finished = self.QUICK + self.FULL
        self.work()
        self.d.tokens["IOS-1"] = 150_000
        self.d.states["IOS-1"]["kind"] = "quick"
        self.assertEqual(self.later(5), [])
        self.d.tokens["IOS-1"] = 250_000  # over the cap of quick, and it escalated in the same five minutes
        self.d.states["IOS-1"]["kind"] = "full"
        self.assertEqual(self.later(10), [])
        self.assertEqual(self.record()["kind"], "full")
        self.d.terminal.sent.clear()  # the warning before the cap
        self.d.tokens["IOS-1"] = 1_200_000
        self.assert_stopped(self.later(5), "1,200,000 of 1,200,000 tokens")

    def test_a_quick_run_is_stopped_at_the_cap_of_quick(self):
        self.d.finished = self.QUICK + self.FULL
        self.work()
        self.d.states["IOS-1"]["kind"], self.d.tokens["IOS-1"] = "quick", 200_000
        self.assert_stopped(self.later(5), "200,000 of 200,000 tokens")

    def test_a_run_stopped_at_the_old_cap_keeps_it_whichever_way_the_new_one_lies(self):
        """A Ledger from before the update: stopped at 3 times the median."""
        for finished in ([200] * 3, self.FULL):  # 400 and 1,200,000 now, and it was stopped at 2,400
            for kind in ("", "full"):
                with self.subTest(finished=finished[0], kind=kind):
                    self.setUp()
                    self.work()
                    led = ap.Ledger(self.path)
                    led.tickets["IOS-1"].update(status="blocked", run_cap="run cap: tokens", capped={"tokens": 2400},
                                                detail="IOS-1 needs you: run cap: tokens")
                    led.save()
                    self.d.states["IOS-1"].update(waiting="owner", waiting_reason="run cap: tokens", kind=kind)
                    self.d.finished, self.d.tokens["IOS-1"] = finished, 2500
                    self.assertEqual(self.later(10), [])
                    self.assertEqual((self.status("IOS-1"), self.d.terminal.sent), ("blocked", []))  # not released
                    self.clear()
                    self.d.tokens["IOS-1"] = 2_000_000
                    self.assertEqual(self.later(10), [])
                    self.assertEqual((self.status("IOS-1"), self.d.waits), ("running", []))  # and not stopped again

    def test_the_owners_cap_for_a_kind_wins_over_the_one_for_the_repo(self):
        repo = self.cfg["repos"]["ios"]
        repo.update(token_cap=1000, token_cap_quick=300, token_cap_investigate=0)
        self.assertEqual([self.cap_of(self.FULL, kind) for kind in ("", "quick", "full", "investigation")], [1000, 300, 1000, 0])
        del repo["token_cap"]
        self.assertEqual([self.cap_of(self.FULL, kind) for kind in ("", "quick", "full")], [1_200_000, 300, 1_200_000])
        self.assertEqual(self.cap_of(self.FULL, "quick", extended={"tokens": 900}), 900)
        self.assertEqual(self.cap_of(self.FULL, "investigation", extended={"tokens": 900}), 0)

    def test_a_token_cap_of_zero_is_off_for_every_kind(self):
        self.cfg["repos"]["ios"]["token_cap"] = 0
        for kind in ("", "quick", "full", "investigation"):
            self.assertEqual(self.cap_of(self.QUICK + self.FULL, kind), 0)

    def test_the_ledger_notes_the_stop_where_the_scorecard_looks(self):
        self.d.finished = self.QUICK
        self.work()
        (ap.home() / "config.toml").write_text('[repos.ios]\npath = "/r/ios"\n')
        self.assertEqual(ap.token_use.cap_notes(Path("/r/ios"), "IOS-1"), {})
        self.d.states["IOS-1"]["kind"], self.d.tokens["IOS-1"] = "quick", 200_000
        self.later(5)
        self.assertEqual(ap.token_use.cap_notes(Path("/r/ios"), "IOS-1"), {"cap_stopped": True})

    def test_the_status_says_which_cap_a_ticket_has_and_whose_it_is(self):
        self.d.finished = self.QUICK + [("full", 600_000)]
        self.work()

        def cap(config="", **rec):
            led = ap.Ledger(self.path)
            led.data["tickets"] = {"IOS-1": {"repo": "ios", "status": "running", **rec}}
            led.save()
            code, said = self.configured(config, "status", "--json")
            self.assertEqual(code, 0, said)
            return json.loads(said)["tickets"][0].get("cap")

        self.assertEqual(cap(kind="quick"), {"tokens": 200_000, "hours": 4, "from": "kind"})
        self.assertEqual(cap(kind="full"), {"tokens": 200_000, "hours": 4, "from": "repo"})
        self.assertEqual(cap("token_cap = 2e6", kind="quick"), {"tokens": 2_000_000, "hours": 4, "from": "owner"})
        self.assertEqual(cap("token_cap_quick = 7\nhours_cap = 1.5", kind="quick"), {"tokens": 7, "hours": 1.5, "from": "owner"})
        self.assertEqual(cap(kind="quick", extended={"tokens": 300_000}), {"tokens": 300_000, "hours": 4, "from": "extended"})
        self.assertEqual(cap("token_cap = 5", extended={"tokens": 9}), {"tokens": 9, "hours": 4, "from": "extended"})
        self.assertEqual(cap("token_cap = 10", extended={"tokens": 9}), {"tokens": 10, "hours": 4, "from": "owner"})
        self.assertEqual(cap("token_cap = 0\nhours_cap = 3"), {"hours": 3, "from": "owner"})
        self.assertIsNone(cap("token_cap = 0\nhours_cap = 0"))
        self.assertIsNone(cap("token_cap = -1"))  # `check` names it
        self.assertEqual(cap(capped={"tokens": 900}), {"tokens": 900, "hours": 4, "from": "repo"})  # an older Ledger's stop
        self.assertEqual(cap(capped={"tokens": 900}, capped_from={"tokens": "kind"})["from"], "kind")
        for over in ({"status": "adopted"}, {"status": "cleaned"}, {"status": "delivered", "verdict": "not-code"}, {"repo": "gone"}):
            self.assertIsNone(cap(**over), over)
        self.d.finished = [1, 2]
        self.assertEqual(cap(), {"hours": 4, "from": "repo"})

    def test_a_stop_at_a_computed_cap_remembers_what_it_was_computed_from(self):
        self.d.finished = self.QUICK
        self.work()
        self.d.states["IOS-1"]["kind"], self.d.tokens["IOS-1"] = "quick", 200_000
        self.later(5)
        self.assertEqual((self.record()["capped"], self.record()["capped_from"]), ({"tokens": 200_000}, {"tokens": "kind"}))

    # the warning before a token cap: one message in the window, and nothing else
    def warned(self, tokens, minutes=5):
        """The messages typed into the window when the run has used this much. The owner is told nothing."""
        self.d.terminal.sent.clear()
        self.d.tokens["IOS-1"] = tokens
        self.assertEqual(self.later(minutes), [])
        self.assertEqual((self.status("IOS-1"), self.record()["detail"]), ("running", "IOS-1 running"))
        return [text for _, text in self.d.terminal.sent]

    def test_at_70_percent_of_the_token_cap_the_run_is_told_once_and_goes_on(self):
        self.work(token_cap=1_000_000)
        self.assertEqual(self.warned(699_999), [])
        [message] = self.warned(700_000)
        for text in ("IOS-1", "700,000", "1,000,000", "300,000"):  # what it has used, of what, and what is left
            self.assertIn(text, message)
        self.assertNotIn("\n", message)  # a line break would send half of it
        self.assertEqual(self.warned(900_000, minutes=15), [])
        self.assertEqual(self.d.waits, [])
        self.d.tokens["IOS-1"] = 1_000_000
        self.assert_stopped(self.later(5), "1,000,000 of 1,000,000 tokens")
        self.assertIn("Stop now", self.d.terminal.sent[0][1])

    def test_the_warning_is_no_leave_to_cut_corners(self):
        self.work(token_cap=1000)
        [message] = self.warned(700)
        for text in ("Finish what the contract asks", "start nothing it does not ask for",
                     "do not read again what you already know",
                     "The Proofs, the reviews and the Verification are the same as ever"):
            self.assertIn(text, message)
        for text in ("skip", "without review", "good enough"):
            self.assertNotIn(text, message.lower())

    def test_a_cap_the_owner_raises_is_warned_about_once_more(self):
        def extend():
            self.assertEqual(self.extend("--tokens", "3000", config="token_cap = 1000\nhours_cap = 0")[0], 0)

        for raised in (extend, lambda: self.cfg["repos"]["ios"].update(token_cap=3000)):
            for stopped in (False, True):
                with self.subTest(stopped=stopped):
                    self.setUp()
                    self.work(token_cap=1000, hours_cap=0)
                    self.assertEqual(len(self.warned(700)), 1)
                    if stopped:
                        self.d.terminal.sent.clear()
                        self.d.tokens["IOS-1"] = 1000
                        self.assert_stopped(self.later(5), "run cap: tokens")
                        self.clear()
                        self.later(5)
                    raised()
                    self.assertEqual(self.warned(2099, minutes=10), [])
                    [message] = self.warned(2100, minutes=15)
                    self.assertIn("2,100 of the 3,000 tokens", message)

    def test_a_median_that_moves_is_no_new_cap_and_another_lane_is(self):
        self.d.finished = self.QUICK + self.FULL
        self.work()
        self.d.states["IOS-1"]["kind"] = "quick"
        self.assertEqual(len(self.warned(140_000)), 1)
        self.d.finished = [("quick", 110_000)] * 5 + self.FULL
        self.assertEqual(self.warned(160_000), [])
        self.d.states["IOS-1"]["kind"] = "full"
        self.assertEqual(self.warned(839_999), [])
        self.assertEqual(len(self.warned(840_000, minutes=15)), 1)

    def test_a_window_that_cannot_be_written_to_costs_only_the_warning(self):
        self.work(token_cap=1000)
        with mock.patch.object(self.d.terminal, "send", side_effect=RuntimeError("no window")):
            self.assertEqual(self.warned(700, minutes=10), [])
            self.assertNotIn("warned", self.record())
            self.d.tokens["IOS-1"] = 1000
            [told] = self.later(10)
        self.assertIn("run cap: tokens", told)
        self.assertEqual((self.status("IOS-1"), self.d.waits), ("blocked", [("IOS-1", "run cap: tokens")]))

    def test_a_run_without_a_window_is_not_warned(self):
        for window in ("dead", "missing", "goes"):
            with self.subTest(window):
                self.setUp()
                self.work(token_cap=1000)
                self.d.states["IOS-1"]["pr"] = "https://x/7"
                if window == "goes":  # after the pass has seen it
                    self.d.terminal.goes_at_send = True
                elif window == "dead":
                    self.d.terminal.windows["IOS-1"]["status"] = window
                else:
                    self.d.terminal.windows.clear()
                self.assertEqual(self.warned(700, minutes=15), [])
                self.assertNotIn("warned", self.record())

    def test_a_run_that_waits_or_was_just_told_to_go_on_is_warned_later(self):
        self.work(token_cap=1000)
        self.d.asks_meanwhile = {"waiting": "owner", "waiting_reason": "pick a colour"}  # after the pass read its state
        self.assertEqual(self.warned(700), [])
        self.assertEqual(self.later(10), ["IOS-1 needs you: pick a colour"])
        self.assertEqual(self.d.terminal.sent, [])
        self.d.asks_meanwhile = {}
        self.clear()
        self.later(5)
        self.assertEqual(self.d.terminal.sent, [self.ANSWERED])  # one message in a pass
        self.assertEqual(len(self.warned(700, minutes=15)), 1)

    def test_a_pass_that_dies_around_the_warning_never_says_it_twice(self):
        self.work(token_cap=1000)
        self.d.terminal.die_at, self.d.tokens["IOS-1"] = "after send", 700
        with self.assertRaises(Killed):
            self.later(5)
        self.assertEqual(len(self.d.terminal.sent), 1)
        self.d.terminal.die_at = None
        self.assertEqual(self.warned(700, minutes=15), [])

    def test_warn_at_moves_the_warning_and_0_switches_it_off(self):
        for at, before, then in ((0.5, 499, 500), (0.995, 994, 995), (0, 999, None)):
            with self.subTest(at):
                self.setUp()
                self.work(token_cap=1000, warn_at=at)
                self.assertEqual(self.warned(before), [])
                if then:
                    self.assertEqual(len(self.warned(then, minutes=10)), 1)

    def test_without_a_token_cap_or_a_count_there_is_no_warning(self):
        for caps, tokens in (({"token_cap": 0}, 10 ** 9), ({"hours_cap": 9}, 10 ** 9), ({"token_cap": 1}, None)):
            with self.subTest(caps):
                self.setUp()
                self.work(**caps)
                self.assertEqual(self.warned(tokens, minutes=15), [])

    def test_a_warn_at_that_is_no_share_below_1_is_named_and_nothing_starts(self):
        for value in ("1", "1.0", "70", "-0.1", '"0.7"', "true", "nan", "inf", "[0.7]"):
            for command in (["check"], ["run", "--once"]):
                with self.subTest(value=value, command=command):
                    code, said = self.configured(f"warn_at = {value}", *command)
                    self.assertEqual(code, 1)
                    self.assertIn("[repos.ios] warn_at", said)
        for value in ("0", "0.0", "0.7", "0.99"):
            self.assertEqual(self.configured(f"warn_at = {value}", "check")[0], 0, value)

    def test_the_ledger_notes_the_warning_for_the_scorecard_and_the_status(self):
        config = "token_cap = 1000\nhours_cap = 0"

        def said(config=config):
            code, out = self.configured(config, "status", "--json")
            self.assertEqual(code, 0, out)
            [found] = json.loads(out)["tickets"]
            return found.get("warned"), ap.token_use.cap_notes(ap.home().parent / "repo", "IOS-1")

        self.work(token_cap=1000, hours_cap=0)
        self.warned(699)
        self.assertEqual(said(), (None, {}))
        self.warned(700)
        self.assertEqual(said(), (True, {"cap_warned": True}))
        # A raised cap was not warned about yet. The Scorecard still says that the run was warned once.
        self.assertEqual(said("token_cap = 3000\nhours_cap = 0"), (None, {"cap_warned": True}))
        self.assertEqual(said("token_cap = 0\nhours_cap = 2"), (None, {"cap_warned": True}))

    def test_a_dry_run_says_that_it_would_warn_and_changes_nothing(self):
        self.work(token_cap=1000)
        self.d.tokens["IOS-1"], before, out = 700, self.path.read_bytes(), io.StringIO()
        with contextlib.redirect_stdout(out):
            self.go(dry=True)
        self.assertIn("would warn IOS-1", out.getvalue())
        self.assertEqual((self.path.read_bytes(), self.d.terminal.sent), (before, []))

    def test_with_no_cap_set_a_run_stops_after_four_hours(self):
        self.d.finished = [100]
        self.work()
        self.assertEqual(self.later(230), [])
        self.assert_stopped(self.later(30), "run cap: hours", "4.0 of 4 hours")

    def test_with_no_scorecard_to_compute_from_no_cap_applies(self):
        for finished in ([], ValueError("half a file")):
            with self.subTest(finished):
                self.setUp()
                self.d.finished = finished
                self.work()
                self.d.tokens["IOS-1"] = 10 ** 12
                self.assertEqual(self.later(600), [])
                self.assertEqual((self.status("IOS-1"), self.d.waits, self.d.token_reads), ("running", [], []))

    def test_a_scorecard_with_an_odd_count_is_left_out_and_ends_no_pass(self):
        """The harness writes no such count, but a Scorecard is a file anybody can edit."""
        odd = [float("nan"), float("inf"), -3, 0, "12", [1], True]
        for finished, cap in ((odd, 0), (odd + [300] * 3, 600)):
            with self.subTest(finished):
                self.setUp()
                self.d.finished = finished
                self.work()
                self.d.tokens["IOS-1"] = 600
                told = self.later(5)
                self.assertEqual(self.status("IOS-1"), "blocked" if cap else "running", told)
                self.assertEqual(self.cap_of(finished), cap)

    def test_each_cap_is_filled_in_alone(self):
        for caps, tokens, reason in (({"token_cap": 5000}, 700, "4.0 of 4 hours"), ({"hours_cap": 9}, 700, "700 of 600 tokens"),
                                     ({"token_cap": 0}, 700, "4.0 of 4 hours"), ({"hours_cap": 0}, 700, "700 of 600 tokens")):
            with self.subTest(caps):
                self.setUp()
                self.d.finished = [300] * 3
                self.work(**caps)
                self.d.tokens["IOS-1"] = tokens
                self.assert_stopped(self.later(300), reason)

    def test_zero_means_no_cap_and_no_default(self):
        self.d.finished = [200]
        self.work(token_cap=0, hours_cap=0)
        self.d.tokens["IOS-1"] = 10 ** 12
        self.assertEqual(self.later(600), [])
        self.assertEqual((self.status("IOS-1"), self.d.waits, self.d.token_reads, self.d.card_reads),
                         ("running", [], [], []))

    def test_scorecards_are_read_once_per_pass_and_repo_and_only_when_a_cap_is_not_set(self):
        self.d.finished = [200]
        self.d.tickets = [ticket(n, id=f"API-{n}", team="") for n in (1, 2)]
        self.go()
        self.d.states.update({t: self.state() for t in ("API-1", "API-2")})
        self.d.card_reads.clear()
        self.go()
        self.assertEqual(self.d.card_reads, ["/r/api"])
        self.go()
        self.assertEqual(self.d.card_reads, ["/r/api"] * 2)
        self.cfg["repos"]["api"].update(token_cap=5000, hours_cap=5)
        self.go()
        self.assertEqual(self.d.card_reads, ["/r/api"] * 2)

    def test_a_default_that_moves_after_the_answer_does_not_stop_the_run_again(self):
        """Only the owner sets a higher cap. A median that moved with another finished run is not their word."""
        self.d.finished = [300] * 3
        self.work()
        self.d.tokens["IOS-1"] = 600
        self.later(5)
        self.clear()
        self.d.finished, self.d.tokens["IOS-1"] = [300, 400, 400], 5000
        self.assertEqual(self.later(30), [])
        self.assertEqual((self.status("IOS-1"), len(self.d.waits)), ("running", 1))
        self.assertEqual(self.record()["usage"]["tokens"], 5000)  # still counted, so `extend` knows it

    def test_check_shows_each_cap_and_where_it_comes_from(self):
        def lines(config):
            code, said = self.configured(config, "check")
            self.assertEqual((code, said.splitlines()[-1]), (0, "OK"))
            *tokens, hours = [line for line in said.splitlines()[:-1] if not line.startswith("[day] ")]
            self.assertTrue(all(line.startswith("[repos.ios] token_cap") for line in tokens), said)
            self.assertTrue(hours.startswith("[repos.ios] hours_cap "), said)
            self.assertIn(len(tokens), (1, 4))  # one that holds for every run, or one for each kind and before the Lane
            return (*tokens, hours)

        tokens, hours = lines("token_cap = 2_000_000\nhours_cap = 1.5")
        self.assertIn("2,000,000 (configured", tokens)
        self.assertIn("1.5 (configured", hours)
        self.assertEqual(self.d.card_reads, [])
        for line in lines(""):
            self.assertIn("no default can be computed", line)
            self.assertIn("no cap applies", line)
        self.d.finished = [100_000, 300_000, 400_000_000]
        self.d.card_reads.clear()
        *tokens, hours = lines("")
        for line in tokens:
            self.assertIn("600,000 (computed: 2 times the median of all 3 finished runs", line)
            self.assertIn("token_cap = 0", line)  # the way out
        self.assertIn("4 (computed", hours)
        self.assertIn("hours_cap = 0", hours)
        self.assertEqual(len(self.d.card_reads), 1)
        tokens, hours = lines("token_cap = 0")
        self.assertIn("off", tokens)
        self.assertIn("4 (computed", hours)
        self.d.finished = ValueError("half a file")
        self.assertIn("half a file", lines("")[0])

    def test_check_shows_the_cap_of_each_kind_and_which_have_too_few_runs(self):
        def lines(config=""):
            code, said = self.configured(config, "check")
            self.assertEqual(code, 0, said)
            return [line.removeprefix("[repos.ios] ") for line in said.splitlines() if "token_cap" in line]

        self.d.finished = self.QUICK + [("full", 600_000)] * 2
        quick, full, investigation, before = lines()
        self.assertIn("quick: 200,000 (computed: 2 times the median of 5 finished quick runs", quick)
        self.assertIn("full: 200,000 (computed: 2 times the median of all 7 finished runs", full)
        self.assertIn("too few full runs yet: 2 of 5", full)
        self.assertIn("too few investigation runs yet: 0 of 5", investigation)
        self.assertIn("before the Lane is set: 200,000", before)
        self.assertNotIn("too few", quick + before)
        self.d.finished = [("quick", 5), ("full", 5)]
        for line in lines():
            self.assertIn("no default can be computed", line)
            self.assertIn("2 of 3", line)
        self.d.finished = self.QUICK
        quick, full, investigation, before = lines("token_cap = 9\ntoken_cap_investigate = 0\ntoken_cap_full = 2_000")
        self.assertIn("quick: 9 (configured)", quick)
        self.assertIn("full: 2,000 (configured)", full)
        self.assertIn("investigation: off (configured as 0)", investigation)
        self.assertIn("before the Lane is set: 9 (configured)", before)

    def test_check_names_each_setting_that_jira_needs(self):
        for config, missing in (("", ("site", "email")), ('jira = "acme.atlassian.net"\n', ("site", "email")),
                                ('[jira]\nsite = "acme.atlassian.net"\n', ("email",)), ('[jira]\nsite = ""\nemail = "a@b.c"\n', ("site",))):
            with self.subTest(config), mock.patch.object(self, "JIRA", config if config.startswith("[") else ""):
                code, said = self.configured("", "check")
                if config.startswith("jira"):
                    path = ap.home() / "config.toml"
                    path.write_text(config + path.read_text())
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out):
                        code, said = ap.main(["check"], self.d), out.getvalue()
                self.assertEqual((code, [name for name in ("site", "email") if f"config: [jira] {name}" in said]), (1, list(missing)))
        (ap.home() / "config.toml").write_text(self.JIRA)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(ap.main(["check"], self.d), 1)
        self.assertIn("owner (Jira account id)", out.getvalue())

    def test_check_and_extend_need_no_jira_token(self):
        self.work()
        with mock.patch.object(ap.jira, "Jira", side_effect=RuntimeError("no token")):
            self.d, fake = None, self.d
            self.assertEqual(self.configured("token_cap = 5", "check")[0], 0)
            code, said = self.configured("token_cap = 5", "extend", "NOPE-9", "--tokens", "9")
            self.d = fake
        self.assertEqual(code, 1)
        self.assertIn("NOPE-9", said)

    def test_the_real_scorecards_give_the_tokens_of_finished_runs_as_a_running_one_is_counted(self):
        count = {"input": 1, "output": 20, "cache_write": 300, "cache_read": 4000, "sessions": 1}
        none = {**count, "input": 0, "output": 0, "cache_write": 0}
        rows = {"_archive/A-1": {"claimed": "2026-12-01", "tokens": count, "kind": "investigation", "lane": "full"},
                "_archive/A-2": {"lane": "quick", "delivered": "2026-12-01", "tokens": {**count, "output": 0}},  # from before claims
                "_archive/A-3": {"claimed": "2026-12-01", "tokens": "unknown"}, "_archive/A-4": {"claimed": "2026-12-01"},
                "_archive/A-5": {"claimed": "2026-12-01", "tokens": none},  # a session with nothing in it: not known
                "A-6": {"claimed": "", "delivered": "", "tokens": count}, "A-7": {"claimed": "2026-12-02", "tokens": count}}
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "-q", repo], check=True)
            for name, card in rows.items():
                folder = Path(repo) / "task" / name
                folder.mkdir(parents=True)
                (folder / "state.yaml").write_text("")
                (folder / "scorecard.json").write_text(json.dumps(card))
            real = ap.Real.__new__(ap.Real)
            self.assertEqual(sorted(real.finished_tokens(repo)), [("investigation", 321), ("quick", 301), ("unknown", 321)])

    # `autopilot extend`
    def extend(self, *argv, config="token_cap = 1000\nhours_cap = 2"):
        """`autopilot.py extend IOS-1 <argv>` on this config. Gives (exit, output)."""
        return self.configured(config, "extend", "ios-1", *argv)

    def capped(self, tokens=1500):
        self.work(token_cap=1000, hours_cap=2)
        self.d.tokens["IOS-1"] = tokens
        self.assert_stopped(self.later(5), "run cap: tokens")
        self.d.terminal.sent.clear()

    def goes_on_and_stops_at(self, cap):
        """After both the new cap and the owner's answer: told once to go on, and stopped again only at the new cap."""
        self.assertEqual(self.later(10), [])
        self.assertEqual((self.status("IOS-1"), self.d.terminal.sent), ("running", [self.ANSWERED]))
        self.d.tokens["IOS-1"] = cap - 1
        self.assertEqual(self.later(10), [])
        self.d.terminal.sent.clear()
        self.d.tokens["IOS-1"] = cap
        self.assert_stopped(self.later(10), f"{cap:,} of {cap:,} tokens")
        self.assertEqual(self.d.waits, [("IOS-1", "run cap: tokens")] * 2)

    def test_extend_then_clear(self):
        self.capped()
        code, said = self.extend("--tokens", "3000")
        self.assertEqual(code, 0)
        for text in ("3,000", "harness owner-token IOS-1 clear", "harness wait IOS-1 clear", "Tower"):  # the next step
            self.assertIn(text, said)
        self.assertEqual(self.later(10), [])  # the wait is the owner's to clear, so nothing moves before that
        self.assertEqual((self.status("IOS-1"), self.d.states["IOS-1"]["waiting"]), ("blocked", "owner"))
        self.clear()
        self.goes_on_and_stops_at(3000)

    def test_clear_then_extend_before_the_next_pass(self):
        self.capped()
        self.clear()
        code, said = self.extend("--tokens", "3000")
        self.assertEqual(code, 0)
        self.assertNotIn("owner-token", said)
        self.goes_on_and_stops_at(3000)

    def test_clear_then_extend_after_the_run_went_on(self):
        self.capped()
        self.clear()
        self.later(10)
        self.assertEqual(self.extend("--tokens", "3000")[0], 0)
        self.goes_on_and_stops_at(3000)

    def test_extend_raises_the_hours_and_both_at_once(self):
        self.work(token_cap=1000, hours_cap=2)
        self.d.tokens["IOS-1"] = 10
        self.later(110)
        self.assertEqual(self.extend("--hours", "3")[0], 0)
        self.assertEqual(self.later(55), [])
        self.assertEqual(self.extend("--hours", "3.5", "--tokens", "2_000")[0], 0)
        self.assertEqual(self.later(30), [])
        self.assert_stopped(self.later(15), "3.5 of 3.5 hours")

    def test_extend_raises_a_computed_cap_and_the_ticket_keeps_its_own(self):
        self.d.finished = [300] * 3
        self.work()
        self.d.tokens["IOS-1"] = 600
        self.later(5)
        self.assertEqual(self.extend("--tokens", "600", config="")[0], 1)
        self.assertEqual(self.extend("--tokens", "700", config="")[0], 0)
        self.d.terminal.sent.clear()
        self.clear()
        self.d.finished = [9000] * 3  # the owner's number holds, whatever the median does
        self.assertEqual(self.later(10), [])
        self.d.terminal.sent.clear()
        self.d.tokens["IOS-1"] = 700
        self.assert_stopped(self.later(5), "700 of 700 tokens")

    def test_a_higher_or_switched_off_cap_of_the_repo_wins_over_an_extended_one(self):
        for cap in (9000, 0):
            with self.subTest(cap):
                self.setUp()
                self.work(token_cap=1000, hours_cap=0)
                self.assertEqual(self.extend("--tokens", "2000")[0], 0)
                self.cfg["repos"]["ios"]["token_cap"] = cap
                self.d.tokens["IOS-1"] = 8999
                self.assertEqual(self.later(10), [])
                self.assertEqual(self.d.waits, [])

    def test_each_refusal_of_extend_says_why_and_changes_nothing(self):
        self.capped()
        self.d.tokens["IOS-1"] = 1800  # it went on after it was told to stop, and no pass has counted that
        saved = ap.Ledger(self.path)

        def refused(want, *argv, config="token_cap = 1000\nhours_cap = 2", **rec):
            with self.subTest(want=want, argv=argv, rec=rec):
                led = ap.Ledger(self.path)
                led.data["tickets"] = {"IOS-1": {**saved.tickets["IOS-1"], **rec}} if "gone" not in rec else {}
                led.save()
                before = {p: p.read_bytes() for p in ap.home().rglob("*") if p.is_file() and p.name != "config.toml"}
                code, said = self.extend(*argv, config=config)
                self.assertEqual(code, 1, said)
                self.assertIn(want, said)
                after = {p: p.read_bytes() for p in ap.home().rglob("*") if p.is_file() and p.name != "config.toml"}
                after.pop(ap.home() / "autopilot.lock", None)
                before.pop(ap.home() / "autopilot.lock", None)
                self.assertEqual(after, before)

        for value in ("0", "-5", "nan", "inf", "many", "", "5M"):
            refused("positive number", "--tokens", value)
            refused("positive number", "--hours", value)
        refused("does not know", "--tokens", "9000", gone=True)
        refused("adopted", "--tokens", "9000", status="adopted")
        refused("cap in force is 1,000", "--tokens", "1000")
        refused("cap in force is 1,000", "--tokens", "999")
        refused("cap in force is 2", "--hours", "2")
        refused("has used 1,800", "--tokens", "1700")
        refused("has used 1,800", "--tokens", "1800")  # the next pass would stop it at once
        refused("has used 2.5", "--hours", "2.5", usage={"seconds": 9000})
        refused("has used 1,800", "--hours", "9", "--tokens", "1700")  # one refused: neither is written
        refused("no token cap", "--tokens", "9000", config="token_cap = 0")
        refused("no hours cap", "--hours", "9", config="token_cap = 1000")
        refused("not in config.toml", "--tokens", "9000", repo="gone")
        refused("[repos.ios] hours_cap", "--tokens", "9000", config="hours_cap = -1")
        for status in ("failed", "lost", "cleaning", "cleaned"):
            refused("is over", "--tokens", "9000", status=status)
        self.d.states["IOS-1"].update(status="claimed-done", waiting="", done=True)
        for status in ("running", "blocked", "delivered"):
            refused("is over", "--tokens", "9000", status=status)
        self.d.states["IOS-1"] = None
        refused("is over", "--tokens", "9000", status="delivered")
        self.assertEqual((self.d.terminal.sent, self.d.terminal.closed, len(self.d.waits)), ([], [], 1))

    def test_extend_in_a_repo_whose_folder_is_gone_says_so(self):
        self.work(token_cap=1000)
        before = self.path.read_bytes()
        (ap.home() / "config.toml").write_text('owner = "me"\n[repos.ios]\npath = "/nowhere/ios"\nteam = "IOS"\ntoken_cap = 1000\n')
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            self.assertEqual(ap.main(["extend", "IOS-1", "--tokens", "3000"], self.d), 1)
        self.assertIn("/nowhere/ios", out.getvalue())
        self.assertEqual(self.path.read_bytes(), before)

    def test_extend_needs_a_number_and_says_it_is_the_new_total(self):
        self.work(token_cap=1000)
        with self.assertRaises(SystemExit) as e:
            self.extend()
        self.assertEqual(e.exception.code, 2)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            ap.main(["extend", "--help"])
        self.assertIn("new total", out.getvalue())

    def test_a_delivered_run_the_owner_took_back_can_be_extended_at_once(self):
        self.work(token_cap=1000)
        self.d.states["IOS-1"].update(status="claimed-done", pr="https://x/7", done=True)
        self.later(5)
        self.assertEqual(self.status("IOS-1"), "delivered")
        self.d.states["IOS-1"].update(status="work", done=False)
        self.assertEqual(self.extend("--tokens", "3000")[0], 0)

    def test_the_real_token_count_leaves_out_cache_reads_and_keeps_unknown(self):
        real = ap.Real.__new__(ap.Real)
        count = {"input": 1, "output": 20, "cache_write": 300, "cache_read": 4000, "sessions": 1}
        for given, want in ((count, 321), ("unknown", None)):
            with mock.patch.object(ap.core, "Run"), mock.patch.object(ap.learn, "transcript_tokens", return_value=given):
                self.assertEqual(real.run_tokens("/r/ios", "IOS-1"), want)
        with mock.patch.object(ap.core, "Run"), \
                mock.patch.object(ap.learn, "transcript_tokens", side_effect=FileNotFoundError):  # deleted meanwhile
            self.assertIsNone(real.run_tokens("/r/ios", "IOS-1"))

    def test_the_real_token_count_reads_a_run_whose_folder_is_archived(self):
        """A cleanup uses tokens too, and the pass that sees its end finds no run folder any more."""
        real, asked = ap.Real.__new__(ap.Real), []
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "-q", repo], check=True)
            with mock.patch.object(ap.learn, "transcript_tokens", side_effect=lambda run, state: asked.append(state.ticket)):
                real.run_tokens(repo, "IOS-1")
        self.assertEqual(asked, ["IOS-1"])

    def test_the_real_count_of_the_verifiers_reviews_leaves_out_cache_reads_and_unknown_ones(self):
        real, used = ap.Real.__new__(ap.Real), {"input": 1, "output": 20, "cache_write": 300, "cache_read": 4000}
        row = {"kind": "code", "n": 1, "usd": 1, "at": "2027-01-01T10:00:00+00:00"}
        for spent, want in (([], 0), ([{**row, "tokens": "unknown"}], 0),
                            ([{**row, "tokens": used}, {**row, "tokens": "unknown"}, {**row, "tokens": used}], 642)):
            with mock.patch.object(ap.verification, "history", return_value=[{"head": "a", "at": row["at"], "spent": spent}]):
                self.assertEqual(real.review_tokens("/r/ios", "IOS-1"), want)
        with mock.patch.object(ap.verification, "history", side_effect=OSError("gone")):
            self.assertIsNone(real.review_tokens("/r/ios", "IOS-1"))

    # the day: with a Day ceiling set, what every run and the Verifier's reviews use is kept per local day
    NIGHT = datetime(2027, 1, 1, 23, 0, tzinfo=timezone.utc).timestamp()
    FREE = {"token_cap": 0, "hours_cap": 0}
    FAR = 10 ** 15

    def day_work(self, **day):
        """A run in a repo without caps, seen working at 23:05 on 1 January in UTC, with a ceiling that is never reached."""
        self.cfg["day"] = {"token_ceiling": self.FAR, "timezone": "UTC", **day}
        self.d.t = self.NIGHT
        self.work(**self.FREE)

    def days(self):
        """{day: (runs, reviews, runs that could not be counted)} as the Ledger on disk has it."""
        return {day: (row["runs"], row["reviews"], len(row["uncounted"]))
                for day, row in ap.Ledger(self.path).data["day_use"]["days"].items()}

    def test_with_a_ceiling_a_run_without_caps_is_counted_and_never_capped(self):
        self.day_work()
        self.d.tokens["IOS-1"] = 10 ** 12
        self.assertEqual(self.later(50), [])
        self.assertEqual((self.status("IOS-1"), self.d.waits, self.d.terminal.sent), ("running", [], []))
        self.assertEqual((self.record()["usage"]["tokens"], self.days()), (10 ** 12, {"2027-01-01": (10 ** 12, 0, 0)}))

    def test_a_run_over_midnight_counts_in_each_day_what_it_used_there(self):
        self.day_work()
        self.d.tokens["IOS-1"] = 100_000
        self.later(5)
        self.d.tokens["IOS-1"] = 300_000
        self.later(45)  # 23:55
        self.assertEqual(self.days(), {"2027-01-01": (300_000, 0, 0)})
        self.d.tokens["IOS-1"] = 500_000
        self.later(10)  # every pass reads the Ledger from disk again, as after a restart
        self.assertEqual(self.days(), {"2027-01-01": (300_000, 0, 0), "2027-01-02": (200_000, 0, 0)})

    def test_what_was_used_while_the_loop_was_off_counts_in_the_day_of_the_pass_that_finds_it(self):
        self.day_work()
        self.d.tokens["IOS-1"] = 300_000
        self.later(5)
        self.d.t += 2 * 24 * 3600
        self.d.tokens["IOS-1"] = 900_000
        self.later(5)
        self.assertEqual(self.days(), {"2027-01-01": (300_000, 0, 0), "2027-01-03": (600_000, 0, 0)})

    def test_the_day_is_the_machines_unless_a_timezone_is_named(self):
        """23:10 in UTC is already the next morning in Singapore."""
        self.addCleanup(time.tzset)
        with mock.patch.dict(os.environ, {"TZ": "Asia/Singapore"}):
            time.tzset()
            for day, want in (({}, "2027-01-02"), ({"timezone": "UTC"}, "2027-01-01"), ({"timezone": "America/New_York"}, "2027-01-01")):
                with self.subTest(day):
                    self.setUp()
                    self.cfg["day"], self.d.t = {"token_ceiling": self.FAR, **day}, self.NIGHT
                    self.work(**self.FREE)
                    self.d.tokens["IOS-1"] = 7
                    self.later(5)
                    self.assertEqual(self.days(), {want: (7, 0, 0)})

    def test_without_a_ceiling_the_ledger_is_to_the_letter_as_before(self):
        kept = []
        for day in (None, {}, {"timezone": "UTC"}, {"token_ceiling": 0}):
            for caps in (self.FREE, {"token_cap": 10 ** 9, "hours_cap": 0}):
                self.setUp()
                if day is not None:
                    self.cfg["day"] = day
                self.work(**caps)
                self.d.tokens["IOS-1"] = self.d.verify_costs = 5000
                self.later(10)
                self.d.states["IOS-1"].update(status="claimed-done", pr="https://x/7", done=True)
                self.later(10)
                data = json.loads(self.path.read_text())
                self.assertEqual(sorted(data), ["refusals", "restarts", "tickets"])
                data["tickets"]["IOS-1"].pop("contract")  # in a new folder each time
                kept.append((data, len(self.d.token_reads)))
        self.assertEqual(kept[2:], kept[:2] * 3)
        self.assertEqual(("usage" in kept[0][0]["tickets"]["IOS-1"], kept[0][1]), (False, 0))

    def test_the_verifiers_own_reviews_are_kept_apart_and_counted_once(self):
        self.day_work()
        self.d.tokens["IOS-1"], self.d.verify_costs = 300_000, 120_000
        self.d.states["IOS-1"].update(status="claimed-done", pr="https://x/7", done=True)
        self.later(5)  # the run ended between two passes, and the pass that sees it verifies the claim
        self.assertEqual((self.status("IOS-1"), self.days()), ("delivered", {"2027-01-01": (300_000, 120_000, 0)}))
        self.later(60)
        self.assertEqual(self.days(), {"2027-01-01": (300_000, 120_000, 0)})
        self.d.tokens["IOS-1"] += 50_000  # the owner asked the delivered run something
        self.later(5)
        self.assertEqual(self.days()["2027-01-02"], (50_000, 0, 0))

    def test_an_adopted_run_and_one_that_waits_are_counted_too(self):
        self.cfg["day"], self.d.t = {"token_ceiling": self.FAR, "timezone": "UTC"}, self.NIGHT
        self.go()
        self.d.existing_map["IOS-1"] = "run folder"
        self.d.tickets, self.d.states["IOS-1"] = [ticket(1)], self.state(waiting="owner", waiting_reason="pick a colour")
        self.d.tokens["IOS-1"] = 5000
        self.later(10)
        self.assertEqual((self.status("IOS-1"), self.days()), ("adopted", {"2027-01-01": (5000, 0, 0)}))

    def test_a_run_whose_tokens_cannot_be_counted_adds_nothing_and_is_named_in_its_day(self):
        self.day_work()
        self.d.used["IOS-1"] = self.d.t
        self.later(10)
        self.assertEqual(self.days(), {"2027-01-01": (0, 0, 1)})  # once, however many passes
        self.later(60)
        self.assertEqual(self.days(), {"2027-01-01": (0, 0, 1)})  # nobody worked on it since midnight
        self.d.used["IOS-1"] = self.d.t
        self.later(5)
        self.assertEqual(self.days()["2027-01-02"], (0, 0, 1))
        self.d.tokens["IOS-1"] = 400
        self.later(5)
        self.assertEqual(self.days()["2027-01-02"], (400, 0, 0))

    def test_days_older_than_30_are_dropped(self):
        self.day_work()
        self.d.tokens["IOS-1"] = 100
        self.later(5)
        self.d.t += 30 * 24 * 3600
        self.d.tokens["IOS-1"] = 300
        self.later(5)
        self.assertEqual(self.days(), {"2027-01-01": (100, 0, 0), "2027-01-31": (200, 0, 0)})
        self.d.t += 24 * 3600
        self.later(5)
        self.assertEqual(self.days(), {"2027-01-31": (200, 0, 0)})

    def test_what_was_used_before_the_ceiling_was_set_is_in_no_day(self):
        self.d.t = self.NIGHT
        self.work(**self.FREE)
        self.d.tokens["IOS-1"], self.d.reviewed["IOS-1"] = 2_000_000, 400_000
        self.later(5)
        self.cfg["day"] = {"token_ceiling": self.FAR, "timezone": "UTC"}
        self.later(5)
        self.assertEqual(self.days(), {})
        self.d.tokens["IOS-1"] += 1000
        self.later(5)
        self.assertEqual(self.days(), {"2027-01-01": (1000, 0, 0)})

    def test_a_ticket_that_is_reset_and_goes_on_is_not_counted_twice(self):
        for when in ("counted before", "lost before the ceiling was set"):
            with self.subTest(when):
                self.setUp()
                self.day_work(**({} if when == "counted before" else {"token_ceiling": 0}))
                self.d.tokens["IOS-1"] = 300_000
                self.later(5)
                self.d.terminal.windows.clear()
                self.later(5)
                self.assertEqual(self.status("IOS-1"), "lost")
                self.cfg["day"]["token_ceiling"] = self.FAR
                self.later(5)
                led = ap.Ledger(self.path)
                led.forget("IOS-1")
                led.save()
                self.d.tokens["IOS-1"] = 310_000
                self.later(10)
                self.assertEqual(self.status("IOS-1"), "running")
                self.assertEqual(self.days(), {"2027-01-01": (310_000 if when == "counted before" else 10_000, 0, 0)})

    def test_tokens_are_read_once_a_pass_for_the_caps_and_the_day(self):
        self.day_work()
        self.cfg["repos"]["ios"].update(token_cap=10 ** 9, hours_cap=9)
        self.d.token_reads.clear()
        self.later(5)
        self.assertEqual(self.d.token_reads, ["IOS-1"])

    def test_a_dry_run_counts_nothing_in_the_ledger(self):
        self.day_work()
        self.d.tokens["IOS-1"], before = 5000, self.path.read_bytes()
        self.go(dry=True)
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_day_that_cannot_be_used_is_named_and_nothing_starts(self):
        self.d.tickets = [ticket(1)]
        cases = [("timezone", f'token_ceiling = 5\ntimezone = {value}')
                 for value in ('"Asia/Nowhere"', '""', '"../x"', "8", '"/etc"')]
        cases += [("timezone", 'timezone = "Asia/Nowhere"')]
        cases += [("token_ceiling", f"token_ceiling = {value}") for value in ("-1", '"5M"', "true", "nan", "[4]")]
        for name, lines in cases:
            for command in (["check"], ["run", "--once"]):
                with self.subTest(lines=lines, command=command):
                    code, said = self.configured(f"[day]\n{lines}", *command)
                    self.assertEqual(code, 1)
                    self.assertIn(f"[day] {name}", said)
        with mock.patch.object(self, "JIRA", ""):
            repo = ap.home().parent / "repo"
            self.configured("", "check")
            (ap.home() / "config.toml").write_text(f'owner = "me"\nday = 5\n[repos.ios]\npath = "{repo}"\n{Loop.JIRA}')
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(ap.main(["check"], self.d), 1)
            self.assertIn("[day]", out.getvalue())
        self.assertEqual((self.path.exists(), self.d.terminal.started), (False, []))
        for lines in ("token_ceiling = 5_000_000", 'token_ceiling = 0\ntimezone = "Asia/Singapore"', ""):
            self.assertEqual(self.configured(f"[day]\n{lines}", "check")[0], 0, lines)

    def test_status_says_the_days_use_when_a_ceiling_is_set(self):
        day = '[day]\ntoken_ceiling = 5_000_000\ntimezone = "Asia/Singapore"'

        def status(config):
            code, board = self.configured(config, "status")
            self.assertEqual(code, 0)
            code, found = self.configured(config, "status", "--json")
            self.assertEqual(code, 0, found)
            return [line for line in board.splitlines() if line.startswith("today")], json.loads(found)

        self.day_work(timezone="Asia/Singapore")  # 07:05 on 2 January there
        self.d.tokens["IOS-1"], self.d.reviewed["IOS-1"] = 380_000, 120_000
        self.later(5)
        [line], found = status(day)
        self.assertEqual(found["day"], {"used": 500_000, "used_by_reviews": 120_000, "uncounted_runs": 0,
                                        "ends_at": "2027-01-03T00:00:00+08:00", "token_ceiling": 5_000_000,
                                        "reached": False, "waiting": []})
        self.assertEqual(found["version"], 1)
        for text in ("500,000 tokens", "120,000", "2027-01-03 00:00"):
            self.assertIn(text, line)
        self.assertNotIn("not counted", line)
        self.d.t += 24 * 3600  # no pass has looked at the new day yet
        self.assertEqual(status(day)[1]["day"]["used"], 0)
        self.d.tokens["IOS-1"], self.d.used["IOS-1"] = None, self.d.t
        self.later(5)
        [line], found = status(day)
        self.assertEqual(found["day"]["uncounted_runs"], 1)
        self.assertIn("1 run could not be counted", line)
        for config in ("", "[day]\ntoken_ceiling = 0"):
            lines, found = status(config)
            self.assertEqual((lines, "day" in found), ([], False))
        led = ap.Ledger(self.path)
        del led.data["day_use"]
        led.save()
        [line], found = status(day)
        self.assertIn("nothing is counted yet", line)
        self.assertNotIn("day", found)

    # the Day ceiling: at it a pass picks up nothing by itself, and nothing under way is touched (ADR 0010)
    M = 1_000_000
    DAY = '[day]\ntoken_ceiling = 1_000_000\ntimezone = "UTC"'
    ROOM = "cap = 5\ntoken_cap = 0\nhours_cap = 0\n"

    def day_at(self, used, *ready, **caps):
        """IOS-1 works and the day's use is this, at a ceiling of 1M. These tickets are ready, with room for all of them.
        Gives what the owner was told."""
        self.day_work(token_ceiling=self.M)
        self.cfg["repos"]["ios"].update(cap=5, **caps)
        self.cfg["global_cap"] = 9
        self.d.tickets = [ticket(1), *(ticket(n) for n in ready)]
        self.d.tokens["IOS-1"] = used
        return self.later(5)

    def logged(self): return (ap.home() / "events.log").read_text().splitlines()

    def asked_day(self, config=DAY):
        """The `day` of `status --json`."""
        code, found = self.configured(self.ROOM + config, "status", "--json")
        self.assertEqual(code, 0, found)
        return json.loads(found)["day"]

    def test_at_the_day_ceiling_a_ready_ticket_stays_where_it_is_and_is_no_refusal(self):
        for used, started in ((self.M - 1, ["IOS-1", "IOS-3", "IOS-2"]), (self.M, ["IOS-1"]), (1_100_000, ["IOS-1"])):
            with self.subTest(used):
                self.setUp()
                self.day_at(used, 3, 2)
                led = ap.Ledger(self.path)
                self.assertEqual((self.d.terminal.started, sorted(led.tickets), led.data["refusals"]), (started, sorted(started), {}))

    def test_the_verifiers_reviews_count_toward_the_ceiling(self):
        self.d.reviewed["IOS-1"] = 400_000
        self.day_at(600_000, 2)
        self.assertEqual(self.d.terminal.started, ["IOS-1"])

    def test_at_the_day_ceiling_a_ticket_that_fails_a_check_is_refused_as_ever(self):
        self.day_at(1_100_000)
        self.d.tickets.append(ticket(3, blocked_by=[{"id": "IOS-9", "state_type": "started"}]))
        self.assertEqual(self.later(10), ["not picked up IOS-3 [blocked-by-IOS-9]"])

    def test_at_the_day_ceiling_a_run_goes_on_to_its_own_cap_and_the_answer_reaches_it(self):
        self.day_at(1_100_000, 2, token_cap=2 * self.M)
        self.assertEqual((self.later(30), self.status("IOS-1"), self.d.terminal.sent, self.d.waits), ([], "running", [], []))
        self.d.tokens["IOS-1"] = 2 * self.M
        self.assert_stopped(self.later(5), "run cap: tokens")
        self.d.terminal.sent.clear()
        self.clear()
        self.later(5)
        self.assertEqual((self.status("IOS-1"), self.d.terminal.sent), ("running", [self.ANSWERED]))
        self.assertEqual(self.d.terminal.started, ["IOS-1"])

    def test_at_the_day_ceiling_a_claim_is_verified_and_a_red_pr_gets_its_turn(self):
        self.day_at(1_100_000, 2)
        self.d.states["IOS-1"].update(status="claimed-done", pr="https://x/7", done=True)
        self.later(5)
        self.assertEqual((self.status("IOS-1"), self.d.verified), ("delivered", [("IOS-1", "a" * 40)]))
        self.d.health = {"health": "red", "failing": ["unit"]}
        self.later(5)
        self.assertEqual((self.d.terminal.sent, self.d.terminal.started), ([self.CI], ["IOS-1"]))

    def test_after_midnight_what_waited_is_taken_in_the_order_it_would_have_had(self):
        self.day_at(1_100_000, 3, 2)
        self.later(45)  # 23:55
        self.assertEqual(self.d.terminal.started, ["IOS-1"])
        self.later(5)
        self.assertEqual(self.d.terminal.started, ["IOS-1", "IOS-3", "IOS-2"])
        self.assertEqual(self.asked_day()["waiting"], [])

    def test_the_owner_is_told_once_a_day_at_the_ceiling_and_quietly_at_80_percent(self):
        self.assertEqual(self.day_at(799_999), [])
        self.assertFalse([line for line in self.logged() if "80%" in line])
        self.d.tokens["IOS-1"] = 800_000
        self.assertEqual(self.later(15), [])
        [line] = [line for line in self.logged() if "80%" in line]
        self.assertIn("800,000 of 1,000,000 tokens", line)
        self.d.tokens["IOS-1"] = 1_100_000
        self.d.tickets += [ticket(3), ticket(4)]
        [told] = self.later(20)  # every pass reads the Ledger from disk again, as after a restart
        for text in ("Day ceiling", "1,100,000 of 1,000,000 tokens", "2 ready tickets wait", "2027-01-02 00:00", "autopilot extend --today"):
            self.assertIn(text, told)
        self.assertEqual(len([line for line in self.logged() if "80%" in line]), 1)
        self.d.tickets, self.d.t = [ticket(1)], self.d.t + 3600
        self.d.tokens["IOS-1"] += self.M
        self.assertEqual(len(self.later(10)), 1)  # the next day has its own

    def test_a_day_that_goes_past_both_marks_at_once_is_told_the_ceiling_only(self):
        [told] = self.day_at(1_100_000)
        self.assertIn("no ready ticket waits", told)
        self.assertEqual(self.later(20), [])
        self.assertFalse([line for line in self.logged() if "80%" in line])

    def test_a_pass_that_could_not_look_does_not_say_how_many_wait(self):
        for why in ("paused", "Jira is down"):
            with self.subTest(why):
                self.setUp()
                self.day_at(0, 2)
                if why == "paused":
                    (ap.home() / "PAUSE").write_text("")
                else:
                    self.d.tracker_fails = OSError("no network")
                self.d.tokens["IOS-1"] = 1_100_000
                [told] = [note for note in self.later(10) if "Day ceiling" in note]
                self.assertNotIn("wait", told)

    def test_a_dry_run_at_the_ceiling_names_what_waits_and_keeps_nothing(self):
        self.day_at(900_000)
        self.d.tokens["IOS-1"], before, out = self.M, self.path.read_bytes(), io.StringIO()
        self.d.tickets.append(ticket(2))
        with contextlib.redirect_stdout(out):
            self.go(dry=True)
        self.assertIn("IOS-2 is ready and waits", out.getvalue())
        self.assertNotIn("would pick up", out.getvalue())
        self.assertEqual((self.path.read_bytes(), self.d.notes), (before, []))

    def test_a_start_the_owner_asked_for_goes_through_and_says_that_the_day_is_over_its_ceiling(self):
        self.day_at(1_100_000, 2, 3)
        self.d.notes.clear()
        code, said = self.configured(self.ROOM + self.DAY, "start", "IOS-3")
        self.assertEqual((code, len(said.splitlines())), (0, 1), said)
        self.assertIn("over its ceiling", said)
        self.assertIn("1,100,000 of 1,000,000 tokens", said)
        self.later(5)
        self.assertEqual(self.d.terminal.started, ["IOS-1", "IOS-3"])
        [told] = self.d.notes
        self.assertIn("IOS-3", told)
        self.assertIn("over its ceiling", told)
        self.assertEqual(self.asked_day()["waiting"], ["IOS-2"])
        self.d.states["IOS-3"], self.d.tokens["IOS-3"] = self.state(), 50_000
        self.later(5)
        self.assertEqual(self.asked_day()["used"], 1_150_000)

    def test_a_start_under_the_ceiling_says_nothing_of_it(self):
        self.day_at(900_000)
        self.d.tickets.append(ticket(3))
        code, said = self.configured(self.ROOM + self.DAY, "start", "IOS-3")
        self.assertEqual(code, 0, said)
        self.assertNotIn("ceiling", said)
        self.assertEqual(self.later(5), [])
        self.assertEqual(self.d.terminal.started, ["IOS-1", "IOS-3"])

    def test_the_status_says_what_the_day_ceiling_holds_back(self):
        self.day_at(1_100_000, 3, 2)
        self.assertEqual(self.asked_day(), {"used": 1_100_000, "used_by_reviews": 0, "uncounted_runs": 0, "token_ceiling": self.M,
                                            "reached": True, "waiting": ["IOS-3", "IOS-2"], "ends_at": "2027-01-02T00:00:00+00:00"})
        [line] = [line for line in self.configured(self.ROOM + self.DAY, "status")[1].splitlines() if line.startswith("today")]
        for text in ("1,100,000 tokens", "Day ceiling of 1,000,000 is reached", "2 ready tickets wait (IOS-3, IOS-2)", "2027-01-02 00:00"):
            self.assertIn(text, line)
        self.d.t += 3600  # after midnight, and no pass has looked yet
        found = self.asked_day()
        self.assertEqual((found["used"], found["reached"], found["waiting"]), (0, False, []))

    # `autopilot extend --today`
    def today(self, *argv, config=DAY, **env):
        """`autopilot.py extend --today <argv>` as from the owner's own terminal. Gives (exit, output)."""
        with mock.patch.dict(os.environ, env):
            for name in set(AGENT_ENVS) - set(env):
                os.environ.pop(name, None)
            return self.configured(self.ROOM + config, "extend", "--today", *argv)

    def test_extend_today_raises_the_ceiling_for_the_day_only(self):
        self.day_at(1_100_000, 2)
        code, said = self.today("1500000")
        self.assertEqual(code, 0, said)
        for text in ("1,500,000", "1,000,000", "2027-01-02 00:00"):
            self.assertIn(text, said)
        found = self.asked_day()
        self.assertEqual((found["token_ceiling"], found["reached"], found["waiting"]), (1_500_000, False, []))
        self.later(5)
        self.assertEqual(self.d.terminal.started, ["IOS-1", "IOS-2"])
        self.d.states["IOS-2"] = self.state()
        self.d.tokens["IOS-1"] = 1_500_000
        self.d.tickets.append(ticket(3))
        [told] = self.later(20)  # the owner's new number is told once too
        self.assertIn("1,500,000 of 1,500,000 tokens", told)
        self.later(30)  # 00:05
        self.assertEqual(self.d.terminal.started, ["IOS-1", "IOS-2", "IOS-3"])
        self.assertEqual(self.asked_day()["token_ceiling"], self.M)

    def test_extend_today_is_refused_in_an_agent_session(self):
        self.day_at(1_100_000)
        before = self.path.read_bytes()
        for name in ap.session.AGENT_ENVS:
            code, said = self.today("1500000", **{name: "1"})
            self.assertEqual(code, 1, name)
            self.assertIn(name, said)
        self.assertEqual(self.path.read_bytes(), before)

    def test_extend_today_takes_only_a_number_above_the_use_and_the_ceiling(self):
        self.day_at(1_100_000)
        before = self.path.read_bytes()
        for value, want in (("1100000", "1,100,000 already"), ("900000", "1,100,000 already"), ("0", "positive number"),
                            ("-5", "positive number"), ("nan", "positive number"), ("many", "positive number")):
            with self.subTest(value):
                code, said = self.today(value) if value != "-5" else self.configured(self.ROOM + self.DAY, "extend", "--today=-5")
                self.assertEqual(code, 1, said)
                if value != "-5":
                    self.assertIn(want, said)
        for config in ("", "[day]\ntoken_ceiling = 0", '[day]\ntoken_ceiling = "5M"'):
            code, said = self.today("1500000", config=config)
            self.assertEqual(code, 1)
            self.assertIn("token_ceiling", said)
        self.assertEqual(self.path.read_bytes(), before)
        self.setUp()
        self.day_at(500_000)
        before = self.path.read_bytes()
        code, said = self.today("900000")  # above the use, and no raise
        self.assertEqual((code, self.path.read_bytes()), (1, before))
        self.assertIn("1,000,000 already", said)

    def test_extend_takes_a_ticket_or_today(self):
        self.day_at(1_100_000)
        for argv in (["--today", "5", "IOS-1"], ["--today", "5", "--tokens", "9"], ["--tokens", "9"], []):
            with self.subTest(argv), self.assertRaises(SystemExit) as e:
                self.configured(self.ROOM + self.DAY, "extend", *argv)
            self.assertEqual(e.exception.code, 2)

    def test_extend_today_before_the_first_count_puts_no_earlier_use_on_the_day(self):
        self.d.t = self.NIGHT
        self.work(**self.FREE)
        self.d.tokens["IOS-1"] = 5 * self.M
        self.assertEqual(self.today("2000000")[0], 0)
        self.cfg["day"] = {"token_ceiling": self.M, "timezone": "UTC"}
        self.later(5)
        self.d.tokens["IOS-1"] += 7
        self.later(5)
        found = self.asked_day()
        self.assertEqual((found["used"], found["token_ceiling"]), (7, 2 * self.M))

    def test_what_was_used_while_no_ceiling_was_set_is_in_no_day(self):
        self.day_at(300_000)
        self.cfg["day"]["token_ceiling"] = 0
        self.d.tokens["IOS-1"] = 5 * self.M
        self.later(10)
        self.cfg["day"]["token_ceiling"] = self.M
        self.d.tokens["IOS-1"] = 6 * self.M
        self.d.tickets.append(ticket(2))
        self.assertEqual(self.later(5), [])
        self.assertEqual((self.days(), self.d.terminal.started), ({"2027-01-01": (300_000, 0, 0)}, ["IOS-1", "IOS-2"]))
        self.d.tokens["IOS-1"] += 1000
        self.later(5)
        self.assertEqual(self.days(), {"2027-01-01": (301_000, 0, 0)})

    def test_check_shows_the_day_ceiling_or_the_days_to_choose_one_from(self):
        def line(config):
            code, said = self.configured(config, "check")
            self.assertEqual((code, said.splitlines()[-1]), (0, "OK"), said)
            [found] = [line for line in said.splitlines() if line.startswith("[day] ")]
            return found

        self.assertIn("token_ceiling 1,000,000 (configured)", line(self.DAY))
        self.assertIn("no tokens are known", line(""))
        today, api = datetime.now().astimezone().date(), ap.home().parent / "api"
        (api / ".git").mkdir(parents=True)

        def cards(**days):
            return [{"ticket": "A", "kind": "quick", "tokens": {"by_day": {
                (today - timedelta(days=int(ago[1:]))).isoformat(): {"input": n, "output": 0, "cache_write": 0} for ago, n in days.items()}}}]
        self.d.scorecards = {"repo": cards(d1=100_000, d2=300_000, d20=9 * self.M), "api": cards(d1=600_000, d3=200_000)}
        both = f'[repos.api]\npath = "{api}"\n'
        for config in (both, both + "[day]\ntoken_ceiling = 0"):
            found = line(config)
            for text in ("none", "median 300,000", "highest 700,000", (today - timedelta(days=1)).isoformat()):
                self.assertIn(text, found)
        self.d.scorecards["api"] = ValueError("half a file")
        found = line(both)
        self.assertIn("highest 300,000", found)
        self.assertIn("without api", found)

    def test_cleanup_that_returns_without_archiving_is_blocked_and_nothing_is_closed(self):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.states["IOS-1"] = self.state(status="claimed-done", pr="p", done=True)
        self.d.prs["p"] = "MERGED"
        self.go()
        self.assertEqual(self.status("IOS-1"), "cleaning")
        self.go()
        self.assertEqual(self.status("IOS-1"), "blocked")
        self.assertIn("IOS-1", self.d.terminal.windows)
        self.assertTrue(any("cleanup did not finish" in n for n in self.d.notes))

    def test_jira_failure_after_the_send_keeps_the_agent_tracked(self):
        self.d.tickets = [ticket(1)]
        self.d.tracker.mark_started = lambda t: (_ for _ in ()).throw(RuntimeError("jira down"))
        self.go()
        self.assertEqual(self.status("IOS-1"), "dispatched")
        self.assertEqual(len(self.d.terminal.sent), 1)
        self.assertTrue(any("not moved to In Progress in Jira: jira down" in n for n in self.d.notes))

    def test_dead_pane_with_no_run_state_is_lost(self):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.terminal.windows["IOS-1"]["status"] = "dead"
        self.go()
        self.assertEqual(self.status("IOS-1"), "lost")

    def test_cleanup_whose_agent_is_gone_is_blocked_not_stuck(self):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.states["IOS-1"] = self.state(status="claimed-done", pr="p", done=True)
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
        self.d.states["IOS-1"] = self.state(status="claimed-done", pr="p", done=True)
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
                self.assertEqual(ap.main(["extend", "IOS-1", "--tokens", "5"]), 1)
            finally:
                ap.load_config = real_cfg

    # a pass that died after the claim
    BUILD = "/harness:build IOS-1 --unattended --contract "

    def die(self, at):
        self.d.tickets = [ticket(1)]
        self.d.terminal.die_at = at
        with self.assertRaises(Killed):
            self.go()
        self.d.terminal.die_at = None
        self.assertEqual(self.status("IOS-1"), "claimed")

    def builds(self): return [text for t, text in self.d.terminal.sent if text.startswith(self.BUILD)]

    def test_a_claim_with_no_window_is_released_and_picked_up_once_in_the_same_pass(self):
        self.die("prompt")
        self.d.terminal.windows.clear()
        self.assertEqual(self.go().tickets["IOS-1"]["status"], "dispatched")
        self.go()
        self.assertEqual((len(self.builds()), self.d.tracker.started), (1, ["IOS-1"]))

    def test_a_released_ticket_goes_through_the_ready_checks_and_frees_its_slot(self):
        self.die("prompt")
        self.d.terminal.windows.clear()
        self.d.tickets = [ticket(1, description_history=[{"at": "x", "editor": "mate"}]), ticket(2)]
        led = self.go()
        self.assertEqual(list(led.tickets), ["IOS-2"])
        self.assertIn("last-edit-not-owner", led.data["refusals"]["IOS-1"])

    def test_a_released_ticket_waits_while_paused(self):
        self.die("prompt")
        (ap.home() / "PAUSE").write_text("")
        self.assertEqual(self.go().tickets, {})
        self.assertEqual((self.d.terminal.closed, self.builds()), (["IOS-1"], []))

    def test_a_window_nothing_was_sent_to_is_closed_and_the_ticket_starts_over(self):
        self.die("prompt")
        self.go()
        self.assertEqual((self.d.terminal.closed, self.d.terminal.started, len(self.builds())),
                         (["IOS-1"], ["IOS-1"] * 2, 1))

    def test_a_window_that_may_have_the_command_is_left_alone_and_the_owner_is_told_once(self):
        for at in ("before send", "after send"):
            with self.subTest(at):
                self.setUp()
                self.die(at)
                sent = list(self.d.terminal.sent)
                self.go()
                self.assertEqual(self.status("IOS-1"), "claimed")
                self.d.t += ap.GRACE_SECONDS + 1
                self.go()
                self.go()
                self.assertEqual(self.status("IOS-1"), "blocked")
                self.assertEqual((self.d.terminal.sent, self.d.terminal.closed), (sent, []))
                self.assertEqual(len(self.d.notes), 1)
                self.assertIn(self.BUILD, self.d.notes[0])
                # The owner typed it, or it was only slow: the run is watched, and nothing is typed to it.
                self.d.states["IOS-1"] = self.state()
                self.go()
                self.assertEqual((self.status("IOS-1"), self.d.terminal.sent), ("running", sent))
                self.assertEqual(self.d.tracker.started, ["IOS-1"])

    def test_a_claim_from_before_the_note_existed_is_never_closed_or_sent_again(self):
        self.die("prompt")
        led = ap.Ledger(self.path)
        led.tickets["IOS-1"].pop("typing")
        led.save()
        self.d.t += ap.GRACE_SECONDS + 1
        self.go()
        self.assertEqual((self.status("IOS-1"), self.d.terminal.closed, self.builds()), ("blocked", [], []))

    def test_a_claim_whose_run_started_is_watched_and_never_started_again(self):
        self.die("after send")
        self.d.states["IOS-1"] = self.state()
        self.go()
        self.go()
        self.assertEqual(self.status("IOS-1"), "running")
        self.assertEqual((len(self.builds()), self.d.tracker.started), (1, ["IOS-1"]))

    def test_a_claim_whose_agent_died_after_the_command_is_lost(self):
        self.die("after send")
        self.d.terminal.windows["IOS-1"]["status"] = "dead"
        self.go()
        self.assertEqual((self.status("IOS-1"), self.d.terminal.closed), ("lost", []))

    def test_a_run_the_owner_started_on_a_claim_that_sent_nothing_is_adopted(self):
        self.die("prompt")
        self.d.states["IOS-1"] = self.state()
        self.go()
        self.assertEqual((self.status("IOS-1"), self.d.terminal.closed), ("adopted", []))

    # reset
    def lose(self):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.states["IOS-1"], self.d.used["IOS-1"] = self.state(), self.d.t + 60
        self.d.terminal.windows["IOS-1"]["status"] = "dead"
        self.d.t += 3600
        self.go()
        self.assertEqual(self.status("IOS-1"), "lost")

    def test_failed_and_lost_are_never_retried_without_reset(self):
        self.lose()
        self.d.tickets = [ticket(1), ticket(2)]
        self.d.terminal.ready = False
        self.go()
        self.d.terminal.ready = True
        self.go()
        self.assertEqual((self.status("IOS-1"), self.status("IOS-2"), len(self.d.terminal.sent)), ("lost", "failed", 1))

    def test_reset_lets_a_lost_run_go_on_from_its_folder_with_its_own_contract(self):
        self.lose()
        self.d.approved.clear()
        self.d.new_runs.clear()
        contract = ap.home() / "contracts" / "IOS-1.md"
        before = contract.read_text()
        self.d.tickets = [ticket(1, title="Another title")]
        ap.main(["reset", "IOS-1"])
        self.go()
        self.assertEqual((self.status("IOS-1"), len(self.builds())), ("dispatched", 2))
        self.assertEqual((self.d.approved, contract.read_text()), ({}, before))
        self.assertEqual(self.d.new_runs, [])  # the same run goes on, so it has no second raise
        self.go()
        self.assertEqual((self.status("IOS-1"), len(self.builds())), ("running", 2))
        self.assertEqual(ap.Ledger(self.path).restarts, {})

    def test_reset_closes_the_unused_window_of_a_failed_ticket(self):
        self.d.terminal.ready = False
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.terminal.ready = True
        ap.main(["reset", "IOS-1"])
        self.go(dry=True)
        self.assertEqual(self.d.terminal.closed, [])
        self.go()
        self.assertEqual((self.status("IOS-1"), self.d.terminal.closed, len(self.builds())), ("dispatched", ["IOS-1"], 1))

    def test_reset_never_takes_over_what_the_owner_is_using(self):
        for name in ("busy window", "own run in the failed window", "window opened for the lost run", "finished run"):
            with self.subTest(name):
                self.setUp()
                if name in ("busy window", "own run in the failed window"):
                    self.d.terminal.ready = False
                    self.d.tickets = [ticket(1)]
                    self.go()
                    self.d.terminal.ready = True
                    if name == "busy window":
                        self.d.terminal.windows["IOS-1"]["status"] = "busy"
                    else:
                        self.d.states["IOS-1"] = self.state()
                else:
                    self.lose()
                    if name == "finished run":
                        self.d.states["IOS-1"] = self.state(done=True)
                    else:
                        self.d.terminal.windows["IOS-1"]["status"] = "idle"
                sent = list(self.d.terminal.sent)
                ap.main(["reset", "IOS-1"])
                self.go()
                self.assertEqual((self.status("IOS-1"), self.d.terminal.closed, self.d.terminal.sent),
                                 ("adopted", [], sent))

    def test_a_restart_that_fails_or_dies_can_still_go_on_from_the_folder(self):
        self.lose()
        ap.main(["reset", "IOS-1"])
        self.die("prompt")
        self.d.terminal.ready = False
        self.go()  # released, then failed at the prompt
        self.assertEqual(self.status("IOS-1"), "failed")
        self.d.terminal.ready = True
        ap.main(["reset", "IOS-1"])
        self.go()
        self.assertEqual((self.status("IOS-1"), len(self.builds())), ("dispatched", 2))

    def test_a_restart_that_died_at_the_send_does_not_take_the_old_folder_as_proof(self):
        self.lose()
        ap.main(["reset", "IOS-1"])
        self.die("before send")
        self.d.t += ap.GRACE_SECONDS + 1
        self.go()
        self.go()
        self.assertEqual(self.status("IOS-1"), "blocked")
        self.d.used["IOS-1"] = self.d.t
        self.go()
        self.assertEqual((self.status("IOS-1"), len(self.builds())), ("running", 1))

    def test_an_unsure_restart_starts_again_once_the_owner_closed_its_window_and_reset(self):
        self.lose()
        ap.main(["reset", "IOS-1"])
        self.die("before send")
        self.d.t += ap.GRACE_SECONDS + 1
        self.go()
        self.assertEqual(self.status("IOS-1"), "blocked")
        self.d.terminal.windows.clear()
        ap.main(["reset", "IOS-1"])
        self.go()
        self.assertEqual((self.status("IOS-1"), len(self.builds())), ("dispatched", 2))

    def test_a_dry_run_changes_nothing_in_any_state(self):
        """Every Run status, with every window and run: no window, message, Ledger or Jira change."""
        runs = {"none": None, "working": self.state(), "waiting": self.state(waiting="owner", waiting_reason="?"),
                "returned": self.state(returned="t", pr="p"), "done": self.state(done=True, pr="p")}
        for status in sorted(STATUSES):
            for typing in (False, True):
                for window in ("missing", "dead", "busy", "idle"):
                    for run, state in runs.items():
                        for merged in (False, True):
                            with self.subTest(status=status, typing=typing, window=window, run=run, merged=merged):
                                self.d = Fake()
                                self.d.t = 1e6
                                self.d.tickets = [ticket(1), ticket(2)]
                                self.d.states["IOS-1"] = state
                                self.d.prs["p"] = "MERGED" if merged else "OPEN"
                                if run == "none":
                                    self.d.archived.add("IOS-1")
                                if window != "missing":
                                    self.d.terminal.windows["IOS-1"] = {"cwd": "/r/ios", "status": window}
                                led = ap.Ledger(self.path)
                                led.data.update(restarts={}, refusals={}, tickets={"IOS-1": {
                                    "status": status, "repo": "ios", "ai": "claude", "title": "x", "typing": typing,
                                    "claimed_at": 0, "hub": "", "contract": "c"}})
                                led.save()
                                before = {p: p.read_bytes() for p in ap.home().rglob("*") if p.is_file()}
                                windows = {t: dict(w) for t, w in self.d.terminal.windows.items()}
                                self.go(dry=True)
                                term = self.d.terminal
                                self.assertEqual({p: p.read_bytes() for p in ap.home().rglob("*") if p.is_file()}, before)
                                self.assertEqual((term.windows, term.sent, term.started, term.closed),
                                                 (windows, [], [], []))
                                self.assertEqual((self.d.tracker.started, self.d.notes, self.d.verified, self.d.approved),
                                                 ([], [], [], {}))

    def test_every_run_status_is_in_the_glossary(self):
        text = (ap.PLUGIN / "CONTEXT.md").read_text()
        entry = text.split("**Run status**:")[1].split("_Avoid_")[0].lower()
        line = entry.split("cleaned.")[0] + "cleaned"  # claimed → … → cleaned
        self.assertEqual([s for s in sorted(STATUSES) if s not in line and f"{s} means" not in entry], [])

    def test_run_used_at_reads_the_runs_lock_file(self):
        with tempfile.TemporaryDirectory() as repo:
            real = ap.Real.__new__(ap.Real)
            self.assertEqual(real.run_used_at(repo, "IOS-1"), 0)
            (Path(repo) / "task" / "IOS-1").mkdir(parents=True)
            lock = Path(repo) / "task" / "IOS-1" / ".lock"
            lock.write_text("")
            os.utime(lock, (500, 500))
            self.assertEqual(real.run_used_at(repo, "IOS-1"), 500)

    def test_existing_skips_only_what_it_is_told_to(self):
        with tempfile.TemporaryDirectory() as repo:
            real = ap.Real.__new__(ap.Real)
            real.terminal = self.d.terminal
            (Path(repo) / "task" / "IOS-1").mkdir(parents=True)
            (Path(repo) / "task" / "IOS-1" / "state.yaml").write_text("")
            self.d.terminal.windows["IOS-1"] = {"cwd": repo, "status": "dead"}
            self.assertEqual(real.existing(repo, "IOS-1"), "run folder")
            self.assertEqual(real.existing(repo, "IOS-1", frozenset({"run folder"})), "terminal window")
            self.assertIsNone(real.existing(repo, "IOS-1", frozenset({"run folder", "terminal window", "open PR"})))

    def test_status_board_lists_every_ticket(self):
        self.d.tickets = [ticket(1)]
        self.go()
        out = ap.board(ap.Ledger(self.path))
        self.assertIn("IOS-1", out)
        self.assertIn("dispatched", out)

    # what `status --json` needs from the Ledger
    def test_a_failed_dispatch_keeps_its_reason(self):
        self.d.terminal.fail_start = True
        self.d.tickets = [ticket(1)]
        self.assertIn("failed at dispatch: tmux down", self.go().tickets["IOS-1"]["detail"])

    def test_the_pr_of_a_run_is_kept_for_a_driven_and_an_adopted_ticket(self):
        self.d.tickets = [ticket(1)]
        self.go()
        self.d.states["IOS-1"] = self.state()
        self.assertNotIn("pr", self.go().tickets["IOS-1"])
        self.d.states["IOS-1"] = self.state(pr="https://x/7", waiting="owner", waiting_reason="pick a colour")
        self.assertEqual(self.go().tickets["IOS-1"]["pr"], "https://x/7")
        led = ap.Ledger(self.path)
        led.tickets["IOS-1"] = {"status": "adopted", "repo": "ios", "adopted_from": "run folder"}
        led.save()
        self.assertEqual(self.go().tickets["IOS-1"]["pr"], "https://x/7")


class StatusJson(unittest.TestCase):
    """`autopilot status --json`, the answer another program reads (ADR 0008)."""
    REASON = "pick a colour"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        env = mock.patch.dict(os.environ, {"HARNESS_HOME": str(self.root / "home")})
        env.start()
        self.addCleanup(env.stop)
        self.repo, self.path = self.root / "repo", ap.home() / "ledger.json"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        ap.home().mkdir(parents=True)
        (ap.home() / "config.toml").write_text(f'owner = "jira-owner-id"\n[repos.ios]\npath = "{self.repo}"\n')

    def ledger(self, tickets, **more):
        self.path.write_text(json.dumps({"tickets": tickets, **more}))

    def waits(self, tid):
        """A run that waits on the owner, and its ticket in the Ledger."""
        folder = self.repo / "task" / tid
        folder.mkdir(parents=True)
        (folder / "state.yaml").write_text(f"ticket: {tid}\nstatus: work\nwaiting: owner\n"
                                           f"waiting_reason: {self.REASON}\nwaiting_since: 2026-12-29T10:00:00+00:00\n")
        return {"status": "blocked", "repo": "ios", "detail": f"{tid} needs you: {self.REASON}"}

    def run_status(self, *flags):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ap.main(["status", *flags])
        return code, out.getvalue(), err.getvalue()

    def read(self):
        code, out, _ = self.run_status("--json")
        self.assertEqual(code, 0)
        found = json.loads(out)
        self.assertEqual(found["version"], 1)
        return found

    def by_id(self):
        return {t["id"]: t for t in self.read()["tickets"]}

    def test_no_ledger_and_an_empty_one_have_no_tickets(self):
        nothing = {"version": 1, "looping": False, "tickets": [], "refusals": []}
        self.assertEqual(self.read(), nothing)
        self.assertFalse(self.path.exists())
        for text in ("{}", '{"tickets": {}, "refusals": {}, "restarts": {}}'):
            self.path.write_text(text)
            self.assertEqual(self.read(), nothing, text)

    def test_one_ticket_in_every_status_and_one_nobody_knows_yet(self):
        statuses = sorted(STATUSES | {"cleaned", "adopted", "lost", "failed", "later-status"})
        self.ledger({f"IOS-{n}": {"status": s, "repo": "ios", "detail": f"said {s}"} for n, s in enumerate(statuses)})
        self.assertEqual({t["id"]: (t["status"], t["detail"]) for t in self.read()["tickets"]},
                         {f"IOS-{n}": (s, f"said {s}") for n, s in enumerate(statuses)})

    def test_a_ticket_has_the_fields_the_skill_describes(self):
        self.ledger({"IOS-1": {**self.waits("IOS-1"), "title": "Add a greeting", "pr": "https://x/7", "ai": "claude",
                               "hub": "secret-hub", "contract": "/private/contract.md", "claimed_at": 5.0,
                               "usage": {"seconds": 5400.4, "seen": 9.0, "tokens": 1200}}})
        [found] = self.read()["tickets"]
        mark = found["question"].pop("mark")
        self.assertRegex(mark, r"^[0-9a-f]{12}$")
        self.assertEqual(found, {
            "id": "IOS-1", "repo": "ios", "title": "Add a greeting", "status": "blocked",
            "detail": "IOS-1 needs you: pick a colour", "pr": "https://x/7", "usage": {"tokens": 1200, "seconds": 5400},
            "happened": "pick a colour",
            "question": {"verb": "clear", "label": "Clear the wait",
                         "means": "The run goes on. The tap tells it no more than that."}})
        doc = (ap.PLUGIN / "skills" / "autopilot" / "SKILL.md").read_text()
        for name in (*found, "version", "tickets", "refusals", "reasons", "mark", "verb", "label", "tokens", "seconds",
                     "verdict"):
            self.assertIn(f"`{name}`", doc)

    def test_a_field_without_a_value_is_left_out(self):
        self.ledger({"IOS-1": {"status": "adopted", "repo": "-", "adopted_from": "by hand"},
                     "IOS-2": {"status": "claimed", "repo": "ios", "title": "", "verdict": None, "usage": {}}})
        self.assertEqual(self.read()["tickets"], [{"id": "IOS-1", "status": "adopted"},
                                                  {"id": "IOS-2", "repo": "ios", "status": "claimed"}])

    def test_a_run_that_ended_on_a_verdict_is_delivered_as_on_the_board(self):
        self.ledger({"IOS-1": {"status": "adopted", "repo": "ios", "active": False, "verdict": "not-code"}})
        self.assertEqual(self.by_id()["IOS-1"], {"id": "IOS-1", "repo": "ios", "status": "delivered", "verdict": "not-code"})
        self.assertIn("delivered (not-code)", self.run_status()[1])

    def test_a_refused_ticket_is_listed_with_its_reasons_until_it_is_picked_up(self):
        self.ledger({"IOS-2": {"status": "adopted", "repo": "ios"}},
                    refusals={"IOS-1": ["no-repo", "edited-by-someone-else"], "IOS-2": ["repo-cap-ios"]})
        found = self.read()
        self.assertEqual(found["refusals"], [{"id": "IOS-1", "reasons": ["no-repo", "edited-by-someone-else"]}])
        self.assertEqual([t["id"] for t in found["tickets"]], ["IOS-2"])

    def test_only_a_blocked_ticket_has_a_question(self):
        rec = self.waits("IOS-1")
        for status in sorted(STATUSES):
            self.ledger({"IOS-1": {**rec, "status": status}})
            self.assertEqual("question" in self.by_id()["IOS-1"], status == "blocked", status)

    def test_a_question_newer_than_the_detail_is_not_shown(self):
        self.ledger({"IOS-1": {**self.waits("IOS-1"), "detail": "IOS-1 needs you: may I drop the table?"}})
        self.assertNotIn("question", self.by_id()["IOS-1"])

    def test_a_run_folder_that_cannot_be_read_costs_only_its_question(self):
        def gone(folder): (folder / "state.yaml").unlink()
        def no_text(folder): (folder / "state.yaml").write_bytes(b"waiting: \xff\xfe\n")

        def a_folder(folder):
            gone(folder)
            (folder / "state.yaml").mkdir()

        def closed(folder):
            folder.chmod(0)
            self.addCleanup(folder.chmod, 0o700)

        for n, spoil in enumerate((gone, no_text, a_folder, closed), 1):
            with self.subTest(spoil.__name__):
                bad, good = f"BAD-{n}", f"IOS-{n}"
                self.ledger({bad: self.waits(bad), good: self.waits(good)})
                self.assertIn("question", self.by_id()[bad])
                spoil(self.repo / "task" / bad)
                found = self.by_id()
                self.assertEqual(found[bad], {"id": bad, "repo": "ios", "status": "blocked",
                                              "detail": f"{bad} needs you: {self.REASON}"})
                self.assertIn("question", found[good])

    def test_a_repo_that_cannot_be_read_costs_only_its_questions(self):
        self.ledger({"IOS-1": self.waits("IOS-1"), "IOS-2": {**self.waits("IOS-2"), "repo": "taken-out"}})
        self.assertEqual([t for t, found in self.by_id().items() if "question" in found], ["IOS-1"])
        (self.repo / ".harness").mkdir()
        (self.repo / ap.core.CONFIG_PATH).write_text("this is no TOML")
        self.assertEqual([found["status"] for found in self.by_id().values()], ["blocked", "blocked"])
        self.assertFalse(any("question" in found for found in self.by_id().values()))

    def test_it_works_while_a_pass_holds_the_lock_and_changes_no_file(self):
        import fcntl
        self.ledger({"IOS-1": self.waits("IOS-1")}, refusals={"IOS-2": ["no-repo"]})
        with (ap.home() / "autopilot.lock").open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            before = {p: (p.stat().st_mtime_ns, p.is_file() and p.read_bytes()) for p in self.root.rglob("*")}
            self.assertIn("question", self.by_id()["IOS-1"])
            after = {p: (p.stat().st_mtime_ns, p.is_file() and p.read_bytes()) for p in self.root.rglob("*")}
        self.assertEqual(after, before)

    def test_a_ledger_that_is_no_json_is_an_error_and_never_no_tickets(self):
        for text in ("", '{"tickets": {"IOS-1"', "\n"):
            self.path.write_text(text)
            code, out, err = self.run_status("--json")
            self.assertEqual((code, out), (1, ""), text)
            self.assertIn("ledger.json", err)

    def test_nothing_private_is_in_it(self):
        self.ledger({"IOS-1": {**self.waits("IOS-1"), "contract": "/private/contract.md", "hub": "secret-hub"}})
        out = self.run_status("--json")[1]
        for private in ("jira-owner-id", str(self.root), "/private", "secret-hub"):
            self.assertNotIn(private, out)

    def test_status_without_the_flag_prints_the_board(self):
        self.ledger({"IOS-1": {**self.waits("IOS-1"), "ai": "claude"}}, refusals={"IOS-2": ["no-repo"]})
        self.assertEqual(self.run_status(), (0, "ticket  repo  ai      status \nIOS-1   ios   claude  blocked\n", ""))


class Answer(unittest.TestCase):
    """`autopilot answer`, on a real run: the owner's answer to the question `status --json` showed (ADR 0008)."""
    APPLIED, FAILED, USAGE, LATE = 0, 1, 2, 3
    CAP = {"review_cap_head": "abc", "review_cap_round": "3"}

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        for name in AGENT_ENVS:  # the owner's channel is no agent session
            self.r.env.pop(name, None)
        env = mock.patch.dict(os.environ, self.r.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        ap.home().mkdir(parents=True)
        (ap.home() / "config.toml").write_text(f'[repos.ios]\npath = "{self.r.main}"\n')

    def asks(self, reason="pick a colour", **forced):
        """The run waits on the owner, a pass has seen it, and `status --json` gives the mark. '' when it has none."""
        self.r.h("wait", "ABC-1", "owner", reason)
        if forced:
            self.r.force_state(**forced)
        self.ledger(status="blocked", detail=f"ABC-1 needs you: {reason}")
        return self.shown().get("question", {}).get("mark", "")

    def ledger(self, **rec):
        (ap.home() / "ledger.json").write_text(json.dumps({"tickets": {"ABC-1": {"repo": "ios", **rec}}}))

    def shown(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(ap.main(["status", "--json"]), 0)
        return json.loads(out.getvalue())["tickets"][0]

    def answer(self, mark, *more, ticket="ABC-1", via="roci"):
        """(exit code, its one line). The line is on stdout exactly when the answer was applied."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = ap.main(["answer", ticket, "--question", mark, *(["--via", via] if via else []), *more])
            except SystemExit as stop:  # argparse
                return stop.code, err.getvalue()
        said, silent = (out, err) if code == 0 else (err, out)
        self.assertEqual(silent.getvalue(), "")
        self.assertRegex(said.getvalue(), r"\A[^\n]+\n\Z")
        return code, said.getvalue().strip()

    def state(self, key="waiting"):
        return self.r.h("state", "ABC-1", "--get", key)[1].strip()

    def files(self):
        """Everything the run and Autopilot keep, less the lock file a command touches."""
        return {p: p.read_bytes() for top in (self.r.run_dir, ap.home()) for p in top.rglob("*")
                if p.is_file() and p.name != ".lock"}

    def tokens(self):
        return [token for verb in owner_token.VERBS for token in verification.live_tokens(self.r.main, "ABC-1", verb)]

    def changes_nothing(self, code, mark, *says, **how):
        before = self.files()
        got, said = self.answer(mark, **how)
        self.assertEqual(got, code, said)
        for text in says:
            self.assertIn(text, said)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.tokens(), [])

    def test_a_matching_answer_ends_the_wait_and_a_second_is_too_late(self):
        mark = self.asks()
        ledger = (ap.home() / "ledger.json").read_bytes()
        self.assertEqual(self.answer(mark), (self.APPLIED, "ABC-1: wait cleared"))
        self.assertEqual(self.state(), "")
        journal = (self.r.run_dir / "journal.md").read_text()
        self.assertIn("answered through roci", journal)
        self.assertNotIn("Tower", journal)
        self.assertEqual((ap.home() / "ledger.json").read_bytes(), ledger)
        self.assertEqual(self.tokens(), [])
        self.changes_nothing(self.LATE, mark, "ABC-1", "already answered")

    def test_the_token_says_who_made_it(self):
        mark = self.asks()
        self.answer(mark)
        [path] = (Path(self.r.env["HARNESS_HOME"]) / "verifications").glob("*/_tokens/ABC-1/*.json")
        token = json.loads(path.read_text())
        self.assertEqual((token["by"], token["verb"], token["details"]["question"]), ("roci", "clear", mark))

    def test_it_allows_one_more_review_round(self):
        mark = self.asks("Review round 3 ended with 1 open", **self.CAP)
        self.assertEqual(self.answer(mark), (self.APPLIED, "ABC-1: one more round allowed"))
        self.assertEqual((self.state("review_extra"), self.state()), ("1", ""))
        self.assertIn("answered through roci", (self.r.run_dir / "owner-events.jsonl").read_text())
        self.changes_nothing(self.LATE, mark)

    def test_an_old_mark_is_too_late_after_the_run_asked_something_newer(self):
        old = self.asks()
        new = self.asks("may I drop the table?")
        self.assertNotEqual(old, new)
        self.changes_nothing(self.LATE, old, "may I drop the table?")
        self.assertEqual(self.answer(new)[0], self.APPLIED)

    def test_a_newer_question_no_pass_has_seen_is_not_answered(self):
        old = self.asks()
        self.r.h("wait", "ABC-1", "owner", "may I drop the table?")
        self.changes_nothing(self.LATE, old)
        now = owner_token.question(self.r_state(), "clear")
        self.changes_nothing(self.FAILED, now, "may I drop the table?")

    def test_a_question_asked_while_the_answer_is_applied_stays_open(self):
        mark = self.asks()
        raced = racing(self.r, "wait", "ABC-1", "owner", "may I drop the table?")
        with mock.patch.object(ap, "HARNESS", raced):
            self.assertEqual(self.answer(mark), (self.LATE, "ABC-1: too late, already answered or no longer open"))
        self.assertEqual((self.state(), self.state("waiting_reason")), ("owner", "may I drop the table?"))
        self.assertNotIn("answered through roci", (self.r.run_dir / "journal.md").read_text())
        self.assertEqual(self.tokens(), [])

    def test_an_answer_is_not_told_as_applied_when_the_terminal_answered_a_newer_question(self):
        for verb, reason, forced, newer in (("clear", "pick a colour", {}, "may I DROP THE TABLE?"),
                                            ("another-round", "Review round 3 ended", self.CAP, "Review round 4 ended")):
            with self.subTest(verb):
                mark = self.asks(reason, **forced)
                with mock.patch.object(ap, "HARNESS", racing(self.r, *asks_again(verb), first=True)):
                    self.assertEqual(self.answer(mark), (self.LATE, "ABC-1: too late, already answered or no longer open"))
                self.assertEqual((self.state(), self.state("waiting_reason"), self.state("review_extra")), ("owner", newer, ""))
                [token] = self.tokens()  # the owner's own, for the newer question
                self.assertEqual(token["details"]["words"], "yes in a terminal")
                verification.spend(self.r.main, token)

    def r_state(self):
        return owner_token.waiting_run("ABC-1", {"repo": "ios"}, {"ios": {"path": str(self.r.main)}})[1]

    def test_what_needs_the_owners_words_is_refused_with_the_reason(self):
        mark = self.asks("diagnosis")
        self.r.force_state(kind="investigate")
        self.assertNotIn("question", self.shown())
        self.changes_nothing(self.FAILED, mark, "diagnosis", "own words")

    def test_a_ticket_the_ledger_does_not_know(self):
        mark = self.asks()
        self.changes_nothing(self.FAILED, mark, "XYZ-9", ticket="XYZ-9")
        (ap.home() / "ledger.json").unlink()
        self.changes_nothing(self.FAILED, mark, "ABC-1")
        self.assertEqual(self.state(), "owner")

    def test_a_ledger_a_config_or_a_run_that_cannot_be_read_is_not_too_late(self):
        mark = self.asks()
        ledger, config, state = ap.home() / "ledger.json", ap.home() / "config.toml", self.r.run_dir / "state.yaml"
        for path in (ledger, config, state):
            with self.subTest(path.name):
                kept = path.read_bytes()
                path.write_bytes(b"\xff{")
                self.changes_nothing(self.FAILED, mark)
                path.write_bytes(kept)
        self.assertEqual(self.answer(mark)[0], self.APPLIED)

    def test_only_a_blocked_ticket_has_an_open_question(self):
        mark = self.asks()
        self.ledger(status="running", detail="ABC-1 needs you: pick a colour")
        self.assertNotIn("question", self.shown())
        self.changes_nothing(self.FAILED, mark, "pick a colour")

    def test_a_mark_belongs_to_the_ticket_that_was_named(self):
        """Two tickets can have the same mark, so another ticket's answer is nothing here."""
        mark = self.asks()
        self.ledger(status="blocked", detail="ABC-1 needs you: pick a colour")
        path = ap.home() / "ledger.json"
        found = json.loads(path.read_text())
        found["tickets"]["ABC-2"] = {**found["tickets"]["ABC-1"], "status": "cleaned"}
        path.write_text(json.dumps(found))
        self.changes_nothing(self.LATE, mark, "ABC-2", ticket="ABC-2")
        self.assertEqual(self.state(), "owner")

    def test_a_refused_verb_leaves_no_token_and_the_question_stays_open(self):
        mark = self.asks()
        with mock.patch.object(ap, "HARNESS", Path("/nowhere/harness.py")):
            self.changes_nothing(self.FAILED, mark, "ABC-1", "nowhere")
        self.assertEqual(self.answer(mark)[0], self.APPLIED)

    def test_via_is_a_short_plain_name_and_never_tower_or_the_owners_terminal(self):
        mark = self.asks()
        for via in ("", "tower", "Tower", "owner", "OWNER", "ro ci", "roci\n", "-roci", "r" * 21, "röci", "a/b", "roci."):
            with self.subTest(via=via):
                self.changes_nothing(self.USAGE, mark, "--via", via=via)
        self.changes_nothing(self.USAGE, mark, "--via", via=None)
        self.assertEqual(self.answer(mark, via="roci-2")[0], self.APPLIED)

    def test_it_refuses_inside_the_run_and_in_an_agent_session(self):
        mark = self.asks()
        for name in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID"):
            with self.subTest(name), mock.patch.dict(os.environ, {name: "1"}):
                self.changes_nothing(self.FAILED, mark, "cannot answer for the owner", name)
        p = self.start(mark)  # its parent, this process, holds the run
        self.assertEqual((p.wait(), p.stdout.read()), (self.FAILED, ""))
        self.assertIn("which holds ABC-1", p.stderr.read())
        self.assertEqual(self.state(), "owner")

    def start(self, mark):
        p = subprocess.Popen([sys.executable, str(ap.PLUGIN / "autopilot" / "autopilot.py"), "answer", "ABC-1",
                              "--question", mark, "--via", "roci"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.stdout.close(), p.stderr.close()))
        return p

    def test_of_two_answers_at_the_same_moment_one_is_applied(self):
        for reason, forced in (("pick a colour", {}), ("Review round 3 ended with 1 open", self.CAP)):
            with self.subTest(reason):
                mark = self.asks(reason, **forced)
                (self.r.run_dir / ".lock").unlink(missing_ok=True)  # a Roci is not under the run
                before = (self.r.run_dir / "journal.md").read_text().count("answered through roci")
                both = [self.start(mark) for _ in range(2)]
                self.assertEqual(sorted(p.wait() for p in both), [self.APPLIED, self.LATE], [p.stderr.read() for p in both])
                after = (self.r.run_dir / "journal.md").read_text().count("answered through roci")
                self.assertEqual((after - before, self.tokens(), self.state()), (1, [], ""))

    def test_a_question_that_changes_while_the_token_is_made_is_not_answered(self):
        mint = owner_token.mint
        for when in ("before", "after"):
            with self.subTest(when):
                mark = self.asks("may I rename the column?")

                def slow(*args):
                    made = mint(*args) if when == "after" else None
                    self.r.h("wait", "ABC-1", "owner", "may I DROP THE TABLE?")
                    return made or mint(*args)

                with mock.patch.object(owner_token, "mint", slow):
                    code, said = self.answer(mark)
                self.assertEqual((code, self.state(), self.state("waiting_reason"), self.tokens()),
                                 (self.LATE, "owner", "may I DROP THE TABLE?", []), said)

    def test_it_gives_up_when_another_answer_to_the_ticket_hangs(self):
        mark = self.asks()
        with verification.one_answer(self.r.main, "ABC-1"), mock.patch.object(verification, "ANSWER_WAIT", 0.2):
            self.changes_nothing(self.FAILED, mark, "another answer to this ticket is being given")
        self.assertEqual(self.answer(mark)[0], self.APPLIED)

    def test_an_empty_mark_is_a_wrong_command_line(self):
        self.asks()
        for mark in ("", " "):
            self.changes_nothing(self.USAGE, mark, "--question")

    def test_a_mark_that_never_existed_is_too_late(self):
        self.asks()
        self.changes_nothing(self.LATE, "0123456789ab")

    def test_a_ledger_of_the_wrong_shape_cannot_be_read(self):
        mark, path = self.asks(), ap.home() / "ledger.json"
        good = json.loads(path.read_text())["tickets"]["ABC-1"]
        ticket = [None, [], "x", {}, {**good, "status": 1}, {**good, "status": None}, {**good, "repo": ["ios"]},
                  {**good, "detail": 5}, {**good, "usage": [1]}, {**good, "usage": {"tokens": "many"}},
                  {**good, "usage": {"seconds": float("nan")}}]
        for wrong in ([], None, 3, "x", {"tickets": []}, {"tickets": None}, {"tickets": {}, "refusals": []},
                      {"tickets": {}, "refusals": {"ABC-1": "no-repo"}}, *({"tickets": {"ABC-1": rec}} for rec in ticket),
                      *({"tickets": {"ABC-1": good}, "day_use": use} for use in (
                          [], {}, {"days": []}, {"days": {"2027-01-01": 5}}, {"days": {"2027-01-01": {"runs": "many"}}},
                          {"days": {"2027-01-01": {"runs": 1, "reviews": 1, "uncounted": 2}}},
                          *({"days": {"2027-01-01": {"runs": 1, "reviews": 1, "uncounted": [], **more}}}
                            for more in ({"waiting": 5}, {"ceiling": "5M"}))))):
            with self.subTest(wrong=wrong):
                path.write_text(json.dumps(wrong))
                self.changes_nothing(self.FAILED, mark, "cannot read", "ledger.json")
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    self.assertEqual(ap.main(["status", "--json"]), 1)
                self.assertEqual(out.getvalue(), "")
                self.assertRegex(err.getvalue(), r"\Acannot read [^\n]*ledger\.json[^\n]*\n\Z")

    def test_a_ledger_field_that_is_null_is_a_field_without_a_value(self):
        self.asks()
        self.ledger(status="blocked", detail=None, title=None, usage=None)
        self.assertEqual(self.shown(), {"id": "ABC-1", "repo": "ios", "status": "blocked"})

    def test_it_works_while_a_pass_holds_the_lock(self):
        import fcntl
        mark = self.asks()
        with (ap.home() / "autopilot.lock").open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual(self.answer(mark)[0], self.APPLIED)

    def test_the_skill_describes_the_exit_codes(self):
        doc = (ap.PLUGIN / "skills" / "autopilot" / "SKILL.md").read_text()
        self.assertIn("`autopilot answer <T> --question <mark> --via <name>`", doc)
        for code in (self.APPLIED, self.FAILED, self.USAGE, self.LATE):
            self.assertRegex(doc, rf"(?m)^ +- `{code}`: ")


class Start(unittest.TestCase):
    """`autopilot start` asks for one ticket, and a pass takes the request (ADR 0008)."""
    DONE, REFUSED, USAGE = 0, 1, 2  # as `answer` has them

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        env = mock.patch.dict(os.environ, {"HARNESS_HOME": str(self.root / "home")})
        env.start()
        self.addCleanup(env.stop)
        self.path, self.requests = ap.home() / "ledger.json", ap.home() / "requests"
        ap.home().mkdir(parents=True)
        self.configure()
        self.d = Fake()

    def configure(self, cap=1, global_cap=3, interval=300):
        (ap.home() / "config.toml").write_text(
            f'owner = "me"\nglobal_cap = {global_cap}\ninterval = {interval}\n'
            f'[repos.ios]\npath = "/r/ios"\nteam = "IOS"\ncap = {cap}\n[repos.api]\npath = "/r/api"\nprefix = "API"\n')

    def call(self, *argv, deps=None):
        """(exit code, stdout, stderr) of one `autopilot.py` command."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = ap.main(list(argv), deps or self.d)
            except SystemExit as stop:  # argparse
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def start(self, tid="IOS-1", deps=None):
        """(exit code, its one line). The line is on stdout exactly when the exit is 0."""
        code, out, err = self.call("start", tid, deps=deps)
        said, silent = (out, err) if code == 0 else (err, out)
        self.assertEqual(silent, "")
        self.assertRegex(said, r"\A[^\n]+\n\Z")
        return code, said.strip()

    def asks(self, tid="IOS-1"):
        code, said = self.start(tid)
        self.assertEqual(code, self.DONE, said)
        self.assertIn(tid.upper(), self.waiting())
        return said

    def once(self):
        code, out, err = self.call("run", "--once")
        self.assertEqual((code, err), (0, ""))
        return out

    def waiting(self): return sorted(p.name for p in self.requests.iterdir()) if self.requests.exists() else []

    def shown(self):
        code, out, err = self.call("status", "--json")
        self.assertEqual((code, err), (0, ""))
        found = json.loads(out)
        self.assertEqual(found["version"], 1)
        return found

    def shown_request(self, tid="IOS-1"):
        """What `status --json` has on this waiting request, which is then nowhere else in it."""
        found = self.shown()
        self.assertNotIn(tid, [t["id"] for t in found["tickets"] + found["refusals"]])
        [request] = [r for r in found.get("requests", []) if r["id"] == tid]
        return request

    def refusal(self, tid="IOS-1"):
        found = self.shown()
        self.assertNotIn("requests", found)
        return next((r["reasons"] for r in found["refusals"] if r["id"] == tid), None)

    def ledger(self, tickets, **more): self.path.write_text(json.dumps({"tickets": tickets, **more}))
    def status(self, tid="IOS-1"): return ap.Ledger(self.path).tickets[tid]["status"]

    def builds(self): return [t for t, text in self.d.terminal.sent if text.startswith("/harness:build ")]

    MATE = [{"at": "2026-11-01", "editor": "me"}, {"at": "2026-11-02", "editor": "mate"}]

    # a request and the pass that takes it
    def test_a_ready_ticket_that_was_asked_for_is_picked_up_by_the_next_pass_once(self):
        self.d.tickets = [ticket(1)]
        said = self.asks("ios-1")
        self.assertIn("IOS-1", said)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.builds(), [])
        self.assertRegex(self.shown_request()["asked_at"], r"^\d{4}-\d\d-\d\dT")
        self.assertNotIn("waits_for", self.shown_request())  # no pass has looked yet
        self.once()
        self.assertEqual((self.status(), self.waiting()), ("dispatched", []))
        self.assertNotIn("requests", self.shown())
        self.once()
        self.assertEqual((self.builds(), self.d.tracker.started), (["IOS-1"], ["IOS-1"]))

    def test_a_ticket_the_pass_does_not_list_is_read_and_picked_up(self):
        """As one that the search has not caught up with."""
        self.d.others = [ticket(1)]
        self.asks()
        self.once()
        self.assertEqual((self.status(), self.waiting()), ("dispatched", []))

    def test_what_was_asked_for_goes_before_the_other_ready_tickets(self):
        self.d.tickets = [ticket(1), ticket(2), ticket(3)]
        self.asks("IOS-3")
        self.asks("IOS-2")
        self.configure(cap=2)
        self.once()
        self.assertEqual(sorted(self.builds()), ["IOS-2", "IOS-3"])

    def test_a_request_holds_only_when_it_was_made(self):
        self.d.tickets = [ticket(1, title="secret-title", description=ticket(1)["description"] + "- mc: secret-hub\n")]
        self.asks()
        self.assertRegex((self.requests / "IOS-1").read_text(), r"\A\d{4}-\d\d-\d\dT[0-9:]+[+-]\d\d:\d\d\Z")

    # one set of checks
    CHECKS = {
        "not-assigned-to-owner": {"assignee": "mate"}, "ticket-closed": {"state_type": "completed"},
        "state-is-triage": {"state_type": "triage"}, "state-is-duplicate": {"state_type": "duplicate"},
        "ticket-archived": {"archived": True}, "no-ready-marker": {"description": READY_BODY},
        "marker-is-later": {"description": READY_BODY + "\nOwner's notes\n- agent: later\n"},
        "no-edit-history": {"description_history": []}, "last-edit-not-owner": {"description_history": MATE},
        "no ## Repo reality table": {"description": "x\n\nOwner's notes\n- agent: ready\n"},
        "no-repo": {"team": "ZZZ"}, "no-folder-api": {"team": "", "description": READY_BODY + "\nOwner's notes\n- agent: ready\n- repo: api\n"},
        "blocked-by-IOS-9": {"blocked_by": [{"id": "IOS-9", "state_type": "started"}]}}

    def test_each_failed_check_prints_its_reason_and_leaves_no_request(self):
        self.d.no_folder = {"/r/api"}
        for reason, wrong in self.CHECKS.items():
            with self.subTest(reason):
                self.d.others = [ticket(1, **wrong)]
                code, said = self.start()
                self.assertEqual(code, self.REFUSED)
                self.assertIn(f"[{reason}]", said)
                self.assertEqual(self.waiting(), [])
        self.assertFalse(self.path.exists())

    def test_the_pass_checks_a_request_again_with_the_same_answers(self):
        self.d.no_folder = {"/r/api"}
        for listed in (False, True):
            for reason, wrong in self.CHECKS.items():
                with self.subTest(reason, listed=listed):
                    self.d.tickets, self.d.others, self.d.notes = [], [ticket(1)], []
                    self.ledger({})
                    self.asks()
                    self.d.tickets, self.d.others = [[], [ticket(1, **wrong)]][::-1 if listed else 1]
                    self.once()
                    self.assertEqual((self.builds(), self.refusal(), self.waiting()), ([], [reason], []))
                    self.assertEqual(self.d.notes, [f"not picked up IOS-1 [{reason}]"])

    def test_a_pass_stays_silent_about_a_ticket_nobody_asked_for(self):
        for reason in ("not-assigned-to-owner", "ticket-closed", "no-ready-marker"):
            self.d.tickets = [ticket(1, **self.CHECKS[reason])]
            self.once()
            self.assertEqual((self.d.notes, self.refusal()), ([], None), reason)

    def test_a_ticket_somebody_else_edited_since_is_told_also_when_it_was_refused_for_that_before(self):
        self.d.tickets = [ticket(1, description_history=self.MATE)]
        self.once()
        self.d.tickets = [ticket(1, description=READY_BODY)]
        self.ledger({}, refusals={"IOS-1": ["last-edit-not-owner", "no-repo"]})
        self.d.tickets = [ticket(1)]
        self.asks()
        self.shown_request()  # the old reasons are not about this request
        self.d.tickets, self.d.notes = [ticket(1, description_history=self.MATE)], []
        self.once()
        self.assertEqual((self.refusal(), self.builds()), (["last-edit-not-owner"], []))
        self.assertEqual(self.d.notes, ["not picked up IOS-1 [last-edit-not-owner]"])

    def test_work_that_is_there_already_is_adopted_before_the_blockers_are_looked_at(self):
        self.d.tickets = [ticket(1, blocked_by=[{"id": "IOS-9", "state_type": "started"}])]
        self.d.existing_map["IOS-1"] = "open PR"
        self.once()
        self.assertEqual(self.status(), "adopted")

    def test_a_ticket_that_is_gone_or_has_another_id_now(self):
        for now, reason in ((None, "no-such-ticket"), (ticket(7, id="API-7"), "is-now-API-7")):
            with self.subTest(reason):
                with mock.patch.object(self.d, "candidate", lambda t: now):
                    code, said = self.start()
                self.assertEqual((code, self.waiting()), (self.REFUSED, []))
                self.assertIn(f"[{reason}]", said)
                self.d.others = [ticket(1)]
                self.asks()
                with mock.patch.object(self.d, "candidate", lambda t: now):
                    self.once()
                self.assertEqual((self.refusal(), self.waiting(), self.builds()), ([reason], [], []))

    def test_a_start_that_fails_a_check_leaves_an_older_request_for_the_pass_to_answer(self):
        """Whoever asked first reads `status --json`, so their ticket never vanishes from it without a reason."""
        self.d.others = [ticket(1)]
        self.asks()
        self.d.others = [ticket(1, description_history=self.MATE)]
        before = self.shown()
        code, said = self.start()
        self.assertEqual((code, self.waiting(), self.shown()), (self.REFUSED, ["IOS-1"], before))
        for part in ("[last-edit-not-owner]", "earlier request", "status --json"):
            self.assertIn(part, said)
        self.once()
        self.assertEqual((self.refusal(), self.waiting(), self.builds()), (["last-edit-not-owner"], [], []))
        self.assertNotIn("earlier request", self.start()[1])

    def test_a_request_that_cannot_be_removed_is_told_once_for_each_reason(self):
        self.d.tickets = [ticket(1)]
        self.asks()
        self.requests.chmod(0o500)
        self.addCleanup(self.requests.chmod, 0o700)

        def passes():
            for _ in range(3):
                code, _, err = self.call("run", "--once")
                self.assertEqual(code, 0)
                self.assertIn("cannot remove the request", err)
        self.d.tickets = [ticket(1, description_history=self.MATE)]
        passes()
        told = ["not picked up IOS-1 [last-edit-not-owner]"]
        self.assertEqual((self.d.notes, self.waiting()), (told, ["IOS-1"]))
        self.assertEqual(self.refusal(), ["last-edit-not-owner"])  # it has its answer, so it is not shown as waiting
        self.d.tickets = [ticket(1, team="ZZZ")]
        passes()
        told.append("not picked up IOS-1 [no-repo]")
        self.assertEqual(self.d.notes, told)
        self.assertEqual(self.call("reset", "IOS-1")[0], 0)  # its refusals are forgotten, and the request is still there
        self.shown_request()
        self.requests.chmod(0o700)
        self.d.tickets = [ticket(1)]
        self.asks()  # a new request, so its answer is told again
        self.shown_request()
        self.d.tickets = [ticket(1, team="ZZZ")]
        self.once()
        self.assertEqual((self.d.notes, self.refusal(), self.waiting()), ([*told, told[-1]], ["no-repo"], []))

    def test_a_start_that_cannot_leave_its_request_leaves_no_other_file(self):
        self.d.tickets = [ticket(1)]
        (self.requests / "IOS-1").mkdir(parents=True)  # so the last step fails
        self.assertEqual((self.start()[0], self.waiting()), (self.REFUSED, ["IOS-1"]))
        self.assertTrue((self.requests / "IOS-1").is_dir())

    def test_a_command_closes_the_lock_it_took(self):
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            for command in (["run", "--once"], ["reset", "IOS-1"], ["adopt", "IOS-1"]):
                self.assertEqual(self.call(*command)[0], 0)
            import fcntl
            with (ap.home() / "autopilot.lock").open("w") as held:
                fcntl.flock(held, fcntl.LOCK_EX)
                for command in (["run", "--once"], ["reset", "IOS-1"]):
                    self.assertEqual(self.call(*command)[0], 1)
            gc.collect()
        self.assertEqual([str(w.message) for w in seen if w.category is ResourceWarning], [])

    # caps
    def test_a_full_cap_keeps_the_request_and_the_ticket_starts_when_there_is_room(self):
        for full, caps in (("repo-cap-ios", {}), ("global-cap", {"cap": 2, "global_cap": 1})):
            with self.subTest(full):
                self.d = Fake()
                self.configure(**caps)
                self.ledger({"IOS-9": {"status": "adopted", "repo": "ios", "active": True}})
                self.d.states["IOS-9"] = {"done": False, "waiting": "", "pr": ""}
                self.d.tickets = [ticket(1)]
                self.assertIn(f"[{full}]", self.asks())
                for _ in range(2):  # each is a new process, as after a restart
                    self.once()
                    self.assertEqual((self.waiting(), self.builds(), self.d.notes), (["IOS-1"], [], []))
                    self.assertEqual(self.shown_request()["waits_for"], full)
                self.d.states["IOS-9"]["done"] = True
                self.once()
                self.assertEqual((self.waiting(), self.builds()), ([], ["IOS-1"]))

    def test_a_waiting_request_whose_ticket_fails_a_check_later_is_dropped_with_the_reason(self):
        self.ledger({"IOS-9": {"status": "adopted", "repo": "ios", "active": True}})
        self.d.states["IOS-9"] = {"done": False, "waiting": "", "pr": ""}
        self.d.tickets = [ticket(1)]
        self.asks()
        self.once()
        self.d.tickets = [ticket(1, description_history=self.MATE)]
        self.once()
        self.assertEqual((self.refusal(), self.waiting()), (["last-edit-not-owner"], []))

    # a ticket Autopilot has
    def test_asking_twice_starts_nothing_more(self):
        self.d.tickets = [ticket(1)]
        self.asks()
        self.asks()
        self.assertEqual(self.waiting(), ["IOS-1"])
        self.once()
        code, said = self.start()
        self.assertEqual(code, self.DONE)
        self.assertIn("dispatched", said)
        self.once()
        self.assertEqual((self.builds(), self.waiting()), (["IOS-1"], []))

    def test_a_ticket_it_has_gets_its_status_and_jira_is_not_asked(self):
        for status in sorted(STATUSES - ap.RETRYABLE):
            self.ledger({"IOS-1": {"status": status, "repo": "ios", "detail": "what was\nsaid last"}})
            code, said = self.start()
            self.assertEqual((code, self.waiting()), (self.DONE, []), status)
            self.assertIn(status, said)
            self.assertIn("what was said last", said)
        self.ledger({"IOS-1": {"status": "adopted", "repo": "ios", "verdict": "not-code"}})
        self.assertIn("delivered (not-code)", self.start()[1])
        self.assertEqual(self.d.tracker_reads, [])

    def test_a_failed_or_lost_ticket_needs_the_owners_reset(self):
        self.d.tickets = [ticket(1)]
        for status in sorted(ap.RETRYABLE):
            self.ledger({"IOS-1": {"status": status, "repo": "ios", "detail": f"IOS-1 {status}: tmux down"}})
            code, said = self.start()
            self.assertEqual((code, self.waiting()), (self.REFUSED, []))
            for part in (status, "tmux down", "autopilot reset IOS-1"):
                self.assertIn(part, said)

    def test_a_request_for_a_ticket_it_got_meanwhile_is_dropped(self):
        self.d.tickets = [ticket(1)]
        self.asks()
        self.ledger({"IOS-1": {"status": "delivered", "repo": "ios", "verdict": "x"}})
        self.d.states["IOS-1"] = {"done": True, "waiting": "", "pr": "p"}
        self.assertNotIn("requests", self.shown())
        self.once()
        self.assertEqual((self.waiting(), self.builds()), ([], []))

    def test_a_request_for_a_ticket_somebody_works_on_ends_in_an_adoption(self):
        self.d.tickets = [ticket(1)]
        self.asks()
        self.d.existing_map["IOS-1"] = "open PR"
        self.once()
        self.assertEqual((self.status(), self.waiting(), self.builds()), ("adopted", [], []))

    def test_reset_and_adopt_drop_the_request(self):
        self.d.tickets = [ticket(1), ticket(2)]
        for command in ("reset", "adopt"):
            self.asks()
            self.asks("IOS-2")
            self.assertEqual(self.call(command, "ios-1")[0], 0)
            self.assertEqual(self.waiting(), ["IOS-2"], command)
        (self.root / "KEPT").write_text("x")  # `reset` takes any text, in capitals
        self.assertTrue((self.requests / "../../../KEPT").exists())
        self.call("reset", "../../../KEPT")
        self.assertTrue((self.root / "KEPT").exists())

    def test_a_pass_that_dies_at_the_dispatch_starts_it_once(self):
        self.d.others = [ticket(1)]
        for at, status in (("before send", "claimed"), ("prompt", "claimed")):
            with self.subTest(at):
                self.d.terminal = FakeTerminal()
                self.ledger({})
                self.asks()
                self.d.terminal.die_at = at
                with self.assertRaises(Killed):
                    self.call("run", "--once")
                self.assertEqual(self.status(), status)
                self.d.terminal.die_at = None
                self.d.terminal.windows.clear()
                self.once()
                self.once()
                self.assertEqual((self.status(), self.builds(), self.waiting()), ("dispatched", ["IOS-1"], []))

    def test_what_is_asked_again_during_the_pass_is_not_lost(self):
        self.d.tickets = [ticket(1)]
        self.asks()
        self.d.tickets = [ticket(1, description_history=self.MATE)]

        def fixed_and_asked_again(message):
            self.d.tickets = [ticket(1)]
            self.asks()
        self.d.notify = fixed_and_asked_again  # after the check, and before the request is dropped
        self.once()
        self.assertEqual(self.waiting(), ["IOS-1"])
        self.once()
        self.assertEqual((self.builds(), self.waiting()), (["IOS-1"], []))

    # what cannot be read
    def test_an_id_that_is_no_plain_ticket_id_is_a_wrong_command_line(self):
        for wrong in ("", "IOS", "7", "IOS-", "IOS-1 ", "IOS-1\n", "../IOS-1", "IOS-1/../../x", "/tmp/IOS-1", ".IOS-1", "IOS-1.json",
                      "IOS_1", "IOS-\u0661", "\uff29OS-1", "-IOS-1"):
            code, out, err = self.call("start", wrong)
            self.assertEqual((code, out), (self.USAGE, ""), wrong)
            self.assertIn("arguments are required" if wrong.startswith("-") else "is no ticket id", err)
        self.assertEqual((self.d.tracker_reads, self.requests.exists()), ([], False))

    def test_a_request_that_cannot_be_read_does_not_stop_the_pass(self):
        self.d.tickets = [ticket(1), ticket(2), ticket(3)]
        self.configure(cap=3)
        self.asks("IOS-2")
        (self.requests / "IOS-1").write_bytes(b"\xff\xfe half")
        (self.requests / "IOS-3").mkdir()
        for name in (".IOS-4.123", "notes.txt", "ios-5", ".DS_Store"):
            (self.requests / name).write_text("x")
        self.assertEqual([sorted(r) for r in self.shown()["requests"]], [["id", "waits_for_loop"], ["asked_at", "id", "waits_for_loop"]])
        self.once()
        self.assertEqual(sorted(self.builds()), ["IOS-1", "IOS-2", "IOS-3"])
        self.assertNotIn("requests", self.shown())

    def test_a_requests_folder_that_cannot_be_read_does_not_stop_the_pass(self):
        self.requests.write_text("no folder")
        self.d.tickets = [ticket(1)]
        self.once()
        self.assertEqual(self.builds(), ["IOS-1"])
        self.d.others = [ticket(3)]
        code, said = self.start("IOS-3")
        self.assertEqual(code, self.REFUSED)
        self.assertIn("requests", said)
        self.assertEqual(self.call("reset", "IOS-1"), (0, "reset IOS-1\n", ""))
        code, out, err = self.call("status", "--json")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("requests", err)

    def test_jira_out_of_reach_is_reported_and_leaves_no_request(self):
        for error in (urllib.error.URLError("no network"), RuntimeError("authentication\nfailed"), ValueError("no JSON"), KeyError("state")):
            self.d.tracker_fails = error
            code, said = self.start()
            self.assertEqual((code, self.waiting()), (self.REFUSED, []))
            self.assertIn("Jira cannot be read", said)

    def test_jira_out_of_reach_keeps_the_requests_that_wait(self):
        self.d.others = [ticket(1)]
        self.asks()
        self.d.tracker_fails = urllib.error.URLError("no network")
        self.assertEqual((self.start()[0], self.waiting()), (self.REFUSED, ["IOS-1"]))
        self.d.tracker_reads.clear()
        self.once()
        self.assertEqual((self.waiting(), self.d.tracker_reads), (["IOS-1"], ["all"]))
        self.assertEqual(self.shown_request()["waits_for"], "jira-cannot-be-read")
        self.d.tracker_fails = None
        self.once()
        self.assertEqual((self.waiting(), self.builds()), ([], ["IOS-1"]))

    def test_one_ticket_that_cannot_be_read_costs_only_itself(self):
        self.d.others, self.d.tickets = [ticket(1)], [ticket(2)]
        self.asks()
        with mock.patch.object(self.d, "candidate", side_effect=TimeoutError("slow")):
            self.once()
        self.assertEqual((self.waiting(), self.builds()), (["IOS-1"], ["IOS-2"]))
        self.assertEqual(self.shown_request()["waits_for"], "jira-cannot-be-read")

    def test_a_ledger_that_cannot_be_read_is_an_error_and_leaves_no_request(self):
        self.d.tickets = [ticket(1)]
        for text in ("", "[]", '{"tickets": []}', '{"tickets": {}, "requests": 5}'):
            self.path.write_text(text)
            code, said = self.start()
            self.assertEqual((code, self.waiting()), (self.REFUSED, []), text)
            self.assertIn("ledger.json", said)

    def test_a_dry_run_names_a_waiting_request_and_leaves_it(self):
        self.d.tickets = [ticket(1), ticket(2, description_history=self.MATE)]
        self.asks()
        self.requests.joinpath("IOS-2").write_text("")

        def files(): return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.rglob("*") if p.is_file() and p.name != "autopilot.lock"}
        for paused in (False, True):
            if paused:
                (ap.home() / "PAUSE").write_text("")
            before = files()
            code, out, _ = self.call("run", "--dry-run")
            self.assertEqual(code, 0)
            for tid in ("IOS-1", "IOS-2"):
                self.assertIn(f"asked for: {tid}", out)
            self.assertEqual(files(), before)

    # the loop
    def loop(self, events, seconds=290):
        """Let `run` loop on a clock of its own. `events` is {second: what happens then}. Gives when each pass began."""
        passes, clock, left = [], [0.0], dict(events)
        real = ap.Pass.run

        def watched(this):
            passes.append(clock[0])
            real(this)

        def sleep(n):
            self.assertGreater(n, 0)
            for at in sorted(at for at in left if at <= clock[0] + n):
                clock[0] = max(clock[0], at)
                left.pop(at)()
            clock[0] += n
            if clock[0] >= seconds:
                raise Killed
        with mock.patch.object(ap.Pass, "run", watched), mock.patch.object(ap.time, "sleep", sleep), self.assertRaises(Killed):
            self.call("run")
        return passes

    def test_a_looping_run_takes_a_request_within_seconds_and_asks_jira_only_then(self):
        self.d.others = [ticket(1)]
        said = []
        passes = self.loop({100: lambda: said.append(self.asks())})
        self.assertEqual(len(passes), 2)
        self.assertLess(passes[1] - 100, 10)
        self.assertEqual((self.builds(), self.waiting()), (["IOS-1"], []))
        self.assertEqual(self.d.tracker_reads, ["all", "IOS-1", "all", "IOS-1"])  # the first IOS-1 is `start` itself
        self.assertNotIn("waits", said[0])

    def test_the_interval_holds_for_everything_else(self):
        self.assertEqual(self.loop({}, seconds=950), [0, 300, 600, 900])
        self.configure(interval=2)
        self.assertEqual(self.loop({}, seconds=7), [0, 2, 4, 6])

    def test_a_request_that_waits_for_a_cap_makes_one_pass_and_not_one_every_few_seconds(self):
        self.ledger({"IOS-9": {"status": "adopted", "repo": "ios", "active": True}})
        self.d.states["IOS-9"] = {"done": False, "waiting": "", "pr": ""}
        self.d.others = [ticket(1)]
        passes = self.loop({100: self.asks}, seconds=650)
        self.assertEqual(len(passes), 3, passes)
        self.assertEqual((self.waiting(), self.builds()), (["IOS-1"], []))

    def test_a_ticket_the_last_pass_left_waiting_wakes_no_loop_however_often_it_is_asked_for(self):
        def every_ten_seconds(): return {at: self.asks for at in range(100, 650, 10)}

        def jira_down(): self.d.candidates = mock.Mock(side_effect=TimeoutError("slow"))
        for why, prepare in (("repo-cap-ios", lambda: None), ("paused", (ap.home() / "PAUSE").touch), ("jira-cannot-be-read", jira_down)):
            with self.subTest(why):
                (ap.home() / "PAUSE").unlink(missing_ok=True)
                self.d = Fake()
                self.ledger({} if why != "repo-cap-ios" else {"IOS-9": {"status": "adopted", "repo": "ios", "active": True}})
                self.d.states["IOS-9"] = {"done": False, "waiting": "", "pr": ""}
                self.d.others = [ticket(1)]
                prepare()
                passes = self.loop(every_ten_seconds(), seconds=650)
                self.assertEqual(len(passes), 3, passes)
                self.assertLess(passes[1] - 100, 10)
                self.assertGreaterEqual(passes[2] - passes[1], 300)
                self.assertEqual((self.waiting(), self.builds(), self.shown_request()["waits_for"]), (["IOS-1"], [], why))
                self.ask_away()

    def ask_away(self):
        for path in self.requests.iterdir():
            path.unlink()

    def test_the_line_says_that_a_ticket_the_last_pass_left_waits_for_the_next_one(self):
        self.d.tickets = [ticket(1)]
        for why in ("paused", "jira-cannot-be-read"):  # over by now, but this wakes no loop
            self.ledger({}, requests={"IOS-1": why})
            said = self.asks()
            self.assertIn(f"[{why}]", said)
            self.assertNotIn("within seconds", said)

    def test_what_is_asked_again_while_a_pass_refuses_it_is_answered_within_seconds(self):
        self.d.others, again = [ticket(1)], []

        def spoiled_after_the_request():
            self.asks()
            self.d.others = [ticket(1, description_history=self.MATE)]

        def fixed_and_asked_again(message):
            self.d.others = [ticket(1)]
            again.append(self.asks())
        self.d.notify = fixed_and_asked_again  # after the check, and before the request is dropped
        passes = self.loop({100: spoiled_after_the_request})
        self.assertEqual((len(passes), len(again)), (3, 1), passes)
        self.assertLess(passes[2] - passes[1], 10)
        self.assertEqual((self.builds(), self.waiting()), (["IOS-1"], []))

    def test_a_request_made_during_a_pass_is_seen_after_it(self):
        self.d.others, self.d.tickets = [ticket(1, id="API-1")], [ticket(2, description_history=self.MATE)]
        self.d.notify = lambda message: self.asks("API-1")  # the pass has read the requests by then
        passes = self.loop({})
        self.assertEqual(len(passes), 2, passes)
        self.assertLess(passes[1], 10)
        self.assertEqual(self.builds(), ["API-1"])

    def test_paused_nothing_starts_and_there_is_no_pass_every_few_seconds(self):
        (ap.home() / "PAUSE").write_text("")
        self.d.others, said = [ticket(1)], []
        passes = self.loop({100: lambda: said.append(self.asks())})
        self.assertLessEqual(len(passes), 2)
        self.assertIn("paused", said[0])
        self.assertEqual((self.waiting(), self.builds()), (["IOS-1"], []))
        self.assertEqual(self.shown_request()["waits_for"], "paused")
        (ap.home() / "PAUSE").unlink()
        self.once()
        self.assertEqual((self.waiting(), self.builds()), ([], ["IOS-1"]))

    def test_it_says_when_no_loop_is_running(self):
        self.d.tickets = [ticket(1)]
        self.assertIn("no `autopilot run` is looping", self.asks())
        for left in ("999999999 Tue Dec 29 10:00:00 2026", f"{os.getpid()} Tue Dec 29 10:00:00 1998", str(os.getpid()), "x", ""):
            (ap.home() / "loop").write_text(left)  # a loop that was killed, and maybe its pid is another process now
            self.assertIn("no `autopilot run` is looping", self.asks(), left)
        (ap.home() / "loop").unlink()
        self.once()
        self.assertFalse((ap.home() / "loop").exists())  # one pass is no loop
        self.loop({})
        self.assertFalse((ap.home() / "loop").exists())

    def test_it_never_touches_the_lock(self):
        """Even a lock tried for a moment would make a `run` that starts just then fail."""
        import fcntl
        self.d.tickets = [ticket(1)]
        lock = ap.home() / "autopilot.lock"
        with mock.patch.object(ap.fcntl, "flock", side_effect=AssertionError("the lock was asked for")):
            self.asks()
        self.assertFalse(lock.exists())
        with lock.open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.asks()

    def test_two_processes_a_loop_with_an_interval_of_300_and_a_start(self):
        """The real loop, with real sleeps and a real lock. Only Jira, the terminal and the harness are fakes."""
        code = (f"import sys; sys.path.insert(0, {str(Path(__file__).resolve().parent)!r}); import selftest as s\n"
                "d = s.Fake(); d.others = [s.ticket(1)]\ns.ap.main(['run'], d)")
        loop = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(loop.communicate)
        self.addCleanup(loop.kill)

        def until(what, seconds):
            end = ap.time.monotonic() + seconds
            while not what():
                self.assertIsNone(loop.poll(), "the loop ended")
                self.assertLess(ap.time.monotonic(), end, "not in time")
                ap.time.sleep(0.05)
        until(self.path.exists, 30)  # its first pass is over
        self.d.others = [ticket(1)]
        code, said = self.start()
        self.assertEqual(code, self.DONE)
        self.assertNotIn("no `autopilot run`", said)
        until(lambda: "IOS-1" in ap.Ledger(self.path).tickets and not self.waiting(), 10)

    # on the shape Jira returns
    NOTES = (fj.para("Owner\u2019s notes"), fj.items("bulletList", [fj.para("agent: ready")]))
    REALITY = (fj.heading(2, "Repo reality"), fj.node(
        "table", fj.row("tableHeader", "Assumes", "Where"), fj.row("tableCell", "Greeting", "MISSING \u2014 prerequisite: IOS-9")))
    READY = fj.doc(*REALITY, *NOTES)

    def jira(self, *changes, tid="IOS-1", **fields):
        """Everything the Autopilot asks its tracker comes from a stand-in for Jira, which has this one ready ticket."""
        if not isinstance(self.d.tracker, ap.jira.Jira):
            self.site = fj.FakeJira()
            for patch in (mock.patch("tracker.urllib.request.urlopen", self.site.urlopen),
                          mock.patch.dict(os.environ, {"HARNESS_JIRA_TOKEN": fj.TOKEN}), mock.patch("terminal.Tmux"),
                          mock.patch("keychain.secret", side_effect=AssertionError("a test read the real Keychain"))):
                patch.start()
                self.addCleanup(patch.stop)
            real = ap.Real({"owner": "me", "jira": {"site": fj.SITE, "email": fj.EMAIL}})
            self.d.tracker, self.d.candidates, self.d.candidate = real.tracker, real.candidates, real.candidate
        self.site.add(tid, *changes, **{"description": self.READY, **fields})

    def test_a_ready_jira_subtask_is_picked_up_once_and_moved_to_in_progress(self):
        self.jira(parent={"key": "IOS-100", "fields": {"status": fj.status("indeterminate")}})
        self.once()
        self.once()
        self.assertEqual((self.status(), self.builds(), self.site.moved), ("dispatched", ["IOS-1"], [("IOS-1", "21")]))
        self.assertEqual(self.site.issues["IOS-1"]["status"]["name"], "In Progress")
        self.assertIn("| Greeting | MISSING", (ap.home() / "contracts" / "IOS-1.md").read_text())

    def test_start_takes_a_jira_key_and_the_next_pass_starts_it(self):
        self.jira()
        self.asks("ios-1")
        self.assertEqual((self.builds(), self.site.moved), ([], []))
        self.once()
        self.assertEqual((self.builds(), self.waiting(), self.site.moved), (["IOS-1"], [], [("IOS-1", "21")]))

    def test_each_failed_check_on_a_jira_ticket_has_its_reason_for_start_and_for_the_pass(self):
        mine, theirs = fj.change("2026-12-02T09:00:00.000+0000", "me"), fj.change("2026-12-03T09:00:00.000+0000", "mate")
        for reason, changes, fields in (
                ("not-assigned-to-owner", (), {"assignee": fj.user("mate")}), ("not-assigned-to-owner", (), {"assignee": None}),
                ("ticket-closed", (), {"status": fj.status("done")}), ("state-is-undefined", (), {"status": fj.status("undefined")}),
                ("no-ready-marker", (), {"description": None}), ("no-ready-marker", (), {"description": fj.doc(*self.REALITY)}),
                ("last-edit-not-owner", (mine, theirs), {}), ("last-edit-not-owner", (), {"creator": fj.user("mate")}),
                ("no ## Repo reality table", (), {"description": fj.doc(*self.NOTES)}),
                ("no-repo", (), {"project": {"key": "ZZZ"}}), ("blocked-by-IOS-9", (), {"issuelinks": [fj.link("IOS-9")]})):
            with self.subTest(reason, fields=list(fields)):
                self.ledger({})
                self.jira()
                self.asks()
                self.jira(*changes, **fields)
                code, said = self.start()
                self.assertEqual(code, self.REFUSED)
                self.assertIn(f"[{reason}]", said)
                self.once()
                self.assertEqual((self.refusal(), self.builds(), self.site.moved), ([reason], [], []))
        code, said = self.start("IOS-404")
        self.assertEqual((code, "[no-such-ticket]" in said, self.waiting()), (self.REFUSED, True, []))

    def test_a_jira_ticket_starts_when_what_blocks_it_is_done(self):
        self.jira(issuelinks=[fj.link("IOS-9", "indeterminate")])
        self.once()
        self.assertEqual((self.refusal(), self.builds()), (["blocked-by-IOS-9"], []))
        self.jira(issuelinks=[fj.link("IOS-9", "done")])
        self.once()
        self.assertEqual(self.builds(), ["IOS-1"])

    def test_the_text_and_its_editor_are_never_from_two_moments(self):
        """The search can be behind. Its text by somebody else must not pass as the owner's, who edited it after them."""
        self.jira(fj.change("2026-12-02T09:00:00.000+0000", "mate"), fj.change("2026-12-03T09:00:00.000+0000", "me"))
        self.site.indexed["IOS-1"] = {"description": fj.doc(fj.heading(2, "Goal"), fj.para("What mate wrote"), *self.REALITY, *self.NOTES)}
        self.once()
        self.assertEqual(self.builds(), ["IOS-1"])
        self.assertNotIn("What mate wrote", (ap.home() / "contracts" / "IOS-1.md").read_text())

    def test_a_pass_reads_only_marked_tickets_in_full_and_all_pages(self):
        for n in range(2, 132):
            self.jira(tid=f"IOS-{n}", description=None if n < 130 else self.READY, created=f"2026-11-01T09:{n // 60:02}:{n % 60:02}.000+0000")
        self.jira(tid="IOS-200", assignee=fj.user("mate"))
        self.configure(cap=5)
        self.once()
        self.assertEqual(self.builds(), ["IOS-130", "IOS-131"])
        self.assertEqual(self.d.notes, [])
        read = {path.split("/")[5] for path, _ in self.site.asked if "/issue/" in path}
        self.assertEqual(read, {"IOS-130", "IOS-131"})

    def test_a_ticket_in_progress_is_not_moved_again(self):
        self.jira(status=fj.status("indeterminate", "In Review"))
        self.once()
        self.assertEqual((self.builds(), self.site.moved, self.d.notes), (["IOS-1"], [], []))

    def test_a_move_jira_does_not_make_is_told_and_the_run_goes_on(self):
        no_way = [fj.move("11", "new"), fj.move("41", "done")]
        for moves, says in ((no_way, "In Progress"), ([], "In Progress"), ([fj.move("21", "indeterminate")], "It is not on the workflow.")):
            with self.subTest(says, moves=len(moves)):
                self.d = Fake()
                self.ledger({})
                self.jira()
                self.site.moves = moves
                if moves and moves is not no_way:  # it is gone between the question and the move
                    self.site.after_issue = lambda: self.site.moves.clear() if any(q.get("expand") for _, q in self.site.asked) else None
                self.once()
                self.once()
                self.assertEqual((self.status(), self.builds(), self.site.moved), ("dispatched", ["IOS-1"], []))
                [note] = self.d.notes
                self.assertIn("IOS-1 is running but was not moved to In Progress in Jira", note)
                self.assertIn(says, note)

    def test_jira_out_of_reach_leaves_the_request_and_says_jira(self):
        self.jira()
        self.asks()
        self.site.fails = urllib.error.URLError("no route")
        self.once()
        self.assertEqual((self.waiting(), self.shown_request()["waits_for"]), (["IOS-1"], "jira-cannot-be-read"))
        [note] = self.d.notes
        self.assertIn("Jira cannot be read", note)
        self.assertNotIn(fj.TOKEN, note)

    def test_a_ledger_with_linear_tickets_loads_and_jira_is_not_asked_about_them(self):
        """Jira can have an issue with the same key, and it is another ticket."""
        old = {"repo": "ios", "ai": "claude", "title": "From Linear", "claimed_at": 1000.0, "contract": "/c", "hub": ""}
        self.ledger({"IOS-1": {**old, "status": "claimed", "typing": True}, "IOS-2": {**old, "status": "running"},
                     "IOS-3": {**old, "status": "cleaned"}}, refusals={"IOS-4": ["no-repo"]}, linear_down=True)
        for n in (1, 2):
            self.jira(tid=f"IOS-{n}", description=None)
            self.d.states[f"IOS-{n}"] = {"status": "work", "waiting": "", "waiting_reason": "", "pr": "", "done": False}
            self.d.terminal.windows[f"IOS-{n}"] = {"cwd": "/r/ios", "status": "busy"}
        before = self.shown()
        self.assertEqual([(t["id"], t["title"]) for t in before["tickets"]], [(f"IOS-{n}", "From Linear") for n in (1, 2, 3)])
        self.once()
        self.assertEqual([(t["id"], t["status"]) for t in self.shown()["tickets"]],
                         [("IOS-1", "running"), ("IOS-2", "running"), ("IOS-3", "cleaned")])
        self.assertEqual({path for path, _ in self.site.asked}, {"/rest/api/3/search/jql"})
        self.assertEqual((self.site.moved, self.d.notes), ([], []))
        self.d.states["IOS-2"].update(status="claimed-done", pr="https://x/7", done=True)  # and it finishes as any other
        self.once()
        self.assertEqual(self.status("IOS-2"), "delivered")
        self.d.prs["https://x/7"], self.d.terminal.windows["IOS-2"]["status"] = "MERGED", "idle"
        self.once()
        self.d.archived.add("IOS-2")
        self.d.states["IOS-2"] = None
        self.once()
        self.assertEqual(self.status("IOS-2"), "cleaned")
        self.assertEqual({path for path, _ in self.site.asked}, {"/rest/api/3/search/jql"})
        self.assertEqual(self.site.moved, [])

    def test_the_skill_describes_it(self):
        doc = (ap.PLUGIN / "skills" / "autopilot" / "SKILL.md").read_text()
        part = doc.split("autopilot start <T>")[1].split("\n- **")[0]
        for text in ("`0`", "`1`", "`2`", "reset", "`requests`", "PAUSE"):
            self.assertIn(text, part)
        for name in ("requests", "asked_at", "waits_for"):
            self.assertIn(f"`{name}`", doc)


class Runs(Fake):
    """The usual fake, on the run folders and the harness of a real repo."""
    harness_state, cleaned, run_used_at = ap.Runs.harness_state, ap.Real.cleaned, ap.Real.run_used_at

    def existing(self, path, t, skip=frozenset()):
        folder = (Path(path) / "task" / t / "state.yaml").exists()
        return "run folder" if folder and "run folder" not in skip else super().existing(path, t, skip)


class Investigate(unittest.TestCase):
    """`start --investigate --evidence`, and the Diagnosis gate for another program (bug-reproduction 01)."""
    call = Start.call
    DONE, REFUSED, USAGE, LATE = 0, 1, 2, 3
    ISSUE, CRASH = b"# A tester's issue\r\nIt shouts.\n", b'{"frames": ["greet.py:2"]}\x00\n'

    def setUp(self):
        self.r = Repo(files={"greet.py": BUG})
        self.addCleanup(self.r.close)
        for name in AGENT_ENVS:  # the owner's channel is no agent session
            self.r.env.pop(name, None)
        env = mock.patch.dict(os.environ, self.r.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.sha = self.r.sh("git", "rev-parse", "HEAD")
        ap.home().mkdir(parents=True)
        self.path = ap.home() / "ledger.json"
        (ap.home() / "config.toml").write_text(f'owner = "me"\n[repos.ios]\npath = "{self.r.main}"\nprefix = "ABC"\n')
        self.d = Runs()
        self.d.tickets = [ticket(1, id="ABC-1", team="")]
        self.given = self.r.main.parent / "given"
        (self.given / "events").mkdir(parents=True)
        (self.given / "issue.md").write_bytes(self.ISSUE)
        (self.given / "events" / "crash.json").write_bytes(self.CRASH)

    # helpers
    def start(self, *more, code=0):
        got, out, err = self.call("start", "ABC-1", *(more or ("--investigate", "--evidence", str(self.given))))
        self.assertEqual(got, code, out + err)
        return (out + err).strip()

    def once(self, *more):
        code, out, err = self.call("run", "--once", *more)
        self.assertEqual((code, err), (0, ""))
        return out

    def rec(self): return ap.Ledger(self.path).tickets.get("ABC-1", {})

    def sent(self):
        """What was typed since the last time this was asked."""
        found, self.d.terminal.sent = [text for _, text in self.d.terminal.sent], []
        return found

    def kept(self): return sorted(p.relative_to(ap.home()).as_posix() for p in (ap.home() / "evidence").rglob("*") if p.is_file())

    def shown(self):
        code, out, err = self.call("status", "--json")
        self.assertEqual((code, err), (0, ""))
        found = json.loads(out)
        self.assertEqual(found["version"], 1)
        return next((t for t in found["tickets"] if t["id"] == "ABC-1"), {})

    def answer(self, mark, *more, via="roci"):
        code, out, err = self.call("answer", "ABC-1", "--question", mark, "--via", via, *more)
        said, silent = (out, err) if code == 0 else (err, out)
        self.assertEqual(silent, "")
        if code != self.USAGE:
            self.assertRegex(said, r"\A[^\n]+\n\Z")
        return code, said.strip()

    def state(self, key): return self.r.h("state", "ABC-1", "--get", key)[1].strip()

    def tokens(self):
        return [token for verb in owner_token.VERBS for token in verification.live_tokens(self.r.main, "ABC-1", verb)]

    def runs(self):
        """Autopilot starts the run, and the run does what the typed command says."""
        self.start()
        self.once()
        [typed] = self.sent()
        args = typed.split()
        self.assertEqual(args[:2], ["/harness:build", "ABC-1"])
        code, out = self.r.h("init", *args[1:], "--deployed", self.sha)
        self.assertEqual(code, 0, out)
        return typed

    def to_gate(self, verdict="fix", contract=CONTRACT, cold=True):
        """The run reaches the gate and a pass has seen it. Gives what `status --json` has on the ticket."""
        self.runs()
        self.diagnose(verdict, contract, cold)
        self.once()
        return self.shown()

    def diagnose(self, verdict="fix", contract=CONTRACT, cold=True, n=1):
        text = DIAGNOSIS.replace("{sha}", self.sha).replace("Verdict: fix", f"Verdict: {verdict}")
        (self.r.run_dir / "diagnosis.md").write_text(text.replace("evidence/report.txt", "evidence/issue.md"))
        if contract:
            (self.r.run_dir / "contract.md").write_text(contract)
        if cold:
            path = self.r.review("diagnosis", self.sha, n=n)
            self.assertEqual(self.r.h("review", "ABC-1", "record", "--file", path)[0], 0)
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "diagnosis")[0], 3)

    # the start
    def test_at_the_day_ceiling_an_investigation_the_owner_asked_for_starts(self):
        config = ap.home() / "config.toml"
        config.write_text(config.read_text() + "[day]\ntoken_ceiling = 1000\n")
        day = datetime.fromtimestamp(self.d.t).date().isoformat()
        self.path.write_text(json.dumps({"day_use": {"counted": {}, "days": {day: {"runs": 1200, "reviews": 0, "uncounted": []}}}}))
        self.once()
        self.assertEqual(self.rec(), {})
        said = self.start()
        self.assertIn("as an investigation", said)
        self.assertIn("over its ceiling", said)
        self.once()
        self.assertEqual(self.rec()["status"], "dispatched")

    def test_it_starts_an_attended_run_with_the_evidence_verbatim(self):
        said = self.start()
        self.assertIn("as an investigation", said)
        subprocess.run(["rm", "-r", str(self.given)], check=True)  # the caller's folder may go
        self.once()
        [typed] = self.sent()
        self.assertRegex(typed, r"\A/harness:build ABC-1 --investigate --evidence \S+\Z")
        self.assertEqual((self.rec()["status"], self.d.tracker.started, self.d.approved), ("dispatched", ["ABC-1"], {}))
        code, out = self.r.h("init", *typed.split()[1:])
        self.assertEqual(code, 0, out)
        self.assertEqual((self.state("kind"), self.state("unattended")), ("investigate", "false"))
        inputs, evidence = (self.r.run_dir / "inputs.md").read_bytes(), self.r.run_dir / "evidence"
        self.assertEqual((evidence / "issue.md").read_bytes(), self.ISSUE)
        self.assertEqual((evidence / "events" / "crash.json").read_bytes(), self.CRASH)
        self.assertIn(self.ISSUE, inputs)
        self.assertIn(b"# ABC-1 \xe2\x80\x94 Add a greeting screen now", inputs)  # the ticket's own text
        self.once()
        self.assertEqual((self.rec()["status"], self.sent()), ("running", []))

    def test_every_start_check_holds(self):
        good = self.d.tickets
        for change, why in (({"assignee": "mate"}, "not-assigned-to-owner"), ({"description": "x"}, "no-ready-marker"),
                            ({"description_history": Start.MATE}, "last-edit-not-owner"),
                            ({"state_type": "completed"}, "ticket-closed"),
                            ({"description": "x\n\nOwner's notes\n- agent: ready\n"}, "Repo reality"),
                            ({"blocked_by": [{"id": "ABC-9", "state_type": "started"}]}, "blocked-by-ABC-9")):
            with self.subTest(why):
                self.d.tickets = [{**good[0], **change}]
                self.assertIn(why, self.start(code=self.REFUSED))
                self.assertEqual((ap.requests(), self.kept()), ({}, []))
                self.d.tickets = good
                self.start()
                self.d.tickets = [{**good[0], **change}]
                self.once()  # the pass checks again
                self.assertEqual((self.rec(), self.sent(), ap.requests()), ({}, [], {}))
                self.call("reset", "ABC-1")
                self.assertEqual(self.kept(), [])
                self.d.tickets = good

    def test_a_ticket_refused_once_is_still_an_investigation_when_it_is_ready(self):
        """Else the loop would give an Incident to an unattended build as soon as the owner has edited the ticket."""
        good = self.d.tickets
        self.start()
        self.d.tickets = [{**good[0], "description_history": Start.MATE}]
        self.once()
        self.d.tickets = good
        self.once()
        self.assertIn("--investigate --evidence", self.sent()[0])

    def test_the_two_flags_go_together(self):
        for flags in (("--investigate",), ("--evidence", str(self.given)), ("--investigate", "--evidence", str(self.given), "--unattended")):
            with self.subTest(flags=flags):
                self.start(*flags, code=self.USAGE)
        self.assertEqual((ap.requests(), self.kept()), ({}, []))

    def test_what_is_no_evidence_is_refused_with_the_reason(self):
        def refused(words):
            self.assertIn(words, self.start(code=self.REFUSED))
            self.assertEqual((ap.requests(), self.kept()), ({}, []))
        (self.given / "link.md").symlink_to("/etc/hosts")
        refused("link.md")
        (self.given / "link.md").unlink()
        (self.given / "ABC-1.md").write_text("taken")  # the name the ticket's own text gets
        refused("ABC-1.md")
        subprocess.run(["rm", "-r", str(self.given)], check=True)
        refused("no such folder")

    def test_newer_evidence_wins_while_the_request_waits(self):
        self.start()
        (self.given / "issue.md").write_bytes(b"newer\n")
        self.start()
        self.once()
        folder = Path(self.sent()[0].split()[-1])
        self.assertEqual((folder / "issue.md").read_bytes(), b"newer\n")

    def test_a_ticket_it_has_is_not_started_twice(self):
        self.start()
        self.once()
        self.assertIn("not added", self.start())
        self.call("reset", "ABC-1")

    def test_an_ordinary_run_is_never_called_an_investigation(self):
        self.call("start", "ABC-1")
        self.once()
        self.assertIn("--unattended", self.sent()[0])
        self.assertIn("ordinary", self.start(code=self.REFUSED))
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        self.path.unlink()  # its run folder is there, and the Autopilot does not know it
        self.assertIn("ordinary", self.start(code=self.REFUSED))
        self.assertEqual(self.kept(), [])

    def test_a_dry_run_says_so_and_changes_nothing(self):
        self.start()
        before = self.kept()
        self.assertIn("would pick up ABC-1 \u2192 ios, to investigate", self.once("--dry-run"))
        self.assertEqual((self.kept(), self.rec(), self.sent()), (before, {}, []))

    def test_reset_keeps_an_investigation_that_failed_and_forgets_one_that_ended(self):
        self.start()
        self.d.terminal.fail_start = True
        self.once()
        self.assertEqual(self.rec()["status"], "failed")
        self.d.terminal.fail_start = False
        self.call("reset", "ABC-1")
        self.once()
        self.assertIn("--investigate --evidence", self.sent()[0])
        ledger = ap.Ledger(self.path)
        ledger.tickets["ABC-1"].update(status="delivered", verdict="not-code")
        ledger.save()
        self.call("reset", "ABC-1")
        self.assertEqual(self.kept(), [])

    # the gate
    def test_the_gate_the_verdict_and_the_result_are_in_the_status(self):
        shown = self.to_gate()
        result = self.r.run_dir / "result.json"
        self.assertRegex(shown.pop("gate_mark"), r"^[0-9a-f]{12}$")
        self.assertEqual({name: shown[name] for name in ("status", "gate", "verdict", "result", "detail")},
                         {"status": "blocked", "gate": "waiting", "verdict": "fix", "result": str(result),
                          "detail": "ABC-1 needs you: diagnosis"})
        self.assertNotIn("question", shown)  # no one tap answers it, so an older reader shows no button
        self.assertEqual(json.loads(result.read_text())["verdict"], "fix")

    def test_before_the_gate_there_is_nothing_to_show(self):
        self.runs()
        self.once()
        self.assertFalse({"gate", "gate_mark", "verdict", "result"} & set(self.shown()))

    def test_an_ordinary_run_has_none_of_it(self):
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        self.r.h("wait", "ABC-1", "owner", "diagnosis")
        self.path.write_text(json.dumps({"tickets": {"ABC-1": {"status": "blocked", "repo": "ios", "detail": "ABC-1 needs you: diagnosis"}}}))
        self.assertEqual(set(self.shown()), {"id", "repo", "status", "detail", "happened", "question"})

    def test_a_result_that_cannot_be_read_costs_only_itself(self):
        self.to_gate()
        for text in ("{", "[]", '"x"', "\xff"):
            (self.r.run_dir / "result.json").write_bytes(text.encode("latin-1"))
            shown = self.shown()
            self.assertEqual((shown["gate"], shown["status"]), ("waiting", "blocked"))
            self.assertFalse({"gate_mark", "verdict", "result"} & set(shown), text)

    def test_go_settles_the_gate_and_the_run_is_told(self):
        mark = self.to_gate()["gate_mark"]
        code, said = self.answer(mark, "--gate", "go")
        self.assertEqual((code, said), (self.DONE, "ABC-1: go recorded"))
        self.assertEqual((self.state("gate"), self.state("waiting"), self.tokens()), ("go", "", []))
        self.assertIn("answered through roci", (self.r.run_dir / "journal.md").read_text())
        self.once()
        self.assertEqual((self.sent(), self.rec()["status"]), (["/harness:build ABC-1 --investigate --answered"], "running"))
        shown = self.shown()
        self.assertEqual((shown["gate"], shown["verdict"], shown["status"]), ("answered", "fix", "running"))
        self.assertNotIn("gate_mark", shown)

    def test_redirect_needs_words_and_the_run_gets_them(self):
        mark = self.to_gate()["gate_mark"]
        self.assertEqual(self.answer(mark, "--gate", "redirect")[0], self.USAGE)
        self.assertEqual(self.answer(mark, "--words", "look again")[0], self.USAGE)
        self.assertEqual(self.answer(mark, "--gate", "redirect", "--words", "look at the web app")[0], self.DONE)
        self.assertRegex((self.r.run_dir / "journal.md").read_text(), r"redirect .*look at the web app \(answered through roci\)")
        self.once()
        self.assertEqual(self.sent(), ["/harness:build ABC-1 --investigate --answered"])
        shown = self.shown()
        self.assertEqual(shown["gate"], "answered")
        self.assertFalse({"verdict", "result", "gate_mark"} & set(shown))  # that Diagnosis was sent back
        self.diagnose("elsewhere", n=2)
        self.once()
        shown = self.shown()
        self.assertEqual((shown["gate"], shown["verdict"]), ("waiting", "elsewhere"))
        self.assertNotEqual(shown["gate_mark"], mark)

    def test_stop_delivers_the_verdict_with_no_pr(self):
        mark = self.to_gate()["gate_mark"]
        self.assertEqual(self.answer(mark, "--gate", "stop", "--words", "not worth it")[0], self.DONE)
        self.d.notes.clear()
        self.once()
        self.once()
        self.assertEqual((self.rec()["status"], self.d.notes), ("delivered", ["ABC-1 delivered \u00b7 Verdict fix"]))
        self.assertEqual((self.sent(), self.d.verified), ([], []))
        shown = self.shown()
        self.assertEqual((shown["status"], shown["verdict"], shown["gate"]), ("delivered", "fix", "answered"))
        self.assertNotIn("pr", shown)
        self.assertEqual(ap.Ledger(self.path).live(), 0)
        self.assertIn("delivered (fix)", self.call("status")[1])

    def test_a_stop_on_another_verdict_is_delivered_and_the_run_writes_its_handoff(self):
        mark = self.to_gate("cannot-reproduce")["gate_mark"]
        self.answer(mark, "--gate", "stop")
        self.d.terminal.windows["ABC-1"]["status"] = "busy"
        self.once()
        self.assertEqual((self.rec()["status"], self.sent()), ("delivered", []))
        self.d.terminal.windows["ABC-1"]["status"] = "idle"
        self.once()
        self.once()
        self.assertEqual(self.sent(), ["/harness:build ABC-1 --investigate --answered"])
        (self.r.run_dir / "handoff.md").write_text(ENDINGS["cannot-reproduce"])
        self.d.notes.clear()
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.once()
        self.assertEqual((self.shown()["verdict"], self.d.notes), ("cannot-reproduce", []))

    def test_a_go_on_a_verdict_that_builds_nothing_ends_delivered(self):
        mark = self.to_gate("not-code", contract=None)["gate_mark"]
        self.answer(mark, "--gate", "go")
        self.once()
        self.assertEqual(self.sent(), ["/harness:build ABC-1 --investigate --answered"])
        (self.r.run_dir / "handoff.md").write_text(ENDINGS["not-code"])
        self.assertEqual(self.r.h("done", "ABC-1")[0], 0)
        self.once()
        self.assertEqual((self.rec()["status"], self.shown()["verdict"], self.sent()), ("delivered", "not-code", []))
        self.assertEqual(self.r.h("cleanup", "ABC-1")[0], 0)
        self.d.terminal.windows.clear()
        self.once()
        self.assertEqual((self.rec()["status"], self.shown()["verdict"]), ("cleaned", "not-code"))

    def test_the_wrong_kind_of_answer_changes_nothing(self):
        mark = self.to_gate()["gate_mark"]
        code, said = self.answer(mark)
        self.assertEqual(code, self.REFUSED)
        self.assertIn("--gate", said)
        self.assertEqual(self.answer("0123456789ab", "--gate", "go")[0], self.LATE)
        self.assertEqual(self.answer(mark, "--gate", "maybe")[0], self.USAGE)
        self.assertEqual((self.state("gate"), self.state("waiting"), self.tokens()), ("", "owner", []))
        self.r.h("wait", "ABC-1", "owner", "pick a colour")
        code, said = self.answer(mark, "--gate", "stop")
        self.assertEqual(code, self.LATE)
        self.assertIn("pick a colour", said)
        self.assertEqual((self.state("status"), self.tokens()), ("intake", []))

    def test_a_second_answer_is_too_late(self):
        mark = self.to_gate()["gate_mark"]
        self.assertEqual(self.answer(mark, "--gate", "stop")[0], self.DONE)
        self.assertEqual(self.answer(mark, "--gate", "go")[0], self.LATE)
        self.assertEqual((self.state("gate"), self.state("status")), ("stop", "stopped"))

    def test_an_answer_is_for_the_diagnosis_that_was_shown(self):
        mark = self.to_gate()["gate_mark"]
        with (self.r.run_dir / "contract.md").open("a") as f:
            f.write("\nand more\n")
        self.assertEqual(self.answer(mark, "--gate", "go")[0], self.LATE)
        path = self.r.run_dir / "diagnosis.md"
        path.write_text(path.read_text().replace("Verdict: fix", "Verdict: elsewhere"))
        self.assertNotIn("gate_mark", self.shown())  # the result still says `fix`
        self.assertEqual((self.state("gate"), self.tokens()), ("", []))

    def test_a_diagnosis_that_changes_while_the_token_is_made_gets_no_answer(self):
        mark, mint = self.to_gate()["gate_mark"], owner_token.mint

        def slow(*args):
            with (self.r.run_dir / "contract.md").open("a") as f:
                f.write("\nand more\n")
            return mint(*args)

        with mock.patch.object(owner_token, "mint", slow):
            self.assertEqual(self.answer(mark, "--gate", "stop")[0], self.LATE)
        self.assertEqual((self.state("gate"), self.tokens()), ("", []))

    def test_a_go_the_harness_refuses_says_why_and_the_gate_stays_open(self):
        mark = self.to_gate(cold=False)["gate_mark"]
        code, said = self.answer(mark, "--gate", "go")
        self.assertEqual(code, self.REFUSED)
        self.assertIn("plan-reviewer", said)
        self.assertEqual((self.state("gate"), self.state("waiting"), self.tokens()), ("", "owner", []))
        self.assertEqual(self.shown()["gate_mark"], mark)

    def test_an_answer_takes_back_an_unused_one_from_the_terminal(self):
        mark = self.to_gate()["gate_mark"]
        self.assertEqual(self.r.token("go", "yes")[0], 0)
        self.assertEqual(self.answer(mark, "--gate", "stop")[0], self.DONE)
        self.assertEqual(self.tokens(), [])
        self.assertEqual(self.r.h("owner", "ABC-1", "go")[0], 1)
        self.assertEqual(self.state("status"), "stopped")

    def test_it_refuses_in_an_agent_session(self):
        mark = self.to_gate()["gate_mark"]
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            code, said = self.answer(mark, "--gate", "go")
        self.assertEqual((code, self.state("gate")), (self.REFUSED, ""), said)

    def test_an_investigation_the_owner_started_shows_its_gate_and_stays_theirs(self):
        self.assertEqual(self.r.h("init", "ABC-1", "--investigate", "--deployed", self.sha)[0], 0)
        (self.r.run_dir / "evidence" / "issue.md").write_text("it shouts\n")
        self.once()
        self.diagnose()
        self.once()
        shown = self.shown()
        self.assertEqual((shown["status"], shown["gate"], shown["verdict"]), ("adopted", "waiting", "fix"))
        self.assertNotIn("gate_mark", shown)
        self.assertEqual(self.r.owner("stop", "no")[0], 0)
        self.once()
        self.assertEqual((self.shown()["status"], self.sent()), ("adopted", []))

    def test_every_command_typed_to_it_is_attended(self):
        """`--unattended` is refused for an investigation, so a command with it would end at `init`."""
        fake, pr = Fake(), "https://x/1"
        run = {"status": "work", "waiting": "", "waiting_reason": "", "pr": pr, "done": False}
        ledger = ap.Ledger(self.path)
        cfg = ap.load_config()
        for status, state, flag in (("blocked", {}, "--answered"), ("running", {"returned": "t"}, "--returned"),
                                    ("delivered", {"done": True, "status": "delivered"}, "--ci")):
            with self.subTest(flag):
                fake.terminal.windows, fake.terminal.sent = {"ABC-1": {"cwd": "", "status": "idle"}}, []
                fake.states["ABC-1"] = {**run, **state}
                fake.found["ABC-1", "a" * 40] = {"result": "pass", "problems": []}
                fake.health = {"health": "red", "failing": ["unit"]}
                ledger.tickets["ABC-1"] = {"status": status, "repo": "ios", "evidence": "/e", "claimed_at": 0, "detail": "x"}
                with contextlib.redirect_stdout(io.StringIO()):
                    ap.Pass(cfg, ledger, fake).watch()
                self.assertEqual(fake.terminal.sent, [("ABC-1", f"/harness:build ABC-1 --investigate {flag}")])

    def test_the_skills_describe_it(self):
        doc = (ap.PLUGIN / "skills" / "autopilot" / "SKILL.md").read_text()
        for text in ("autopilot start <T> --investigate --evidence <dir>", "--gate go|redirect|stop", "`gate`", "`gate_mark`",
                     "`result`", "`waiting`", "`answered`", "`tried`", "`suspect`", "`control`", "`reproduction`"):
            self.assertIn(text, doc)
        doc = (ap.PLUGIN / "skills" / "build" / "references" / "investigate.md").read_text()
        for text in ("--evidence <dir>", "never open a dialog", "## Tried", "## Notes"):
            self.assertIn(text, doc)


class Marked(unittest.TestCase):
    """A ready ticket whose notes say `- kind: investigate` waits for `start --investigate` (bug-reproduction 06)."""
    call, ISSUE, CRASH = Start.call, Investigate.ISSUE, Investigate.CRASH
    start, once, rec, sent, kept, state = (Investigate.start, Investigate.once, Investigate.rec, Investigate.sent,
                                           Investigate.kept, Investigate.state)
    DONE, REFUSED = 0, 1
    NOTES = "\nOwner's notes\n- agent: ready\n- kind: investigate\n"
    WAITS = "autopilot start ABC-1 --investigate --evidence <dir>"

    def setUp(self):
        Investigate.setUp(self)
        self.plain = self.d.tickets
        self.d.tickets = [ticket(1, id="ABC-1", team="", description=READY_BODY + self.NOTES)]

    def configure(self, cap):
        (ap.home() / "config.toml").write_text(f'owner = "me"\n[repos.ios]\npath = "{self.r.main}"\nprefix = "ABC"\ncap = {cap}\n')

    def shown(self):
        code, out, err = self.call("status", "--json")
        self.assertEqual((code, err), (0, ""))
        return json.loads(out)

    def untouched(self):
        """Nothing was started, and nobody was told."""
        log = ap.home() / "events.log"
        self.assertEqual((self.rec(), self.sent(), self.d.notes, self.d.tracker.started, self.d.approved), ({}, [], [], [], {}))
        self.assertEqual((self.d.terminal.started, log.read_text() if log.exists() else ""), ([], ""))

    # a pass
    def test_a_pass_leaves_it_alone_and_tells_nobody_with_and_without_a_free_cap(self):
        for cap in (1, 0):
            with self.subTest(cap=cap):
                self.configure(cap)
                for _ in range(2):
                    said = self.once()
                    self.assertIn("ABC-1", said)
                    self.assertIn(self.WAITS, said)
                    self.assertNotIn("not picked up", said)
                    self.untouched()
                # A reader that does not know the marker sees nothing of it, and the same version.
                self.assertEqual(self.shown(), {"version": 1, "looping": False, "tickets": [], "refusals": []})

    def test_a_dry_run_names_it_and_says_what_it_waits_for(self):
        said = self.once("--dry-run")
        self.assertRegex(said, rf"(?m)^ABC-1 .*`kind: investigate`.*{re.escape(self.WAITS)}")
        self.assertNotIn("would pick up", said)
        self.untouched()

    def test_one_that_is_not_ready_is_refused_as_any_other(self):
        self.d.tickets = [{**self.d.tickets[0], "blocked_by": [{"id": "ABC-9", "state_type": "started"}]}]
        self.once()
        self.assertEqual(self.d.notes, ["not picked up ABC-1 [blocked-by-ABC-9]"])

    def test_work_that_is_there_already_is_adopted_as_before(self):
        self.assertEqual(self.r.h("init", "ABC-1", "--investigate", "--deployed", self.r.sh("git", "rev-parse", "HEAD"))[0], 0)
        self.once()
        self.assertEqual(self.rec()["status"], "adopted")

    # the start
    def test_start_with_evidence_starts_the_investigation_and_a_later_pass_keeps_it_one(self):
        self.assertIn("as an investigation", self.start())
        self.once()
        [typed] = self.sent()
        self.assertRegex(typed, r"\A/harness:build ABC-1 --investigate --evidence \S+\Z")
        self.assertEqual((self.rec()["status"], self.d.approved), ("dispatched", {}))
        code, out = self.r.h("init", *typed.split()[1:])
        self.assertEqual(code, 0, out)
        self.once()
        self.assertEqual((self.rec()["status"], self.state("kind"), self.sent()), ("running", "investigate", []))
        self.assertTrue(self.rec()["evidence"])

    def test_it_waits_at_a_full_cap_as_a_request_and_is_then_an_investigation(self):
        self.configure(0)
        self.start()
        self.once()
        self.assertEqual((self.shown()["requests"][0]["waits_for"], self.sent(), self.d.notes), ("repo-cap-ios", [], []))
        self.configure(1)
        self.once()
        self.assertIn("--investigate --evidence", self.sent()[0])

    def test_start_without_investigate_is_refused_and_names_the_marker(self):
        code, out, err = self.call("start", "ABC-1")
        self.assertEqual((code, out), (self.REFUSED, ""))
        self.assertRegex(err, r"\A[^\n]+\n\Z")
        self.assertIn("[kind-is-investigate]", err)
        self.assertIn("--investigate --evidence <dir>", err)
        self.assertEqual((ap.requests(), self.kept()), ({}, []))
        self.once()
        self.untouched()

    def test_a_request_made_before_the_ticket_was_marked_ends_with_the_reason(self):
        marked, self.d.tickets = self.d.tickets, self.plain
        (ap.home() / "PAUSE").touch()
        self.assertEqual(self.call("start", "ABC-1")[0], self.DONE)
        (ap.home() / "PAUSE").unlink()
        self.d.tickets = marked
        self.once()
        self.assertEqual((self.rec(), self.sent(), ap.requests()), ({}, [], {}))
        self.assertEqual(self.d.notes, ["not picked up ABC-1 [kind-is-investigate]"])
        self.assertEqual(self.shown()["refusals"], [{"id": "ABC-1", "reasons": ["kind-is-investigate"]}])
        self.once()  # it waits on, and the reason stays where whoever asked looks
        self.assertEqual((self.sent(), len(self.d.notes)), ([], 1))
        self.assertEqual(self.shown()["refusals"], [{"id": "ABC-1", "reasons": ["kind-is-investigate"]}])

    def test_once_its_evidence_is_kept_everything_is_as_before(self):
        """Asked for with evidence, refused, and ready later: a pass takes it by itself, and a plain `start` may ask."""
        marked = self.d.tickets
        self.start()
        self.d.tickets = [{**marked[0], "description_history": Start.MATE}]
        self.once()
        self.assertEqual((self.rec(), self.sent()), ({}, []))
        self.d.tickets = marked
        code, out, err = self.call("start", "ABC-1")
        self.assertEqual((code, err), (self.DONE, ""))
        self.assertIn("as an investigation", out)
        self.once()
        self.assertIn("--investigate --evidence", self.sent()[0])

    def test_when_a_reset_ends_the_investigation_it_waits_again(self):
        """Without the marker the next pass would start it as an ordinary build."""
        self.start()
        self.once()
        self.assertIn("--investigate", self.sent()[0])
        ledger = ap.Ledger(self.path)
        ledger.tickets["ABC-1"].update(status="delivered", verdict="not-code")
        ledger.save()
        self.call("reset", "ABC-1")
        self.d.terminal.windows.clear()
        self.d.notes.clear()
        self.assertEqual(self.kept(), [])
        self.assertIn(self.WAITS, self.once())
        self.assertEqual((self.rec(), self.sent(), self.d.notes), ({}, [], []))

    def test_a_kind_it_does_not_know_is_refused_in_every_path(self):
        self.d.tickets = [ticket(1, id="ABC-1", team="", description=READY_BODY + "\nOwner's notes\n- agent: ready\n- kind: investigat\n")]
        self.assertIn("[kind-is-investigat]", self.call("start", "ABC-1")[2])
        self.assertIn("[kind-is-investigat]", self.start(code=self.REFUSED))
        self.assertEqual((ap.requests(), self.kept()), ({}, []))
        self.once()
        self.assertEqual((self.rec(), self.sent(), self.d.notes), ({}, [], ["not picked up ABC-1 [kind-is-investigat]"]))

    def test_the_docs_say_what_the_marker_is_and_who_writes_it(self):
        doc = (ap.PLUGIN / "skills" / "autopilot" / "SKILL.md").read_text()
        part = doc.split("- **An investigation from a program**")[1].split("\n- **")[0]
        for text in ("`- kind: investigate`", "Owner's notes", "writes it when it creates the ticket", "`kind-is-investigate`",
                     "`run --dry-run`"):
            self.assertIn(text, part)
        self.assertNotIn("so ask in the same moment", doc)  # the marker closed that gap
        glossary = (ap.PLUGIN / "CONTEXT.md").read_text()
        self.assertIn("**Investigate marker**", glossary)
        self.assertIn("`- kind: investigate`", glossary.split("**Investigate marker**")[1].split("\n\n")[0])
        self.assertIn("- kind: investigate", (ap.PLUGIN / "docs" / "REPO_OVERVIEW.md").read_text())
        self.assertIn("kind: investigate", ap.__doc__)


class BlockingQuestion(unittest.TestCase):
    """Live trial 1, row 10: a go opens a question, and it reaches the owner (live-trial-1-fixes 05)."""
    DONE, REFUSED, USAGE, LATE, ISSUE, CRASH = 0, 1, 2, 3, Investigate.ISSUE, Investigate.CRASH
    call, setUp, start, once, rec, sent = (Start.call, Investigate.setUp, Investigate.start, Investigate.once,
                                           Investigate.rec, Investigate.sent)
    shown, answer, state, tokens, runs, diagnose = (Investigate.shown, Investigate.answer, Investigate.state,
                                                    Investigate.tokens, Investigate.runs, Investigate.diagnose)
    SAID = "The hotfix goes to the branch release/1.4, always."

    def go(self):
        """The owner says go on a Hotfix through Roci, and the next pass runs. Gives the question, as a program sees it."""
        self.r.sh("git", "push", "-q", "origin", f"{self.sha}:refs/heads/release/1.4")
        (self.r.main / "task" / "adhoc-old").mkdir(parents=True)
        (self.r.main / "task" / "adhoc-old" / "inputs.md").write_text(f"# adhoc-old inputs\n\n{self.SAID}\n")
        self.runs()
        with mock.patch.dict(globals(), DIAGNOSIS=DIAGNOSIS.replace("Verdict: fix\n", "Verdict: fix\nBase: hotfix\n")):
            self.diagnose()
        self.once()
        self.d.terminal.windows["ABC-1"]["status"] = "idle"
        self.d.notes.clear()
        code, said = self.answer(self.shown()["gate_mark"], "--gate", "go", "--words", "go")
        self.assertEqual(code, self.DONE, said)
        self.assertEqual(said.count("Which release branch"), 1, said)
        self.assertNotIn("blocking_question", self.shown())  # no pass has told it yet
        self.once()
        return self.shown()["blocking_question"]

    def question(self): return (self.r.run_dir / "clarify.md").read_text()

    def test_the_owner_is_told_and_the_choice_closes_it_and_the_run_goes_on(self):
        asked, shown = self.go(), self.shown()
        self.assertEqual([note.split(".")[0] for note in self.d.notes],
                         ["ABC-1 needs you: Q1: Which release branch should the Hotfix PR target? [release] branch_template is not set"])
        self.once()
        self.assertEqual((len(self.d.notes), self.sent()), (1, []))
        self.assertEqual((shown["status"], shown["gate"], "question" in shown), ("blocked", "answered", False))
        self.assertEqual((asked["id"], asked["choices"]), ("Q1", [
            {"text": "release/1.4", "owner_said": f'task/adhoc-old/inputs.md:3: "{self.SAID}"'}]))
        self.assertEqual(self.answer(asked["mark"], "--choice", "1"), (self.DONE, "ABC-1: Q1 answered: release/1.4"))
        for line in ("status: ANSWERED", "answer: release/1.4", "answered_by: owner", "source: roci"):
            self.assertIn(line, self.question())
        self.assertEqual((self.state("waiting"), self.tokens()), ("", []))
        self.assertEqual(self.answer(asked["mark"], "--choice", "1")[0], self.LATE)
        self.once()
        self.assertEqual((self.sent(), self.rec()["status"]), (["/harness:build ABC-1 --investigate --answered"], "running"))
        self.assertNotIn("blocking_question", self.shown())

    def test_their_own_words_close_it_too(self):
        mark = self.go()["mark"]
        self.assertEqual(self.answer(mark, "--words", " release/2.0,  please ")[0], self.DONE)
        self.assertIn("answer: release/2.0, please\n", self.question())

    def test_a_tap_that_carries_no_answer_changes_nothing(self):
        mark, before = self.go()["mark"], self.question()
        for more, code in (((), self.REFUSED), (("--choice", "2"), self.REFUSED), (("--choice", "0"), self.REFUSED),
                           (("--gate", "go"), self.REFUSED), (("--choice", "1", "--words", "x"), self.USAGE),
                           (("--choice", "one"), self.USAGE), (("--choice", "1", "--gate", "go"), self.USAGE)):
            with self.subTest(more):
                self.assertEqual(self.answer(mark, *more)[0], code)
                self.assertEqual((self.question(), self.state("waiting"), self.tokens()), (before, "owner", []))

    def test_a_plain_wait_takes_no_choice(self):
        self.once()
        self.r.h("init", "ABC-1", "--unattended")
        self.r.h("wait", "ABC-1", "owner", "pick a colour")
        self.once()
        mark = self.shown()["question"]["mark"]
        self.assertEqual(self.answer(mark, "--choice", "1")[0], self.USAGE)
        self.assertEqual(self.answer(mark)[0], self.DONE)

    def test_an_answer_from_the_terminal_makes_the_tap_too_late(self):
        mark = self.go()["mark"]
        self.assertEqual(self.r.token("answer", "Q1", "release/9.9")[0], 0)
        self.assertEqual(self.r.h("clarify", "ABC-1", "answer", "Q1")[0], 0)
        self.assertEqual(self.answer(mark, "--choice", "1")[0], self.LATE)
        self.assertIn("answer: release/9.9", self.question())

    def test_a_refused_answer_leaves_no_token_and_the_question_open(self):
        mark = self.go()["mark"]
        with mock.patch.object(ap, "HARNESS", Path("/nowhere/harness.py")):
            self.assertEqual(self.answer(mark, "--choice", "1")[0], self.REFUSED)
        self.assertEqual((self.state("waiting"), self.tokens()), ("owner", []))
        self.assertEqual(self.answer(mark, "--choice", "1")[0], self.DONE)

    def test_a_run_cannot_answer_it(self):
        mark = self.go()["mark"]
        with mock.patch.dict(os.environ, CLAUDECODE="1"):
            self.assertEqual(self.answer(mark, "--choice", "1")[0], self.REFUSED)

    def test_an_unattended_run_asks_in_the_same_way(self):
        self.once()
        self.assertIn("--unattended", self.sent()[0])
        self.assertEqual(self.r.h("init", "ABC-1", "--unattended")[0], 0)
        self.r.h("clarify", "ABC-1", "ask", "--blocking", "--context", "which unit?", "--options", "A cents / B dollars")
        self.once()
        self.assertEqual(self.shown()["detail"], "ABC-1 needs you: Q1: which unit?")
        self.assertEqual(self.answer(self.shown()["blocking_question"]["mark"], "--choice", "2")[0], self.DONE)
        self.d.terminal.windows["ABC-1"]["status"] = "idle"
        self.once()
        self.assertEqual(self.sent(), ["/harness:build ABC-1 --unattended --answered"])

    def test_the_skill_describes_it(self):
        doc = (ap.PLUGIN / "skills" / "autopilot" / "SKILL.md").read_text()
        for text in ("`blocking_question`", "`choices`", "`owner_said`", "--choice <n>"):
            self.assertIn(text, doc)


class PortChoice(unittest.TestCase):
    """Live trial 1, row 13: main never had the code of a Hotfix, and the owner says so through Roci (live-trial-1-fixes 06)."""
    DONE, REFUSED, USAGE, LATE, ISSUE, CRASH = 0, 1, 2, 3, Investigate.ISSUE, Investigate.CRASH
    call, setUp, start, once, rec, sent = (Start.call, Investigate.setUp, Investigate.start, Investigate.once,
                                           Investigate.rec, Investigate.sent)
    shown, answer, state, tokens, runs, diagnose = (Investigate.shown, Investigate.answer, Investigate.state,
                                                    Investigate.tokens, Investigate.runs, Investigate.diagnose)
    SAID, go = BlockingQuestion.SAID, BlockingQuestion.go

    def asked(self):
        """The Hotfix is committed, main has no such file, and a pass has seen the wait. Gives the question."""
        self.assertEqual(self.answer(self.go()["mark"], "--choice", "1")[0], self.DONE)
        self.once()
        self.r.sh("git", "rm", "-q", "greet.py")
        self.r.sh("git", "commit", "-q", "-m", "main never had it")
        self.r.sh("git", "push", "-q", "origin", "main")
        self.r.write("greet.py", BUG.replace("HI", "hi"))
        self.r.commit("greet.py")
        code, out = self.r.h("forward-port", "ABC-1")
        self.assertEqual(code, 3, out)
        self.d.terminal.windows["ABC-1"]["status"] = "idle"
        self.sent()
        self.d.notes.clear()
        self.once()
        return self.shown()["blocking_question"]

    def journal(self): return (self.r.run_dir / "journal.md").read_text()

    def test_the_owner_is_told_and_the_choice_settles_it_and_the_run_goes_on(self):
        asked = self.asked()
        self.assertEqual(len(self.d.notes), 1)
        self.assertIn("nothing to port, or bring it to main?", self.d.notes[0])
        self.assertEqual((self.shown()["status"], "question" in self.shown()), ("blocked", False))
        self.assertEqual([c["text"] for c in asked["choices"]], ["Nothing to port", "Bring it to main"])
        code, said = self.answer(asked["mark"], "--choice", "1", "--words", "main has no summary screen")
        self.assertEqual(code, self.DONE, said)
        self.assertIn("nothing to port", said)
        self.assertRegex(self.journal(), r"nothing to port.*roci.*main has no summary screen")
        self.assertEqual((self.state("forward_port_choice"), self.state("waiting"), self.tokens()), ("nothing", "", []))
        self.assertEqual(self.answer(asked["mark"], "--choice", "1")[0], self.LATE)
        self.once()
        self.assertEqual((self.sent(), self.rec()["status"]), (["/harness:build ABC-1 --investigate --answered"], "running"))
        self.assertNotIn("blocking_question", self.shown())

    def test_a_tap_with_no_words_is_the_choice_in_its_own_words(self):
        self.assertEqual(self.answer(self.asked()["mark"], "--choice", "1")[0], self.DONE)
        self.assertIn("Nothing to port", self.journal())

    def test_bring_it_tells_the_owner_what_to_resolve(self):
        mark = self.asked()["mark"]
        self.assertEqual(self.answer(mark, "--choice", "2")[0], self.DONE)
        self.assertEqual((self.state("forward_port_choice"), self.state("waiting")), ("bring", "owner"))
        self.once()
        self.assertEqual(self.sent(), [])
        self.assertIn("cherry-pick", self.shown()["detail"])
        self.assertEqual(self.shown()["question"]["verb"], "clear")

    def test_an_answer_that_carries_no_choice_changes_nothing(self):
        mark = self.asked()["mark"]
        for more, code in (((), self.REFUSED), (("--words", "whatever you think"), self.REFUSED), (("--choice", "3"), self.REFUSED),
                           (("--choice", "0"), self.REFUSED), (("--gate", "go"), self.REFUSED)):
            with self.subTest(more):
                self.assertEqual(self.answer(mark, *more)[0], code)
                self.assertEqual((self.state("forward_port_choice"), self.state("waiting"), self.tokens()), ("", "owner", []))

    def test_a_run_cannot_answer_it(self):
        mark = self.asked()["mark"]
        with mock.patch.dict(os.environ, CLAUDECODE="1"):
            self.assertEqual(self.answer(mark, "--choice", "1")[0], self.REFUSED)
        self.assertEqual(self.state("forward_port_choice"), "")

    def test_the_skill_describes_it(self):
        doc = (ap.PLUGIN / "skills" / "autopilot" / "SKILL.md").read_text()
        for text in ("`forward-port`", "`means`"):
            self.assertIn(text, doc)


class AnsweredFinding(reviews.Claimed):
    """Live trial 1, row 30, in its order: sent back, a wait over the finding, the owner's dismissal, a pass of the
    Verifier in their terminal, and then the loop."""

    def setUp(self):
        super().setUp()
        self.claim()
        self.d, self.path = Runs(), ap.home() / "ledger.json"
        self.d.verification = lambda path, t, head: verification.load(Path(path), t, head)
        self.d.heads[self.state("pr")] = self.head()
        self.d.terminal.start("ABC-1", "", str(self.r.main), "claude")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"tickets": {"ABC-1": {
            "repo": "ios", "status": "running", "detail": "ABC-1 running", "claimed_at": 0}}}))

    def once(self):
        """One pass. Gives the notices it sent."""
        self.d.notes.clear()
        cfg = {"owner": "me", "global_cap": 3, "ai": {"claude": {"cmd": "claude"}},
               "repos": {"ios": {"path": str(self.r.main), "prefix": "ABC", "cap": 1, "ai": "claude",
                                 "token_cap": 0, "hours_cap": 0}}}
        with contextlib.redirect_stdout(io.StringIO()):
            ap.Pass(cfg, ap.Ledger(self.path), self.d, False).run()
        return list(self.d.notes)

    def rec(self): return ap.Ledger(self.path).tickets["ABC-1"]

    def asked(self, reason):
        self.says(fresh={"findings": [reviews.P1]})
        self.fails("SENT BACK")
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", reason)[0], 3)
        self.assertEqual(self.once(), [f"ABC-1 needs you: {reason}"])
        self.assertEqual(self.r.token("dismiss", "V1-F1", "--note", "greet is right")[0], 0)
        self.passes("--dismiss", "V1-F1")

    def test_the_next_pass_reports_it_delivered(self):
        self.asked("V1-F1 is wrong: greet() is right")
        self.assertEqual(self.once(), [f"ABC-1 delivered {self.state('pr')}"])
        self.assertEqual((self.rec()["status"], self.d.verified, self.d.terminal.sent), ("delivered", [], []))
        self.assertEqual(self.once(), [])

    def test_a_question_about_something_else_still_blocks_it(self):
        self.asked("may I drop the table?")
        self.once()
        self.assertEqual((self.rec()["status"], self.rec()["asks"]), ("blocked", "may I drop the table?"))


if __name__ == "__main__":
    unittest.main()
