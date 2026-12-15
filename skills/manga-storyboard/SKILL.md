---
name: manga-storyboard
description: Use when converting a webnovel chapter markdown file into a structured storyboard.json spec and auto-bootstrapping .mangaforge/characters/registry.json for MangaForge rendering.
---

# Manga Storyboarder (`v1.1`)

When the user asks to adapt a chapter (e.g. `"Tạo truyện chương 12"`):

1. **Ensure Character Registry:** Check `.mangaforge/characters/registry.json`. If missing (or when new characters appear), run `uv run python scripts/bootstrap_registry.py --workspace . --sources character.md <chapter.md>` to bootstrap/merge `anime_tag` and `oc` entries conforming to `schemas/character_registry.schema.json`.
2. **Select Poses:** Read `pose_bank/pose_index.json` and choose valid `pose_id` values matching the scene subject count (`subjects: 1` or `2`), especially for 2+ character interactions (`dialogue_two_facing`, `action_clash_two`, `intimate_*`).
3. **Author Storyboard (`schemas/storyboard.schema.json`):** Break the chapter into pages (`3–6` panels/page):
   - Set chapter-level `content_rating` (`"sfw"` or `"nsfw"`, with optional per-panel override) and `reading_order` (`"rtl"` default, or `"ltr"`).
   - Define normalized `box` `[x, y, w, h]` (`0.0–1.0`); add `polygon` (`[[x, y], ...]` >= 3 vertices) for diagonal action cuts (`layout: "diagonal_action"` or `"custom"`).
   - Reference character IDs from `registry.json` in `characters`, add `monochrome, greyscale, manga, screentone, clean lineart` in `prompt_tags`, and choose expressive `camera` angles.
   - Keep `speech_bubbles` concise (`<= 18` words), specifying `pos` (`top_right`, `top_left`, `bottom_right`, `bottom_left`, `custom`), `type` (`"speech"`, `"thought"`, `"shout"`, `"narration"`), optional `x`/`y`, and directional `tail_x`/`tail_y` (`0.0–1.0`) pointing toward the speaker's mouth/chin.
4. **Save, Validate & Render:**
   - Write output to `.mangaforge/out/<chapter_id>/storyboard.json`.
   - Validate against `schemas/storyboard.schema.json` (e.g. via `tests/test_schemas.py` `validate_storyboard`).
   - Dispatch panels with `uv run python scripts/comfy_client.py .mangaforge/out/<chapter_id>/storyboard.json --server <TUNNEL_URL>` (or `--dry-run`) and assemble pages with `uv run python scripts/manga_compositor.py .mangaforge/out/<chapter_id>/storyboard.json`.

## Visual Storytelling Guardrails
- **1 Panel = 1 Clear Action or Emotion:** Follow Japanese manga **Shot / Reverse-Shot** pacing (speaker shot -> listener reaction shot). Never cram 2–3 competing events or expressions into a single panel.
- **Mandatory Visual Anchors:** Every panel's `prompt_tags` MUST specify concrete scene setting + visual anchor object + physical action directly matching its dialogue/SFX (e.g., glowing capture sphere trapping target, dagger held midair, barrier shockwave) — **NEVER** write vague character-name + emotion only.
- **Visual Pacing & Chapter Decompression:** Every page MUST include at least 1 wide/establishing panel (`wide_establishing` or `wide_action`) so readers anchor spatial geography before close-ups. For full webnovel chapters (~3,000–4,000 words), decompress across **8–12 pages** including silent reaction/transition beats instead of cramming everything into 3–4 pages.
- **Regional Prompting (`regions`) on 2-Character Panels:** Split wide 2-character panels into left/right `area` (`[0.0, 0.0, 0.56, 1.0]` & `[0.44, 0.0, 0.56, 1.0]`), specifying `characters`, `strength`, and `prompt_tags` with **only** that region's character + action/outfit tags so CLIP never swaps actions or bleeds traits/clothes.
- **Clean Manga Danbooru Style Tags:** Always use `monochrome, greyscale, manga, screentone, clean lineart`. **NEVER** use `ink` (causes messy ink-wash smudges).
