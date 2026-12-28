"""Entry scripts re-exec under Python 3.11+ (JAC-6 gap closure ticket 01).

Runnable on Python 3.9: `/usr/bin/python3 tests/test_entry_launcher.py`.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
HOOKS = PLUGIN / "hooks"
LAUNCH = HOOKS / "launch.py"
FINDER = HOOKS / "py311.py"
GUARD = HOOKS / "guard.py"
ADR = PLUGIN / "docs" / "adr" / "0004-hooks-fail-closed-on-old-python.md"
SCRIPTS = (
    PLUGIN / "skills" / "build" / "scripts" / "harness.py",
    PLUGIN / "skills" / "hub" / "scripts" / "hub.py",
    PLUGIN / "autopilot" / "autopilot.py",
    PLUGIN / "tower" / "tower.py",
)


def _version(exe):
    try:
        out = subprocess.check_output(
            [exe, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
            stderr=subprocess.DEVNULL,
            universal_newlines=True,
        )
        major, minor = out.strip().split(".")
        return int(major), int(minor)
    except (OSError, subprocess.CalledProcessError, ValueError):
        return None


def old_python():
    """An interpreter older than 3.11, preferring /usr/bin/python3 when it is one."""
    if sys.version_info < (3, 11):
        return sys.executable
    candidates = ["/usr/bin/python3"]
    for name in ("python3.9", "python3.10"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    candidates.append(os.path.expanduser("~/.local/bin/python3.9"))
    candidates.append(os.path.expanduser("~/.local/bin/python3.10"))
    seen = set()
    for path in candidates:
        if not path or path in seen or not os.path.isfile(path):
            continue
        seen.add(path)
        ver = _version(path)
        if ver and ver < (3, 11):
            return path
    raise AssertionError("no Python older than 3.11; the launcher test needs one")


def _env(path):
    env = dict(os.environ)
    env["PATH"] = path
    env["HARNESS_HOME"] = os.path.join(tempfile.gettempdir(), "harness-launcher-test")  # never the owner's cache
    for key in list(env):
        if key.startswith("HARNESS_PY"):
            env.pop(key)
    return env


class EntryScriptLauncher(unittest.TestCase):
    def setUp(self):
        self.old = old_python()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bin = Path(self.tmp.name)

    def run_py(self, exe, args, path, stdin="", timeout=15):
        try:
            return subprocess.run(
                [exe, *args],
                env=_env(path),
                input=stdin,
                capture_output=True,
                universal_newlines=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            self.fail("timed out (re-exec loop?)\nstdout=%r\nstderr=%r" % (exc.stdout, exc.stderr))

    def test_finder_and_entry_scripts_compile_on_old_python(self):
        files = [LAUNCH, FINDER, *SCRIPTS]
        for path in files:
            proc = subprocess.run(
                [self.old, "-m", "py_compile", str(path)],
                capture_output=True,
                universal_newlines=True,
            )
            self.assertEqual(proc.returncode, 0, "%s\n%s" % (path, proc.stderr))

    def test_help_reexecs_when_python3_is_old(self):
        path = os.pathsep.join(["/usr/bin", "/bin", os.environ.get("PATH", "")])
        for script in SCRIPTS:
            proc = self.run_py(self.old, [str(script), "--help"], path)
            self.assertEqual(proc.returncode, 0, "%s\n%s" % (script.name, proc.stderr))
            self.assertIn("usage", proc.stdout.lower(), script.name)
            self.assertNotIn("Traceback", proc.stderr, script.name)
            self.assertNotIn("tomllib", proc.stderr, script.name)

    def test_missing_interpreter_is_one_line_and_names_the_search(self):
        for script in SCRIPTS:
            proc = self.run_py(self.old, [str(script), "--help"], str(self.bin))
            self.assertEqual(proc.returncode, 2, "%s\n%s\n%s" % (script.name, proc.stdout, proc.stderr))
            self.assertNotIn("Traceback", proc.stdout + proc.stderr, script.name)
            lines = [line for line in proc.stderr.splitlines() if line.strip()]
            self.assertEqual(len(lines), 1, proc.stderr)
            line = lines[0]
            for name in ("python3.13", "python3.12", "python3.11", "python3", "uv"):
                self.assertIn(name, line, script.name)
            self.assertIn("install", line.lower(), script.name)

    def test_hook_launcher_uses_the_same_not_found_line(self):
        entry = self.run_py(self.old, [str(SCRIPTS[0]), "--help"], str(self.bin))
        hook = self.run_py(self.old, ["-I", str(LAUNCH), str(GUARD)], str(self.bin))
        self.assertEqual(hook.returncode, 2, hook.stderr)
        entry_lines = [line for line in entry.stderr.splitlines() if line.strip()]
        hook_lines = [line for line in hook.stderr.splitlines() if line.strip()]
        self.assertEqual(hook_lines, entry_lines)
        self.assertEqual(len(hook_lines), 1, hook.stderr)

    def test_reexec_keeps_arguments_and_exit_code(self):
        path = os.pathsep.join(["/usr/bin", "/bin", os.environ.get("PATH", "")])
        proc = self.run_py(self.old, [str(SCRIPTS[0]), "not-a-command"], path)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("not-a-command", proc.stderr)
        self.assertNotIn("tomllib", proc.stderr)

    def test_reexec_keeps_stdin_arguments_and_exit_code(self):
        path = os.pathsep.join(["/usr/bin", "/bin", os.environ.get("PATH", "")])
        script = self.bin / "echo_stdio.py"
        script.write_text(
            "import importlib.util, os, sys\n"
            "spec = importlib.util.spec_from_file_location('_harness_py311', os.environ['PY311'])\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "mod.reexec()\n"
            "sys.stdout.write('ARGV %s\\n' % '|'.join(sys.argv[1:]))\n"
            "sys.stdout.write('STDIN %s' % sys.stdin.read())\n"
            "raise SystemExit(int(sys.argv[2]))\n"
        )
        env_path = path
        proc = subprocess.run(
            [self.old, str(script), "kept-arg", "7"],
            env={**_env(env_path), "PY311": str(FINDER)},
            input="from-parent\n",
            capture_output=True,
            universal_newlines=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 7, proc.stderr)
        self.assertIn("ARGV kept-arg|7", proc.stdout)
        self.assertIn("STDIN from-parent\n", proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)

    def test_reexec_does_not_loop(self):
        log = self.bin / "calls"
        fake = self.bin / "python3.12"
        fake.write_text(
            "#!/bin/sh\n"
            "printf '%%s\\n' \"$*\" >> '%s'\n"
            "if [ \"$1\" = \"-c\" ]; then\n"
            "  echo 3.12\n"
            "  exit 0\n"
            "fi\n"
            "exec '%s' \"$@\"\n" % (log, self.old)
        )
        fake.chmod(0o755)
        proc = self.run_py(self.old, [str(SCRIPTS[0]), "--help"], str(self.bin), timeout=5)
        calls = log.read_text().splitlines() if log.exists() else []
        script_calls = [line for line in calls if not line.startswith("-c ")]
        self.assertEqual(len(script_calls), 1, "calls=%r\nstderr=%s" % (calls, proc.stderr))
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("Python 3.11", proc.stderr)

    def test_reexec_does_not_leave_the_guard_on_children(self):
        path = os.pathsep.join(["/usr/bin", "/bin", os.environ.get("PATH", "")])
        child = self.bin / "child.py"
        parent = self.bin / "parent.py"
        child.write_text(
            "import importlib.util, os, sys\n"
            "spec = importlib.util.spec_from_file_location('_harness_py311', os.environ['PY311'])\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "mod.reexec()\n"
            "sys.stdout.write('%d.%d\\n' % sys.version_info[:2])\n"
        )
        parent.write_text(
            "import importlib.util, os, subprocess, sys\n"
            "spec = importlib.util.spec_from_file_location('_harness_py311', os.environ['PY311'])\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "mod.reexec()\n"
            "proc = subprocess.run([os.environ['OLD'], os.environ['CHILD']],\n"
            "                      capture_output=True, universal_newlines=True)\n"
            "sys.stdout.write(proc.stdout)\n"
            "sys.stderr.write(proc.stderr)\n"
            "raise SystemExit(proc.returncode)\n"
        )
        env = _env(path)
        env["PY311"] = str(FINDER)
        env["OLD"] = self.old
        env["CHILD"] = str(child)
        proc = subprocess.run(
            [self.old, str(parent)],
            env=env,
            capture_output=True,
            universal_newlines=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        major = int(proc.stdout.strip().split(".", 1)[0])
        minor = int(proc.stdout.strip().split(".", 1)[1])
        self.assertGreaterEqual((major, minor), (3, 11), proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)

    def test_hook_launcher_without_finder_fails_closed(self):
        lone = self.bin / "launch.py"
        lone.write_text(LAUNCH.read_text())
        proc = self.run_py(self.old, ["-I", str(lone), str(GUARD)], str(self.bin))
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertNotIn("Traceback", proc.stdout + proc.stderr)
        self.assertIn("Python 3.11", proc.stderr)
        session = self.run_py(self.old, ["-I", str(lone), "--session-end", str(GUARD)], str(self.bin))
        self.assertEqual(session.returncode, 0, session.stderr)
        self.assertNotIn("Traceback", session.stdout + session.stderr)
        self.assertIn("Python 3.11", session.stderr)

    def test_adr_0004_notes_entry_scripts(self):
        text = ADR.read_text().lower()
        self.assertIn("entry script", text)
        self.assertIn("3.11", text)

    def test_launcher_test_runs_under_usr_bin_python3(self):
        usr = "/usr/bin/python3"
        if os.environ.get("HARNESS_LAUNCHER_TEST_CHILD"):
            return
        if os.path.isfile(usr) and os.path.realpath(sys.executable) == os.path.realpath(usr):
            return
        env = dict(os.environ)
        env["HARNESS_LAUNCHER_TEST_CHILD"] = "1"
        proc = subprocess.run(
            [usr, str(Path(__file__).resolve())],
            env=env,
            capture_output=True,
            universal_newlines=True,
            timeout=120,
            cwd=str(PLUGIN),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)


if __name__ == "__main__":
    unittest.main()
