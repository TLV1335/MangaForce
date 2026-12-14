---
description: Run all MangaForge local sensors (ruff, mypy, pytest) and audit harness maturity with harness-score.
---

Run the full verification suite in order and report exact pass/fail counts:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy scripts/
uv run pytest -v
npx -y harness-score . --references
```
