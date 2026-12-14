---
description: Adapt a webnovel chapter markdown file into storyboard.json and compose mock or rendered manga pages.
---

Follow `.agents/skills/manga-storyboard/SKILL.md`:
1. Ensure `.mangaforge/characters/registry.json` is bootstrapped from `character.md` or the target chapter.
2. Generate `storyboard.json` conforming to `schemas/storyboard.schema.json`.
3. Validate prompt compilation with `uv run python scripts/comfy_client.py <storyboard.json> --dry-run`.
4. Compose pages with `uv run python scripts/manga_compositor.py <storyboard.json> --mock` (or without `--mock` when Kaggle panels exist).
