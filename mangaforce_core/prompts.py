"""Prompt builder v2: model-family formats + injected prompt blocks.

Evidence (2026-12-17, same scene/seed/size/steps/CFG on the user's GPU):
natural-language prompts scored 6.2-6.8/10 on NoobAI-XL-v1.1, while
danbooru tags with base -> style -> location -> shot -> composition ->
character blocks injected in that order scored 7.9/10. NoobAI/Illustrious
and Pony are tag models; prose beats must not leak into their tag stream.
Natural-language models keep the phase-3 prose path. Written fresh; the
block-injection idea follows the TT_AutoManga comparison, no code copied.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any

from mangaforce_core.models import PanelIntent
from mangaforce_core.storyboard import Character, StoryPanel, Storyboard

DEFAULT_MODEL = "Anime_Manga_Eps/NoobAI-XL-v1.1.safetensors"

STYLE_TAGS = (
    "monochrome, greyscale, manga, ink (medium), screentone, clean lineart, "
    "masterpiece, best quality"
)
NATURAL_STYLE = (
    "monochrome, greyscale, manga, screentone, clean lineart, "
    "single scene, no border, no frame, no text, no speech bubble"
)
NEGATIVE_TAGS = (
    "color, colored, comic page, multiple panels, border, frame, text, "
    "speech bubble, watermark, bad anatomy, bad hands, extra fingers, "
    "missing fingers, extra legs, floating, extra sword, lowres, blurry"
)
FORBIDDEN_PROMPT_WORDS = ("panel", "frame", "border", "speech bubble", "comic page")
_GUARDS = ("no border", "no frame", "no text", "no speech bubble")
_ANCHOR_REPEAT_OK = {"solo", "1boy", "1girl", "monochrome", "greyscale"}


class PromptFormat(Enum):
    DANBOORU_TAGS = "danbooru_tags"
    NATURAL_LANGUAGE = "natural_language"


class ModelFamily(Enum):
    NOOBAI_EPS = "noobai_eps"
    NOOBAI_VPRED = "noobai_vpred"
    PONY = "pony"
    ILLUSTRIOUS = "illustrious"
    NATURAL = "natural"


@dataclass(frozen=True)
class ModelRecipe:
    family: ModelFamily
    prompt_format: PromptFormat
    width: int = 832
    height: int = 1216
    steps: int = 28
    cfg_scale: float = 5.0
    sampler: str = ""  # empty = SwarmUI default, as in the measured runs
    recommended: bool = True
    experimental: bool = False
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "family": self.family.value,
            "prompt_format": self.prompt_format.value,
            "width": self.width,
            "height": self.height,
            "steps": self.steps,
            "cfg_scale": self.cfg_scale,
            "sampler": self.sampler,
            "recommended": self.recommended,
            "experimental": self.experimental,
            "notes": list(self.notes),
        }


_RECIPES = {
    ModelFamily.NOOBAI_EPS: ModelRecipe(
        family=ModelFamily.NOOBAI_EPS,
        prompt_format=PromptFormat.DANBOORU_TAGS,
        notes=("baseline measured 2026-12-17: 7.9/10 with tag blocks",),
    ),
    ModelFamily.NOOBAI_VPRED: ModelRecipe(
        family=ModelFamily.NOOBAI_VPRED,
        prompt_format=PromptFormat.DANBOORU_TAGS,
        cfg_scale=3.0,
        recommended=False,
        experimental=True,
        notes=(
            "NOT recommended with the Eps recipe: scored 6.0/10, colour leaked",
            "CFG 3.0 is an unmeasured trial value; V-pred needs its own "
            "CFG/sampler sweep before production use",
        ),
    ),
    ModelFamily.PONY: ModelRecipe(
        family=ModelFamily.PONY,
        prompt_format=PromptFormat.DANBOORU_TAGS,
        notes=(
            "scored 7.8/10; cleanest anatomy, slight colour residue",
            "optional score tags via PromptOptions.pony_score_tags",
            "force greyscale in assembly/QA to remove colour residue",
        ),
    ),
    ModelFamily.ILLUSTRIOUS: ModelRecipe(
        family=ModelFamily.ILLUSTRIOUS,
        prompt_format=PromptFormat.DANBOORU_TAGS,
        notes=("tag family like NoobAI; not measured on this GPU yet",),
    ),
    ModelFamily.NATURAL: ModelRecipe(
        family=ModelFamily.NATURAL,
        prompt_format=PromptFormat.NATURAL_LANGUAGE,
        cfg_scale=7.0,
        notes=("prose prompt path for natural-language models",),
    ),
}


def detect_model_family(model: str) -> ModelFamily:
    name = (model or "").lower()
    if "vpred" in name or "v-pred" in name:
        return ModelFamily.NOOBAI_VPRED
    if "noobai" in name or "noob-ai" in name:
        return ModelFamily.NOOBAI_EPS
    if "pony" in name:
        return ModelFamily.PONY
    if "illustrious" in name:
        return ModelFamily.ILLUSTRIOUS
    return ModelFamily.NATURAL


def recipe_for_model(model: str) -> ModelRecipe:
    return _RECIPES[detect_model_family(model)]


@dataclass(frozen=True)
class PromptOptions:
    model: str = DEFAULT_MODEL
    format_override: str = ""  # "" | danbooru_tags | natural_language
    base_tags: str = ""  # explicit scene tags; wins over derivation
    style_profile: str = ""  # empty = default B/W manga style
    location_block: str = ""  # empty = panel location block / location
    composition: str = ""  # empty = panel composition / inferred
    negative_extra: str = ""
    pony_score_tags: bool = False


@dataclass(frozen=True)
class PromptBuild:
    prompt: str
    negative_prompt: str
    prompt_format: PromptFormat
    model_family: ModelFamily
    model: str
    blocks: tuple[tuple[str, str], ...] = ()
    recipe: ModelRecipe = field(
        default_factory=lambda: _RECIPES[ModelFamily.NOOBAI_EPS]
    )
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt": self.prompt,
            "negative_prompt": self.negative_prompt,
            "prompt_format": self.prompt_format.value,
            "model_family": self.model_family.value,
            "model": self.model,
            "blocks": {name: text for name, text in self.blocks},
            "recipe": self.recipe.to_dict(),
            "warnings": list(self.warnings),
        }


SHOT_TAGS = {
    "wide_establishing": "wide shot, scenic view, full scenery",
    "wide_shot": "wide shot, scenic view",
    "wide": "wide shot, scenic view, full scenery",
    "wide_two_shot": "wide shot, two characters facing each other",
    "medium_shot": "medium shot",
    "medium": "medium shot",
    "medium_two_shot": "medium shot, two characters",
    "close_up": "close-up, face focus",
    "closeup": "close-up, face focus",
    "over_shoulder": "over shoulder, from behind",
    "low_angle": "from below, dynamic angle",
    "high_angle": "from above",
    "action": "dynamic pose, motion lines, speed lines",
}

COMPOSITION_PRESETS = {
    "solo-low-angle": "solo, from below, dynamic angle",
    "solo-eye-level": "solo, eye level, standing",
    "two-shot": "2people, facing each other, eye level",
    "close-up-face": "close-up, face focus, looking at viewer",
    "wide-establishing": "scenic view, full scenery, tiny figure",
    "action-diagonal": "dynamic pose, diagonal composition, motion lines",
}

_WIDE_SHOTS = {"wide_establishing", "wide_shot", "wide", "wide_two_shot"}
_CLOSE_COMPOSITIONS = {"close-up-face"}


def composition_conflicts(shot: str, composition: str) -> list[str]:
    """Contradictory shot/composition pairs that confuse tag models."""
    conflicts = []
    if composition in _CLOSE_COMPOSITIONS and shot in _WIDE_SHOTS:
        conflicts.append(
            f"composition {composition!r} conflicts with wide shot {shot!r}; "
            "wide scenic tags dropped"
        )
    if composition == "wide-establishing" and shot in {"close_up", "closeup"}:
        conflicts.append(
            f"composition {composition!r} conflicts with close-up shot; "
            "close-up tags dropped"
        )
    if composition.startswith("solo") and "two" in shot:
        conflicts.append(
            f"solo composition conflicts with two-character shot {shot!r}"
        )
    return conflicts


def forbidden_words_in(prompt: str) -> list[str]:
    """Forbidden framing words present outside the explicit 'no X' guards."""
    cleaned = prompt.lower()
    for guard in _GUARDS:
        cleaned = cleaned.replace(guard, "")
    return [
        word
        for word in FORBIDDEN_PROMPT_WORDS
        if re.search(rf"\b{re.escape(word)}\b", cleaned)
    ]


def _split_tags(text: str) -> list[str]:
    return [tag.strip() for tag in text.split(",") if tag.strip()]


def _is_tag_like(text: str) -> bool:
    """Short ASCII phrase; long or non-ASCII prose is not a danbooru tag."""
    return text.isascii() and len(text.split()) <= 5 and "." not in text


def prose_segments(text: str) -> list[str]:
    """Comma segments that look like prose, not tags (validator warning)."""
    return [seg for seg in _split_tags(text) if not _is_tag_like(seg)]


def _join_blocks(blocks: list[tuple[str, str]]) -> str:
    """Join blocks, deduping tags but allowing one anchor repeat.

    Character-block tags that already appeared earlier are kept once more:
    repeating identity anchors (1boy, solo, coat...) is what made the
    measured TT-style prompt hold together. Everything else dedupes.
    """
    seen: dict[str, int] = {}
    out: list[str] = []
    for name, text in blocks:
        for tag in _split_tags(text):
            key = tag.lower()
            count = seen.get(key, 0)
            if count and not (name == "character" and count == 1):
                if key not in _ANCHOR_REPEAT_OK or count >= 2:
                    continue
            seen[key] = count + 1
            out.append(tag)
    return ", ".join(out)


def _sanitize(text: str) -> str:
    for index, guard in enumerate(_GUARDS):
        text = text.replace(guard, f"\x00{index}\x00")
    for word in FORBIDDEN_PROMPT_WORDS:
        text = re.sub(rf"\b{re.escape(word)}\b", "scene", text, flags=re.IGNORECASE)
    for index, guard in enumerate(_GUARDS):
        text = text.replace(f"\x00{index}\x00", guard)
    return text


def _character_block(
    panel: StoryPanel, registry: dict[str, Character], warnings: list[str]
) -> str:
    parts: list[str] = []
    for char_id in panel.characters:
        char = registry.get(char_id)
        if char is None:
            warnings.append(f"missing_character_block:{char_id}")
            continue
        block = ", ".join(p for p in (char.appearance, char.outfit) if p.strip())
        if block:
            parts.append(block)
        else:
            warnings.append(f"empty_character_block:{char_id}")
    return ", ".join(parts)


def _derive_base_tags(
    panel: StoryPanel, warnings: list[str]
) -> str:
    tags: list[str] = []
    for item in panel.intent.must_show:
        if _is_tag_like(item):
            tags.append(item)
        else:
            warnings.append(f"must_show_not_a_tag:{item[:40]}")
    if panel.emotion and _is_tag_like(panel.emotion):
        tags.append(f"{panel.emotion} expression")
    if panel.intent.beat.strip():
        warnings.append(
            "beat_prose_excluded_from_tags: set panel.base_tags with "
            "danbooru scene tags so the action is not lost"
        )
    if not tags:
        warnings.append("missing_base_tags: scene action tags are empty")
    return ", ".join(tags)


def build_prompt_detailed(
    panel: StoryPanel,
    registry: dict[str, Character],
    options: PromptOptions | None = None,
) -> PromptBuild:
    """Build prompt + provenance: final text, blocks, recipe, warnings."""
    opts = options or PromptOptions()
    recipe = recipe_for_model(opts.model)
    fmt = recipe.prompt_format
    override = (opts.format_override or panel.prompt_format or "").strip()
    if override:
        fmt = PromptFormat(override)
    warnings: list[str] = []
    if not recipe.recommended:
        warnings.append(f"recipe_not_recommended:{recipe.family.value}")

    composition = opts.composition or panel.composition
    if not composition and len(panel.characters) == 1:
        composition = "solo-eye-level"
    conflicts = composition_conflicts(panel.shot, composition)
    warnings.extend(conflicts)

    character = _character_block(panel, registry, warnings)
    location = opts.location_block or panel.location_block or panel.location
    if panel.location and not location:
        warnings.append("missing_location_block")
    if location and fmt is PromptFormat.DANBOORU_TAGS:
        bad = prose_segments(location)
        if bad:
            warnings.append(f"location_block_prose:{bad[0][:40]}")
            location = ", ".join(
                seg for seg in _split_tags(location) if _is_tag_like(seg)
            )

    if fmt is PromptFormat.DANBOORU_TAGS:
        base = opts.base_tags or panel.base_tags
        if base:
            bad = prose_segments(base)
            if bad:
                warnings.append(f"base_tags_prose:{bad[0][:40]}")
                base = ", ".join(
                    seg for seg in _split_tags(base) if _is_tag_like(seg)
                )
        else:
            base = _derive_base_tags(panel, warnings)
        style = opts.style_profile or STYLE_TAGS
        if recipe.family is ModelFamily.PONY and opts.pony_score_tags:
            style = f"score_9, score_8_up, score_7_up, {style}"
        shot_tags = SHOT_TAGS.get(panel.shot, panel.shot.replace("_", " "))
        if composition in _CLOSE_COMPOSITIONS and panel.shot in _WIDE_SHOTS:
            shot_tags = "close-up, face focus"
        if composition == "wide-establishing" and panel.shot in (
            "close_up",
            "closeup",
        ):
            shot_tags = "wide shot"
        if panel.camera:
            shot_tags = f"{shot_tags}, {panel.camera.replace('_', ' ')}"
        comp_tags = COMPOSITION_PRESETS.get(
            composition, composition.replace("-", " ")
        )
        blocks = [
            ("base", base),
            ("style", style),
            ("location", location),
            ("shot", shot_tags),
            ("composition", comp_tags),
            ("character", character),
        ]
        prompt = _sanitize(_join_blocks(blocks))
    else:
        base_parts = [panel.intent.beat]
        base_parts.extend(panel.intent.must_show)
        if panel.emotion:
            base_parts.append(f"{panel.emotion} expression")
        base = ", ".join(part for part in base_parts if part.strip())
        style = opts.style_profile or NATURAL_STYLE
        shot_tags = SHOT_TAGS.get(panel.shot, panel.shot.replace("_", " "))
        comp_tags = COMPOSITION_PRESETS.get(
            composition, composition.replace("-", " ")
        )
        blocks = [
            ("base", base),
            ("style", style),
            ("location", location),
            ("shot", shot_tags),
            ("composition", comp_tags),
            ("character", character),
        ]
        prompt = _sanitize(
            ", ".join(text.strip(" ,") for _, text in blocks if text.strip())
        )

    negative = NEGATIVE_TAGS
    if composition.startswith("solo") or len(panel.characters) <= 1:
        negative = f"{negative}, multiple people"
    if opts.negative_extra:
        negative = f"{negative}, {opts.negative_extra}"
    kept_blocks = tuple((name, text) for name, text in blocks if text.strip())
    return PromptBuild(
        prompt=prompt,
        negative_prompt=negative,
        prompt_format=fmt,
        model_family=recipe.family,
        model=opts.model,
        blocks=kept_blocks,
        recipe=recipe,
        warnings=tuple(dict.fromkeys(warnings)),
    )


def build_prompt(
    panel: StoryPanel,
    registry: dict[str, Character],
    options: PromptOptions | None = None,
) -> tuple[str, str]:
    """Backward-compatible (prompt, negative) pair."""
    built = build_prompt_detailed(panel, registry, options)
    return built.prompt, built.negative_prompt


def apply_prompts(
    board: Storyboard, options: PromptOptions | None = None
) -> Storyboard:
    """Fill prompt/negative for panels without an edited prompt yet.

    Board-level style profile and location blocks are honoured; panels
    with a hand-edited prompt are left untouched.
    """
    opts = options or PromptOptions()
    registry = {char.id: char for char in board.characters}
    panels = []
    for panel in board.panels:
        if panel.prompt.strip():
            panels.append(panel)
            continue
        panel_opts = replace(
            opts,
            style_profile=opts.style_profile or board.style_profile,
            location_block=(
                opts.location_block
                or board.location_blocks.get(panel.location, "")
            ),
        )
        built = build_prompt_detailed(panel, registry, panel_opts)
        panels.append(
            replace(panel, prompt=built.prompt, negative_prompt=built.negative_prompt)
        )
    return replace(board, panels=tuple(panels))


def demo_swordsman() -> tuple[StoryPanel, dict[str, Character]]:
    """The measured rooftop-swordsman scene, as builder input (Eps)."""
    kaito = Character(
        id="kaito",
        name="Kaito",
        appearance="1boy, messy black hair, spiky hair, scar on cheek",
        outfit=(
            "long dark coat, brass buttons, white shirt, black pants, "
            "black boots, katana, dark blue scabbard, brown leather belt"
        ),
    )
    panel = StoryPanel(
        id="demo-swordsman",
        scene_id="demo",
        beat_id="demo",
        source_ref="tt-automanga-compare",
        intent=PanelIntent(
            beat="Kiếm sĩ đứng trên sân thượng lúc hoàng hôn, gió thổi áo",
            must_show=("long coat", "katana at hip"),
        ),
        characters=("kaito",),
        location="city rooftop",
        location_block=(
            "concrete rooftop, parapet, water tower, antenna, city skyline"
        ),
        shot="wide",
        composition="solo-low-angle",
        base_tags=(
            "1boy, solo, standing on rooftop, sunset, wind, "
            "long coat fluttering, hand on hilt, katana at hip, "
            "cityscape below, dramatic clouds, crows, looking into distance"
        ),
        seed=42,
    )
    return panel, {kaito.id: kaito}
