"""Typed storyboard model + Gate A state (phase 3).

Chapter markdown becomes outline scenes and panels with structured intent.
Gate A is on by default: a storyboard must be validated and approved, and
the approval is bound to a content hash, so editing after approval forces
re-approval before any image generation. Written fresh; no code copied.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from mangaforce_core.models import PanelIntent, ValidationError

STORYBOARD_SCHEMA_VERSION = 1
# Measured on the user's RTX 4050: first real panel (incl. model load).
MEASURED_FIRST_PANEL_SECONDS = 51.9


class GateStatus(Enum):
    DRAFT = "draft"
    VALIDATED = "validated"
    APPROVED = "approved"
    REJECTED = "rejected"


class GateError(RuntimeError):
    """Raised when generation is attempted without a valid Gate A approval."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValidationError(message)


@dataclass(frozen=True)
class Character:
    id: str
    name: str
    appearance: str = ""  # English tags, injected into every prompt
    outfit: str = ""
    role: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "appearance": self.appearance,
            "outfit": self.outfit,
            "role": self.role,
        }

    @classmethod
    def from_dict(cls, data: Any) -> Character:
        _require(isinstance(data, dict), "character must be an object")
        char = cls(
            id=str(data.get("id", "")),
            name=str(data.get("name", "")),
            appearance=str(data.get("appearance", "")),
            outfit=str(data.get("outfit", "")),
            role=str(data.get("role", "")),
        )
        _require(bool(char.id and char.name), "character id/name must not be empty")
        return char


@dataclass(frozen=True)
class DialogueLine:
    speaker: str  # character id, display name, or "" if unknown (validator flags)
    text: str
    kind: str = "speech"  # speech | thought | narration | shout

    def to_dict(self) -> dict[str, Any]:
        return {"speaker": self.speaker, "text": self.text, "kind": self.kind}

    @classmethod
    def from_dict(cls, data: Any) -> DialogueLine:
        _require(isinstance(data, dict), "dialogue line must be an object")
        return cls(
            speaker=str(data.get("speaker", "")),
            text=str(data.get("text", "")),
            kind=str(data.get("kind", "speech")),
        )


@dataclass(frozen=True)
class StoryPanel:
    id: str
    scene_id: str
    beat_id: str
    source_ref: str
    intent: PanelIntent = field(default_factory=PanelIntent)
    characters: tuple[str, ...] = ()
    location: str = ""
    emotion: str = ""
    shot: str = "medium_shot"
    camera: str = ""
    dialogue: tuple[DialogueLine, ...] = ()
    prompt: str = ""  # built by prompts.py; editable before generation
    negative_prompt: str = ""
    seed: int = -1
    base_tags: str = ""  # danbooru scene tags for tag-model families
    location_block: str = ""  # fixed location tags, injected per panel
    composition: str = ""  # composition preset name, e.g. solo-low-angle
    prompt_format: str = ""  # "" = by model family; else explicit override

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "scene_id": self.scene_id,
            "beat_id": self.beat_id,
            "source_ref": self.source_ref,
            "intent": self.intent.to_dict(),
            "characters": list(self.characters),
            "location": self.location,
            "emotion": self.emotion,
            "shot": self.shot,
            "camera": self.camera,
            "dialogue": [line.to_dict() for line in self.dialogue],
            "prompt": self.prompt,
            "negative_prompt": self.negative_prompt,
            "seed": self.seed,
            "base_tags": self.base_tags,
            "location_block": self.location_block,
            "composition": self.composition,
            "prompt_format": self.prompt_format,
        }

    @classmethod
    def from_dict(cls, data: Any) -> StoryPanel:
        _require(isinstance(data, dict), "story panel must be an object")
        panel_id = str(data.get("id", ""))
        return cls(
            id=panel_id,
            scene_id=str(data.get("scene_id", "")),
            beat_id=str(data.get("beat_id", "")),
            source_ref=str(data.get("source_ref", "")),
            intent=PanelIntent.from_dict(data.get("intent", {}), panel_id or "panel"),
            characters=tuple(str(item) for item in data.get("characters", [])),
            location=str(data.get("location", "")),
            emotion=str(data.get("emotion", "")),
            shot=str(data.get("shot", "medium_shot")),
            camera=str(data.get("camera", "")),
            dialogue=tuple(DialogueLine.from_dict(item) for item in data.get("dialogue", [])),
            prompt=str(data.get("prompt", "")),
            negative_prompt=str(data.get("negative_prompt", "")),
            seed=int(data.get("seed", -1)),
            base_tags=str(data.get("base_tags", "")),
            location_block=str(data.get("location_block", "")),
            composition=str(data.get("composition", "")),
            prompt_format=str(data.get("prompt_format", "")),
        )


@dataclass(frozen=True)
class Scene:
    id: str
    title: str
    location: str = ""
    summary: str = ""
    panel_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "location": self.location,
            "summary": self.summary,
            "panel_ids": list(self.panel_ids),
        }

    @classmethod
    def from_dict(cls, data: Any) -> Scene:
        _require(isinstance(data, dict), "scene must be an object")
        return cls(
            id=str(data.get("id", "")),
            title=str(data.get("title", "")),
            location=str(data.get("location", "")),
            summary=str(data.get("summary", "")),
            panel_ids=tuple(str(item) for item in data.get("panel_ids", [])),
        )


