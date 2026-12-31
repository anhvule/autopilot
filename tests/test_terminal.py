"""When an agent's window counts as ready for the build command. No tmux: the screen is given."""
import sys
import unittest
from unittest import mock

from support import PLUGIN

sys.path.insert(0, str(PLUGIN / "autopilot"))
import terminal  # noqa: E402

RULE = "─" * 66
# As captured in the live trial of 2026-12-31.
AUTO_MODE = f"""\
 ▐▛███▛█   Claude Code v2.1.358
▝▜██████▀  Fable 5.2 · Claude Pro
 ▝▝   ▝▝   ~/Documents/Spendly
⚠ Your login expires in 3 days · run /login to renew
  ✉ You've got mail · a letter from the Claude Code team · /letter to open
  1 more notice hidden (ctrl+o to expand)
{RULE}
❯ Try "refactor SpendlyApp.swift"
{RULE}
  ⏵⏵ auto mode on (shift+tab to cycle)
"""
DIALOG = """
 Do you trust the files in this folder?
 ❯ 1. Yes, proceed
   2. No, exit
 Enter to confirm · Esc to exit
"""


class Screen(terminal.Tmux):
    """A window that always shows the same screen."""

    def __init__(self, text: str):
        super().__init__()
        self.text, self.reads = text, 0

    def read(self, ticket: str, lines: int = 80) -> str:
        self.reads += 1
        return self.text


class Ready(unittest.TestCase):
    def ready(self, text: str) -> bool:
        """What wait_ready says of this screen. Its clock moves only when it sleeps, so nothing waits."""
        now, screen = [0.0], Screen(text)
        with mock.patch.object(terminal, "time") as clock:
            clock.time.side_effect = lambda: now[0]
            clock.sleep.side_effect = lambda s: now.__setitem__(0, now[0] + s)
            answer = screen.wait_ready("IOS-1", timeout=3)
        self.assertGreater(screen.reads, 0, "the screen was never read")
        return answer

    def test_the_prompt_in_auto_mode_is_ready(self):
        self.assertTrue(self.ready(AUTO_MODE))

    def test_the_prompt_in_every_other_mode_is_ready(self):
        for footer in ("⏵⏵ bypass permissions on (shift+tab to cycle)", "? for shortcuts",
                       "⏵⏵ accept edits on (shift+tab to cycle)", "⏸ plan mode on (shift+tab to cycle)"):
            with self.subTest(footer):
                self.assertTrue(self.ready(f"{RULE}\n❯ \n{RULE}\n  {footer}\n"))

    def test_a_dialog_is_not_ready_in_any_mode(self):
        for footer in ("⏵⏵ auto mode on (shift+tab to cycle)", "⏵⏵ bypass permissions on (shift+tab to cycle)"):
            with self.subTest(footer):
                self.assertFalse(self.ready(f"{DIALOG}  {footer}\n"))

    def test_a_screen_without_the_prompt_is_not_ready(self):
        for name, text in (("trust dialog", DIALOG), ("shell prompt", "jackle@mac Spendly % \n"), ("empty", ""),
                           ("still starting", AUTO_MODE.split(RULE)[0])):
            with self.subTest(name):
                self.assertFalse(self.ready(text))


if __name__ == "__main__":
    unittest.main()
