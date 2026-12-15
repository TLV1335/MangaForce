---
name: manga-storyboard
description: Use when converting a webnovel chapter markdown file into a structured storyboard.json spec and auto-bootstrapping .mangaforge/characters/registry.json for MangaForge rendering.
---

# Manga Storyboarder (`v1.0`)

When the user asks to adapt a chapter (e.g. `"Tạo truyện chương 12"`):

1. **Ensure Character Registry:** Check `.mangaforge/characters/registry.json`. If missing (or when new characters appear), run `uv run python scripts/bootstrap_registry.py --workspace . --sources character.md <chapter.md>` to bootstrap/merge `anime_tag` and `oc` entries conforming to `schemas/character_registry.schema.json`.
2. **Select Poses:** Read `pose_bank/pose_index.json` and choose valid `pose_id` values matching the scene subject count (`subjects: 1` or `2`), especially for 2+ character interactions (`dialogue_two_facing`, `action_clash_two`, `intimate_*`).
3. **Author Storyboard (`schemas/storyboard.schema.json`):** Break the chapter into pages (`3–6` panels/page):
   - Set chapter-level `content_rating` (`"sfw"` or `"nsfw"`, with optional per-panel override) and `reading_order` (`"rtl"` default, or `"ltr"`).
   - Define normalized `box` `[x, y, w, h]` (`0.0–1.0`); add `polygon` (`[[x, y], ...]` >= 3 vertices) for diagonal action cuts (`layout: "diagonal_action"` or `"custom"`).
   - Reference character IDs from `registry.json` in `characters`, add `monochrome, manga, screentone` in `prompt_tags`, and choose expressive `camera` angles.
   - Keep `speech_bubbles` concise (`<= 18` words), specifying `pos` (`top_right`, `top_left`, `bottom_right`, `bottom_left`, `custom`), `type` (`"speech"`, `"thought"`, `"shout"`, `"narration"`), optional `x`/`y`, and directional `tail_x`/`tail_y` (`0.0–1.0`) pointing toward the speaker.
4. **Save, Validate & Render:**
   - Write output to `.mangaforge/out/<chapter_id>/storyboard.json`.
   - Validate against `schemas/storyboard.schema.json` (e.g. via `tests/test_schemas.py` `validate_storyboard`).
   - Dispatch panels with `uv run python scripts/comfy_client.py .mangaforge/out/<chapter_id>/storyboard.json --server <TUNNEL_URL>` (or `--dry-run`) and assemble pages with `uv run python scripts/manga_compositor.py .mangaforge/out/<chapter_id>/storyboard.json`.
