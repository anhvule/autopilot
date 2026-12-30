"""An owner's answer settles only the question it was given for, whatever the run asks meanwhile (roci-owner-channel 05).

`Interleaved` puts a new question of a second process at every read and every write of a command, and each time it lets
the state go, one at a time.
`ManyAtOnce` lets processes race for a few seconds.
"""
import contextlib
import fcntl
import io
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import time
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


class InProcess(unittest.TestCase):
    """A real run, and commands of the harness in this process."""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        env = patch.dict(os.environ, {**self.r.env, "HARNESS_HEARTBEAT_SECONDS": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.r.main)
        self.assertEqual(self.r.h("init", KEY)[0], 0)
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


class Interleaved(InProcess):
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


# One process of the race. Each says what it did, as JSON lines, when its time is up.
RACER = f"""
import contextlib, io, json, random, sys, time, types
sys.path.insert(0, {str(HARNESS.parent)!r})
import core, harness, owner_token, review_rounds, verification
role, seconds, seed = sys.argv[1], float(sys.argv[2]), int(sys.argv[3])
random.seed(seed)
r, did = core.Run({KEY!r}), []
core.main_root, harness.touch_holder = lambda start=None: r.main, lambda key: False
verification.stored_key = lambda: "k" * 64
print("ready", flush=True)
sys.stdin.readline()
until = time.monotonic() + seconds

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
    while time.monotonic() < until:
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
            did.append(("gone", n))  # nobody but an answer to it may end it
    did.append(("last", n))

def answer(by_hand):
    while time.monotonic() < until:
        state = r.state()
        verb, _ = owner_token.tappable(state)
        n = number(state)
        if not verb or not n:
            time.sleep(0.0005)
            continue
        mark = owner_token.question(state, verb)
        try:
            if by_hand:
                owner_token.mint(r, verb, {{"words": f"yes to #{{n}}", "question": mark}}, "owner")
                code = command(["", "", *(["wait", r.key, "clear"] if verb == "clear" else ["owner", r.key, verb])]).returncode
                did.append(("by hand", code))
            else:
                owner_token.answer(r, verb, mark, f"yes to #{{n}}", "test", "harness.py", command)
                did.append(("applied", n))
        except owner_token.Closed:
            did.append(("too late", n))
        except core.Usage:
            did.append(("by hand", 2))
        except core.Fail as e:  # an answer by hand took the place of this one, for a question that is still open
            did.append(("refused" if "needs an Owner token" in str(e) else str(e), n))

def write():
    n = 0
    while time.monotonic() < until:
        n += 1
        r.set(**{{f"note{{seed}}": n}})
        time.sleep(0.001)
    did.append(("wrote", n))

{{"ask": ask, "answer": lambda: answer(False), "by hand": lambda: answer(True), "write": write}}[role]()
print(json.dumps(did), flush=True)
"""


class ManyAtOnce(InProcess):
    SECONDS = 4

    def race(self, *answering):
        """(what each process did, how often each question was answered, by the run's own files)."""
        roles = ["ask", "write", "write", *answering]
        racers = [self.background(RACER, role, str(self.SECONDS), str(seed)) for seed, role in enumerate(roles)]
        for racer in racers:
            racer.stdin.write("go\n")
            racer.stdin.flush()
        said = [racer.communicate(timeout=60)[0] for racer in racers]
        self.assertEqual([racer.returncode for racer in racers], [0] * len(racers))
        did = [json.loads(text) for text in said]
        # `clear` is in the journal as resumed, and another round as an event of the owner.
        applied = Counter(int(line.rpartition("yes to #")[2].split()[0]) for line in self.journal().splitlines()
                          if "yes to #" in line and ("**resumed**" in line or "owner another-round" in line))
        gone, last = [n for kind, n in did[0] if kind == "gone"], did[0][-1][1]
        if os.environ.get("SHOW_RACE"):
            print(f"\nasked {last}, ended {len(gone)}, answered {sum(applied.values())}; writes {did[1]} {did[2]}; "
                  f"{[Counter(kind for kind, _ in one) for one in did[3:]]}")
        self.assertEqual([n for n in gone if n not in applied], [], "questions that ended with no answer to them")
        self.assertEqual([n for n, times in applied.items() if times > 1], [], "questions answered twice")
        self.assertTrue(last in applied or f"#{last}" in self.run_.state().waiting_reason, "the last question is lost")
        for seed in (1, 2):
            self.assertEqual(self.state(f"note{seed}")[f"note{seed}"], str(did[seed][-1][1]), "a lost write")
        self.assertTrue(applied and last > len(applied), "that was no race")
        return did[3:], applied

    def test_no_question_is_lost_and_each_answer_is_applied_once_or_too_late(self):
        did, applied = self.race("answer", "answer", "answer")
        self.assertLessEqual({kind for one in did for kind, _ in one}, {"applied", "too late"})
        self.assertEqual(Counter(n for one in did for kind, n in one if kind == "applied"), applied)

    def test_nor_when_the_owner_answers_in_a_terminal_too(self):
        """Then one command may use the token of the other: both are the owner's answer to the same question."""
        did, applied = self.race("answer", "answer", "by hand")
        told = [n for one in did[:2] for kind, n in one if kind == "applied"]
        self.assertEqual([n for n in told if n not in applied], [], "answers told as applied that were not")


if __name__ == "__main__":
    unittest.main()
