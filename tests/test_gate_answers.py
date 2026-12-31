"""`go` and `redirect` answer the diagnosis gate, and end only the wait they answer (roci-owner-channel 06)."""
import contextlib
import io
import itertools
import json
import sys
import types
import unittest
from unittest.mock import patch

from support import PLUGIN
from test_investigate import BUG, CONTRACT, DIAGNOSIS
from test_late_answers import ASKED, KEY, OPEN, ROUND, THEN, Interleaving, in_process

sys.path.insert(0, str(PLUGIN / "autopilot"))
import autopilot  # noqa: E402
import core  # noqa: E402
import diagnosis  # noqa: E402
import harness  # noqa: E402
import hotfix  # noqa: E402
import owner_token  # noqa: E402
import review_rounds  # noqa: E402
import verification  # noqa: E402

BOTH = ("go", "redirect")
GATE = {**OPEN, "waiting_reason": "diagnosis"}
NONE = dict.fromkeys(OPEN, "")
RUN_CAP = {**OPEN, "waiting_reason": "run cap: hours"}
MORE = {"run cap": {"waiting": "owner", "waiting_reason": "run cap: tokens", "waiting_since": THEN},
        "hub": {"waiting": "clarify", "waiting_reason": "Q1 which unit?", "waiting_since": THEN}}


class AtTheGate(Interleaving):
    """An investigate run whose Diagnosis may get a `go`."""
    FILES = {"greet.py": BUG}
    INIT = ("init", KEY, "--investigate", "--deployed", "main")

    def setUp(self):
        super().setUp()
        for name, value in MORE.items():
            more = patch.dict(ASKED, {name: value})
            more.start()
            self.addCleanup(more.stop)
        (self.r.run_dir / "evidence" / "report.txt").write_text("the screen says HI\n")
        (self.r.run_dir / "diagnosis.md").write_text(DIAGNOSIS.replace("{sha}", self.run_.state().deployed_sha))
        (self.r.run_dir / "contract.md").write_text(CONTRACT)
        self.reads_cold()

    def reads_cold(self):
        with contextlib.redirect_stdout(io.StringIO()):
            path = self.r.review("diagnosis", self.run_.head())
            self.assertEqual(harness.main(["review", KEY, "record", "--file", path]), 0)

    def fresh(self, **state):
        """The gate has no answer, no token is left, and the run waits on this."""
        self.r.force_state(**{**NONE, **dict.fromkeys(("waiting_cap", "review_cap_head", "review_cap_round", "review_extra",
                                                       "gate", "gate_read", "verdict", "contract"), ""), "status": "intake", **state})
        for token in self.tokens():
            verification.spend(self.r.main, token)

    def mint(self, verb):
        return owner_token.mint(self.run_, verb, {"words": "yes"}, "owner")

    def asks(self, kind):
        """The second process asks this now."""
        self.asker.stdin.write(f"{kind}\n")
        self.asker.stdin.flush()
        self.assertEqual(self.hears(), "asked")

    def applies(self, verb):
        """The verb is applied: what its command says."""
        p = in_process(["", "", "owner", KEY, verb])
        self.assertEqual((p.returncode, self.run_.state().gate, self.tokens()), (0, verb, []), p.stdout)
        return p.stdout


