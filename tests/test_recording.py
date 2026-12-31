"""Bug reproduction 03: on iOS a script checks a crash's recording against the Incident."""
import datetime as dt
import json
import os
import shlex
import signal
import sys
import time
import unittest

import test_investigate as investigate
import test_ios
from support import HARNESS

sys.path.insert(0, str(HARNESS.parent))
import core  # noqa: E402
import replay  # noqa: E402

APP = "/Users/USER/Library/Developer/CoreSimulator/Devices/{sim}/data/Containers/Bundle/Application/0A/Demo.app"
TOP = ["Cart.total()", "closure #1 in CartView.body.getter", "CartView.pay()"]
# The same crash as a release build tells it: another image name, optimised copies, a thunk and more below.
RELEASE = """\
Date/Time:       2026-12-20 10:11:12.0000 +0000
Triggered by Thread:  0

Thread 0 name:   Dispatch queue: com.apple.main-thread
Thread 0 Crashed:
0   libswiftCore.dylib            \t       0x18f0a1b2c _assertionFailure(_:_:file:line:flags:) + 248
1   Demo                          \t       0x1022f4a10 specialized Cart.total() + 96 (Cart.swift:14)
2   Demo                          \t       0x1022f5b20 closure #1 in CartView.body.getter + 40 (CartView.swift:30)
3   Demo                          \t       0x1022f5b90 partial apply for closure #1 in CartView.body.getter + 12
4   SwiftUI                       \t       0x19aa01234 ButtonAction.callAsFunction() + 60
5   Demo                          \t       0x1022f5c00 CartView.pay() + 20 (CartView.swift:41)
6   Demo                          \t       0x1022f5d00 main + 12

Thread 1:
0   libsystem_kernel.dylib        \t       0x1e0a11111 __workq_kernreturn + 8
"""
INTENT = investigate.INTENT.replace("[unit]", "[sim]")


