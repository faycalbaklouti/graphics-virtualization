#!/usr/bin/env python3
"""Compare GOAL.md's S table (read from stdin) with lend-qa's flags and each case's --help output."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lendqa.flags import GOAL  # noqa: E402


def goal_rows(text: str) -> dict[str, list[tuple[str, object]]]:
    rows = {}
    for case, command in re.findall(r"^\| (S\d\d) \| [^`]*`\$L (?:S\d\d) ([^`]*)`", text, re.M):
        tokens, parsed = command.split(), []
        for i, tok in enumerate(tokens):
            if tok.startswith("--"):
                value = tokens[i + 1] if i + 1 < len(tokens) and not tokens[i + 1].startswith("--") else True
                parsed.append((tok[2:], int(value) if isinstance(value, str) and value.isdigit() else value))
        rows[case] = parsed
    return rows


def help_flags(case: str) -> list[str]:
    out = subprocess.run([sys.executable, str(ROOT / "lend-qa"), case, "--help"], capture_output=True, text=True, check=True).stdout
    return sorted(set(re.findall(r"^\s+(--[a-z0-9-]+)", out, re.M)) - {"--help"})


def main() -> int:
    rows, bad = goal_rows(sys.stdin.read()), 0
    if sorted(rows) != sorted(GOAL):
        print(f"FAIL cases: GOAL.md {sorted(rows)} vs lend-qa {sorted(GOAL)}")
        return 1
    for case in sorted(GOAL):
        table = [(f, v) for f, v, _ in GOAL[case]]
        shown = help_flags(case)
        ok = table == rows[case] and shown == sorted(f"--{f}" for f, _ in rows[case])
        bad += not ok
        print(f"{'PASS' if ok else 'FAIL'} {case}: GOAL.md {rows[case]}; lend-qa table {table}; --help {shown}")
    print("GOAL FLAGS PASS" if not bad else f"GOAL FLAGS FAIL: {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
