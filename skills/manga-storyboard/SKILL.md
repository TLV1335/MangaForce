---
name: manga-storyboard
description: Use when converting a webnovel chapter markdown file into a structured storyboard.json spec and auto-bootstrapping .mangaforge/characters/registry.json for MangaForge rendering.
---

# Manga Storyboarder

When the user asks to adapt a chapter (e.g. `"Tạo truyện chương 12"`):

1. Check `.mangaforge/characters/registry.json` (if missing, auto-bootstrap from `character.md` or the chapter `.md`, classifying `anime_tag` vs `oc`).
2. Read the target chapter `.md` and `pose_bank/pose_index.json` (if present).
3. Break the chapter into **Pages** (`~3–6` panels per page, `rtl` default or `ltr` per `reading_order`).
4. Output a valid JSON matching `schemas/storyboard.schema.json`:
   - Choose expressive camera angles (`close_up`, `low_angle`, `over_shoulder`, `wide_establishing`).
   - Reference `pose_id` from `pose_bank/` whenever 2+ characters interact.
   - Keep `speech_bubbles` concise (<= 18 words per bubble) and specify `pos` (`top_right`, `top_left`, `bottom_right`, `bottom_left`) away from the character's face.
5. Pass the JSON to `scripts/comfy_client.py` (with `--server <TUNNEL_URL>` or `--dry-run`) and `scripts/manga_compositor.py` to assemble final pages.
