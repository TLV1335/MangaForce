---
description: "Python coding, typing, and testing conventions for MangaForge scripts and tests"
globs: ["scripts/**/*.py", "tests/**/*.py"]
alwaysApply: false
---

# Python Scripts & Tests Rules

- Target Python 3.12+ with explicit type hints on public functions; run `uv run mypy scripts/`.
- Format and lint with Ruff (`uv run ruff check .` and `uv run ruff format --check .`, line length 100).
- Never install packages globally; add runtime dependencies to `pyproject.toml` and run `uv lock`.
- Keep CLI scripts deterministic, support `--help`, and never hardcode secrets or absolute user home paths.
- Every bug fix or new feature in `scripts/` must include or update a `pytest` test in `tests/`.
