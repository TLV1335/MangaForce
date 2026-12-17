"""Typed domain models for the MangaForce phase-1 core experiment.

Written fresh for this experiment. The *ideas* (one project file as the
source of truth, structured panel intent, deterministic assembly) follow the
2026-12-17 audit conclusions; no code was copied from TT_AutoManga.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SCHEMA_VERSION = 1
PAGE_WIDTH = 1600
PAGE_HEIGHT = 2260
READING_DIRECTIONS = ("rtl", "ltr")


class ValidationError(ValueError):
    """Raised when project data is structurally invalid."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValidationError(message)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


@dataclass(frozen=True)
class Anchor:
    """Focal point of a panel image, as fractions of width/height (0..1).

    Assembly crops around this point so the subject is not cut off.
    """

    x: float = 0.5
    y: float = 0.5

    def validate(self, where: str) -> None:
        _require(_is_number(self.x) and 0.0 <= self.x <= 1.0, f"{where}.anchor.x must be in 0..1")
        _require(_is_number(self.y) and 0.0 <= self.y <= 1.0, f"{where}.anchor.y must be in 0..1")

    def to_dict(self) -> dict[str, Any]:
        return {"x": self.x, "y": self.y}

    @classmethod
    def from_dict(cls, data: Any, where: str) -> Anchor:
        _require(isinstance(data, dict), f"{where}.anchor must be an object")
        anchor = cls(x=data.get("x", 0.5), y=data.get("y", 0.5))
        anchor.validate(where)
        return anchor


@dataclass(frozen=True)
class PanelIntent:
    """Structured intent: what a panel must communicate, kept from MangaForce."""

    beat: str = ""
    continuity: str = ""
    must_show: tuple[str, ...] = ()
    anchor: Anchor = field(default_factory=Anchor)

    def validate(self, where: str) -> None:
        _require(isinstance(self.beat, str), f"{where}.intent.beat must be a string")
        _require(isinstance(self.continuity, str), f"{where}.intent.continuity must be a string")
        _require(
            all(isinstance(item, str) and item for item in self.must_show),
            f"{where}.intent.must_show must contain non-empty strings",
        )
        self.anchor.validate(where)

    def to_dict(self) -> dict[str, Any]:
        return {
            "beat": self.beat,
            "continuity": self.continuity,
            "must_show": list(self.must_show),
            "anchor": self.anchor.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: Any, where: str) -> PanelIntent:
        _require(isinstance(data, dict), f"{where}.intent must be an object")
        must_show = data.get("must_show", [])
        _require(isinstance(must_show, list), f"{where}.intent.must_show must be a list")
        intent = cls(
            beat=data.get("beat", ""),
            continuity=data.get("continuity", ""),
            must_show=tuple(must_show),
            anchor=Anchor.from_dict(data.get("anchor", {}), where),
        )
        intent.validate(where)
        return intent


@dataclass(frozen=True)
class Bubble:
    """A speech bubble placed relative to its panel (fractions, 0..1)."""

    text: str
    speaker: str = ""
    x: float = 0.5
    y: float = 0.16
    width: float = 0.72

    def validate(self, where: str) -> None:
        _require(isinstance(self.text, str) and bool(self.text.strip()), f"{where}.text is empty")
        _require(isinstance(self.speaker, str), f"{where}.speaker must be a string")
        for name in ("x", "y"):
            value = getattr(self, name)
            _require(_is_number(value) and 0.0 <= value <= 1.0, f"{where}.{name} must be in 0..1")
        _require(
            _is_number(self.width) and 0.1 <= self.width <= 1.0,
            f"{where}.width must be in 0.1..1",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "speaker": self.speaker,
            "x": self.x,
            "y": self.y,
            "width": self.width,
        }

    @classmethod
    def from_dict(cls, data: Any, where: str) -> Bubble:
        _require(isinstance(data, dict), f"{where} must be an object")
        bubble = cls(
            text=data.get("text", ""),
            speaker=data.get("speaker", ""),
            x=data.get("x", 0.5),
            y=data.get("y", 0.16),
            width=data.get("width", 0.72),
        )
        bubble.validate(where)
        return bubble


