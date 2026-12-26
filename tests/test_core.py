"""The core library stands on its own: siblings import it, and it imports none of them (ADR 0001)."""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPTS = PLUGIN / "skills" / "build" / "scripts"
ENTRY = (SCRIPTS / "harness.py", PLUGIN / "skills" / "hub" / "scripts" / "hub.py",
         PLUGIN / "autopilot" / "autopilot.py", PLUGIN / "tower" / "tower.py")


class CoreLibrary(unittest.TestCase):
    def test_core_loads_no_sibling_and_no_adapter(self):
        p = subprocess.run([sys.executable, "-c", "import sys, json; import core; print(json.dumps(sorted(sys.modules)))"],
                           cwd=SCRIPTS, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        loaded = set(json.loads(p.stdout))
        siblings = {f.stem for f in SCRIPTS.glob("*.py")} - {"core"}
        self.assertEqual(loaded & siblings, set())
        self.assertFalse([m for m in loaded if m.startswith("adapters")])

    def test_entry_scripts_share_one_interpreter_preamble(self):
        for path in ENTRY:
            text = path.read_text()
            self.assertIn("py311.reexec()", text, path.name)
            self.assertIsNone(re.search(r"spec_from_file_location|sys\.version_info", text), path.name)


if __name__ == "__main__":
    unittest.main()
