# AGENTS.md — MangaForge

MangaForge automates ~80% of adapting webnovel chapters (`.md`) into Japanese-style black-and-white manga pages (`1600×2260`, `rtl`/`ltr`), with the final 20% polished via a local Web Reviewer.
Source of truth: [SPEC.md](SPEC.md) · Active work: [WORKPLAN.md](WORKPLAN.md) · Harness guide: [HARNESS_SETUP.md](HARNESS_SETUP.md).

## Repository Map
- `scripts/` — Python CLI tools (`comfy_client.py`, `manga_compositor.py`, `sync_kaggle_dataset.py`, `auto_qa.py`, `hooks/`).
- `schemas/` — JSON Schemas (`storyboard.schema.json`).
- `examples/` — Sample storyboard inputs (`demo_page.json`).
- `skills/` & `.agents/skills/` — Agent skills (`manga-storyboard`, `harness-verify`, `comfyui-kaggle-ops`).
- `.agents/rules/` — Scoped project rules (loaded by path globs to save tokens).
- `.claude/commands/` & `.claude/agents/` — Explicit commands and specialized subagents.
- `tests/` — Pytest suite for schemas, prompt builder, compositor, and hooks.
- `pose_bank/`, `characters/`, `workflows/` — Shared pose skeletons, character refs, and ComfyUI API graphs.

## Verification Commands (Run Before Finishing)
```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy scripts/
uv run pytest
npx -y harness-score . --min-level 4 --references
```

## Non-Negotiable Guardrails
- Never run global `pip install`; always use `uv` (`uv sync --dev`, `uv run ...`).
- Never commit `.env`, API tokens, or generated `out/` / `.mangaforge/` artifacts.
- Keep `AGENTS.md` and rule files concise; move long procedures into `skills/`.
- Always keep `WORKPLAN.md` scoped to a single Epic; delete and recreate it when the Epic completes.
- Delegate deterministic edits, unit tests, and formatting to fast models (`flash`/`hydrogen`); reserve high-reasoning models (`neon`/`pro`) for architecture, storyboarding, and complex review.
