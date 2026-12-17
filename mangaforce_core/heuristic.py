"""Deterministic, LLM-free storyboard splitter (phase 3 fallback/demo).

Splits a Vietnamese webnovel chapter markdown into scenes (headings),
beats (paragraphs) and panels, extracting dialogue in quotes or dash
lines. This is the offline/demo path: real quality needs the LLM adapter
or human editing at Gate A, which is exactly why Gate A exists.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import replace

from mangaforce_core.models import Anchor, PanelIntent
from mangaforce_core.prompts import apply_prompts
from mangaforce_core.storyboard import (
    Character,
    DialogueLine,
    PagePlan,
    Scene,
    StoryPanel,
    Storyboard,
)

MAX_DIALOGUE_WORDS = 18  # bubble guidance from the manga-storyboard skill
_QUOTE_RE = re.compile(r"[\"“]([^\"”]{2,})[\"”]")
_DASH_RE = re.compile(r"^\s*[—–-]\s+(.+)$")
_SFX_RE = re.compile(r"^\*([^*]{2,30})\*$")
_HEADING_RE = re.compile(r"^(#{1,3})\s+(.*)$")
_SPEECH_VERBS = (
    "nói", "hỏi", "đáp", "thì thầm", "hét", "quát", "cười", "nhếch môi",
    "ghì", "siêt", "siết", "khẽ", "lạnh lẽo", "vang lên", "thốt",
)
_EMOTIONS = {
    "phẫn nộ": "angry", "tức giận": "angry", "kiên quyết": "determined",
    "lạnh lẽo": "cold", "cười": "smiling", "nhếch môi": "smirking",
    "khựng lại": "stunned", "sợ": "afraid", "buồn": "sad",
}
_LOCATION_HINTS = {
    "sân thượng": "rainy rooftop at night, neon city below, steel railing",
    "mưa": "heavy rain, wet ground, dramatic clouds",
    "trực thăng": "helicopter searchlight beams",
    "thang máy": "elevator shaft",
    "phố": "city street at night, neon signs",
    "rừng": "dense forest",
    "phòng": "interior room",
}
_SHOT_CYCLE = ("wide_establishing", "medium_shot", "close_up", "medium_two_shot", "action")


def slugify(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    ascii_text = normalized.encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_text.lower()).strip("_")
    return slug or "chapter"


def parse_character_table(markdown: str) -> tuple[Character, ...]:
    """Parse the sample_character.md table: name | role | appearance | outfit."""
    characters: list[Character] = []
    for line in markdown.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 5 or not cells[0].isdigit():
            continue
        name = cells[1]
        characters.append(
            Character(
                id=slugify(name),
                name=name,
                appearance=cells[3],
                outfit=cells[4],
                role=cells[2],
            )
        )
    return tuple(characters)


def _split_dialogue_words(text: str) -> list[str]:
    words = text.split()
    if len(words) <= MAX_DIALOGUE_WORDS:
        return [text]
    chunks = []
    for start in range(0, len(words), MAX_DIALOGUE_WORDS):
        chunks.append(" ".join(words[start : start + MAX_DIALOGUE_WORDS]))
    return chunks


def _infer_speaker(context: str, characters: tuple[Character, ...]) -> str:
    """Nearest known character name near a speech verb wins; else unknown."""
    best: tuple[int, str] | None = None
    lowered = context.lower()
    for char in characters:
        index = lowered.rfind(char.name.lower())
        if index >= 0 and (best is None or index > best[0]):
            best = (index, char.id)
    if best is None:
        return ""
    window = lowered[max(0, best[0] - 60) : best[0] + 80]
    if any(verb in window for verb in _SPEECH_VERBS) or ":" in context:
        return best[1]
    return best[1]


def _emotion_of(text: str) -> str:
    lowered = text.lower()
    for keyword, emotion in _EMOTIONS.items():
        if keyword in lowered:
            return emotion
    return ""


def _location_of(scene_title: str, text: str) -> str:
    lowered = f"{scene_title} {text}".lower()
    hints = [hint for keyword, hint in _LOCATION_HINTS.items() if keyword in lowered]
    return ", ".join(dict.fromkeys(hints)) or scene_title


def _must_show(text: str, characters: tuple[Character, ...]) -> tuple[str, ...]:
    items = [char.name for char in characters if char.name in text]
    keywords = (
        "đoản đao", "kiếm", "con chip", "thẻ dữ liệu", "trực thăng", "lan can"
    )
    for keyword in keywords:
        if keyword in text.lower():
            items.append(keyword)
    return tuple(dict.fromkeys(items)) or ("main subject clearly visible",)


def _panels_for_paragraph(
    paragraph: str,
    scene_id: str,
    scene_title: str,
    source_ref: str,
    characters: tuple[Character, ...],
    start_index: int,
    previous_panel_id: str,
    context: str = "",
    next_context: str = "",
) -> list[StoryPanel]:
    panels: list[StoryPanel] = []
    quotes = _QUOTE_RE.findall(paragraph)
    dash = _DASH_RE.match(paragraph)
    sfx = _SFX_RE.match(paragraph.strip())
    narration = _QUOTE_RE.sub("", paragraph).strip(" :")
    present = tuple(char.id for char in characters if char.name in paragraph)
    location = _location_of(scene_title, paragraph)

    def make(dialogue: tuple[DialogueLine, ...], beat_text: str) -> StoryPanel:
        index = start_index + len(panels)
        panel_id = f"p{index + 1:03d}"
        return StoryPanel(
            id=panel_id,
            scene_id=scene_id,
            beat_id=f"{scene_id}-b{index + 1}",
            source_ref=source_ref,
            intent=PanelIntent(
                beat=beat_text[:240],
                continuity=f"continues from {previous_panel_id}" if previous_panel_id else "",
                must_show=_must_show(paragraph, characters),
                anchor=Anchor(0.5, 0.45),
            ),
            characters=present,
            location=location,
            emotion=_emotion_of(paragraph),
            shot=_SHOT_CYCLE[index % len(_SHOT_CYCLE)] if index else "wide_establishing",
            dialogue=dialogue,
            seed=42000 + index,
        )

    if sfx:
        panels.append(
            make(
                (DialogueLine(speaker="SFX", text=sfx.group(1), kind="shout"),),
                f"sound effect moment: {sfx.group(1)}",
            )
        )
        return panels
    if dash and not quotes:
        speaker = _infer_speaker(
            context + " " + paragraph, characters
        ) or _infer_speaker(next_context, characters)
        for chunk in _split_dialogue_words(dash.group(1).strip()):
            panels.append(make((DialogueLine(speaker, chunk),), narration or chunk))
        return panels
    if quotes:
        # One panel per spoken line; narration before the first quote is
        # the beat description, keeping dialogue within bubble limits.
        for quote in quotes:
            before = paragraph[: paragraph.find(quote)]
            after = paragraph[paragraph.find(quote) + len(quote) :]
            speaker = _infer_speaker(
                context + " " + before + after[:120], characters
            ) or _infer_speaker(next_context, characters)
            kind = "shout" if quote.strip().endswith("!") else "speech"
            for chunk in _split_dialogue_words(quote.strip()):
                panels.append(
                    make(
                        (DialogueLine(speaker, chunk, kind),),
                        (narration or quote)[:240],
                    )
                )
        return panels
    panels.append(make((), paragraph[:240]))
    return panels


def page_plans(panels: list[StoryPanel]) -> tuple[PagePlan, ...]:
    pages: list[PagePlan] = []
    index = 0
    while index < len(panels):
        remaining = len(panels) - index
        if remaining >= 4:
            template, count = "grid4", 4
        elif remaining == 3:
            template, count = "hero3", 3
        elif remaining == 2:
            template, count = "rows2", 2
        else:
            template, count = "splash1", 1
        chunk = panels[index : index + count]
        pages.append(
            PagePlan(
                page_number=len(pages) + 1,
                template=template,
                panel_ids=tuple(panel.id for panel in chunk),
            )
        )
        index += count
    return tuple(pages)


def build_storyboard_heuristic(
    chapter_markdown: str,
    chapter_id: str = "",
    characters: tuple[Character, ...] = (),
    source_path: str = "",
) -> Storyboard:
    title = chapter_id or "chapter"
    scenes_raw: list[tuple[str, list[str]]] = []
    current_title = "Mở đầu"
    current_paragraphs: list[str] = []
    for block in re.split(r"\n\s*\n", chapter_markdown):
        block = block.strip()
        if not block:
            continue
        heading = _HEADING_RE.match(block.splitlines()[0])
        if heading:
            level, text = len(heading.group(1)), heading.group(2).strip()
            rest = "\n".join(block.splitlines()[1:]).strip()
            if level == 1:
                title = text
            else:
                if current_paragraphs:
                    scenes_raw.append((current_title, current_paragraphs))
                current_title, current_paragraphs = text, []
            if rest:
                current_paragraphs.append(rest)
            continue
        current_paragraphs.append(block.replace("\n", " "))
    if current_paragraphs:
        scenes_raw.append((current_title, current_paragraphs))

    panels: list[StoryPanel] = []
    scenes: list[Scene] = []
    for scene_index, (scene_title, paragraphs) in enumerate(scenes_raw):
        scene_id = f"scene-{scene_index + 1}"
        scene_panels: list[StoryPanel] = []
        for para_index, paragraph in enumerate(paragraphs):
            previous = panels[-1].id if panels else ""
            previous_text = paragraphs[para_index - 1] if para_index > 0 else ""
            next_text = (
                paragraphs[para_index + 1] if para_index + 1 < len(paragraphs) else ""
            )
            made = _panels_for_paragraph(
                paragraph,
                scene_id,
                scene_title,
                f"{scene_id}/para-{para_index + 1}",
                characters,
                len(panels),
                previous,
                context=previous_text,
                next_context=next_text,
            )
            scene_panels.extend(made)
            panels.extend(made)
        scenes.append(
            Scene(
                id=scene_id,
                title=scene_title,
                location=_location_of(scene_title, " ".join(paragraphs)),
                summary=(paragraphs[0][:200] if paragraphs else ""),
                panel_ids=tuple(panel.id for panel in scene_panels),
            )
        )

    board = Storyboard(
        chapter_id=chapter_id or slugify(title),
        title=title,
        characters=characters,
        scenes=tuple(scenes),
        panels=tuple(panels),
        pages=page_plans(panels),
        source_path=source_path,
        created_by="heuristic",
    )
    return apply_prompts(board)


def with_characters(board: Storyboard, characters: tuple[Character, ...]) -> Storyboard:
    return apply_prompts(replace(board, characters=characters))
