"""A run's state is read through one typed object, over the same flat file as before."""
import ast
import json
import sys
import unittest

from support import HARNESS, PLUGIN, Repo

SCRIPTS = HARNESS.parent
sys.path.insert(0, str(SCRIPTS))
import core  # noqa: E402
import run_state  # noqa: E402
from run_state import State  # noqa: E402

CODE = sorted(p for folder in ("skills/build/scripts", "hooks", "tower") for p in (PLUGIN / folder).rglob("*.py")
              if p.name != "selftest.py")

# As 0.7.66 wrote it, with a key of an older version (`review_sent_at`) and one the run set itself (`mine`).
OLD_FILE = """ticket: ABC-1
status: work
lane: full
lane_reason: escalated: a second module
contract: /r/task/ABC-1/contract.md
hub_slug: 
unattended: true
branch: harness/abc-1
worktree: /r/.worktrees/ABC-1
base: main
base_sha: 0123456789abcdef
waiting: owner
waiting_reason: TEST_FAIL 3 in a row. Last evidence: a: b: c
waiting_since: 2026-12-01T10:00:00+00:00
pr: 
harness_version: 0.7.66+abc
started: 2026-12-01T09:00:00+00:00
claimed: 
delivered: 
lane_touches: auth,migration
fail_step_test: TEST_FAIL
fail_TEST_FAIL: 3
fail_LINT: 0
fail_free_test: pending
waiting_cap: BUILD_FAIL,TEST_FAIL
known_red_lint: 00ff00ff
blocked_typecheck: no simulator
blocked_item_A1: no wallet
review_cap_head: feed
review_cap_round: 3
review_extra: 1
review_returns: 2
review_reset_n: 4
size_added: 12
size_removed: 3
size_files: 2
size_counted: 15
sensitive_paths: ["auth/a.py"]
probe_calls: 7
no_reality_check: false
review_sent_at: then
mine: a=b
"""

# What `state --set` has always refused, and the command it names. The first row that fits wins.
OWNED_BEFORE = (
    (("status", "claimed", "closed_verdict"), "harness done <T>"),
    (("delivered",), "harness verify <T>"),
    (("ticket", "kind", "started", "harness_version", "worktree", "branch", "contract", "hub_slug", "no_reality_check",
      "base", "base_sha", "base_kind", "main_base_sha", "deployed_*", "release_branch"), "harness init <T>"),
    (("lane", "lane_*"), "harness lane <T>"),
    (("review_extra",), "harness owner <T> another-round"),
    (("review_return*",), "harness verify <T>"),
    (("review_*",), "harness review <T> record"),
    (("waiting", "waiting_*"), "harness wait <T> owner|clear"),
    (("gate", "gate_read", "verdict", "reproduction"), "harness owner <T> go|redirect|stop"),
    (("probe_*",), "harness probe <T>"),
    (("forward_port_*",), "harness forward-port <T>"),
    (("pr",), "harness pr <T>"),
    (("blocked_item_*",), "harness prove <T> <item> --cmd … --retry-blocked"),
    (("blocked_*",), "harness checks <T> --retry-blocked"),
    (("known_red_*",), "harness checks <T> --baseline"),
    (("fail_*",), "harness checks <T>"),
    (("size_*", "sensitive_paths", "undo"), "harness risk <T>"),
    (("escape_run",), "harness owner <T> go"),
    (("tx_*",), "harness ios tx arm|disarm <T>"),
    (("base_was", "sync_base", "sync_merges"), "harness sync <T>"),  # new with pr lifecycle 05
)


def owned_before(key: str) -> str:
    return next((command for patterns, command in OWNED_BEFORE
                 if any(key == p or (p.endswith("*") and key.startswith(p[:-1])) for p in patterns)), "")


