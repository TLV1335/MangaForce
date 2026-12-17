"""Prompt builder for SwarmUI/NoobAI panels (phase 3).

Lesson from the first real panel: the word "panel" made the model draw
nested panel borders. Prompts therefore describe a single scene and say
"no border, no frame, no text, no speech bubble"; page frames are the
assembly stage's job. Prompts stay editable in storyboard.json.
"""

from __future__ import annotations

import re
from dataclasses import replace

from mangaforce_core.storyboard import Character, StoryPanel, Storyboard

STYLE_TAGS = (
    "monochrome, greyscale, manga, screentone, clean lineart, "
    "single scene, no border, no frame, no text, no speech bubble"
)
NEGATIVE_TAGS = (
    "color, colored, panel border, frame, border, comic page, multiple panels, "
    "text, speech bubble, watermark, lowres, bad anatomy, bad hands, "
    "extra fingers, blurry"
)
# Words that must never appear in a generation prompt (validator enforces).
FORBIDDEN_PROMPT_WORDS = ("panel", "frame", "border", "speech bubble", "comic page")

_SHOT_TAGS = {
    "wide_establishing": "wide shot, establishing view",
    "wide_shot": "wide shot",
    "wide_two_shot": "wide shot, two characters facing each other",
    "medium_shot": "medium shot",
    "medium_two_shot": "medium shot, two characters",
    "close_up": "close-up portrait",
    "over_shoulder": "over-the-shoulder view",
    "low_angle": "dynamic low angle",
    "high_angle": "high angle view",
    "action": "dynamic action pose, motion lines",
}


def forbidden_words_in(prompt: str) -> list[str]:
    """Forbidden framing words present outside the explicit 'no X' guards."""
    cleaned = prompt.lower()
    for guard in ("no border", "no frame", "no text", "no speech bubble"):
        cleaned = cleaned.replace(guard, "")
    found = []
    for word in FORBIDDEN_PROMPT_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", cleaned):
            found.append(word)
    return found


def _character_tags(panel: StoryPanel, registry: dict[str, Character]) -> list[str]:
    tags: list[str] = []
    for char_id in panel.characters:
        char = registry.get(char_id)
        if char is None:
            continue
        if char.appearance:
            tags.append(char.appearance)
        if char.outfit:
            tags.append(char.outfit)
    return tags


def build_prompt(panel: StoryPanel, registry: dict[str, Character]) -> tuple[str, str]:
    """Build (prompt, negative) from structured intent + character registry."""
    parts: list[str] = []
    parts.extend(_character_tags(panel, registry))
    if panel.intent.beat:
        parts.append(panel.intent.beat)
    if panel.emotion:
        parts.append(f"{panel.emotion} expression")
    if panel.location:
        parts.append(panel.location)
    for item in panel.intent.must_show:
        if item not in parts:
            parts.append(item)
    shot = _SHOT_TAGS.get(panel.shot, panel.shot.replace("_", " "))
    if shot:
        parts.append(shot)
    if panel.camera:
        parts.append(panel.camera.replace("_", " "))
    parts.append(STYLE_TAGS)
    prompt = ", ".join(part.strip(" ,") for part in parts if part.strip())
    # Safety net: a beat/location must never smuggle framing words back in,
    # while the explicit "no X" guards from STYLE_TAGS stay intact.
    guards = ("no border", "no frame", "no text", "no speech bubble")
    for index, guard in enumerate(guards):
        prompt = prompt.replace(guard, f"\x00{index}\x00")
    for word in FORBIDDEN_PROMPT_WORDS:
        prompt = re.sub(rf"\b{re.escape(word)}\b", "scene", prompt, flags=re.IGNORECASE)
    for index, guard in enumerate(guards):
        prompt = prompt.replace(f"\x00{index}\x00", guard)
    return prompt, NEGATIVE_TAGS


def apply_prompts(board: Storyboard) -> Storyboard:
    """Fill prompt/negative for panels that do not have an edited prompt yet."""
    registry = {char.id: char for char in board.characters}
    panels = []
    for panel in board.panels:
        if panel.prompt.strip():
            panels.append(panel)
            continue
        prompt, negative = build_prompt(panel, registry)
        panels.append(replace(panel, prompt=prompt, negative_prompt=negative))
    return replace(board, panels=tuple(panels))