@dataclass(frozen=True)
class PagePlan:
    page_number: int
    template: str
    panel_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_number": self.page_number,
            "template": self.template,
            "panel_ids": list(self.panel_ids),
        }

    @classmethod
    def from_dict(cls, data: Any) -> PagePlan:
        _require(isinstance(data, dict), "page plan must be an object")
        return cls(
            page_number=int(data.get("page_number", 0)),
            template=str(data.get("template", "")),
            panel_ids=tuple(str(item) for item in data.get("panel_ids", [])),
        )


@dataclass
class Storyboard:
    chapter_id: str
    title: str
    characters: tuple[Character, ...] = ()
    scenes: tuple[Scene, ...] = ()
    panels: tuple[StoryPanel, ...] = ()
    pages: tuple[PagePlan, ...] = ()
    schema_version: int = STORYBOARD_SCHEMA_VERSION
    revision: int = 0
    reading_direction: str = "rtl"
    source_path: str = ""
    created_by: str = "heuristic"  # heuristic | llm:<model>
    gate_status: GateStatus = GateStatus.DRAFT
    gate_hash: str = ""  # content hash at approval/validation time
    gate_note: str = ""
    llm_usage: dict[str, Any] = field(default_factory=dict)
    style_profile: str = ""  # fixed style block injected into every prompt
    location_blocks: dict[str, str] = field(default_factory=dict)

    def panel(self, panel_id: str) -> StoryPanel:
        for panel in self.panels:
            if panel.id == panel_id:
                return panel
        raise KeyError(panel_id)

    def content_dict(self) -> dict[str, Any]:
        """The parts Gate A approves; gate/revision/usage are excluded."""
        return {
            "schema_version": self.schema_version,
            "chapter_id": self.chapter_id,
            "title": self.title,
            "reading_direction": self.reading_direction,
            "style_profile": self.style_profile,
            "location_blocks": dict(self.location_blocks),
            "characters": [char.to_dict() for char in self.characters],
            "scenes": [scene.to_dict() for scene in self.scenes],
            "panels": [panel.to_dict() for panel in self.panels],
            "pages": [page.to_dict() for page in self.pages],
        }

    def content_hash(self) -> str:
        payload = json.dumps(self.content_dict(), ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @property
    def gate_is_current(self) -> bool:
        return bool(self.gate_hash) and self.gate_hash == self.content_hash()

    def estimate(self, variants_per_panel: int = 1) -> dict[str, Any]:
        generations = len(self.panels) * variants_per_panel
        return {
            "scenes": len(self.scenes),
            "panels": len(self.panels),
            "pages": len(self.pages),
            "generations": generations,
            "estimated_gpu_seconds": generations * MEASURED_FIRST_PANEL_SECONDS,
            "estimate_basis": (
                f"{MEASURED_FIRST_PANEL_SECONDS}s/panel measured on first real "
                "panel incl. model load; later panels likely faster"
            ),
        }

    def to_dict(self) -> dict[str, Any]:
        data = self.content_dict()
        data.update(
            {
                "revision": self.revision,
                "source_path": self.source_path,
                "created_by": self.created_by,
                "gate_status": self.gate_status.value,
                "gate_hash": self.gate_hash,
                "gate_note": self.gate_note,
                "llm_usage": self.llm_usage,
            }
        )
        return data

    @classmethod
    def from_dict(cls, data: Any) -> Storyboard:
        _require(isinstance(data, dict), "storyboard must be a JSON object")
        version = int(data.get("schema_version", 0))
        _require(
            version == STORYBOARD_SCHEMA_VERSION,
            f"unsupported storyboard schema_version {version!r}",
        )
        board = cls(
            chapter_id=str(data.get("chapter_id", "")),
            title=str(data.get("title", "")),
            characters=tuple(Character.from_dict(item) for item in data.get("characters", [])),
            scenes=tuple(Scene.from_dict(item) for item in data.get("scenes", [])),
            panels=tuple(StoryPanel.from_dict(item) for item in data.get("panels", [])),
            pages=tuple(PagePlan.from_dict(item) for item in data.get("pages", [])),
            schema_version=version,
            revision=int(data.get("revision", 0)),
            reading_direction=str(data.get("reading_direction", "rtl")),
            source_path=str(data.get("source_path", "")),
            created_by=str(data.get("created_by", "heuristic")),
            gate_status=GateStatus(str(data.get("gate_status", "draft"))),
            gate_hash=str(data.get("gate_hash", "")),
            gate_note=str(data.get("gate_note", "")),
            llm_usage=dict(data.get("llm_usage", {})),
            style_profile=str(data.get("style_profile", "")),
            location_blocks={
                str(k): str(v)
                for k, v in dict(data.get("location_blocks", {})).items()
            },
        )
        _require(bool(board.chapter_id), "storyboard.chapter_id is empty")
        return board


class StoryboardStore:
    """Atomic + CAS persistence for storyboard.json (phase-1 discipline)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def load(self) -> Storyboard:
        return Storyboard.from_dict(json.loads(self.path.read_text(encoding="utf-8")))

    def save(self, board: Storyboard, expected_revision: int) -> int:
        with self._lock:
            current: int | None = self.load().revision if self.path.exists() else None
            expected_current = None if expected_revision < 0 else expected_revision
            if current != expected_current:
                raise RuntimeError(
                    f"{self.path} is at revision {current}, save expected {expected_current}"
                )
            board.revision = expected_revision + 1
            payload = json.dumps(board.to_dict(), ensure_ascii=False, indent=2) + "\n"
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.path.with_name(f".{self.path.name}.tmp-{os.getpid()}")
            try:
                with open(tmp_path, "w", encoding="utf-8") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_path, self.path)
            finally:
                tmp_path.unlink(missing_ok=True)
            return board.revision