class TypedState(unittest.TestCase):
    def setUp(self):
        self.old = State(core.parse_flat(OLD_FILE))

    def test_a_value_has_the_type_of_its_key(self):
        s = self.old
        self.assertEqual((s.unattended, s.no_reality_check, s.review_extra), (True, False, True))
        self.assertEqual((s.review_returns, s.review_reset_n, s.size_counted, s.probe_calls, s.probe_tokens), (2, 4, 15, 7, 0))
        self.assertEqual((s.waiting_cap, s.lane_touches), (["BUILD_FAIL", "TEST_FAIL"], ["auth", "migration"]))
        self.assertEqual((s.fail("TEST_FAIL"), s.fail("BUILD_FAIL"), s.fail_step("test"), s.fail_free("test")),
                         (3, 0, "TEST_FAIL", "pending"))
        self.assertEqual((s.known_red("lint"), s.blocked("typecheck"), s.blocked_item("A1")),
                         ("00ff00ff", "no simulator", "no wallet"))
        self.assertEqual((s.waiting_reason, s.hub_slug), ("TEST_FAIL 3 in a row. Last evidence: a: b: c", ""))

    def test_an_empty_state_reads_as_nothing(self):
        s = State()
        self.assertFalse(s)
        self.assertEqual((s.unattended, s.review_extra, s.review_returns, s.waiting_cap, s.lane), (False, False, 0, [], ""))
        self.assertNotIn(State.size_added, s)
        self.assertEqual((s.saved(State.base, "main"), s.saved(State.started, None)), ("main", None))
        with self.assertRaises(KeyError):
            s.must(State.base_sha)

    def test_the_file_keeps_its_format(self):
        """Read and written again, an old file is the same to the byte, unknown keys included."""
        r = Repo()
        self.addCleanup(r.close)
        path = r.main / "state.yaml"
        path.write_text(OLD_FILE)
        core.write_state(path, core.read_state(path))
        self.assertEqual(path.read_text(), OLD_FILE)
        s = core.read_state(path)
        core.write_state(path, s.update(
            unattended=s.unattended, no_reality_check=s.no_reality_check, review_extra=s.review_extra,
            review_returns=s.review_returns, waiting_cap=s.waiting_cap, lane_touches=s.lane_touches,
            size_added=s.size_added, **{State.fail("LINT").name: s.fail("LINT")}))
        self.assertEqual(path.read_text(), OLD_FILE)

    def test_a_flag_is_spelled_as_before(self):
        s = State.of(unattended=True, no_reality_check=False, review_extra=True)
        self.assertEqual(s.text, {"unattended": "true", "no_reality_check": "false", "review_extra": "1"})
        self.assertEqual(s.update(review_extra=False, waiting_cap=[], pr=None).text,
                         {"unattended": "true", "no_reality_check": "false", "review_extra": "", "waiting_cap": "", "pr": ""})

    def test_a_value_of_the_wrong_type_is_refused(self):
        for values in ({"unattended": "false"}, {"review_extra": "1"}, {"waiting_cap": "TEST_FAIL"}):
            with self.subTest(values=values), self.assertRaises(TypeError):
                State.of(**values)

    def test_a_key_nobody_declared_is_an_error(self):
        with self.assertRaises(AttributeError):
            self.old.waiting_raeson

    def test_a_run_sets_a_flag_as_text(self):
        """`state --set` takes what was typed, as it always did."""
        r = Repo()
        self.addCleanup(r.close)
        r.h("init", "ABC-1", "--unattended")
        self.assertIn("unattended: true\n", (r.run_dir / "state.yaml").read_text())
        self.assertEqual(r.h("state", "ABC-1", "--set", "unattended=yes")[0], 0)
        self.assertIn("unattended: yes\n", (r.run_dir / "state.yaml").read_text())
        self.assertFalse(core.read_state(r.run_dir / "state.yaml").unattended)

    def test_every_key_has_the_owner_it_had(self):
        names = {*run_state.KEYS, *core.parse_flat(OLD_FILE), "lane_x", "lanes", "review", "review_returnx", "waiting_x",
                 "wait", "deployed_x", "probe_x", "forward_port_x", "forward_port", "fail_x", "fail_step_x", "failed",
                 "known_red_x", "known_red", "blocked_x", "blocked_item_x", "blocked", "size_x", "sizes", "sensitive", "tx_x"}
        self.assertEqual({n: core.owning_command(n) for n in names}, {n: owned_before(n) for n in names})


class OneNameForAKey(unittest.TestCase):
    def test_no_code_looks_a_key_up_by_text(self):
        found = []
        for path in CODE:
            for node in ast.walk(ast.parse(path.read_text())):
                asked = node.func.value if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr == "get" else node.value if isinstance(node, ast.Subscript) else None
                if isinstance(asked, ast.Call) and isinstance(asked.func, ast.Attribute) and asked.func.attr == "state" \
                        or isinstance(asked, ast.Name) and asked.id == "state":
                    found.append(f"{path.name}:{node.lineno}")
        self.assertEqual(found, [])

    def test_every_key_a_command_writes_is_declared(self):
        unknown = []
        for path in CODE:
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "set" \
                        and isinstance(node.func.value, ast.Name) and node.func.value.id == "r":
                    unknown += [f"{path.name}:{node.lineno} {k.arg}" for k in node.keywords
                                if k.arg and k.arg not in run_state.KEYS]
        self.assertEqual(unknown, [])


class Watchers(unittest.TestCase):
    def test_autopilot_and_tower_get_the_same_shape(self):
        r = Repo()
        self.addCleanup(r.close)
        r.run_dir.mkdir(parents=True)
        (r.run_dir / "state.yaml").write_text(OLD_FILE)
        code, out = r.h("state", "ABC-1", "--json")
        self.assertEqual((code, json.loads(out)), (0, {
            "status": "work", "waiting": "owner", "waiting_reason": "TEST_FAIL 3 in a row. Last evidence: a: b: c",
            "pr": "", "done": False, "kind": "full"}))
        self.assertEqual(r.h("state", "ABC-1"), (0, OLD_FILE))


if __name__ == "__main__":
    unittest.main()
