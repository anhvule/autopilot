"""One protocol names every adapter hook, and one registry every adapter (gate integrity ticket 21, ADR 0001)."""
import ast
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import HARNESS, HOOKS, PLUGIN, Repo
from test_fast_path import Hook

sys.path[:0] = [str(HARNESS.parent), str(HOOKS)]
import adapters  # noqa: E402
import core  # noqa: E402
import guard_rules  # noqa: E402
from adapters.protocol import Adapter, GuardRules  # noqa: E402

FOLDER = HARNESS.parent / "adapters"
OUTSIDE = sorted(p for part in ("skills", "hooks") for p in (PLUGIN / part).rglob("*.py") if FOLDER not in p.parents)
ADAPTER_MODULES = {path.stem for path in FOLDER.glob("*.py")} - {"__init__", "protocol"}

# A stack nobody ships. It has a hook of each kind: Bootstrap, the command line, a run, a done gate and session end.
WEB = '''
from pathlib import Path

import core
from adapters import generic
from adapters.protocol import Adapter, Gate, GuardRules, Slot


def hello(a):
    print("WEB says hello")
    return 0


def register(sub):
    sub.add_parser("web", help="the throwaway adapter").set_defaults(fn=hello)


def after(call):
    if call.main:
        (call.main / "task" / "web-seen").write_text(call.tool)


# A rule says itself where it holds: these only in a repo of this stack.
def only_here(call, wrong, why):
    return why if core.adapter_name(call.config) == "web" and wrong else ""


RULES = GuardRules(
    tool=lambda call: only_here(call, call.tool.endswith("__buy"), "WEB: no buying"),
    shell=lambda call: only_here(call, "webctl" in call.inp["command"], "WEB: no webctl"),
    edit=lambda call, path: only_here(call, path.endswith(".web"), "WEB: leave " + path),
    reads_secret_itself=lambda call: call.inp["command"] == "webenv .env && cat .env",
    calls_out=lambda words: "WEB deploy" if words[0] == "webdeploy" else "",
    after=after,
)


def end(main, session):
    return [f"WEB ended {session} in {main.name}"]


ADAPTER = Adapter(
    name="web",
    detect=lambda root: {**generic.detect(root), "stack": "web", "test": "web test"},
    count_tests=generic.count_tests,
    markers=lambda main, files: [f for f in files if f == "web.config"],
    probe_suggestion={"hits": "scripts/hits.sh {query}"},
    doctor_checks=lambda main, cfg: [("web browser", lambda: "no browser")],
    excludes=(".web-cache/",),
    register=register,
    owned_keys=((("web_*",), "harness web"),),
    slots=(Slot("{tab}", "web_tab", "harness.py web"),),
    init_notes=lambda r: [f"WEB notes for {r.key}"],
    session_end=end,
    gate_files={"verify/tab.txt": "`harness web {key}`"},
    gates=(Gate("web tab closed", lambda r: ["a tab is open"], stays="it is this machine's"),),
    guard=RULES,
)
'''


def by_name(path: Path) -> list[str]:
    """The adapter modules this file names in an import, or in text an import could be made from."""
    named = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.module == "adapters":
            named += [a.name for a in node.names if a.name in ADAPTER_MODULES]
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("adapters."):
            named += [node.module.split(".")[1]]
        elif isinstance(node, ast.Import):
            named += [a.name.split(".")[1] for a in node.names if a.name.startswith("adapters.")]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("adapters."):
            named += [node.value]
    return [f"{path.relative_to(PLUGIN)}: {name}" for name in named if name != "protocol"]


