"""The one macOS Keychain access. Autopilot and Tower read their tokens through it; the Verifier keeps its key there."""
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


def store(service: str, value: str) -> bool:
    """Add a new password for `service`. False when one exists or there is no Keychain. Never replaces one.

    `value` is letters and digits. It goes over stdin, so it never shows in a process list.
    """
    try:
        p = subprocess.run(["security", "-i"], capture_output=True, text=True,
                           input=f"add-generic-password -a harness -s {service} -w {value}\n")
    except OSError:
        return False
    return p.returncode == 0 and secret(service) == value
