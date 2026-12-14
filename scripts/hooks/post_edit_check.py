#!/usr/bin/env python3
"""PostToolUse feedback hook validating Python syntax and JSON files after edits."""

from __future__ import annotations

import json
import py_compile
import sys
from pathlib import Path


def validate_file(path: Path) -> str | None:
    """Validate Python or JSON syntax for a single file. Return error string or None."""
    if not path.exists() or not path.is_file():
        return None
    if path.suffix == ".py":
        try:
            py_compile.compile(str(path), doraise=True)
        except py_compile.PyCompileError as exc:
            return f"Python syntax error in {path}: {exc}"
    elif path.suffix == ".json":
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return f"Invalid JSON in {path}: {exc}"
    return None


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        return 0
    try:
        payload = json.loads(raw)
        tool_input = payload.get("tool_input", {})
        file_path = tool_input.get("file_path") or tool_input.get("path") or ""
    except json.JSONDecodeError:
        return 0

    if not file_path:
        return 0

    err = validate_file(Path(file_path))
    if err:
        print(f"[post_edit_check] {err}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
