---
name: manga-storyboard
description: Use when converting a webnovel chapter markdown file into a structured storyboard.json spec and auto-bootstrapping .mangaforge/characters/registry.json for MangaForge rendering.
---

# Manga Storyboarder (`v1.2`)

When the user asks to adapt a chapter (e.g. `"Tạo truyện chương 12"`):

1. **Ensure Character Registry:** Check `.mangaforge/characters/registry.json`. If missing (or when new characters appear), run `uv run python scripts/bootstrap_registry.py --workspace . --sources character.md <chapter.md>` to bootstrap/merge `anime_tag` and `oc` entries conforming to `schemas/character_registry.schema.json`.
2. **Select Poses:** Read `pose_bank/pose_index.json` and choose valid `pose_id` values matching the scene subject count (`subjects: 1` or `2`), especially for 2+ character interactions (`dialogue_two_facing`, `action_clash_two`, `intimate_*`).
3. **Author Storyboard (`schemas/storyboard.schema.json`):** Break the chapter into pages (`3–6` panels/page; decompress full ~3,000–4,000 word chapters across `8–12` pages):
   - Set chapter-level `content_rating` (`"sfw"` or `"nsfw"`, with optional per-panel override) and `reading_order` (`"rtl"` default, or `"ltr"`).
   - Define normalized `box` `[x, y, w, h]` (`0.0–1.0`); add `polygon` (`[[x, y], ...]` >= 3 vertices) for diagonal action cuts (`layout: "diagonal_action"` or `"custom"`).
   - Populate structured intent fields (`beat_id`, `source_ref`, `scene_id`, `action`, `composition`, `environment`, `must_show`, `face_expected`, `continuity_from`, `crop_anchor`, `anchor_boxes`) alongside `characters`, `prompt_tags`, and `camera`.
   - Keep `speech_bubbles` concise (`<= 18` words), specifying `pos` (`top_right`, `top_left`, `bottom_right`, `bottom_left`, `custom`), `type` (`"speech"`, `"thought"`, `"shout"`, `"narration"`), optional `x`/`y`, and directional `tail_x`/`tail_y` (`0.0–1.0`) pointing toward the speaker's mouth/chin.
4. **Save, Validate & Render Through Gates:**
   - Write output to `.mangaforge/out/<chapter_id>/storyboard.json`.
   - Validate schema, `validate_prompt_detail`, and `validate_storyboard_semantics` before any network/GPU dispatch.
   - Run Stage 1–2 locally (`Nēmu`), stop at **Gate A**, dispatch draft (`--mode draft`) with `scripts/comfy_client.py` + `scripts/auto_qa.py`, stop at **Gate B**, then run `Refine/Final` (`--mode refine`) and assemble pages with `scripts/manga_compositor.py`.

## 6-Stage / 2-Gate Workflow

`Plot -> Nēmu -> Gate A -> Draft -> Auto-QA -> Gate B -> Refine/Final -> Tone & SFX -> Lettering & Page QA -> Story_State Acceptance`

1. **Plot (`Plot_X.md`):** Extract causal beats with `source_ref` (e.g., `chuong_1/Đ2`), Show-vs-Tell decisions, and prior continuity from accepted `Story_State.md` without inventing canon facts.
2. **Nēmu (`storyboard.json` + Nēmu preview):** Build local layout, panel geometry, reading order, visual anchors, and draft bubbles.
   - **Gate A (`nemu_approval`):** User MUST approve story pacing, beat transitions, reading order, and dialogue meaning locally before any GPU draft render.
3. **Draft / Shita-e (`--mode draft`) + Auto-QA:** Render draft panels at matching aspect ratio, run `auto_qa.py` (file completeness, color drift, brightness/contrast, VLM/face checks), and compose the draft review page.
   - **Gate B (`draft_approval` / `page_approval`):** User inspects the composed draft page + individual panel PNGs and selects exact approved revisions before refining.
4. **Refine / Pen-ire (`--mode refine`):** Img2Img refine strictly from Gate B-approved draft PNGs while preserving `crop_anchor`, `anchor_boxes`, framing, and subject placement.
5. **Tone & SFX:** Keep clean lineart/screentone where already sufficient; apply local SFX/contrast backing without needlessly re-rendering full panels.
6. **Lettering & Page QA -> `Story_State` Acceptance:** Place final Vietnamese dialogue, verify tails, non-occlusion, and reading flow via **Page QA**, and update `Story_State.md` **only** upon full acceptance (never on drafts, rerolls, or aborted runs).

**Approval Invalidation Scope:** Changing panel order, dialogue meaning, subject, scene transition, or action invalidates **both Gate A and Gate B**. Swapping a selected panel image or `crop_anchor` invalidates **Gate B** only. Fixing typos or bubble offsets inside safe empty space re-runs composition + **Page QA** without GPU re-renders.

