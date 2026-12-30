"""The hook is cheap where it has nothing to do, and refuses the same calls as before (gate integrity ticket 17)."""
import json
import os
import random
import shlex
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from support import AS_OLD_PYTHON, GIT_ENV, GUARD, HOOKS, LAUNCH, PLUGIN, Repo, fake_python_bin

sys.path[:0] = [str(HOOKS), str(PLUGIN / "skills" / "build" / "scripts"), str(PLUGIN / "tower")]
import core  # noqa: E402
import fast_path  # noqa: E402
import markers  # noqa: E402

NETWORK = {"socket", "_socket", "ssl", "_ssl", "http", "http.client", "urllib.request", "asyncio", "ftplib", "smtplib"}
TARGET_MS = 40  # printed beside the median, never a reason to fail: a busy runner is not a fault in the code

# Runs the launcher and writes down every module it loaded and every program it started.
TRACE = """
import atexit, json, os, runpy, sys
starts = []
def seen(event, args):
    if event in ("subprocess.Popen", "os.exec", "os.posix_spawn", "os.fork", "os.system"):
        starts.append([event, [str(a) for a in args[1]] if len(args) > 1 and args[1] else []])
def report():
    loaded = {name: getattr(module, "__file__", None) or "" for name, module in list(sys.modules.items())}
    with open(os.environ["TRACE_OUT"], "w") as f:
        json.dump({"starts": starts, "loaded": loaded}, f)
sys.addaudithook(seen)
atexit.register(report)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


class Hook(unittest.TestCase):
    """A repo with no harness in it, one with, and a session whose stale-plugin check is behind it."""

    @classmethod
    def setUpClass(cls):
        cls.r = Repo()
        cls.addClassCleanup(cls.r.close)
        cls.tmp = Path(cls.r.tmp.name).resolve()
        cls.plain = cls.tmp / "plain"
        cls.git("init", "-q", "-b", "main", str(cls.plain))
        (cls.plain / "a.txt").write_text("hi\n")
        (cls.plain / "sub").mkdir()
        cls.git("-C", str(cls.plain), "add", "a.txt")
        cls.git("-C", str(cls.plain), "commit", "-q", "-m", "a")
        cls.env = {**cls.r.env, "HOME": str(cls.tmp / "user")}
        cls.env.pop("HARNESS_TOWER", None)
        cls.hook("Read", {"file_path": "a.txt"})  # the session's first call does the stale-plugin check

    @classmethod
    def git(cls, *args):
        subprocess.run(["git", "-c", "protocol.file.allow=always", *args], env={**os.environ, **GIT_ENV}, check=True,
                       capture_output=True)

    @classmethod
    def event(cls, tool, inp, cwd=None, session="s1", **more):
        return json.dumps({"tool_name": tool, "tool_input": inp, "cwd": str(cwd or cls.plain), "session_id": session,
                           "hook_event_name": "PreToolUse", **more})

    @classmethod
    def hook(cls, tool, inp, cwd=None, env=None, how=("-I",), **more):
        return subprocess.run([sys.executable, *how, str(LAUNCH), str(GUARD)], input=cls.event(tool, inp, cwd, **more),
                              env={**cls.env, **(env or {})}, capture_output=True, text=True, cwd=cls.tmp)

    def traced(self, tool, inp, cwd=None, env=None, code=0, **more):
        out = self.tmp / "trace.json"
        p = self.hook(tool, inp, cwd, {**(env or {}), "TRACE_OUT": str(out)}, ("-I", "-c", TRACE), **more)
        self.assertEqual(p.returncode, code, p.stderr)
        return json.loads(out.read_text())

    def fast(self, tool, inp, cwd=None, env=None, **more):
        """True when the call was answered without the harness."""
        return "core" not in self.traced(tool, inp, cwd, env, **more)["loaded"]


class FastPath(Hook):
    CALLS = (("Read", {"file_path": "a.txt"}), ("Edit", {"file_path": "a.txt", "old_string": ".env", "new_string": "x"}),
             ("Bash", {"command": "ls -la && git status"}), ("Glob", {"pattern": "**/*.py"}),
             ("WebFetch", {"url": "https://example.com"}), ("mcp__linear__save_issue", {"title": "x"}))

    def test_it_loads_no_harness_adapter_or_network_module_and_starts_no_program(self):
        for tool, inp in self.CALLS:
            seen = self.traced(tool, inp)
            ours = {Path(f).name for f in seen["loaded"].values() if f.startswith(str(PLUGIN))}
            self.assertLessEqual(ours, {"launch.py", "guard.py", "fast_path.py"}, tool)
            self.assertEqual(NETWORK & set(seen["loaded"]), set(), tool)
            self.assertEqual(seen["starts"], [], tool)

    def test_the_trace_would_see_the_harness_and_a_program(self):
        seen = self.traced("Read", {"file_path": "README.md"}, self.r.main)
        self.assertIn("core", seen["loaded"])
        self.assertTrue(seen["starts"])

    def test_the_full_guard_does_not_load_the_command_line_parser(self):
        self.assertNotIn("argparse", self.traced("Read", {"file_path": "README.md"}, self.r.main)["loaded"])

    def test_a_call_after_the_tool_is_fast_too(self):
        self.assertTrue(self.fast("mcp__linear__get_issue", {}, hook_event_name="PostToolUse", tool_response="x"))

    def test_grep_of_a_folder_takes_one_git_to_list_it(self):
        seen = self.traced("Grep", {"pattern": "x"})
        self.assertNotIn("core", seen["loaded"])
        self.assertEqual([(args[0], args[1]) for _event, args in seen["starts"]], [("git", "ls-files")])
        self.assertEqual(self.traced("Grep", {"pattern": "x", "path": "a.txt"})["starts"], [])

    def test_the_stale_plugin_check_runs_once_per_session_when_there_is_nothing_to_say(self):
        nowhere = self.tmp / "not-a-checkout"
        nowhere.mkdir()
        env = {"HARNESS_PLUGIN_ROOT": str(nowhere)}
        self.assertFalse(self.fast("Read", {"file_path": "a.txt"}, env=env, session="quiet"))
        self.assertTrue(self.fast("Read", {"file_path": "a.txt"}, env=env, session="quiet"))
        self.assertFalse(self.fast("Read", {"file_path": "a.txt"}, env=env, session="another"))

    def test_an_event_it_cannot_read_goes_to_the_full_guard(self):
        for event in (b"", b"x", b"\xff\xfe{", b"[]", b"{}", b'{"tool_name": 1}', b'{"tool_name": "Read", "tool_input": "x"}'):
            p = subprocess.run([sys.executable, "-I", str(LAUNCH), str(GUARD)], input=event, env=self.env, capture_output=True)
            self.assertEqual(p.returncode, 2, event)
        self.assertEqual(self.hook("Read", {"file_path": [".env"]}).returncode, 2)
        self.assertEqual(self.hook("Bash", {"command": ["cat", ".env"]}).returncode, 2)

    def test_a_guard_that_cannot_be_compiled_refuses(self):
        broken = self.tmp / "broken.py"
        for text in ("def (", "raise RuntimeError('x')"):
            broken.write_text(text)
            for flags in ((), ("--session-end",)):
                p = subprocess.run([sys.executable, "-I", str(LAUNCH), *flags, str(broken)], env=self.env, capture_output=True)
                self.assertEqual(p.returncode, 2, (text, flags, p.stderr))


class HarnessRepos(Hook):
    """Every way to be in a harness repo reaches the full guard."""

    def seen(self, cwd, env=None):
        self.assertFalse(self.fast("Read", {"file_path": "x"}, cwd, env), cwd)

    def test_a_folder_a_link_and_a_git_folder_of_the_repo(self):
        (self.r.main / "src" / "deep").mkdir(parents=True)
        link = self.tmp / "link"
        link.symlink_to(self.r.main / "src")
        for cwd in (self.r.main, self.r.main / "src" / "deep", link, self.r.main / ".git"):
            self.seen(cwd)

    def test_a_worktree_that_lies_elsewhere(self):
        away = self.tmp / "away"
        self.git("-C", str(self.r.main), "worktree", "add", "-q", "--detach", str(away))
        self.git("-C", str(away), "rm", "-q", "-r", ".harness")  # so only git's own link leads to the harness
        (away / "in").mkdir()
        self.seen(away / "in")

    def test_a_repo_with_a_run_and_no_config(self):
        repo = self.tmp / "runs"
        self.git("init", "-q", str(repo))
        (repo / "task" / "ABC-1").mkdir(parents=True)
        self.assertTrue(self.fast("Read", {"file_path": "x"}, repo))
        (repo / "task" / "ABC-1" / "state.yaml").write_text("status: building\n")
        self.seen(repo)

    def test_a_repo_whose_git_folder_is_elsewhere(self):
        home = self.tmp / "gitdirs"
        (home / ".harness").mkdir(parents=True)
        (home / ".harness" / "config.toml").write_text("")
        self.git("init", "-q", "--separate-git-dir", str(home / "x.git"), str(self.tmp / "separate"))
        self.seen(self.tmp / "separate")

    def test_an_environment_that_points_git_somewhere_else(self):
        self.seen(self.plain, {"GIT_DIR": str(self.r.main / ".git")})

    def test_answering_for_the_owner_is_judged_as_owner_token_is_in_and_outside_a_harness_repo(self):
        for line in ("harness.py owner-token ABC-1 clear", "autopilot.py answer ABC-1 --question x --via roci",
                     "autopilot.py start ABC-2"):
            said = [self.hook("Bash", {"command": f"python3 {line}"}, cwd).returncode for cwd in (self.r.main, self.plain)]
            self.assertEqual(said, [2, 0], line)

    def test_a_tower_session(self):
        self.assertEqual(self.hook("Write", {"file_path": "x"}, env={"HARNESS_TOWER": "1"}).returncode, 2)
        there = self.tmp / "tower"
        there.mkdir()
        (there / fast_path.TOWER_MARKER).write_text("")
        self.assertEqual(self.hook("Write", {"file_path": "x"}, there).returncode, 2)
        self.assertEqual(fast_path.TOWER_MARKER, markers.TOWER_SESSION_MARKER)


class Secrets(Hook):
    def test_every_secret_name_has_a_hint(self):
        for glob in core.SECRET_GLOBS:
            self.assertTrue(fast_path._hinted(glob.replace("*", "")), glob)

    def test_they_are_refused_outside_a_harness_repo(self):
        for tool, inp in (("Read", {"file_path": "/x/.env"}), ("Edit", {"file_path": "k.pem"}), ("Glob", {"path": ".", "glob": "*.key"}),
                          ("NotebookEdit", {"notebook_path": "secrets.ipynb"}), ("Bash", {"command": "cat .env"}),
                          ("Bash", {"command": "source .e\"nv\""}), ("Bash", {"command": "source .e\\nv"}),
                          ("Bash", {"command": "env -S 'cat -- id_rsa'"}),
                          ("Bash", {"command": "git show HEAD:.env"}), ("Bash", {"command": "sh -c 'source .env'"})):
            p = self.hook(tool, inp)
            self.assertEqual(p.returncode, 2, (inp, p.stderr))
            self.assertIn("secret", p.stderr, inp)

    def test_grep_of_a_folder_that_holds_one(self):
        for name, start in (("tracked", True), ("no-repo", False)):
            folder = self.tmp / name
            folder.mkdir()
            if start:
                self.git("init", "-q", str(folder))
            self.assertEqual(self.hook("Grep", {"pattern": "x"}, folder).returncode, 0)
            (folder / ".env").write_text("A=1\n")
            self.assertEqual(self.hook("Grep", {"pattern": "x"}, folder).returncode, 2, name)
            self.assertEqual(self.hook("Grep", {"pattern": "x", "path": str(folder)}).returncode, 2, name)

    def test_whatever_the_full_guard_refuses_the_fast_path_leaves_to_it(self):
        """Random shell lines, each asked of both. The seed is fixed, so a failure repeats."""
        spec = {"__name__": "guard", "__file__": str(GUARD)}
        exec(compile(GUARD.read_text(), str(GUARD), "exec"), spec)
        pick = random.Random(17)
        readers = ("cat", "source", ".", "head -5", "<", "git show", "git diff HEAD --", "python3 -c", "bash -c", "env -S",
                   "sudo cat", "X=1 source", "grep x", "node -e", "echo")
        names = (".env", ".env.local", "id_rsa", "k.pem", "secrets.yml", ".env.example", "a.txt", "HEAD:.env", "dir/x.key", "$F")
        saved = os.environ.copy(), sys.stderr, sys.path[:]
        os.environ.update(HOME=self.env["HOME"])
        refused = 0
        try:
            sys.stderr = open(os.devnull, "w")
            for _ in range(400):
                parts = []
                for _ in range(pick.randint(1, 3)):
                    name = "".join(pick.choice(("", "", "", "", "", '"', "'", "\\", "\\\n", "$'")) + c for c in pick.choice(names))
                    quote = pick.choice(("", "", "'", '"'))
                    parts.append(f"{pick.choice(readers)} {quote}{name}{quote}")
                raw = self.event("Bash", {"command": pick.choice((" && ", " | ", "; ", "\n")).join(parts)}).encode()
                try:
                    spec["_run"](raw)
                except SystemExit as stop:
                    if stop.code == 2:
                        refused += 1
                        self.assertFalse(fast_path.nothing_to_check(raw), raw)
        finally:
            sys.stderr.close()
            os.environ.clear()
            os.environ.update(saved[0])
            sys.stderr, sys.path[:] = saved[1], saved[2]
        self.assertGreater(refused, 50)


class InterpreterCache(Hook):
    """A `python3` older than 3.11 starts the hook, as on a Mac that has nothing newer under that name."""

    def setUp(self):
        self.bin = Path(tempfile.mkdtemp(dir=self.tmp))
        self.probes = self.bin / "probes.log"
        self.cache = self.bin / "home" / "interpreter"
        fake_python_bin(self.bin, "python3", version="3.9")

    def python(self, name="python3.12", says="", folder=None):
        """A real Python under `name` that logs each version probe. `says` makes it answer and act as an old one."""
        act = " ".join(shlex.quote(a) for a in AS_OLD_PYTHON) if says else ""
        probe = f"echo {says}" if says else f"exec {shlex.quote(sys.executable)} \"$@\""
        path = (folder or self.bin) / name
        path.write_text(f"#!/bin/sh\ncase \"$*\" in\n  *version_info\\[*) echo {name} >> {shlex.quote(str(self.probes))}; {probe}; exit;;\n"
                        f"esac\n[ \"$1\" = -I ] && shift\nexec {shlex.quote(sys.executable)} {act or '-I'} \"$@\"\n")
        path.chmod(0o755)
        return path

    def read(self, name, path=None):
        env = {"PATH": os.pathsep.join([str(path or self.bin), "/usr/bin", "/bin"]), "HARNESS_HOME": str(self.cache.parent)}
        if path is None:  # hide the machine's own newer Pythons, and keep its git
            tools = self.bin / "tools"
            tools.mkdir(exist_ok=True)
            if not (tools / "git").exists():
                (tools / "git").symlink_to(__import__("shutil").which("git"))
            env["PATH"] = os.pathsep.join([str(self.bin), str(tools)])
        return self.hook("Read", {"file_path": name}, env=env, how=AS_OLD_PYTHON)

    def probed(self):
        lines = self.probes.read_text().split() if self.probes.exists() else []
        self.probes.unlink(missing_ok=True)
        return lines

    def works(self):
        self.assertEqual(self.read("a.txt").returncode, 0)
        p = self.read("/x/.env")
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("secret file", p.stderr)

    def test_a_hit_starts_no_version_probe(self):
        found = self.python()
        self.assertEqual(self.read("a.txt").returncode, 0)
        self.assertEqual(self.probed(), ["python3.12"])
        self.assertEqual(self.cache.read_text().split("\n")[0], str(found))
        self.works()
        self.assertEqual(self.probed(), [])

    def test_a_changed_or_removed_interpreter_is_looked_up_again(self):
        found = self.python()
        self.works()
        self.probed()
        os.utime(found, ns=(1, 1))
        self.works()
        self.assertEqual(self.probed(), ["python3.12"])
        found.unlink()
        self.python("python3.11")
        self.works()
        self.assertEqual(self.probed(), ["python3.11"])
        (self.bin / "python3.11").unlink()
        p = self.read("a.txt")
        self.assertEqual(p.returncode, 2)
        self.assertIn("Python 3.11+ not found", p.stderr)

    def test_a_cache_it_cannot_read_falls_back(self):
        self.python()
        self.cache.parent.mkdir()
        for spoil in (lambda: self.cache.write_bytes(b"\xff\x00\xff"), lambda: self.cache.write_text(""),
                      lambda: self.cache.write_text("nonsense"), lambda: self.cache.mkdir()):
            self.cache.unlink(missing_ok=True)
            spoil()
            self.works()
            self.assertIn("python3.12", self.probed())

    def test_an_edited_cache_cannot_name_a_program_that_lets_everything_through(self):
        self.python()
        fake = self.bin / "elsewhere" / "python3.13"
        fake.parent.mkdir()
        fake.write_text("#!/bin/sh\nexit 0\n")
        fake.chmod(0o755)
        self.cache.parent.mkdir()
        st = fake.stat()
        self.cache.write_text(f"{fake}\n{st.st_mtime_ns} {st.st_size} {st.st_ino}\n")
        self.works()
        self.assertEqual(self.cache.read_text().split("\n")[0], str(self.bin / "python3.12"))

    def test_an_edited_cache_that_names_an_old_python_is_looked_up_again(self):
        old, _new = self.python("python3.13", says="3.9"), self.python()
        self.cache.parent.mkdir()
        st = old.stat()
        self.cache.write_text(f"{old}\n{st.st_mtime_ns} {st.st_size} {st.st_ino}\n")
        self.works()
        self.assertEqual(self.cache.read_text().split("\n")[0], str(self.bin / "python3.12"))

    def test_one_that_turns_out_old_after_the_full_lookup_refuses(self):
        liar = self.python("python3.13", says="3.13")  # says 3.13 when asked, and runs as 3.9
        p = self.read("a.txt")
        self.assertEqual(p.returncode, 2, liar)
        self.assertIn("Python 3.11+ not found", p.stderr)

    def test_a_python_only_uv_knows_is_not_cached(self):
        away = self.bin / "uv-pythons"
        away.mkdir()
        found = self.python("python3.12", folder=away)
        uv = self.bin / "uv"
        uv.write_text(f"#!/bin/sh\necho {shlex.quote(str(found))}\n")
        uv.chmod(0o755)
        self.works()
        self.assertFalse(self.cache.exists())

    def test_a_new_enough_python3_runs_the_guard_itself(self):
        self.assertEqual(self.traced("Read", {"file_path": "a.txt"}, env={"HARNESS_HOME": str(self.cache.parent)})["starts"], [])
        self.assertFalse(self.cache.exists())


class HookTime(Hook):
    def test_print_the_median(self):
        """Printed and not judged: the owner decided that only loaded modules and started programs fail CI."""
        for where, cwd in (("fast path", self.plain), ("harness repo", self.r.main)):
            took = []
            for _ in range(23):
                began = time.perf_counter()
                self.assertEqual(self.hook("Bash", {"command": "ls"}, cwd).returncode, 0)
                took.append((time.perf_counter() - began) * 1000)
            goal = f" (target under {TARGET_MS} ms)" if cwd == self.plain else ""
            print(f"\nHOOK TIME {where}: median {statistics.median(took[3:]):.1f} ms over 20 calls{goal}", flush=True)


if __name__ == "__main__":
    unittest.main()
