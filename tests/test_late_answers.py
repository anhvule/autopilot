"""An owner's answer settles only the question it was given for, whatever the run asks meanwhile (roci-owner-channel 05).

`Interleaved` puts a new question of a second process at every read and every write of a command, and each time it lets
the state go, one at a time.
`TapAndTerminal` has the owner answer in a terminal while a tap is applied, in every order that matters.
`ManyAtOnce` lets processes race for a few seconds.
"""
import contextlib
import fcntl
import functools
import io
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import time
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from support import HARNESS, Repo, racing

sys.path.insert(0, str(HARNESS.parent))
import ci_fix  # noqa: E402
import core  # noqa: E402
import diagnosis  # noqa: E402
import forward_port  # noqa: E402
import harness  # noqa: E402
import learn  # noqa: E402
import owner_token  # noqa: E402
import pr_health  # noqa: E402
import review_rounds  # noqa: E402
import stale_base  # noqa: E402
import verification  # noqa: E402
import verifier  # noqa: E402

KEY, HEAD = "ABC-1", "a" * 40
THEN = "2030-01-01T00:00:00"  # when the second process asks

# A second process that asks the owner something each time it is told to. It says when it has, and before that when it
# has to wait for the state.
ASKER = f"""
import contextlib, io, sys, time
sys.path.insert(0, {str(HARNESS.parent)!r})
import core, harness, review_rounds
core.now, harness.touch_holder = lambda: {THEN!r}, lambda key: False
r = core.Run({KEY!r})
core.main_root = lambda start=None: r.main
sleep, out = time.sleep, sys.stdout

def waits(seconds):
    global told
    if not told:
        told = True
        print("waits", file=out, flush=True)
    sleep(seconds)

time.sleep = waits
print("ready", flush=True)
for line in sys.stdin:
    told = False
    with contextlib.redirect_stdout(io.StringIO()):
        if line == "plain\\n":
            harness.main(["wait", {KEY!r}, "owner", "may I drop the table?"])
        elif line == "retry\\n":
            harness.write_needs_you(r, "TEST_FAIL", 3, "boom")
        elif line == "round\\n":
            review_rounds.open_cap(r, 4, "def", "ended with open findings")
        elif line == "run cap\\n":
            harness.main(["wait", {KEY!r}, "owner", "run cap: tokens"])
        elif line == "hub\\n":
            harness.main(["wait", {KEY!r}, "clarify", "Q1 which unit?"])
    print("asked", flush=True)
"""
ASKED = {
    "plain": {"waiting": "owner", "waiting_reason": "may I drop the table?", "waiting_since": THEN},
    "retry": {"waiting": "owner", "waiting_reason": "TEST_FAIL 3 in a row. Last evidence: boom", "waiting_since": THEN},
    "round": {"waiting": "owner", "waiting_reason": "Review round 4 ended with open findings", "waiting_since": THEN,
              "review_cap_head": "def", "review_cap_round": "4", "review_extra": ""},
}
OPEN = {"waiting": "owner", "waiting_reason": "pick a colour", "waiting_since": "2029-01-01T00:00:00"}
ROUND = {**OPEN, "waiting_reason": "Review round 3 ended", "review_cap_head": "abc", "review_cap_round": "3"}
HUB = {**OPEN, "waiting": "clarify", "waiting_reason": "Q1 which unit?"}