class OnlyItsOwnWait(AtTheGate):
    @contextlib.contextmanager
    def waits(self, verb, state):
        """The run waits on this, and the owner answers the gate with the verb."""
        with self.subTest(verb=verb, state=state):
            self.fresh(**state)
            yield

    def test_a_question_at_any_moment_of_the_command(self):
        def applied(kind, code):
            self.assertEqual((code, self.run_.state().gate, self.tokens()), (0, verb, []))
        for verb in BOTH:
            self.everywhere(self.cli("owner", KEY, verb), ("plain", "retry", "round", "run cap"), verb, applied, **GATE)
            self.everywhere(self.cli("owner", KEY, verb), ("plain", "run cap", "hub"), verb, applied)

    def test_a_question_between_the_token_and_the_command(self):
        for kind, asked in ASKED.items():
            for verb, state in itertools.product(BOTH, ([NONE] if kind == "hub" else [NONE, GATE, OPEN])):
                with self.waits(verb, state):
                    self.mint(verb)
                    self.asks(kind)
                    out = self.applies(verb)
                    self.assertEqual(self.state(*asked), asked)
                    said = [line for line in out.splitlines() if line.startswith("STILL OPEN")]
                    self.assertEqual(len(said), 1, out)
                    self.assertIn({"retry": "Retry cap for TEST_FAIL", "round": "round cap (round 4)"}.get(
                        kind, asked["waiting_reason"]), said[0])

    def test_the_same_question_asked_again_is_a_new_one(self):
        for verb in BOTH:
            with self.waits(verb, {**ASKED["plain"], "waiting_since": OPEN["waiting_since"]}):
                self.mint(verb)
                self.asks("plain")
                self.applies(verb)
                self.assertEqual(self.state(*ASKED["plain"]), ASKED["plain"])

    def test_a_run_cap_that_was_open_before_the_token(self):
        for verb in BOTH:
            with self.waits(verb, RUN_CAP):
                self.mint(verb)
                self.assertIn("run cap: hours", self.applies(verb))
                self.assertEqual(self.state(*RUN_CAP), RUN_CAP)

    def test_only_a_clear_ends_a_run_cap_and_then_the_run_goes_on(self):
        for verb in BOTH:
            with self.waits(verb, RUN_CAP):
                self.mint(verb)
                self.applies(verb)
                self.assertTrue(harness.owner_wait_problems(self.run_))
                self.mint("clear")
                self.assertEqual(in_process(["", "", "wait", KEY, "clear"]).returncode, 0)
                self.assertEqual((self.state(*NONE), harness.owner_wait_problems(self.run_)), (NONE, []))
                self.assertEqual(diagnosis.build_problems(self.run_) == [], verb == "go")

    def test_autopilot_tells_the_run_to_go_on_only_after_the_clear(self):
        """Its window is busy: the message to stop may still be queued there."""
        for verb in BOTH:
            with self.waits(verb, RUN_CAP):
                sent, ledger = [], autopilot.Ledger(self.r.main / "ledger.json")
                ledger.tickets[KEY] = {"status": "blocked", "repo": "demo", "run_cap": "run cap: hours", "claimed_at": 0}
                window = types.SimpleNamespace(status=lambda tid: "busy", send=lambda tid, text: sent.append(text))
                deps = types.SimpleNamespace(terminal=window, now=lambda: 0, has_folder=lambda path: True,
                                             harness_state=lambda path, tid: harness.watcher_state(self.run_.state()))
                pilot = autopilot.Pass({"repos": {"demo": {"path": str(self.r.main)}}}, ledger, deps)
                pilot.caps, pilot.event, pilot.save = lambda rec: {}, lambda *a, **k: None, lambda: None
                self.mint(verb)
                self.applies(verb)
                pilot.watch()
                self.assertEqual((sent, ledger.tickets[KEY]["status"]), ([], "blocked"))
                self.mint("clear")
                in_process(["", "", "wait", KEY, "clear"])
                pilot.watch()
                pilot.watch()
                self.assertEqual((sent, ledger.tickets[KEY]["status"]),
                                 ([f"/harness:build {KEY} --unattended --answered"], "running"))

    def test_a_question_that_follows_a_run_cap_is_told_and_its_answer_wakes_a_busy_window(self):
        with self.waits("go", RUN_CAP):
            sent, told, ledger = [], [], autopilot.Ledger(self.r.main / "ledger.json")
            ledger.tickets[KEY] = {"status": "blocked", "repo": "demo", "run_cap": "run cap: hours", "claimed_at": 0,
                                   "detail": f"{KEY} needs you: run cap: hours · 9.0 of 8 hours"}
            window = types.SimpleNamespace(status=lambda tid: "busy", send=lambda tid, text: sent.append(text))
            deps = types.SimpleNamespace(terminal=window, now=lambda: 0, has_folder=lambda path: True,
                                         harness_state=lambda path, tid: harness.watcher_state(self.run_.state()))
            pilot = autopilot.Pass({"repos": {"demo": {"path": str(self.r.main)}}}, ledger, deps)
            pilot.caps, pilot.save = lambda rec: {}, lambda: None
            pilot.event = lambda text, notify=False: told.append(text)
            pilot.watch()
            self.assertEqual(told, [])  # the cap was told when it stopped the run
            self.run_.set(waiting="owner", waiting_reason="Q1: which unit?")
            pilot.watch()
            pilot.watch()
            self.assertEqual((told, sent), ([f"{KEY} needs you: Q1: which unit?"], []))
            self.assertNotIn("run cap", autopilot.board(ledger))
            self.run_.set(**core.wait_ended(self.run_.state()))
            pilot.watch()
            self.assertEqual((sent, ledger.tickets[KEY]["status"]),
                             ([f"/harness:build {KEY} --unattended --answered"], "running"))
            self.assertNotIn("run_cap", ledger.tickets[KEY])

    def test_the_wait_that_was_open_when_the_token_was_made(self):
        for verb, state in itertools.product(BOTH, (GATE, OPEN, {**OPEN, "waiting": "clarify"}, NONE)):
            with self.waits(verb, state):
                self.mint(verb)
                self.assertNotIn("STILL OPEN", self.applies(verb))
                self.assertEqual(self.state(*NONE), NONE)

    def test_the_wait_of_the_gate_recorded_after_the_token(self):
        for verb, state in itertools.product(BOTH, (NONE, OPEN, GATE)):
            with self.waits(verb, state):
                self.mint(verb)
                in_process(["", "", "wait", KEY, "owner", "diagnosis"])
                self.assertEqual(self.run_.state().waiting_reason, "diagnosis")
                self.assertNotIn("STILL OPEN", self.applies(verb))
                self.assertEqual(self.state(*NONE), NONE)

    def test_a_token_with_no_mark_ends_only_the_wait_of_the_gate(self):
        """An older version made it."""
        for verb, state in itertools.product(BOTH, (GATE, OPEN, {**GATE, "waiting": "clarify"})):
            with self.waits(verb, state):
                verification.add_token(self.r.main, KEY, verb, {"words": "yes", **(
                    {"read": diagnosis.fingerprint(self.run_), "base": "main"} if verb == "go" else {})}, "owner")
                self.applies(verb)
                self.assertEqual(self.state(*OPEN), NONE if state is GATE else state)

    def test_a_retry_cap_stays_open_and_becomes_the_wait_again(self):
        for verb, wait in itertools.product(BOTH, ({**OPEN, "waiting_reason": "TEST_FAIL 3 in a row"}, GATE)):
            with self.waits(verb, {**wait, "waiting_cap": "TEST_FAIL"}):
                self.mint(verb)
                self.assertIn("STILL OPEN", self.applies(verb))
                self.assertEqual(self.state("waiting", "waiting_reason", "waiting_cap"),
                                 {"waiting": "owner", "waiting_reason": "Retry cap: TEST_FAIL", "waiting_cap": "TEST_FAIL"})

    def test_a_round_cap_stays_open(self):
        for verb, state in itertools.product(BOTH, (ROUND, {**ROUND, **GATE})):
            with self.waits(verb, state):
                self.mint(verb)
                self.assertIn("round cap (round 3)", self.applies(verb))
                state = self.run_.state()
                self.assertEqual((state.review_cap_head, state.review_extra), ("abc", False))
                self.assertTrue(review_rounds.cap_problem(state))

    def test_the_answer_and_the_end_of_the_wait_are_one_write(self):
        for verb in BOTH:
            with self.waits(verb, GATE):
                self.mint(verb)
                seen, write = [], core.write_state

                def writes(path, state):
                    seen.append((state.gate, state.waiting))
                    write(path, state)
                with patch.object(core, "write_state", writes):
                    self.applies(verb)
                self.assertNotIn((verb, "owner"), seen)
                self.assertNotIn(("", ""), seen)


