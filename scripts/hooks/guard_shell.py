#!/usr/bin/env python3
"""PreToolUse gate hook blocking destructive shell commands or secret leaks."""

from __future__ import annotations

import json
import re
import sys

BLOCKED_PATTERNS: list[tuple[str, str]] = [
    (r"\brm\s+-rf\s+(/|~|\$HOME)(\s|$)", "Refusing recursive delete of root or home directory."),
    (
        r"\bgit\s+push\b.*(--force|-f)\b",
        "Refusing force push; confirm explicitly before rewriting history.",
    ),
    (r"\bgit\s+reset\s+--hard\s+origin/", "Refusing hard reset to remote branch."),
    (r"\bcat\s+\.env(\.|\b)", "Refusing to print .env secrets into agent context."),
]


def check_command(command: str) -> str | None:
    """Return an error reason if the command matches a blocked pattern, else None."""
    for pattern, reason in BLOCKED_PATTERNS:
        if re.search(pattern, command):
            return reason
    return None


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        return 0
    try:
        payload = json.loads(raw)
        tool_input = payload.get("tool_input", {})
        cmd = tool_input.get("command", "") if isinstance(tool_input, dict) else ""
    except json.JSONDecodeError:
        cmd = raw

    if not cmd:
        return 0

    reason = check_command(cmd)
    if reason:
        print(f"[guard_shell] BLOCKED: {reason}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
