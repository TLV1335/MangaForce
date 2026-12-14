---
name: harness-verify
description: Use when verifying changes before completing a task or commit by running ruff, mypy, pytest, and npx harness-score deterministically.
---

# Harness Verify

Run these deterministic checks in order from the repository root before reporting completion:

1. `uv run ruff check .`
2. `uv run ruff format --check .`
3. `uv run mypy scripts/`
4. `uv run pytest`
5. `npx -y harness-score . --references`

If any step fails, fix the root cause and re-run from step 1 until all checks pass.