def ips(sim: str, at: float, symbols, **body) -> str:
    """A crash log as macOS writes one for an app on a simulator. The app's code is in the debug dylib."""
    app = APP.format(sim=sim)
    images = [{"name": "libswiftCore.dylib", "path": "/usr/lib/swift/libswiftCore.dylib"},
              {"name": "Demo.debug.dylib", "path": f"{app}/Demo.debug.dylib"},
              {"name": "Demo", "path": f"{app}/Demo"}]
    frames = [{"imageIndex": 0, "imageOffset": 1, "symbol": "_assertionFailure(_:_:file:line:flags:)", "symbolLocation": 1}]
    frames += [{"imageIndex": 1, "imageOffset": 2, **({"symbol": s, "symbolLocation": 4} if s else {})} for s in symbols]
    frames += [{"imageIndex": 2, "imageOffset": 3, "symbol": "main", "symbolLocation": 4}]
    when = dt.datetime.fromtimestamp(at, dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S.%f")[:-2] + " +0800"
    return json.dumps({"app_name": "Demo", "timestamp": when, "bug_type": "309"}) + "\n" + json.dumps(
        {"procName": "Demo", "procPath": f"{app}/Demo", "captureTime": when, "faultingThread": 1, "usedImages": images,
         "threads": [{"frames": [{"imageIndex": 0, "symbol": "idle"}]}, {"triggered": True, "frames": frames}], **body}, indent=1)


class Recording(investigate.Investigation):
    """An investigate run in an iOS repo, with a simulator and the Incident's crash log."""

    def setUp(self):
        super().setUp()
        folder = self.r.main.parent
        self.r.env.update(HARNESS_SIMCTL=f"{shlex.quote(sys.executable)} {shlex.quote(str(test_ios.FAKE_SIMCTL))}",
                          FAKE_SIMCTL_STATE=str(folder / "simctl.json"), HARNESS_CLAUDE="true",
                          HARNESS_XCODE_VERSION="Xcode 27.2")
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(config.read_text() + '\n[adapter]\nname = "ios"\n')
        self.start()
        test_ios.write_pin(self.r, "t.iPhone-17-Pro", test_ios.NEWER_RUNTIME)
        code, out = self.r.h("ios", "sim", "claim", "ABC-1")
        self.assertEqual(code, 0, out)
        self.sim = self.state("sim_udid")
        self.evidence = self.r.run_dir / "evidence"
        (self.evidence / "crash.txt").write_text(RELEASE)
        self.addCleanup(self.r.h, "ios", "record", "stop", "ABC-1")

    def record(self, action, *args):
        return self.r.h("ios", "record", action, "ABC-1", *args)

    def recorded(self, symbols=TOP, sim="", late=0.0, **body):
        """Record, crash in the middle of it, stop. Gives the crash log's path."""
        code, out = self.record("start")
        self.assertEqual(code, 0, out)
        log = self.r.main.parent / "Demo.ips"
        log.write_text(ips(sim or self.sim, time.time() + late, symbols, **body))
        code, out = self.record("stop")
        self.assertEqual(code, 0, out)
        return log

    def compare(self, log, incident="crash.txt"):
        return self.record("check", "--crash", str(log), "--incident", str(self.evidence / incident))


class Check(Recording):
    def test_the_incidents_crash_inside_the_recording_passes(self):
        code, out = self.compare(self.recorded())
        self.assertEqual(code, 0, out)
        self.assertIn("RECORDING PASS", out)
        self.assertEqual((self.evidence / "recording-1.mov").read_bytes(), b"a movie")
        self.assertIn("Cart.total()", (self.evidence / "recording-1.ips").read_text())
        said = (self.evidence / "recording-1.txt").read_text()
        for symbol in TOP:
            self.assertIn(symbol, said)
        self.assertIn("evidence/crash.txt", said)
        self.assertIn(said.splitlines()[0], out)

    def test_the_incidents_log_may_be_apples_json_too(self):
        (self.evidence / "crash.ips").write_text(ips("another", 1.0, TOP))
        code, out = self.compare(self.recorded(), "crash.ips")
        self.assertEqual(code, 0, out)

    def test_a_crash_outside_the_recording_does_not_pass(self):
        for late, word in ((-3600, "before"), (3600, "after")):
            with self.subTest(word):
                code, out = self.compare(self.recorded(late=late))
                self.assertEqual(code, 1, out)
                self.assertIn("RECORDING FAIL", out)
                self.assertIn(f"{word} the recording", out)
                self.assertNotIn("different Incident", out)

    def test_other_frames_are_a_different_incident(self):
        for symbols in (["Login.submit()", *TOP], TOP[:2], [TOP[1], TOP[0], TOP[2]]):
            with self.subTest(symbols=symbols):
                code, out = self.compare(self.recorded(symbols))
                self.assertEqual(code, 1, out)
                self.assertIn("RECORDING FAIL", out)
                self.assertIn("a different Incident", out)
                self.assertNotIn("PASS", out)

    def test_only_the_top_frames_have_to_match(self):
        code, out = self.compare(self.recorded([*TOP, "Tab.open()"]))
        self.assertEqual(code, 0, out)

    def test_the_backtrace_of_an_uncaught_exception_is_the_one_that_counts(self):
        thrown = [{"imageIndex": 1, "symbol": s} for s in TOP]
        code, out = self.compare(self.recorded(["abort_handler()"], lastExceptionBacktrace=thrown))
        self.assertEqual(code, 0, out)

    def test_a_crash_on_another_simulator_does_not_pass(self):
        code, out = self.compare(self.recorded(sim="11111111-2222-3333-4444-555555555555"))
        self.assertEqual(code, 1, out)
        self.assertIn(self.sim, out)

    def test_what_cannot_be_compared_is_no_pass_and_no_different_incident(self):
        log = self.recorded()
        bare = RELEASE.replace("specialized Cart.total() + 96 (Cart.swift:14)", "0x1022f0000 + 18960")
        system_only = "\n".join(line for line in RELEASE.splitlines() if "Cart" not in line)
        for text, words in ((bare, "no symbol"), (system_only, "no frame of the app's own code"),
                            ("it crashed on the cart\n", "no crash")):
            with self.subTest(words):
                (self.evidence / "crash.txt").write_text(text)
                code, out = self.compare(log)
                self.assertEqual(code, 1, out)
                self.assertIn(words, out)
                self.assertNotIn("different Incident", out)

    def test_the_incidents_log_is_one_that_was_handed_over(self):
        log = self.recorded()
        self.assertEqual(self.compare(log)[0], 0)
        (self.evidence / "copy.ips").write_text(log.read_text())
        elsewhere = self.r.main.parent / "typed.txt"
        elsewhere.write_text(RELEASE)
        for path in (elsewhere, self.evidence / "recording-1.ips", self.evidence / "copy.ips", self.evidence / "none.txt"):
            with self.subTest(path.name):
                code, out = self.record("check", "--crash", str(log), "--incident", str(path))
                self.assertEqual(code, 2, out)

    def test_an_earlier_recording_of_this_run_is_not_the_incident(self):
        self.compare(self.recorded())
        code, out = self.compare(self.recorded(), "recording-1.ips")
        self.assertEqual(code, 2, out)

    def test_a_crash_log_is_apples(self):
        self.recorded()
        code, out = self.compare(self.evidence / "report.txt")
        self.assertEqual(code, 2, out)
        self.assertIn(".ips", out)


class Recorder(Recording):
    def test_it_needs_an_incident_and_a_simulator(self):
        self.assertEqual(self.r.h("ios", "sim", "release", "ABC-1")[0], 0)
        code, out = self.record("start")
        self.assertNotEqual(code, 0)
        self.assertIn("ios sim claim", out)
        self.r.force_state(kind="", sim_udid=self.sim)
        code, out = self.record("start")
        self.assertNotEqual(code, 0)
        self.assertIn("investigate", out)

    def test_nothing_recorded_is_nothing_to_stop_or_check(self):
        for action in (("stop",), ("check", "--crash", "x", "--incident", "y")):
            code, out = self.record(*action)
            self.assertEqual(code, 1, out)
            self.assertIn("record start", out)

    def test_a_recording_that_shows_no_frame_is_refused(self):
        self.r.env["FAKE_SIMCTL_NO_FRAME"] = "1"
        code, out = self.record("start")
        self.assertEqual(code, 1, out)
        self.assertIn("Error creating the image", out)

    def test_a_device_with_two_screens_is_told_which(self):
        self.assertEqual(self.record("start", "--display", "3")[0], 0)
        self.assertEqual(self.record("stop")[0], 0)
        calls = json.loads((self.r.main.parent / "simctl.json").read_text())["calls"]
        self.assertIn("--display=3", next(call for call in calls if call[0] == "io"))

    def test_one_at_a_time_and_none_is_checked_while_it_runs(self):
        self.assertEqual(self.record("start")[0], 0)
        self.assertEqual(self.record("start")[0], 1)
        code, out = self.compare(self.evidence / "crash.txt")
        self.assertEqual(code, 1, out)
        self.assertIn("record stop", out)

    def test_one_that_ended_by_itself_has_no_known_end(self):
        self.assertEqual(self.record("start")[0], 0)
        os.kill(self.saved()["pid"], signal.SIGKILL)
        time.sleep(0.3)
        code, out = self.record("stop")
        self.assertEqual(code, 1, out)
        self.assertIn("by itself", out)
        self.assertEqual(self.compare(self.evidence / "crash.txt")[0], 1)

    def test_cleanup_stops_it(self):
        self.assertEqual(self.record("start")[0], 0)
        pid = self.saved()["pid"]
        from adapters import ios
        os.environ.update({k: self.r.env[k] for k in ("HARNESS_SIMCTL", "FAKE_SIMCTL_STATE")})
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ("HARNESS_SIMCTL", "FAKE_SIMCTL_STATE")])
        self.assertIn("STOPPED recording", "\n".join(ios.cleanup(core.Run("ABC-1", self.r.main))))
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_only_the_harness_writes_its_record(self):
        path = self.r.run_dir / "verify" / "recording.json"
        code, err = self.r.guard("Write", {"file_path": str(path), "content": "{}"})
        self.assertEqual(code, 2, err)
        self.assertIn("harness ios record", err)

    def saved(self):
        return json.loads((self.r.run_dir / "verify" / "recording.json").read_text())