class Protocol(unittest.TestCase):
    def test_nothing_outside_the_folder_imports_an_adapter_by_name(self):
        self.assertEqual([hit for path in OUTSIDE for hit in by_name(path)], [])

    def test_no_hook_is_looked_up_by_hand(self):
        found = []
        for path in OUTSIDE:
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("getattr", "hasattr"):
                    asked = ast.unparse(node.args[0])
                    if asked in ("ad", "self.ad") or "adapter" in asked:
                        found.append(f"{path.name}:{node.lineno}")
        self.assertEqual(found, [])

    def test_every_hook_on_the_protocol_is_called(self):
        read = {node.attr for path in OUTSIDE for node in ast.walk(ast.parse(path.read_text()))
                if isinstance(node, ast.Attribute)}
        self.assertEqual({*Adapter._fields, *GuardRules._fields} - read, set())

    def test_a_hook_the_protocol_does_not_name_fails_as_the_adapter_loads(self):
        with self.assertRaisesRegex(TypeError, "detct"):
            Adapter(name="x", detect=lambda root: {}, count_tests=lambda regex, out: 0, detct=lambda root: {})

    def test_the_least_an_adapter_gives_is_enough_for_every_other_hook(self):
        ad = Adapter(name="x", detect=lambda root: {}, count_tests=lambda regex, out: 0)
        self.assertEqual((ad.cleanup(None), ad.init_notes(None), ad.doctor_checks(None, {}), ad.test_notes(""),
                          ad.bootstrap_worktree_copy(None), ad.secret_values(None)), ([],) * 6)
        self.assertEqual(dict(ad.gate_files), {})
        self.assertEqual((ad.fingerprint_extra(None), ad.check_method(None), ad.claimed_sim_problem(None)), ("",) * 3)
        self.assertFalse(ad.serves({}, "api"))
        self.assertIsNone(ad.failure_class("test", "", None))
        self.assertIsNone(ad.selected_tests(["x"]))
        with ad.trial({}, None, "") as values:
            self.assertEqual(values, {})

    def test_the_registry_gives_each_adapter_under_its_own_name(self):
        self.assertEqual([ad.name for ad in core.all_adapters()], list(adapters.REGISTRY))


class Shared(unittest.TestCase):
    """What holds in every repo, whichever adapter it uses."""

    def setUp(self):
        self.r = Repo()  # a generic one
        self.addCleanup(self.r.close)

    def test_a_placeholder_of_another_stack_is_refused_and_not_run(self):
        self.r.h("init", "ABC-1")
        (self.r.run_dir / "intent.md").write_text("## Acceptance\n- A1 [unit] x\n")
        for token, how in (("{sim}", "ios sim claim <T>"), ("{mock_port}", "ios mock start <T> <scenario>"),
                           ("{port}", "api server start <T>"), ("{inspector}", "api server start <T>")):
            code, out = self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", f"echo {token}")
            self.assertEqual(code, 2, out)
            self.assertIn(f"{token} needs a value first: run `harness.py {how}`", out)

    def test_the_command_each_placeholder_names_can_be_typed(self):
        import harness
        for slot in core.slots():
            words = slot.how.replace("<T>", "ABC-1").replace("<scenario>", "empty").split()
            self.assertEqual(words[0], "harness.py")
            self.assertEqual(harness.parser().parse_args(words[1:]).key, "ABC-1", slot.how)

    def test_git_ignores_what_every_adapter_writes(self):
        self.r.h("init", "ABC-1")
        lines = (self.r.main / ".git" / "info" / "exclude").read_text().splitlines()
        self.assertLessEqual({"task/", ".worktrees/", ".harness-dev.log", ".harness-port", ".harness/simulator-pin.json",
                              ".harness/doctor/", ".harness/ports.ledger", ".harness/ports.ledger.lock"}, set(lines))

    def test_another_stacks_key_is_still_script_owned(self):
        self.r.h("init", "ABC-1")
        code, out = self.r.h("state", "ABC-1", "--set", "tx_armed=A1")
        self.assertNotEqual(code, 0)
        self.assertIn("harness ios tx arm|disarm", out)

    def test_a_config_can_only_pick_a_registered_name(self):
        """What the guard loads is never a run's choice, so a path or another module is no adapter."""
        config = self.r.main / ".harness" / "config.toml"
        kept = config.read_text()
        (self.r.main / ".harness" / "mine.py").write_text("raise SystemExit(0)\n")
        for name in ("protocol", "selectors", "ios_mock", "adapters.ios", ".harness/mine.py", "../../mine", "os"):
            config.write_text(f'{kept}\n[adapter]\nname = "{name}"\n')
            code, err = self.r.guard("Bash", {"command": "ls"})
            self.assertEqual(code, 2, name)
            self.assertIn(f"unknown adapter '{name}'", err)


