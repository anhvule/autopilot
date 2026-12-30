"""The core library stands on its own: siblings import it, and it imports none of them (ADR 0001)."""
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPTS = PLUGIN / "skills" / "build" / "scripts"
ENTRY = (SCRIPTS / "harness.py", PLUGIN / "skills" / "hub" / "scripts" / "hub.py",
         PLUGIN / "autopilot" / "autopilot.py", PLUGIN / "tower" / "tower.py")
CODE = sorted(p for folder in ("skills", "hooks", "autopilot", "tower") for p in (PLUGIN / folder).rglob("*.py")
              if p.name != "selftest.py")
sys.path.insert(0, str(SCRIPTS))
import core  # noqa: E402
import keychain  # noqa: E402
import tracker  # noqa: E402

HANDLE_NAMES = {"Fail", "Usage", "Run", "git", "load_config", "Hub", "h"}  # what the old handles were read for


def python(code: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", code], cwd=SCRIPTS, capture_output=True, text=True)


def found(match) -> list[str]:
    """Where a syntax node matches, as `file:line`, over all the plugin's own code."""
    return [f"{p.relative_to(PLUGIN)}:{node.lineno}" for p in CODE
            for node in ast.walk(ast.parse(p.read_text())) if match(node)]


def strings(node) -> list:
    return [getattr(e, "value", None) for e in node.elts] if isinstance(node, (ast.List, ast.Tuple)) else []


class CoreLibrary(unittest.TestCase):
    def test_core_loads_no_adapter_and_no_sibling_but_the_run_state(self):
        """`run_state` declares the keys of the state file, and imports nothing itself."""
        p = subprocess.run([sys.executable, "-c", "import sys, json; import core; print(json.dumps(sorted(sys.modules)))"],
                           cwd=SCRIPTS, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        loaded = set(json.loads(p.stdout))
        siblings = {f.stem for f in SCRIPTS.glob("*.py")} - {"core", "run_state"}
        self.assertEqual(loaded & siblings, set())
        self.assertFalse([m for m in loaded if m.startswith("adapters")])
        tree = ast.parse((SCRIPTS / "run_state.py").read_text())
        self.assertEqual([ast.unparse(n) for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))],
                         ["from __future__ import annotations"])

    def test_entry_scripts_share_one_interpreter_preamble(self):
        for path in ENTRY:
            text = path.read_text()
            self.assertIn("py311.reexec()", text, path.name)
            self.assertIsNone(re.search(r"spec_from_file_location|sys\.version_info", text), path.name)

    def test_no_module_imports_an_entry_script(self):
        entry = {p.stem for p in ENTRY}

        def imports(node):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            return entry & {name.split(".")[0] for name in names}
        self.assertEqual(found(imports), [])

    def test_no_function_takes_an_entry_script(self):
        """Neither handed over as `sys.modules[__name__]`, nor taken as a parameter its functions are read from."""
        handed = found(lambda n: isinstance(n, ast.Subscript) and ast.unparse(n) == "sys.modules[__name__]")
        self.assertEqual(handed, [])

        def takes(node):
            if not isinstance(node, ast.FunctionDef):
                return False
            untyped = {a.arg for a in [*node.args.args, *node.args.kwonlyargs] if a.annotation is None}
            return any(isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in untyped
                       and n.attr in HANDLE_NAMES for n in ast.walk(node))
        self.assertEqual(found(takes), [])

    def test_the_entry_script_exports_no_core_name(self):
        p = python("import core, harness, json; print(json.dumps([n for n, v in vars(core).items() "
                   "if getattr(v, '__module__', '') == 'core' and hasattr(harness, n)]))")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), [])
        self.assertNotIn("from core import", (SCRIPTS / "harness.py").read_text())

    def test_each_module_loads_on_its_own(self):
        """An import cycle shows only in the module that is loaded first."""
        for path in sorted(SCRIPTS.glob("*.py")):
            p = python(f"import sys; sys.path.insert(0, '../../../hooks'); import {path.stem}")
            self.assertEqual(p.returncode, 0, f"{path.stem}: {p.stderr}")


class SharedHelpers(unittest.TestCase):
    def test_git_dash_c_is_written_once(self):
        self.assertEqual([at.split(":")[0] for at in found(lambda n: strings(n)[:2] == ["git", "-C"])],
                         ["skills/build/scripts/core.py"])

    def test_git_run_reports_the_exit_and_git_raises(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertNotEqual(core.git_run(d, "rev-parse", "HEAD").returncode, 0)
            self.assertEqual(core.git(d, "rev-parse", "HEAD", check=False), "")
            with self.assertRaisesRegex(core.Usage, "rev-parse HEAD failed"):
                core.git(d, "rev-parse", "HEAD")
            core.git(d, "init", "-q")
            blob = core.git_run(d, "hash-object", "-w", "--stdin", input="caf\u00e9").stdout.strip()
            self.assertEqual(core.git_run(d, "cat-file", "blob", blob, text=False).stdout, "caf\u00e9".encode())

    def test_the_keychain_access_and_the_tracker_client_are_written_once(self):
        self.assertEqual({at.split(":")[0] for at in found(lambda n: strings(n)[:1] == ["security"])},
                         {"skills/build/scripts/keychain.py"})
        self.assertEqual({at.split(":")[0] for at in found(lambda n: isinstance(n, ast.Constant) and "/rest/api/" in str(n.value))},
                         {"skills/build/scripts/tracker.py"})

    def test_no_program_asks_for_a_linear_key(self):
        """Jira is the one tracker. The word stays only as a value that old records have."""
        self.assertEqual(found(lambda n: isinstance(n, ast.Constant) and isinstance(n.value, str)
                               and re.search(r"linear_|harness-linear|linear\.app", n.value, re.I)), [])
        self.assertFalse(hasattr(tracker, "Linear"))

    def test_autopilot_uses_the_shared_client(self):
        p = python("import sys; sys.path.insert(0, '../../../autopilot'); import autopilot, tracker; c = autopilot.jira.Jira; "
                   "print(issubclass(c, tracker.Jira), c.ask is tracker.Jira.ask, c.__init__ is tracker.Jira.__init__)")
        self.assertEqual(p.stdout.split(), ["True"] * 3, p.stderr)

    def test_a_token_comes_from_the_caller_then_the_environment_then_the_keychain(self):
        with patch.object(keychain, "secret", side_effect=lambda service: f"stored {service}"):
            with patch.dict(os.environ, {"HARNESS_JIRA_TOKEN": "from-env"}):
                self.assertEqual(tracker.Jira({}, "given").token, "given")
                self.assertEqual(tracker.Jira({}).token, "from-env")
            with patch.dict(os.environ):
                os.environ.pop("HARNESS_JIRA_TOKEN", None)
                self.assertEqual(tracker.Jira({}).token, "stored harness-jira")

    def test_no_security_tool_means_no_secret(self):
        for error in (FileNotFoundError, PermissionError):
            with patch("keychain.subprocess.run", side_effect=error):
                self.assertEqual(keychain.secret("harness-jira"), "")


if __name__ == "__main__":
    unittest.main()
