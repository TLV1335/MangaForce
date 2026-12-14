---
description: "Schema and storyboard skill rules for MangaForge JSON specs and skills"
globs: ["schemas/**/*.json", "examples/**/*.json", ".agents/skills/**/*.md", "skills/**/*.md"]
alwaysApply: false
---

# Storyboard & Schema Rules

- Keep `schemas/storyboard.schema.json` synchronized with `examples/demo_page.json` and `scripts/manga_compositor.py`.
- Keep `.agents/skills/manga-storyboard/SKILL.md` and `skills/manga-storyboard/SKILL.md` identical.
- Every `SKILL.md` must declare YAML frontmatter with `name` (kebab-case) and a trigger-worthy `description` (≥ 40 chars starting with `"Use when..."`).
- Normalized panel `box` coordinates `[x, y, w, h]` must stay within `[0.0, 1.0]`.