## Structured Intent Fields (`schemas/storyboard.schema.json`)

- **Page-level optional:** `beat_id`, `source_ref`, `scene_id`, `adaptation_choices`, `nemu_approval` (`bool | null`), `draft_approval` (`bool | null`), `page_approval` (`bool | null`).
- **Panel-level optional:**
  - `beat_id` / `source_ref` / `scene_id`: Separate causal beat identity from `panel_id` and tie panels to source paragraphs and fixed scene landmarks.
  - `action`: `{ "actor": "<char_id>", "verb": "<action>", "object": "<target_or_anchor>" }` (must align with `characters`).
  - `composition`: `{ "shot": "<shot_type>", "hand_side": "<left|right>", "sfx_zone": "<zone>" }`.
  - `environment`: `{ "place": "<setting>", "fixed_landmarks": ["..."], "light": "<lighting>" }`.
  - `must_show`: Array of concrete visual elements required for Auto-QA verification (e.g., `["finger_pressing_mouse_button", "desk_edge"]`).
  - `face_expected`: Boolean (`false` for hand/object close-ups or back silhouettes so face QA does not false-fail).
  - `continuity_from`: Prior `panel_id` (or `null`) linking pose, direction, outfit, and landmarks.
  - `crop_anchor` & `anchor_boxes`: Normalized focal point (`[x, y]` or `{x, y}`) and protected boxes (`[x, y, w, h]` or `{label, box}`) preserved during cover crop.

## Anti-Split & RTL Reading Order Rules

- **RTL Default (`reading_order: "rtl"`):** Panels MUST be ordered in `panels[]` strictly top-to-bottom across rows, and **right-to-left** within each horizontal row (top-right panel before top-left panel). For `"ltr"`, left-to-right within each row.
- **No Overlaps / No Out-of-Bounds:** Every panel `box` must stay within `[0.0, 1.0]` with positive width/height and zero overlap with sibling panels.
- **Anti-Split Rule:** Never split a single continuous action/beat backwards across disconnected or out-of-order boxes, never invert a two-panel RTL row (left before right), and never cram two competing events into one panel. Keep `source_ref` / `beat_id` monotonic with causal plot order, and reserve bubble/SFX margins away from faces, hands, and `anchor_boxes`.

## Validation Requirements (`validate_prompt_detail` & `validate_storyboard_semantics`)

- **`validate_prompt_detail`:** Every panel's `prompt_tags` MUST contain >= 4 comma-separated tags, an explicit concrete environment/setting cue, and concrete actor + physical action + visual anchor (never vague character-name + emotion only).
- **`validate_storyboard_semantics`:** Pre-flight MUST verify:
  - All panel boxes are in-bounds `[0.0, 1.0]`, non-overlapping, and ordered consistently with `reading_order` (`rtl` or `ltr`).
  - All `panel_id` values are unique and every page includes at least 1 wide establishing/action panel (`wide_establishing` / `wide_action`).
  - Structured intent matches prompt/regions: `action.actor` belongs to `characters` when set, `regions[].characters` belongs to panel `characters`, `regions[].area` is within `[0.0, 1.0]`, and `continuity_from` / `source_ref` never invert causal beat order.

## Visual Storytelling Guardrails

- **4-Part Prompt Structure:** Every panel's `prompt_tags` MUST cover:
  1. `CHARACTERS`: Prefer **Solo-First** (1 character/panel whenever possible); max 2 characters only for wide/interaction shots.
  2. `ACTION`: Explicitly state who is doing what with which anchor object.
  3. `COMPOSITION`: At least 1 wide establishing/action panel per page.
  4. `ENVIRONMENT`: Always describe concrete setting/lighting/background.
- **Consistent Backgrounds & Solo IP-Adapter:** Describe fixed landmarks and lighting and repeat them across consecutive panels sharing `scene_id`. Enable IP-Adapter only for panels containing exactly one character.
- **1 Panel = 1 Clear Action or Emotion:** Follow Japanese manga **Shot / Reverse-Shot** pacing (speaker shot -> listener reaction shot) with silent reaction/transition beats where needed.
- **Regional Prompting (`regions`) on 2-Character Panels:** Split wide 2-character panels into left/right `area` (`[0.0, 0.0, 0.56, 1.0]` & `[0.44, 0.0, 0.56, 1.0]`), specifying `characters`, `strength`, and `prompt_tags` with **only** that region's character + action/outfit tags so CLIP never swaps actions or bleeds traits/clothes.
- **Clean Manga Danbooru Style Tags:** Always use `monochrome, greyscale, manga, screentone, clean lineart`. **NEVER** use `ink` (causes messy ink-wash smudges).