def in_process(cmd, **_):
    """`subprocess.run` for a harness command, in this process."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = harness.main(cmd[2:])
    return types.SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr="")


class InProcess(unittest.TestCase):
    """A real run, and commands of the harness in this process."""
    FILES: dict = {}
    INIT = ("init", KEY)

    def setUp(self):
        self.r = Repo(files=self.FILES)
        self.addCleanup(self.r.close)
        env = patch.dict(os.environ, {**self.r.env, "HARNESS_HEARTBEAT_SECONDS": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.r.main)
        self.assertEqual(self.r.h(*self.INIT)[0], 0)
        self.run_ = core.Run(KEY)

    def tokens(self):
        return [token for verb in owner_token.VERBS for token in verification.live_tokens(self.r.main, KEY, verb)]

    def journal(self):
        return (self.r.run_dir / "journal.md").read_text()

    def state(self, *names):
        text = self.run_.state().text
        return {name: text.get(name, "") for name in names}

    def background(self, code, *args):
        proc = subprocess.Popen([sys.executable, "-c", code, *args], cwd=self.r.main, env=self.r.env, text=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE)

        def end():
            proc.kill()
            proc.communicate()
        self.addCleanup(end)
        self.assertEqual(proc.stdout.readline(), "ready\n")
        return proc


class Interleaving(InProcess):
    """What puts a question of a second process at every moment of a command."""

    def setUp(self):
        super().setUp()
        self.asker = self.background(ASKER)
        self.kept = self.r.main.parent / "kept"
        # What only takes time here: a process for who and where this is and for the key, and a scorecard, which writes no state.
        for where, name, value in ((core, "main_root", lambda start=None: self.r.main), (harness, "touch_holder", lambda key: False),
                                   (verification, "stored_key", lambda: "k" * 64),
                                   (learn, "write_scorecard", lambda r, d: {"grade": "A"})):
            fast = patch.object(where, name, value)
            fast.start()
            self.addCleanup(fast.stop)

    def hears(self):
        """The next thing the second process says."""
        self.assertTrue(select.select([self.asker.stdout], [], [], 20)[0], "the second process says nothing")
        return self.asker.stdout.readline().strip()

    def during(self, action, kind, moment, nth):
        """Run the action, with the question put after its nth read of the state, before its nth write, or when it lets
        the state go for the nth time ("free"). Returns (its result, whether it got that far)."""
        seen, said = 0, ""
        read, write, hold = core.read_state, core.write_state, core.hold_state

        def here(which):
            nonlocal seen, said
            seen += which == moment
            if which == moment and seen == nth:
                self.asker.stdin.write(f"{kind}\n")
                self.asker.stdin.flush()
                said = self.hears()

        def reads(path):
            state = read(path)
            here("read")
            return state

        def writes(path, state):
            here("write")
            write(path, state)

        @contextlib.contextmanager
        def holds(folder):
            with hold(folder):
                yield
            here("free")

        with patch.object(core, "read_state", reads), patch.object(core, "write_state", writes), \
                patch.object(core, "hold_state", holds), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            result = action()
        if said == "waits":  # for the action, which is over now
            said = self.hears()
        self.assertIn(said, ("", "asked"))
        return result, bool(said)

    def everywhere(self, action, kinds=tuple(ASKED), verb="", after=None, **state):
        """The new question is open at the end with all its fields, wherever in the action it came."""
        self.r.force_state(**{**dict.fromkeys(("waiting", "waiting_reason", "waiting_since", "waiting_cap", "review_cap_head",
                                               "review_cap_round", "review_cap_by", "review_extra"), ""), **state})
        shutil.rmtree(self.kept, ignore_errors=True)
        shutil.copytree(self.r.run_dir, self.kept)
        for kind in kinds:
            for moment in ("read", "write", "free"):
                for nth in range(1, 40):
                    shutil.rmtree(self.r.run_dir)
                    shutil.copytree(self.kept, self.r.run_dir)
                    if verb:
                        owner_token.mint(self.run_, verb, {"words": "yes"}, "test")
                    result, fired = self.during(action, kind, moment, nth)
                    if not fired:
                        self.assertGreater(nth, 1, f"the action has no {moment}")
                        break
                    with self.subTest(kind=kind, moment=moment, nth=nth):
                        self.assertEqual(self.state(*ASKED[kind]), ASKED[kind])
                        if kind == "retry":
                            self.assertIn("TEST_FAIL", self.run_.state().waiting_cap)
                            self.assertIn("- [risk] TEST_FAIL 3 in a row", (self.r.run_dir / "handoff.md").read_text())
                        if after:
                            after(kind, result)

    def cli(self, *args):
        return lambda: harness.main(list(args))


class Interleaved(Interleaving):
    def test_wait_clear(self):
        def after(kind, code):
            self.assertIn(code, (0, 3))
            self.assertEqual("resumed" in self.journal(), code == 0)
            self.assertEqual(self.tokens(), [])
        self.everywhere(self.cli("wait", KEY, "clear"), verb="clear", after=after, **OPEN)

    def test_wait_clear_at_a_retry_cap(self):
        def after(kind, code):
            cleared = code == 0
            self.assertEqual("BUILD_FAIL" not in self.run_.state().waiting_cap, cleared)
            self.assertEqual("BUILD_FAIL may run again" in self.journal(), cleared)
            self.assertEqual("BUILD_FAIL 3 in a row" not in (self.r.run_dir / "handoff.md").read_text(), cleared)
        with contextlib.redirect_stdout(io.StringIO()):
            harness.write_needs_you(self.run_, "BUILD_FAIL", 3, "no such file")
        self.everywhere(self.cli("wait", KEY, "clear"), verb="clear", after=after, waiting_cap="BUILD_FAIL",
                        **{**OPEN, "waiting_reason": "BUILD_FAIL 3 in a row"})

    def test_wait_clear_on_a_wait_the_run_may_end(self):
        self.everywhere(self.cli("wait", KEY, "clear"), **HUB)

    def test_wait_clear_with_nothing_open(self):
        self.everywhere(self.cli("wait", KEY, "clear"))

    def test_another_round(self):
        def after(kind, code):
            self.assertIn(code, (0, 3))
            if kind != "round":  # the round cap is still the one the owner answered
                self.assertEqual((code, self.run_.state().review_extra), (0, True))
            events = self.r.run_dir / "owner-events.jsonl"
            self.assertEqual(events.exists(), code == 0)
            self.assertEqual("another-round" in self.journal(), code == 0)
            self.assertEqual(self.tokens(), [])
        self.everywhere(self.cli("owner", KEY, "another-round"), verb="another-round", after=after, **ROUND)

    def test_another_round_when_the_verifier_opened_the_cap(self):
        self.everywhere(self.cli("owner", KEY, "another-round"), verb="another-round", **ROUND, review_cap_by="verifier")

    def test_an_answer_through_a_channel(self):
        """What it says is what happened to the question it was for."""
        for verb, state in (("clear", OPEN), ("another-round", ROUND)):
            (self.r.run_dir / "journal.md").write_text("")
            self.r.force_state(**state)
            mark = owner_token.question(self.run_.state(), verb)

            def answers():
                try:
                    owner_token.answer(self.run_, verb, mark, "yes from the tap", "test", "harness.py", in_process)
                    return "applied"
                except core.Fail as e:
                    return type(e).__name__

            def after(kind, told):
                self.assertIn(told, ("applied", "Closed"))
                self.assertEqual("yes from the tap" in self.journal(), told == "applied")
                self.assertEqual(self.tokens(), [])
            self.everywhere(answers, after=after, **state)

    def test_a_wait_on_the_hub(self):
        self.everywhere(self.cli("wait", KEY, "clarify", "Q1"))

    def test_a_question_to_the_hub(self):
        ask = ("clarify", KEY, "ask", "--blocking", "--context", "which unit?", "--options", "A / B")
        self.everywhere(self.cli(*ask), unattended="true")

    def test_an_answer_from_the_hub(self):
        for _ in range(2):
            core.add_question(self.run_, "which unit?", "A / B", blocking=True)
        for qid in ("Q1", "Q2"):  # with another one open, and the last one
            self.everywhere(self.cli("clarify", KEY, "answer", qid, "A", "--by", "hub", "--source", "session"),
                            **{**HUB, "waiting_reason": f"{qid} which unit?"})
            with contextlib.redirect_stdout(io.StringIO()):
                self.cli("clarify", KEY, "answer", qid, "A", "--by", "hub", "--source", "session", "--replace")()

    def test_commands_about_something_else(self):
        self.everywhere(self.cli("state", KEY, "--set", "note=1"))
        self.everywhere(self.cli("lane", KEY, "--touches", "ui"))

    def test_the_end_of_a_run(self):
        self.everywhere(lambda: harness.close_run(self.run_, "done", core.CLAIMED), **HUB)

    def test_the_end_of_the_extra_round(self):
        clean = [{"kind": "fresh", "head": HEAD, "findings": []}]
        self.everywhere(lambda: harness.end_round(self.run_, clean, ["fresh"], HEAD), review_cap_head="abc",
                        review_cap_round="3", review_extra="1")

    def test_a_passing_verification(self):
        passed = {"result": verification.PASS, "head": HEAD, "problems": []}
        self.everywhere(lambda: verifier.settle(self.run_, core.CLAIMED, passed, False, "passed"), status=core.CLAIMED,
                        **ROUND, review_cap_by="verifier")

    def test_a_fix_the_owner_reported(self):
        # It starts the Review rounds over, so a round cap ends with it.
        self.everywhere(lambda: learn.record_event(KEY, "fix", {"words": "wrong", "layer": "review"}),
                        kinds=("plain", "retry"), status="delivered", **ROUND)

    def test_a_forward_port_that_goes_on(self):
        port = self.r.root
        with patch.object(forward_port, "owed", lambda s: True), patch.object(diagnosis, "build_problems", lambda r: []), \
                patch.object(forward_port, "_make_worktree", lambda r: port), \
                patch.object(forward_port, "_dirty", lambda path: False):
            self.everywhere(self.cli("forward-port", KEY), **{**OPEN, "waiting_reason": f"{forward_port.CONFLICT} in a.py"},
                            base_sha="0" * 40, forward_port_picked=self.run_.head())

    def test_a_ci_fix_after_a_delivery(self):
        seen = {"health": pr_health.RED, "head": HEAD, "failing": ["unit"], "base": "main"}
        with patch.object(verification, "passing", lambda *a: True):
            self.everywhere(lambda: ci_fix._reopen(self.run_, seen, "CI red: unit"), status="delivered")
            self.assertEqual(self.run_.state().status, "work")

    def test_what_asks_only_when_nothing_else_is_open(self):
        def after(kind, code):
            self.assertEqual(code, 3)
            self.assertEqual("waiting on owner: " in self.journal().replace(ASKED[kind]["waiting_reason"], ""),
                             "x.py" in self.journal())
        self.everywhere(lambda: stale_base._park(self.run_, ["x.py"]), after=after)
        self.everywhere(lambda: ci_fix._park(self.run_, "x.py is red"), after=after)

    def test_nor_when_it_was_asked_before_they_got_to_ask(self):
        self.r.force_state(**OPEN)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual((stale_base._park(self.run_, ["x.py"]), ci_fix._park(self.run_, "x.py is red")), (3, 3))
        self.assertEqual(self.state(*OPEN), OPEN)
        self.assertNotIn("x.py", self.journal())
        self.assertEqual(out.getvalue().count("the owner was not asked"), 2)

    def test_a_round_cap_beside_a_fix_is_open_or_lifted_and_never_half(self):
        def whole(kind, _):
            state = self.run_.state()
            self.assertEqual(state.waiting_reason.startswith("Review round 4"), state.review_cap_head == "def")
        with patch.dict(ASKED, round={}):
            self.everywhere(lambda: learn.record_event(KEY, "fix", {"words": "wrong", "layer": "review"}), ("round",),
                            after=whole, status="delivered", **ROUND)

    def test_the_needs_you_lines_go_while_the_state_is_held(self):
        """Else the line of a cap of the same class that opens next could go with them."""
        self.r.force_state(**OPEN, waiting_cap="TEST_FAIL")
        owner_token.mint(self.run_, "clear", {"words": "yes"}, "test")
        seen = []

        def drops(r, caps):
            fd = os.open(self.r.run_dir, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                seen.append("free")
            except BlockingIOError:
                seen.append(caps)
            finally:
                os.close(fd)

        with patch.object(harness, "_drop_cap_needs", drops), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(harness.main(["wait", KEY, "clear"]), 0)
        self.assertEqual(seen, [["TEST_FAIL"]])

    def test_two_retry_caps_at_once_are_both_kept(self):
        def both(kind, _):
            self.assertEqual(sorted(self.run_.state().waiting_cap), ["BUILD_FAIL", "TEST_FAIL"])
        # The newer question takes the place of the older one, so only the caps are compared.
        with patch.dict(ASKED, retry={}):
            self.everywhere(lambda: harness.write_needs_you(self.run_, "BUILD_FAIL", 3, "no such file"), ("retry",), after=both)


class TooLate(InProcess):
    """What the one who answered is told when the run asks something else after the token was used."""

    def answer(self, *args, meanwhile=("wait", KEY, "owner", "may I drop the table?")):
        script = racing(self.r, *meanwhile)
        p = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def test_wait_clear_says_that_it_came_too_late(self):
        self.r.h("wait", KEY, "owner", "pick a colour")
        token = owner_token.mint(self.run_, "clear", {"words": "blue"}, "owner")
        code, out = self.answer("wait", KEY, "clear")
        self.assertEqual(code, 3, out)
        self.assertIn("too late", out)
        self.assertIn("may I drop the table?", out)
        self.assertEqual(self.state("waiting", "waiting_reason"), {"waiting": "owner", "waiting_reason": "may I drop the table?"})
        self.assertTrue(self.state("waiting_since")["waiting_since"])
        self.assertNotIn("blue", self.journal())
        # The token is spent, and answers nothing else.
        self.assertFalse(verification.spend(self.r.main, token))
        code, out = self.r.h("wait", KEY, "clear")
        self.assertEqual((code, "needs an Owner token" in out), (1, True), out)

    def test_another_round_says_so_too(self):
        self.r.force_state(**ROUND)
        owner_token.mint(self.run_, "another-round", {"words": "one more"}, "owner")
        newer = f"import sys; sys.path.insert(0, {str(HARNESS.parent)!r}); import core, review_rounds; " \
                f"review_rounds.open_cap(core.Run({KEY!r}), 4, 'def', 'ended')"
        code, out = self.answer("owner", KEY, "another-round", meanwhile=("-c", newer))
        self.assertEqual(code, 3, out)
        self.assertIn("too late", out)
        self.assertIn("Review round 4", out)
        self.assertEqual(self.state("review_cap_head", "review_extra"), {"review_cap_head": "def", "review_extra": ""})
        self.assertFalse((self.r.run_dir / "owner-events.jsonl").exists())
        self.assertEqual(self.tokens(), [])

    def test_a_question_that_was_answered_elsewhere_is_too_late_as_well(self):
        self.r.h("wait", KEY, "owner", "pick a colour")
        owner_token.mint(self.run_, "clear", {"words": "blue"}, "owner")
        newer = f"import sys; sys.path.insert(0, {str(HARNESS.parent)!r}); import core; " \
                f"core.Run({KEY!r}).set(waiting='', waiting_reason='', waiting_since='')"
        code, out = self.answer("wait", KEY, "clear", meanwhile=("-c", newer))
        self.assertEqual(code, 3, out)
        self.assertIn("already answered", out)
        self.assertNotIn("resumed", self.journal())


def each_verb(test):
    """Run the test for both verbs that answer a question, each on a run that asks nothing and has no token."""
    @functools.wraps(test)
    def both(self):
        for verb in ("clear", "another-round"):
            with self.subTest(verb):
                (self.r.run_dir / "journal.md").write_text("")
                self.r.force_state(waiting="", waiting_reason="", review_cap_head="", review_cap_round="", review_extra="")
                for token in self.tokens():
                    verification.spend(self.r.main, token)
                test(self, verb)
    return both


class TapAndTerminal(InProcess):
    """The owner taps, and answers in a terminal at about the same moment. Each is told what became of its own answer."""

    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, verification, "stored_key", verification.stored_key)
        verification.stored_key = lambda: "k" * 64

    def asks(self, verb, n):
        with contextlib.redirect_stdout(io.StringIO()):
            if verb == "clear":
                harness.main(["wait", KEY, "owner", f"question {n}"])
            else:
                review_rounds.open_cap(self.run_, n, f"head{n}", "ended")
        return owner_token.question(self.run_.state(), verb)

    def mint(self, verb, words="yes in a terminal"):
        return owner_token.mint(self.run_, verb, {"words": words}, "owner")

    def terminal(self, verb):
        """The owner's command in a terminal: (exit code, what it says)."""
        p = in_process(["", "", *(["wait", KEY, "clear"] if verb == "clear" else ["owner", KEY, verb])])
        self.assertNotIn("SETTLED", p.stdout)  # that line is for `answer`
        return p.returncode, p.stdout

    def tap(self, verb, mark, meanwhile=lambda: None, run=in_process):
        """What a tap is told, with something done between its token and its command."""
        def then(*args, **kwargs):
            meanwhile()
            return run(*args, **kwargs)
        try:
            return owner_token.answer(self.run_, verb, mark, "yes from the tap", "test", HARNESS, then)
        except core.Fail as e:
            return e

    def answers(self):
        """The words of every answer the run has applied, in order."""
        return ["terminal" if "yes in a terminal" in line else "tap" for line in self.journal().splitlines()
                if "yes in a terminal" in line or "yes from the tap" in line]

    @each_verb
    def test_the_terminal_answered_a_newer_question(self, verb):
        mark, ran = self.asks(verb, 3), []

        def run(*args, **kwargs):
            ran.append(in_process(*args, **kwargs))
            return ran[0]
        told = self.tap(verb, mark, lambda: (self.asks(verb, 4), self.mint(verb)), run)
        self.assertIsInstance(told, owner_token.Closed)
        self.assertEqual(ran[0].returncode, 3, ran[0].stdout)
        self.assertRegex(ran[0].stdout, "too late, so nothing was changed: .* 4")  # the newer one
        self.assertEqual((self.answers(), self.run_.state().waiting), ([], "owner"))
        self.assertIn("4", self.run_.state().waiting_reason)
        self.assertEqual(self.terminal(verb)[0], 0)  # its token still answers the newer one
        self.assertEqual((self.answers(), self.run_.state().waiting), (["terminal"], ""))

    @each_verb
    def test_the_run_asks_and_the_terminal_answers_while_the_tap_makes_its_token(self, verb):
        bound = owner_token._bound
        mark, asked = self.asks(verb, 3), []

        def slow(*args):
            found = bound(*args)
            if not asked:
                asked.append(self.asks(verb, 4))
                self.mint(verb)
            return found
        with patch.object(owner_token, "_bound", slow):
            self.assertIsInstance(self.tap(verb, mark), owner_token.Closed)
        self.assertEqual([token["details"]["words"] for token in self.tokens()], ["yes in a terminal"])
        self.assertEqual(self.answers(), [])

    @each_verb
    def test_a_token_from_the_terminal_does_not_apply_the_tap_or_stop_it(self, verb):
        for before in (True, False):
            mark = self.asks(verb, 3 + before)
            if before:
                self.mint(verb)
            told = self.tap(verb, mark, lambda: None if before else self.mint(verb))
            self.assertIsInstance(told, str, told)
        self.assertEqual(self.answers(), ["tap", "tap"])
        self.assertEqual(self.tokens(), [])  # both were for the question that is answered

    @each_verb
    def test_the_terminal_is_first(self, verb):
        for before in (True, False):
            mark, said = self.asks(verb, 3 + before), []
            if before:
                self.mint(verb)

            def terminal():
                if not before:
                    self.mint(verb)
                said.append(self.terminal(verb)[0])
            self.assertIsInstance(self.tap(verb, mark, terminal), owner_token.Closed)
            self.assertEqual(said, [0])
        self.assertEqual(self.answers(), ["terminal", "terminal"])
        self.assertEqual(self.tokens(), [])

    @each_verb
    def test_a_command_in_the_terminal_does_not_use_the_token_of_a_tap(self, verb):
        mark, said = self.asks(verb, 3), []
        told = self.tap(verb, mark, lambda: said.append(self.terminal(verb)))
        self.assertIsInstance(told, str, told)
        [(code, out)] = said
        self.assertEqual(code, 1, out)
        self.assertIn("needs an Owner token: it comes from", out)
        self.assertEqual(self.answers(), ["tap"])

    @each_verb
    def test_a_tap_that_ends_while_the_terminal_looks_for_its_token(self, verb):
        live = verification.live_tokens
        mark, told = self.asks(verb, 3), []
        self.mint(verb)

        def slow(*args):
            if not told:
                told.append("")
                told.append(self.tap(verb, mark))
            return live(*args)
        with patch.object(verification, "live_tokens", slow):
            code, out = self.terminal(verb)
        self.assertIsInstance(told[1], str, told)
        self.assertEqual(code, 3, out)
        self.assertIn("too late", out)
        self.assertEqual(self.answers(), ["tap"])

    def test_an_answer_that_was_applied_is_told_so_though_its_command_fails_after_that(self):
        for verb, where, name in (("clear", harness, "_drop_cap_needs"), ("another-round", learn, "write_scorecard")):
            with self.subTest(verb):
                mark = self.asks(verb, 3)

                def crashes(cmd, **kwargs):
                    script = self.r.main.parent / "crashes.py"
                    script.write_text(f"import sys; sys.path.insert(0, {str(HARNESS.parent)!r})\n"
                                      f"import harness, learn, verification\nverification.stored_key = lambda: 'k' * 64\n"
                                      f"def fails(*a, **k): raise OSError('the disk is full')\n"
                                      f"{where.__name__}.{name} = fails\nsys.exit(harness.main())\n")
                    return subprocess.run([cmd[0], str(script), *cmd[2:]], **kwargs)
                told = self.tap(verb, mark, run=crashes)
                self.assertIsInstance(told, str, told)
                self.assertIn("the disk is full", told)
                self.assertNotIn("\n", told)
                self.assertEqual(self.run_.state().waiting, "")

    @each_verb
    def test_an_answer_whose_command_fails_before_that_is_not_applied(self, verb):
        def fails(*args, **kwargs):
            return types.SimpleNamespace(returncode=1, stdout="", stderr="the disk is full")
        told = self.tap(verb, self.asks(verb, 3), run=fails)
        self.assertIsInstance(told, core.Fail)
        self.assertNotIsInstance(told, owner_token.Closed)
        self.assertEqual((self.run_.state().waiting, self.tokens()), ("owner", []))

    @each_verb
    def test_nor_one_whose_command_found_its_question_and_could_not_write(self, verb):
        mark = self.asks(verb, 3)
        with patch.object(core.Run, "set", side_effect=core.Fail("the state was not written")) as written:
            told = self.tap(verb, mark)
        self.assertTrue(written.called)
        self.assertIsInstance(told, core.Fail)
        self.assertNotIsInstance(told, owner_token.Closed)
        self.assertEqual((self.run_.state().waiting, self.tokens()), ("owner", []))

    def test_the_question_is_an_argument_of_the_two_verbs_that_answer_one(self):
        self.asks("clear", 3)
        for args in (["wait", KEY, "owner", "why", "--question", "abc"], ["owner", KEY, "go", "yes", "--question", "abc"],
                     ["owner", KEY, "change-request", "more", "--question", "abc"]):
            with self.subTest(args):
                p = in_process(["", "", *args])
                self.assertEqual(p.returncode, 2, p.stdout)
                self.assertIn("--question", p.stdout)
        self.assertEqual(self.run_.state().waiting_reason, "question 3")