@dataclass(frozen=True)
class Panel:
    id: str
    image_path: str
    intent: PanelIntent = field(default_factory=PanelIntent)
    bubbles: tuple[Bubble, ...] = ()

    def validate(self, where: str) -> None:
        _require(isinstance(self.id, str) and bool(self.id), f"{where}.id is empty")
        _require(
            isinstance(self.image_path, str) and bool(self.image_path),
            f"{where}.image_path is empty",
        )
        self.intent.validate(where)
        for index, bubble in enumerate(self.bubbles):
            bubble.validate(f"{where}.bubbles[{index}]")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "image_path": self.image_path,
            "intent": self.intent.to_dict(),
            "bubbles": [bubble.to_dict() for bubble in self.bubbles],
        }

    @classmethod
    def from_dict(cls, data: Any, where: str) -> Panel:
        _require(isinstance(data, dict), f"{where} must be an object")
        bubbles = data.get("bubbles", [])
        _require(isinstance(bubbles, list), f"{where}.bubbles must be a list")
        panel = cls(
            id=data.get("id", ""),
            image_path=data.get("image_path", ""),
            intent=PanelIntent.from_dict(data.get("intent", {}), where),
            bubbles=tuple(
                Bubble.from_dict(item, f"{where}.bubbles[{index}]")
                for index, item in enumerate(bubbles)
            ),
        )
        panel.validate(where)
        return panel


@dataclass(frozen=True)
class Page:
    id: str
    template: str
    panels: tuple[Panel, ...] = ()

    def validate(self, where: str) -> None:
        _require(isinstance(self.id, str) and bool(self.id), f"{where}.id is empty")
        _require(isinstance(self.template, str) and bool(self.template), f"{where}.template empty")
        _require(bool(self.panels), f"{where}.panels must not be empty")
        seen: set[str] = set()
        for index, panel in enumerate(self.panels):
            panel.validate(f"{where}.panels[{index}]")
            _require(panel.id not in seen, f"{where} has duplicate panel id {panel.id!r}")
            seen.add(panel.id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "template": self.template,
            "panels": [panel.to_dict() for panel in self.panels],
        }

    @classmethod
    def from_dict(cls, data: Any, where: str) -> Page:
        _require(isinstance(data, dict), f"{where} must be an object")
        panels = data.get("panels", [])
        _require(isinstance(panels, list), f"{where}.panels must be a list")
        page = cls(
            id=data.get("id", ""),
            template=data.get("template", ""),
            panels=tuple(
                Panel.from_dict(item, f"{where}.panels[{index}]")
                for index, item in enumerate(panels)
            ),
        )
        page.validate(where)
        return page


@dataclass
class Project:
    """One project = one ``project.json`` source of truth."""

    id: str
    title: str
    pages: tuple[Page, ...] = ()
    schema_version: int = SCHEMA_VERSION
    revision: int = 0
    reading_direction: str = "rtl"
    page_width: int = PAGE_WIDTH
    page_height: int = PAGE_HEIGHT

    def validate(self) -> None:
        _require(
            self.schema_version == SCHEMA_VERSION,
            f"unsupported schema_version {self.schema_version!r}, expected {SCHEMA_VERSION}",
        )
        _require(isinstance(self.id, str) and bool(self.id), "project.id is empty")
        _require(isinstance(self.title, str), "project.title must be a string")
        _require(
            isinstance(self.revision, int) and not isinstance(self.revision, bool)
            and self.revision >= 0,
            "project.revision must be a non-negative integer",
        )
        _require(
            self.reading_direction in READING_DIRECTIONS,
            f"project.reading_direction must be one of {READING_DIRECTIONS}",
        )
        _require(
            self.page_width == PAGE_WIDTH and self.page_height == PAGE_HEIGHT,
            f"phase-1 pages are fixed at {PAGE_WIDTH}x{PAGE_HEIGHT}",
        )
        seen: set[str] = set()
        for index, page in enumerate(self.pages):
            page.validate(f"pages[{index}]")
            _require(page.id not in seen, f"duplicate page id {page.id!r}")
            seen.add(page.id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "title": self.title,
            "revision": self.revision,
            "reading_direction": self.reading_direction,
            "page_width": self.page_width,
            "page_height": self.page_height,
            "pages": [page.to_dict() for page in self.pages],
        }

    @classmethod
    def from_dict(cls, data: Any) -> Project:
        _require(isinstance(data, dict), "project must be a JSON object")
        pages = data.get("pages", [])
        _require(isinstance(pages, list), "project.pages must be a list")
        project = cls(
            id=data.get("id", ""),
            title=data.get("title", ""),
            pages=tuple(
                Page.from_dict(item, f"pages[{index}]") for index, item in enumerate(pages)
            ),
            schema_version=data.get("schema_version", SCHEMA_VERSION),
            revision=data.get("revision", 0),
            reading_direction=data.get("reading_direction", "rtl"),
            page_width=data.get("page_width", PAGE_WIDTH),
            page_height=data.get("page_height", PAGE_HEIGHT),
        )
        project.validate()
        return project