class StillTrueAtTheWrite(AtTheGate):
    """What else the answer was checked against, changed by another process just before the state is written."""

    def meanwhile(self, verb, change):
        """(exit code, output) of the verb, with `change` done after its checks: where a `go` moves the worktree."""
        self.mint(verb)
        with patch.object(hotfix, "move", lambda r, base: change()):
            p = in_process(["", "", "owner", KEY, verb])
        return p.returncode, p.stdout

    def test_a_go_is_only_for_what_was_checked(self):
        path, reviews = self.r.run_dir / "contract.md", self.r.run_dir / "reports" / "reviews.json"
        clean = reviews.read_text()

        def objects():
            review = json.loads(clean)
            review[-1]["findings"] = [{"id": "F1", "severity": "P1", "status": "open", "summary": "the cause is another one"}]
            reviews.write_text(json.dumps(review))
        for what, change in (("a finding", objects), ("contract.md", lambda: path.write_text(CONTRACT + "\nmore\n")),
                             ("deployed", lambda: self.run_.set(deployed_sha="b" * 40)),
                             ("probe", lambda: self.run_.set(probe_cap="15 of 15 probe calls used"))):
            with self.subTest(what):
                path.write_text(CONTRACT)
                reviews.write_text(clean)
                self.fresh(**GATE, deployed_sha=self.run_.head(), probe_cap="")
                code, out = self.meanwhile("go", change)
                self.assertEqual((code, self.run_.state().gate, len(self.tokens())), (1, "", 1), out)
                self.assertEqual(self.state(*GATE), GATE)
                self.assertNotIn("owner go", (self.r.run_dir / "journal.md").read_text())

    def test_a_go_is_not_for_another_diagnosis_that_was_read_cold_since(self):
        """Changed before the go is checked again, and after that."""
        path, answerable = self.r.run_dir / "contract.md", diagnosis.answerable
        for nth in (2, 3):  # the first is before the token is used
            with self.subTest(nth):
                path.write_text(CONTRACT)
                self.reads_cold()
                self.fresh(**GATE)
                self.mint("go")
                calls = []

                def changes(r, kind):
                    calls.append(kind)
                    if len(calls) == nth:
                        path.write_text(CONTRACT + "\nmore\n")
                        self.reads_cold()
                    return answerable(r, kind)
                with patch.object(diagnosis, "answerable", changes):
                    p = in_process(["", "", "owner", KEY, "go"])
                self.assertEqual((p.returncode, self.run_.state().gate), (1, ""), p.stdout)

    def test_no_answer_undoes_a_later_one(self):
        read = diagnosis.read
        for verb, later in itertools.permutations(diagnosis.ANSWERS, 2):
            with self.subTest(verb=verb, later=later):
                self.fresh(**GATE)
                self.mint(verb)
                did = []

                def answers(r):
                    if not did:
                        did.append(later)
                        self.mint(later)
                        self.assertEqual(in_process(["", "", "owner", KEY, later]).returncode, 0)
                    return read(r)
                with patch.object(diagnosis, "read", answers):
                    p = in_process(["", "", "owner", KEY, verb])
                state = self.run_.state()
                self.assertEqual((p.returncode, state.gate, self.tokens()), (3, later, []), p.stdout)
                self.assertEqual(state.status == "stopped", later == "stop")
                self.assertIn("too late", p.stdout)

    def test_a_stop_is_for_the_diagnosis_its_verdict_was_read_from(self):
        path, read = self.r.run_dir / "contract.md", diagnosis.read
        self.fresh(**GATE)
        self.mint("stop")

        def changes(r):
            found = read(r)
            path.write_text(CONTRACT + "\nmore\n")
            return found
        with patch.object(diagnosis, "read", changes):
            self.assertEqual(in_process(["", "", "owner", KEY, "stop"]).returncode, 0)
        self.assertIn("changed after the owner answered", "; ".join(diagnosis.answer_problems(self.run_)))

    def test_no_answer_reopens_a_run_that_ended_meanwhile(self):
        read = diagnosis.read
        for verb in diagnosis.ANSWERS:
            with self.subTest(verb):
                self.fresh(**GATE)
                self.mint(verb)

                def ends(r):
                    self.run_.set(status=core.CLAIMED)
                    return read(r)
                with patch.object(diagnosis, "read", ends):
                    p = in_process(["", "", "owner", KEY, verb])
                self.assertEqual((p.returncode, self.run_.state().status, self.run_.state().gate), (2, core.CLAIMED, ""), p.stdout)


class Stop(AtTheGate):
    def test_it_ends_the_run_with_whatever_it_asks(self):
        for kind in ("plain", "retry", "run cap"):
            with self.subTest(kind):
                self.fresh(**GATE)
                self.mint("stop")
                self.asks(kind)
                self.assertNotIn("STILL OPEN", self.applies("stop"))
                state = self.run_.state()
                self.assertEqual((state.status, state.waiting, state.waiting_cap), ("stopped", "", []))


if __name__ == "__main__":
    unittest.main()
