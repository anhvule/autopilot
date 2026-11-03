#!/usr/bin/env python3
"""Run every harness test: `python3 selftest.py`. Run it after every change to the plugin."""
import sys
import unittest
from pathlib import Path

tests = Path(__file__).resolve().parent / "tests"
sys.path.insert(0, str(tests))
result = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.discover(str(tests)))
sys.exit(0 if result.wasSuccessful() else 1)
