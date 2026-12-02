"""Shared Tower session markers and read-only tool allowlist.

Used by tower/tower.py (session setup) and hooks/guard.py (PreToolUse).
Keep names here so the Send gate and free-text cwd markers cannot drift.
"""

TOWER_SESSION_MARKER = ".tower-session"
TOWER_SLACK_SEND_MARKER = ".tower-slack-send"
# Free-text Sonnet agent: only these built-ins; guard still refuses writes/outbound.
TOWER_READONLY_TOOLS = ("Read", "Grep", "Glob")
