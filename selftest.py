#!/usr/bin/env python3
"""Run every harness test: `python3 selftest.py`. Run it after every change to the plugin.

`--jobs N` runs each test file in its own process, N at a time, and prints the slowest tests.
Name files to run only those: `python3 selftest.py test_guard autopilot`.
CI runs a part on each of N machines: `--jobs 4 --shard K/N --report FILE`. Then `--total DIR` reads the reports, prints
how many tests ran in all, and fails unless every test file ran once and passed.
"""
import argparse
import compileall
import concurrent.futures
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

root = Path(__file__).resolve().parent
COMPONENTS = ("autopilot", "tower")  # each one's selftest.py shares a file name, so load by path
SLOWEST = 20


def files(tests: Path) -> list[str]:
    names = [p.stem for p in sorted(tests.glob("test*.py"))]
    if tests == root / "tests":
        names += [name for name in COMPONENTS if (root / name / "selftest.py").is_file()]
    return names


def load(tests: Path, names: list[str]) -> unittest.TestSuite:
    if str(tests) not in sys.path:
        sys.path.insert(0, str(tests))
    loader, suite = unittest.defaultTestLoader, unittest.TestSuite()
    for name in names:
        if name in COMPONENTS:
            spec = importlib.util.spec_from_file_location(f"{name}_selftest", root / name / "selftest.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            suite.addTests(loader.loadTestsFromModule(module))
        else:
            suite.addTests(loader.loadTestsFromName(name))
    return suite


class Timed(unittest.TextTestResult):
    """The usual result, plus how long each test took."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.took: list[tuple[float, str]] = []

    def startTest(self, test):
        self._began = time.monotonic()
        super().startTest(test)

    def stopTest(self, test):
        self.took.append((time.monotonic() - self._began, test.id()))
        super().stopTest(test)


def run_here(tests: Path, names: list[str], timings: str) -> int:
    result = unittest.TextTestRunner(verbosity=1, resultclass=Timed).run(load(tests, names))
    if timings:
        Path(timings).write_text(json.dumps(result.took))
    return 0 if result.wasSuccessful() else 1


def job_env(home: Path, slot: int = 0) -> dict:
    """A home, a temp folder and a port range of its own, so two files never share a lock, a state file or a port.

    The ranges stay below the ports a system hands out by itself. Each has 50 server ports, then 50 inspector ports.
    """
    env = dict(os.environ)
    gitconfig = Path.home() / ".gitconfig"
    if "GIT_CONFIG_GLOBAL" not in env and gitconfig.is_file():
        env["GIT_CONFIG_GLOBAL"] = str(gitconfig)
    (home / "tmp").mkdir(parents=True)
    env.update(HOME=str(home), TMPDIR=str(home / "tmp"))
    env.update(HARNESS_API_BASE_PORT=str(20000 + 100 * slot), HARNESS_API_BASE_INSPECTOR=str(20050 + 100 * slot))
    env.pop("HARNESS_HOME", None)
    return env


def run_job(tests: Path, name: str, scratch: Path, slot: int) -> dict:
    home, timings = scratch / name, scratch / f"{name}.json"
    began = time.monotonic()
    p = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--tests", str(tests),
                        "--timings", str(timings), name],
                       env=job_env(home, slot), cwd=root, capture_output=True, text=True)
    took = json.loads(timings.read_text()) if timings.is_file() else []
    return {"name": name, "code": p.returncode, "out": p.stdout + p.stderr,
            "seconds": time.monotonic() - began, "took": took}


def biggest_first(tests: Path, names: list[str]) -> list[tuple[int, str]]:
    def size(name):
        path = root / name / "selftest.py" if name in COMPONENTS else tests / f"{name}.py"
        return path.stat().st_size

    return sorted(((size(name), name) for name in names), reverse=True)


def shards(tests: Path, names: list[str], n: int) -> list[list[str]]:
    """The files in n parts of about the same size, the same on every machine that has the same files."""
    parts: list[list[str]] = [[] for _ in range(n)]
    sizes = [0] * n
    for size, name in biggest_first(tests, names):
        least = sizes.index(min(sizes))
        parts[least].append(name)
        sizes[least] += size
    return parts


def total(tests: Path, folder: Path) -> int:
    """Whether the shards' reports together are every test file, each once and passed."""
    ran: dict[str, int] = {}
    problems, reports = [], sorted(folder.rglob("*.json"))
    for path in reports:
        report = json.loads(path.read_text())
        problems += [f"{name} ran more than once" for name in report["ran"] if name in ran]
        problems += [f"FAILED {name}" for name in report["failed"]]
        ran.update(report["ran"])
        print(f"{path.stem}: {sum(report['ran'].values())} tests in {len(report['ran'])} files")
    known = files(tests)
    problems += [f"{name} ran no test" for name, tests_ran in ran.items() if not tests_ran]
    problems += [f"no shard ran {name}" for name in known if name not in ran]
    problems += [f"{name} is no test file here" for name in ran if name not in known]
    print(f"\nRan {sum(ran.values())} tests in {len(ran)} files over {len(reports)} shards")
    print("\n".join(problems) or "OK")
    return 1 if problems else 0


def run_jobs(tests: Path, names: list[str], jobs: int, report: str = "") -> int:
    """Each file in its own process. Fails when any file fails, or ends without reporting."""
    began, failed, took, ran = time.monotonic(), [], [], {}
    with tempfile.TemporaryDirectory(prefix="harness-selftest-") as scratch, \
            concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        # The biggest files first, so a long one never starts last.
        waiting = [pool.submit(run_job, tests, name, Path(scratch).resolve(), slot)
                   for slot, (_, name) in enumerate(biggest_first(tests, names))]
        for future in concurrent.futures.as_completed(waiting):
            job = future.result()
            took += [tuple(row) for row in job["took"]]
            ran[job["name"]] = len(job["took"])
            ok = job["code"] == 0 and bool(job["took"])
            print(f"{'PASS' if ok else 'FAIL'} {job['name']} {len(job['took'])} tests {job['seconds']:.1f}s", flush=True)
            if not ok:
                failed.append(job["name"])
                print(job["out"] or "it ran no test", flush=True)
            else:  # a passing file's output is dropped, except what it measured
                for line in job["out"].splitlines():
                    if line.startswith("HOOK TIME"):
                        print(f"  {line}", flush=True)
    print(f"\nSLOWEST {min(SLOWEST, len(took))}")
    for seconds, test in sorted(took, reverse=True)[:SLOWEST]:
        print(f"  {seconds:6.2f}s {test}")
    print(f"\nRan {len(took)} tests in {time.monotonic() - began:.1f}s with {jobs} jobs")
    print(f"FAILED {', '.join(sorted(failed))}" if failed else "OK")
    if report:
        Path(report).write_text(json.dumps({"ran": ran, "failed": sorted(failed)}))
    return 1 if failed else 0


def compile_plugin() -> None:
    """The tests start the plugin's scripts thousands of times. With PYTHONDONTWRITEBYTECODE, as in CI, each start
    would compile every module again."""
    for part in ("autopilot", "hooks", "skills", "tests", "tower"):
        compileall.compile_dir(str(root / part), quiet=2)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("names", nargs="*", help="test files to run, without .py (default: all)")
    p.add_argument("--jobs", type=int, default=0, metavar="N", help="run test files in N processes at a time")
    p.add_argument("--shard", default="", metavar="K/N", help="run only part K of N; needs --jobs")
    p.add_argument("--report", default="", metavar="FILE", help="write which files ran, for --total; needs --jobs")
    p.add_argument("--total", default="", metavar="DIR", help="run nothing; check the reports of all shards")
    p.add_argument("--tests", default=str(root / "tests"), help=argparse.SUPPRESS)
    p.add_argument("--timings", default="", help=argparse.SUPPRESS)
    a = p.parse_args()
    tests = Path(a.tests).resolve()
    known = files(tests)
    unknown = [name for name in a.names if name not in known]
    if unknown:
        p.error(f"no test file {', '.join(unknown)} (one of {', '.join(known)})")
    if a.total:
        return total(tests, Path(a.total))
    names = a.names or known
    if a.jobs < 0:
        p.error("--jobs takes a positive number")
    if (a.shard or a.report) and not a.jobs:
        p.error("--shard and --report need --jobs")
    if a.shard:
        k, _, n = a.shard.partition("/")
        if a.names or not (k.isdecimal() and n.isdecimal() and 1 <= int(k) <= int(n) <= len(known)):
            p.error(f"--shard takes K/N, K from 1 to N and N up to the {len(known)} test files, and no file names")
        names = shards(tests, known, int(n))[int(k) - 1]
    if not a.timings:  # a job's own process: the one that started it has done this
        compile_plugin()
    return run_jobs(tests, names, a.jobs, a.report) if a.jobs else run_here(tests, names, a.timings)


if __name__ == "__main__":
    sys.exit(main())
