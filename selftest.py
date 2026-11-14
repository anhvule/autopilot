#!/usr/bin/env python3
"""Run every harness test: `python3 selftest.py`. Run it after every change to the plugin."""
import importlib.util
import sys
import unittest
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root / "tests"))
loader = unittest.defaultTestLoader
suite = unittest.TestSuite([loader.discover(str(root / "tests"))])
for name in ("autopilot", "tower"):  # each component's selftest.py shares a file name, so load by path
    spec = importlib.util.spec_from_file_location(f"{name}_selftest", root / name / "selftest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    suite.addTests(loader.loadTestsFromModule(module))
result = unittest.TextTestRunner(verbosity=1).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