class TheLock(InProcess):
    HOLDER = f"import sys, time; sys.path.insert(0, {str(HARNESS.parent)!r}); import core\n" \
             f"with core.Run({KEY!r}).hold():\n    print('ready', flush=True)\n    time.sleep(60)"

    def test_a_holder_that_hangs_is_an_error_and_one_that_dies_is_not(self):
        holder = self.background(self.HOLDER)
        os.kill(holder.pid, signal.SIGSTOP)
        self.r.h("state", KEY)  # reading needs no lock
        began = time.monotonic()
        with patch.object(core, "STATE_WAIT", 0.3), self.assertRaisesRegex(core.Fail, "ABC-1.*not written"):
            self.run_.set(note="1")
        self.assertLess(time.monotonic() - began, 5)
        self.assertEqual(self.state("note"), {"note": ""})
        holder.kill()
        holder.wait()
        self.run_.set(note="1")
        self.assertEqual(self.state("note"), {"note": "1"})

    def test_an_answer_that_cannot_get_the_lock_keeps_its_token(self):
        self.r.h("wait", KEY, "owner", "pick a colour")
        owner_token.mint(self.run_, "clear", {"words": "blue"}, "owner")
        self.background(self.HOLDER)
        with patch.object(core, "STATE_WAIT", 0.2), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(harness.main(["wait", KEY, "clear"]), 1)
        self.assertIn("not written", out.getvalue())
        self.assertEqual(len(self.tokens()), 1)
        self.assertEqual(self.state("waiting"), {"waiting": "owner"})

    def test_it_can_be_held_twice_in_one_process_and_is_let_go_once_done(self):
        with verification.one_answer(self.r.main, KEY), self.run_.hold():
            with core.Run(KEY).hold():
                self.run_.set(note="1")
            self.run_.set(note="2")
        with self.assertRaises(ValueError), self.run_.hold():
            raise ValueError
        with patch.object(core, "STATE_WAIT", 2):
            self.assertEqual(self.r.h("state", KEY, "--set", "note=3")[0], 0)
        self.assertEqual(self.state("note"), {"note": "3"})

    def test_it_leaves_no_file(self):
        before = {p.name for p in self.r.run_dir.iterdir()}
        self.run_.set(note="1")
        self.assertEqual({p.name for p in self.r.run_dir.iterdir()}, before)


