"""The one macOS Keychain lookup. Autopilot and Tower read their tokens through it."""
from __future__ import annotations

import subprocess


def secret(service: str) -> str:
    """The password stored for `service`, or '' when there is none. No runnable `security` tool means none.

    Linux and CI have no such tool. WSL also has a `C:\\Windows\\security` directory on
    PATH, and executing that directory raises PermissionError rather than
    FileNotFoundError. Either way there is no token.
    """
    try:
        return subprocess.run(
            ["security", "find-generic-password", "-s", service, "-w"],
            capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""