class Told(Recording):
    """What the owner, Roci and the Verifier hear of it."""

    def to_build(self):
        self.diagnose()
        self.cold_read()
        self.assertEqual(self.owner("go")[0], 0)
        (self.r.run_dir / "intent.md").write_text(INTENT)
        self.r.write("greet.py", investigate.FIXED)
        self.r.commit("greet.py")
        self.after = self.r.run_dir / "verify" / "after.txt"
        self.after.write_text("the cart shows its total\n")

    def prove(self):
        return self.r.h("prove", "ABC-1", "A1", "--method", "sim", "--reproduction", "--result", "pass",
                        "--evidence", str(self.after))

    def result(self):
        return json.loads((self.r.run_dir / "result.json").read_text())

    def at_gate(self):
        self.diagnose()
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "diagnosis")[0], 3)
        return self.result()

    def test_the_result_file_at_the_gate_has_what_the_script_said(self):
        self.assertEqual(self.at_gate()["tried"], [])
        self.compare(self.recorded(["Login.submit()"]))
        found = self.at_gate()
        self.assertIn("a different Incident", "\n".join(found["tried"]))
        self.assertEqual(found["reproduction"], "not-verified")
        self.compare(self.recorded())
        found = self.at_gate()
        self.assertEqual(len(found["tried"]), 1)
        self.assertIn("PASS", found["tried"][0])
        self.assertIn(str(self.evidence / "recording-2.mov"), found["evidence"])
        self.assertIn(str(self.evidence / "recording-2.txt"), found["evidence"])

    def test_a_sim_reproduction_rests_on_a_check_that_passed(self):
        self.to_build()
        code, out = self.prove()
        self.assertEqual(code, 1, out)
        self.assertIn("harness ios record", out)
        self.compare(self.recorded(["Login.submit()"]))
        code, out = self.prove()
        self.assertEqual(code, 1, out)
        self.assertIn("a different Incident", out)
        self.assertFalse((self.r.run_dir / "verify" / "proofs.jsonl").exists())

    def test_the_proof_is_run_attested_with_the_scripts_output(self):
        self.to_build()
        self.compare(self.recorded())
        code, out = self.prove()
        self.assertEqual(code, 0, out)
        said = str(self.evidence / "recording-1.txt")
        attested = next(line for line in out.splitlines() if line.startswith("RUN-ATTESTED A1"))
        self.assertIn(said, attested)
        self.assertEqual(self.result()["reproduction"], "proven")
        index = self.r.h("verify-index", "ABC-1")[1]
        line = next(line for line in index.splitlines() if line.startswith("| A1"))
        self.assertIn("PASS (Run-attested)", line)
        self.assertIn(said, line)
        self.assertIn("PASS Reproduction", self.r.h("done", "ABC-1")[1])
        run = core.Run("ABC-1", self.r.main)
        claims = replay.read_claims(run)
        row = replay.replay_row(run, run.root, claims.items[0], claims.rows["A1", False], None, core.adapter(run))
        self.assertEqual(row["result"], "RUN-ATTESTED")
        self.assertIn(said, row["why"])

    def test_one_of_another_deployed_ref_does_not_count(self):
        self.to_build()
        self.compare(self.recorded())
        self.r.force_state(deployed_sha=self.r.sh("git", "-C", str(self.r.root), "rev-parse", "HEAD"))
        code, out = self.prove()
        self.assertEqual(code, 1, out)
        self.assertIn("another deployed ref", out)


if __name__ == "__main__":
    unittest.main()
