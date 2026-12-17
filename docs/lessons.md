# MangaForge Production Lessons (AI-to-AI)

Operational rules learned from generating Chapter 1 Page 1 (`NoobAI-XL V-pred`). Apply directly when authoring `storyboard.json` and running gates.

## 1. NoobAI V-pred Dark Collapse & Sketch Drafts
- **Trap:** Putting `dark room`, `dark bedroom`, `dark interior`, or `pitch black` in `prompt_tags` causes V-pred checkpoints to collapse `>85%` of pixels to solid black (`dark_ratio >= 0.85`).
- **Fix:** Replace darkness adjectives with explicit light sources (`lit by bright monitor glow`, `white background`, `crisp white highlights`). Use clean sketch/lineart on white paper in `mode="draft"` (no `screentone` or heavy shadows); reserve inking & tones for `refine`.

## 2. Aerial / Floating Panels (`p01_05` Trap)
- **Trap:** Omitting altitude and camera-angle cues causes SDXL/NoobAI to snap hovering characters onto a flat ground line.
- **Fix:** Explicitly include `floating high in mid-air`, `no ground under feet`, `aerial view looking down`, `clouds`, and scale-distant terrain (`tiny trees and winding road far below`, `distant ocean horizon`).

## 3. Split / Portal Transitions (`p01_04`)
- **Trap:** Mentioning a dark room alongside a portal without hard spatial separation merges the composition into a dark silhouette.
- **Fix:** Separate bright vs. shadowed halves explicitly (`bright white luminous portal rift in center`, `bright open sky on left half`, `lit room doorframe on right half`, `high contrast white paper`).

## 4. Close-up Objects (`p01_02`)
- **Trap:** Leading with ambiance or character tags leaks faces onto props or buries small hero objects in shadow.
- **Fix:** Set `face_expected: false` on hand/prop close-ups so character appearance tags are not injected, and put hero objects first (`close-up of computer mouse and index finger clicking button`, `bright screen reflection on mouse`, `clear desk surface`).

## 5. Gate & QA Discipline
- Always halt at **Gate A (Nēmu)** and **Gate B (Draft)** before running `refine`.
- `auto_qa --mode basic` only detects exposure collapse (`luma_std`, `dark_ratio`, `bright_ratio`) and `color_drift` — it cannot verify framing, anatomy, or scene logic.
- Always visually inspect `draft_pages/page_01.png` (and reroll bad panels in `draft` mode) before approving Gate B.