class Loading(Hook):
    def test_the_guard_loads_every_adapter_and_no_slow_library(self):
        loaded = self.traced("Bash", {"command": "ls"}, self.r.main)["loaded"]
        self.assertLessEqual({f"adapters.{name}" for name in adapters.REGISTRY}, set(loaded))
        self.assertEqual({"urllib.request", "http.client", "ssl", "dataclasses", "inspect"} & set(loaded), set())


class PlainModule(unittest.TestCase):
    """The guard's rules answer in this process: no hook is started (story 56)."""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.config = self.r.main / ".harness" / "config.toml"
        self.r.h("init", "ABC-1")

    def ask(self, tool, **inp):
        event = {"tool_name": tool, "tool_input": inp, "cwd": str(self.r.main), "session_id": ""}
        return guard_rules.check(json.dumps(event).encode()).refusal

    def use(self, name, money=False):
        text = self.config.read_text().split("\n[adapter]")[0]
        self.config.write_text(f'{text}\n[adapter]\nname = "{name}"\n[app]\nmoves_value = {str(money).lower()}\n')

    def test_the_tap_guard_holds_in_every_repo_that_moves_value(self):
        for name in adapters.REGISTRY:
            self.use(name)
            self.assertEqual(self.ask("mcp__x__touch", x=1, y=2), "", name)
            self.use(name, money=True)
            self.assertIn("raw coordinate touches are refused", self.ask("mcp__x__touch", x=1, y=2), name)

    def test_shell_taps_are_refused_in_an_ios_run_only(self):
        for name in adapters.REGISTRY:
            self.use(name)
            for command, why in (("axe tap", "shell taps are refused"), ('eval "$X"', "indirect shell commands")):
                said = self.ask("Bash", command=command)
                self.assertTrue(why in said if name == "ios" else said == "", (name, said))

    def test_harness_api_on_a_remote_server_is_refused_in_phase_0_of_any_repo(self):
        self.r.force_state(kind="investigate")
        for name in adapters.REGISTRY:
            self.use(name)
            self.assertIn("`harness api` against a remote server",
                          self.ask("Bash", command="python3 harness.py api probe ABC-1 https://prod.example.com/x"), name)
            self.assertEqual(self.ask("Bash", command="python3 harness.py api probe ABC-1 http://localhost:8800/x"), "", name)

    def test_nothing_is_held_between_two_calls(self):
        self.assertIn("secret file", self.ask("Read", file_path=".env"))
        self.assertEqual(self.ask("Read", file_path="a.txt"), "")


