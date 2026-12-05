#!/usr/bin/env python3
"""Stand-in for AXe. Serves $FAKE_AXE_DUMP and records stdin from `type --stdin`."""
import os
import sys
from pathlib import Path


def main() -> int:
    args = sys.argv[1:]
    if not args:
        print("fake axe: missing command", file=sys.stderr)
        return 2
    if args[0] == "describe-ui":
        sys.stdout.write(Path(os.environ["FAKE_AXE_DUMP"]).read_text())
        return 0
    if args[0] == "type":
        if "--stdin" not in args:
            print("fake axe: text must come from --stdin", file=sys.stderr)
            return 2
        i = 1
        while i < len(args):
            if args[i] == "--udid" and i + 1 < len(args):
                i += 2
                continue
            if args[i] == "--stdin":
                i += 1
                continue
            print("fake axe: unexpected argument", file=sys.stderr)
            return 2
        Path(os.environ["FAKE_AXE_TYPED"]).write_text(sys.stdin.read())
        return 0
    print(f"fake axe: unsupported {args[0]}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