# One process of the race. It writes each thing it did to its file at once, as a JSON line, until the stop file is there.
RACER = f"""
import contextlib, io, json, random, sys, time, types
from pathlib import Path
sys.path.insert(0, {str(HARNESS.parent)!r})
import core, harness, owner_token, review_rounds, verification
role, folder, seed = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3])
random.seed(seed)
r, did, stop = core.Run({KEY!r}), (folder / str(seed)).open("w"), folder / "stop"
core.main_root, harness.touch_holder = lambda start=None: r.main, lambda key: False
verification.stored_key = lambda: "k" * 64
print("ready", flush=True)
sys.stdin.readline()

def tell(kind, n):
    print(json.dumps((kind, n)), file=did, flush=True)

def number(state):
    found = state.waiting_reason.rpartition("#")[2]
    return int(found) if state.waiting and found.isdigit() else 0

def command(cmd, **_):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = harness.main(cmd[2:])
    return types.SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr="")

def ask():
    n = 0
    while not stop.exists():
        n += 1
        with contextlib.redirect_stdout(io.StringIO()):
            if n % 5 == 0:
                review_rounds.open_cap(r, n, f"head{{n}}", f"#{{n}}")
            elif n % 5 == 1:
                harness.write_needs_you(r, "TEST_FAIL", 3, f"#{{n}}")
            else:
                harness.main(["wait", r.key, "owner", f"#{{n}}"])
        patience = time.monotonic() + random.choice((0.001, 0.01, 0.2))
        while (seen := number(r.state())) == n and time.monotonic() < patience:
            time.sleep(0.0005)
        if seen != n:
            tell("gone", n)  # nobody but an answer to it may end it
    tell("last", n)

def answer(by_hand):
    while not stop.exists():
        state = r.state()
        verb, _ = owner_token.tappable(state)
        n = number(state)
        if not verb or not n:
            time.sleep(0.0005)
            continue
        mark = owner_token.question(state, verb)
        try:
            if by_hand:
                owner_token.mint(r, verb, {{"words": f"by hand yes to #{{n}}", "question": mark}}, "owner")
                code = command(["", "", *(["wait", r.key, "clear"] if verb == "clear" else ["owner", r.key, verb])]).returncode
                tell({{0: "ended well", 3: "too late"}}.get(code, f"exit {{code}}"), n)
            else:
                owner_token.answer(r, verb, mark, f"by tap yes to #{{n}}", "test", "harness.py", command)
                tell("applied", n)
        except owner_token.Closed:
            tell("too late", n)
        except TimeoutError:
            tell("busy", n)  # other answers held it for ten seconds: a very slow machine
        except (core.Fail, core.Usage) as e:
            tell(str(e), n)

def write():
    n = 0
    while not stop.exists():
        n += 1
        r.set(**{{f"note{{seed}}": n}})
        time.sleep(0.001)
    tell("wrote", n)

{{"ask": ask, "answer": lambda: answer(False), "by hand": lambda: answer(True), "write": write}}[role]()
"""