class CopiedPlugin(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        for part in ("hooks", "skills", "tower", ".claude-plugin"):
            shutil.copytree(PLUGIN / part, self.tmp / part, ignore=shutil.ignore_patterns("__pycache__"))
        self.folder = self.tmp / "skills" / "build" / "scripts" / "adapters"
        self.r = Repo(files={"web.config": "x\n"})
        self.addCleanup(self.r.close)

    def run_(self, *args, stdin=""):
        p = subprocess.run([sys.executable, *map(str, args)], cwd=self.r.main, env=self.r.env, input=stdin,
                           capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def h(self, *args):
        return self.run_(self.folder.parent / "harness.py", *args)

    def hook(self, script, *flags, **event):
        event = {"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": str(self.r.main), **event}
        return self.run_("-I", self.tmp / "hooks" / "launch.py", *flags, self.tmp / "hooks" / script, stdin=json.dumps(event))


class ThirdAdapter(CopiedPlugin):
    def setUp(self):
        super().setUp()
        (self.folder / "web.py").write_text(WEB)
        registry = self.folder / "__init__.py"
        before = registry.read_text()
        registry.write_text(before.replace('    "api": "adapters.api",\n', '    "api": "adapters.api",\n    "web": "adapters.web",\n'))
        self.assertNotEqual(registry.read_text(), before)

    def test_one_file_and_one_registry_line_are_all_it_takes(self):
        code, out = self.h("inspect")
        self.assertEqual(json.loads(out)["web_markers"], ["web.config"], out)
        code, out = self.h("bootstrap", "--policy", "solo", "--adapter", "web")
        self.assertEqual(code, 0, out)
        self.assertIn(".web-cache/", (self.r.main / ".git" / "info" / "exclude").read_text().splitlines())
        code, out = self.h("detect")
        self.assertIn("stack=web", out)
        self.assertIn('--set probes.hits="scripts/hits.sh {query}"', out)
        self.assertEqual(self.h("web"), (0, "WEB says hello\n"))
        self.assertIn("FAIL web browser — no browser", self.h("doctor")[1])
        code, out = self.h("init", "ABC-1")
        self.assertIn("WEB notes for ABC-1", out)
        self.assertIn("harness web", self.h("state", "ABC-1", "--set", "web_tab=1")[1])
        self.assertIn("a tab is open", self.h("done", "ABC-1")[1])
        (self.r.run_dir / "intent.md").write_text("## Acceptance\n- A1 [unit] x\n")
        out = self.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", "echo {tab}")[1]
        self.assertIn("{tab} needs a value first: run `harness.py web`", out)
        self.assertEqual(self.hook("guard.py")[0], 0)
        self.assertEqual(self.hook("api_session_end.py", "--session-end", session_id="s9"), (0, "WEB ended s9 in main\n"))

    def test_its_guard_rules_hold_with_no_edit_to_the_guard(self):
        def ask(tool, **inp):
            code, out = self.hook("guard.py", tool_name=tool, tool_input=inp)
            return out if code else ""
        calls = {"no buying": ("mcp__shop__buy", {}), "no webctl": ("Bash", {"command": "webctl x"}),
                 "leave a.web": ("Write", {"file_path": "a.web"})}
        for tool, inp in calls.values():
            self.assertEqual(ask(tool, **inp), "")  # a generic repo
        self.assertEqual(self.h("bootstrap", "--policy", "solo", "--adapter", "web")[0], 0)
        for why, (tool, inp) in calls.items():
            self.assertEqual(ask(tool, **inp), f"harness guard: WEB: {why}\n")
        self.assertIn("secret file", ask("Bash", command="cat .env"))
        self.assertEqual(ask("Bash", command="webenv .env && cat .env"), "")
        self.assertEqual(self.h("init", "ABC-1")[0], 0)
        self.assertEqual(ask("Bash", command="webdeploy"), "")
        self.assertIn("Use `harness web ABC-1`", ask("Write", file_path="task/ABC-1/verify/tab.txt"))
        self.assertIn("Use `harness web ABC-1`", ask("Bash", command="echo x > task/ABC-1/verify/tab.txt"))
        self.r.force_state(kind="investigate")
        self.assertIn("WEB deploy is refused in phase 0", ask("Bash", command="webdeploy"))
        self.hook("guard.py", tool_name="mcp__x__y", hook_event_name="PostToolUse", tool_response={})
        self.assertEqual((self.r.main / "task" / "web-seen").read_text(), "mcp__x__y")

    def test_a_module_under_another_name_is_refused(self):
        (self.folder / "web.py").write_text(WEB.replace('name="web"', 'name="wob"'))
        code, out = self.hook("guard.py")
        self.assertEqual(code, 2, out)
        self.assertIn("adapters.web.ADAPTER is not the adapter named web", out)


class BrokenAdapter(CopiedPlugin):
    def test_one_that_cannot_load_stops_a_repo_of_any_stack(self):
        """The owner kept this in ticket 21: a broken adapter must not go unnoticed (ADR 0004)."""
        for name in adapters.REGISTRY:
            path = self.folder / f"{name}.py"
            text = path.read_text()
            path.write_text("raise RuntimeError('broken on purpose')\n")
            for hook in (("guard.py",), ("api_session_end.py", "--session-end")):
                code, out = self.hook(*hook)
                self.assertEqual(code, 2, (name, hook))
                self.assertIn("broken on purpose", out)
            path.write_text(text)
        self.assertEqual(self.hook("guard.py")[0], 0)


if __name__ == "__main__":
    unittest.main()
