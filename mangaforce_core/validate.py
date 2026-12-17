"""Semantic storyboard validation (phase 3): mandatory before render.

Hard errors block generation; warnings are for Gate A review. Issues are
reported per panel so a human (or the LLM path) can fix exactly what is
wrong instead of re-rolling blindly.
"""

from __future__ import annotations

from dataclasses import dataclass

from mangaforce_core.heuristic import MAX_DIALOGUE_WORDS
from mangaforce_core.prompts import (
    composition_conflicts,
    forbidden_words_in,
    prose_segments,
)
from mangaforce_core.storyboard import Storyboard
from mangaforce_core.templates import panel_count

NARRATION_SPEAKERS = {"", "SFX", "Dẫn truyện", "narration"}


@dataclass(frozen=True)
class ValidationIssue:
    severity: str  # error | warning
    code: str
    panel_id: str  # "" for storyboard-level issues
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "severity": self.severity,
            "code": self.code,
            "panel_id": self.panel_id,
            "message": self.message,
        }


@dataclass(frozen=True)
class ValidationReport:
    issues: tuple[ValidationIssue, ...] = ()

    @property
    def errors(self) -> tuple[ValidationIssue, ...]:
        return tuple(issue for issue in self.issues if issue.severity == "error")

    @property
    def warnings(self) -> tuple[ValidationIssue, ...]:
        return tuple(issue for issue in self.issues if issue.severity == "warning")

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "errors": [issue.to_dict() for issue in self.errors],
            "warnings": [issue.to_dict() for issue in self.warnings],
        }

    def summary(self) -> str:
        lines = [f"validate: ok={self.ok} errors={len(self.errors)} "
                 f"warnings={len(self.warnings)}"]
        for issue in self.issues:
            where = issue.panel_id or "-"
            lines.append(f"  [{issue.severity}] {where} {issue.code}: {issue.message}")
        return "\n".join(lines)


def validate_storyboard(
    board: Storyboard,
    unknown_character_severity: str = "warning",
    max_dialogue_words: int = MAX_DIALOGUE_WORDS,
) -> ValidationReport:
    issues: list[ValidationIssue] = []

    def add(severity: str, code: str, panel_id: str, message: str) -> None:
        issues.append(ValidationIssue(severity, code, panel_id, message))

    if not board.panels:
        add("error", "no_panels", "", "storyboard has no panels")
    registry = {char.id for char in board.characters}
    registry_names = {char.name for char in board.characters}
    seen_ids: set[str] = set()
    previous = None
    for panel in board.panels:
        if panel.id in seen_ids:
            add("error", "duplicate_panel_id", panel.id, "panel id is duplicated")
        seen_ids.add(panel.id)
        if not panel.intent.beat.strip():
            add("error", "missing_beat", panel.id, "panel has no beat")
        if not panel.intent.must_show:
            add("error", "missing_must_show", panel.id, "panel has no must_show items")
        if not panel.prompt.strip():
            add("error", "missing_prompt", panel.id, "panel prompt is empty")
        for word in forbidden_words_in(panel.base_tags):
            add(
                "error", "forbidden_base_tag", panel.id,
                f"base_tags contains {word!r}; framing is assembly's job",
            )
        if panel.base_tags and prose_segments(panel.base_tags):
            add(
                "warning", "base_tags_prose", panel.id,
                "base_tags contains prose segments; tag models need "
                "short danbooru tags, prose is dropped at build time",
            )
        for conflict in composition_conflicts(panel.shot, panel.composition):
            add("warning", "composition_conflict", panel.id, conflict)
        registry_by_id = {char.id: char for char in board.characters}
        for char_id in panel.characters:
            char = registry_by_id.get(char_id)
            if char is not None and not (char.appearance or char.outfit):
                add(
                    "warning", "empty_character_block", panel.id,
                    f"character {char_id!r} has no appearance/outfit block",
                )
        if panel.location and not (
            panel.location_block or board.location_blocks.get(panel.location)
        ):
            # panel.location itself may already be English tags; only warn
            # when it looks like prose that cannot inject as a block.
            if prose_segments(panel.location):
                add(
                    "warning", "missing_location_block", panel.id,
                    "location is prose with no location_block tags",
                )
        for word in forbidden_words_in(panel.prompt):
            add(
                "error", "forbidden_prompt_word", panel.id,
                f"prompt contains {word!r}; framing is assembly's job",
            )
        for char_id in panel.characters:
            if registry and char_id not in registry:
                add(
                    unknown_character_severity, "unknown_character", panel.id,
                    f"character {char_id!r} is not in the registry",
                )
        for line in panel.dialogue:
            if len(line.text.split()) > max_dialogue_words:
                add(
                    "error", "dialogue_too_long", panel.id,
                    f"dialogue has {len(line.text.split())} words, "
                    f"bubble limit is {max_dialogue_words}: {line.text[:60]!r}",
                )
            if line.kind in ("speech", "thought", "shout") and not line.speaker.strip():
                add(
                    "error", "dialogue_without_speaker", panel.id,
                    f"dialogue has no speaker: {line.text[:60]!r}",
                )
            elif (
                line.speaker
                and line.speaker not in NARRATION_SPEAKERS
                and registry
                and line.speaker not in registry
                and line.speaker not in registry_names
            ):
                add(
                    unknown_character_severity, "unknown_speaker", panel.id,
                    f"speaker {line.speaker!r} is not in the registry",
                )
        if previous is not None and panel.scene_id == previous.scene_id:
            if (
                panel.location
                and previous.location
                and panel.location != previous.location
                and not panel.intent.continuity.strip()
            ):
                add(
                    "warning", "continuity_location_jump", panel.id,
                    "location changed inside one scene without continuity note",
                )
            if (
                panel.characters
                and previous.characters
                and not set(panel.characters) & set(previous.characters)
                and not panel.intent.continuity.strip()
            ):
                add(
                    "warning", "continuity_character_jump", panel.id,
                    "no character carries over from previous panel and no "
                    "continuity note explains the cut",
                )
        previous = panel

    planned: list[str] = []
    for page in board.pages:
        try:
            capacity = panel_count(page.template)
        except Exception:
            add(
                "error", "unknown_template", "",
                f"page {page.page_number} uses unknown template {page.template!r}",
            )
            continue
        if len(page.panel_ids) > capacity:
            add(
                "error", "page_over_capacity", "",
                f"page {page.page_number} has {len(page.panel_ids)} panels, "
                f"template {page.template} holds {capacity}",
            )
        if not page.panel_ids:
            add("error", "empty_page", "", f"page {page.page_number} has no panels")
        planned.extend(page.panel_ids)
    missing = [panel.id for panel in board.panels if panel.id not in planned]
    if missing:
        add(
            "error", "panels_not_on_pages", "",
            f"panels missing from page plan: {', '.join(missing)}",
        )
    return ValidationReport(issues=tuple(issues))