class ManyAtOnce(InProcess):
    SECONDS = 4  # and then on until there was a race, however slow the machine is
    PATIENCE = 90

    def race(self, *answering):
        """(what each answering process was told, which questions were answered by tap and by hand, by the run's own files)."""
        roles = ["ask", "write", "write", *answering]
        folder = self.r.main.parent / "race"
        folder.mkdir()
        racers = [self.background(RACER, role, str(folder), str(seed)) for seed, role in enumerate(roles)]
        for racer in racers:
            racer.stdin.write("go\n")
            racer.stdin.flush()

        def told(seed):
            return [json.loads(line) for line in (folder / str(seed)).read_text().splitlines(keepends=True) if line.endswith("\n")]

        def applied(how):
            # `clear` is in the journal as resumed, and another round as an event of the owner.
            return Counter(int(line.rpartition("yes to #")[2].split()[0]) for line in self.journal().splitlines()
                           if f"{how} yes to #" in line and ("**resumed**" in line or "owner another-round" in line))

        def raced():
            """Many answers went through, and many met a run that had gone on."""
            late = sum(kind == "too late" for seed in range(3, len(roles)) for kind, _ in told(seed))
            return (len(applied("by tap")) >= 20 and late >= 10
                    and ("by hand" not in answering or len(applied("by hand")) >= 10))

        began = time.monotonic()
        while (took := time.monotonic() - began) < self.SECONDS or not raced() and took < self.PATIENCE:
            time.sleep(0.1)
        (folder / "stop").touch()
        for racer in racers:
            racer.communicate(timeout=60)
        self.assertEqual([racer.returncode for racer in racers], [0] * len(racers))
        did, tap, hand = [told(seed) for seed in range(len(roles))], applied("by tap"), applied("by hand")
        gone, last = [n for kind, n in did[0] if kind == "gone"], did[0][-1][1]
        if os.environ.get("SHOW_RACE"):
            print(f"\n{took:.1f} s: asked {last}, ended {len(gone)}, answered {sum(tap.values())} by tap, {sum(hand.values())} by "
                  f"hand; writes {did[1]} {did[2]}; {[Counter(kind for kind, _ in one) for one in did[3:]]}")
        self.assertTrue(raced(), "that was no race")
        both = tap + hand
        self.assertEqual([n for n in gone if n not in both], [], "questions that ended with no answer to them")
        self.assertEqual([n for n, times in both.items() if times > 1], [], "questions answered twice")
        self.assertTrue(last in both or f"#{last}" in self.run_.state().waiting_reason, "the last question is lost")
        for seed in (1, 2):
            self.assertEqual(self.state(f"note{seed}")[f"note{seed}"], str(did[seed][-1][1]), "a lost write")
        return did[3:], tap, hand

    def exact(self, did, tap):
        """Each answer by tap was told as applied exactly when it was, and else as too late, or that others are first."""
        self.assertEqual({kind for one in did for kind, _ in one} - {"applied", "too late", "busy"}, set())
        self.assertEqual(Counter(n for one in did for kind, n in one if kind == "applied"), tap)

    def test_no_question_is_lost_and_each_answer_is_applied_once_or_too_late(self):
        did, tap, _ = self.race("answer", "answer", "answer")
        self.exact(did, tap)

    def test_nor_when_the_owner_answers_in_a_terminal_too(self):
        did, tap, hand = self.race("answer", "answer", "by hand")
        self.exact(did[:2], tap)
        # A command by hand ends well with nothing open too, so there it is one way only.
        self.assertEqual(set(hand) - {n for kind, n in did[2] if kind == "ended well"}, set(), "applied, and told otherwise")


if __name__ == "__main__":
    unittest.main()
