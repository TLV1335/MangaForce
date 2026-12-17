"""Phase 4: Gate B + panel QA ("readable panel") + reroll + exceptions.

The user's rubric is strict and logic-first: a panel passes only when a
reader can immediately tell who is doing what, limbs/pose/positions are
logically correct, and the image tells its story on its own. Beautiful ink
or dynamic composition never compensates for a logic error: any hard fail
forces verdict=fail regardless of axis scores.

Pixel QA (Pillow) is only a side gate for size/colour/blank/contrast. It
can hard-fail colour residue or a blank image, but it can never pass a
panel by itself (audit lesson: pixel-only QA once passed 20/20 bad pages).
Passing requires a vision or human/agent review with axis scores.

Written fresh; no code copied from TT_AutoManga.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Protocol

from PIL import Image

from mangaforce_core.jobs import Budget, JobBatch, JobEngine, JobItem, JobStore
from mangaforce_core.providers import GenerationRequest, ImageProvider, JobState
from mangaforce_core.storyboard import StoryPanel, Storyboard

QA_SCHEMA_VERSION = 1

RUBRIC = (
    "Judge this manga panel strictly, logic first. It passes only if a "
    "reader can immediately tell who is doing what, limbs, pose and "
    "positions are logically correct, the character count matches the "
    "intent, and the image tells its story on its own. Beautiful ink or "
    "dynamic composition NEVER compensates for a logic error. If the "
    "action is unreadable, anatomy/pose/position logic is wrong, the "
    "character count is wrong, extra objects/people appear, colour "
    "remains in a black-and-white panel, or stray text/frames appear, "
    "list the matching hard_fail and the verdict must be fail."
)


class Verdict(Enum):
    PASS = "pass"
    FAIL = "fail"
    NEEDS_HUMAN = "needs_human"


class HardFail(Enum):
    ACTION_UNREADABLE = "action_unreadable"
    ANATOMY_LOGIC = "anatomy_logic"
    POSE_POSITION_LOGIC = "pose_position_logic"
    WRONG_CHARACTER_COUNT = "wrong_character_count"
    EXTRA_OBJECTS = "extra_objects"
    COLOR_RESIDUE = "color_residue"
    TEXT_OR_FRAME = "text_or_frame"
    BLANK_IMAGE = "blank_image"
    WRONG_SIZE = "wrong_size"


class ReviewSource(Enum):
    PIXEL = "pixel"
    VISION = "vision"
    HUMAN = "human"
    AGENT = "agent"


class GateBError(RuntimeError):
    """Raised when assembly/export is attempted with unapproved panels."""


class VisionError(RuntimeError):
    pass


class VisionConnectionError(VisionError):
    pass


class VisionTimeoutError(VisionError):
    pass


class VisionHTTPError(VisionError):
    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"HTTP {status}: {body[:500]}")
        self.status = status
        self.body = body


class VisionResponseError(VisionError):
    pass


@dataclass(frozen=True)
class AxisScores:
    readability: float = 0.0  # action clarity: who does what, at a glance
    anatomy_logic: float = 0.0  # limbs, pose, positions
    character_count: float = 0.0  # count + identity vs intent
    composition: float = 0.0  # storytelling composition
    ink_cleanliness: float = 0.0  # monochrome ink, no stray text/frame

    def validate(self) -> None:
        for name in (
            "readability",
            "anatomy_logic",
            "character_count",
            "composition",
            "ink_cleanliness",
        ):
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or not 0.0 <= value <= 10.0:
                raise ValueError(f"axis score {name}={value!r} outside 0..10")

    @property
    def overall(self) -> float:
        return round(
            0.30 * self.readability
            + 0.30 * self.anatomy_logic
            + 0.15 * self.character_count
            + 0.15 * self.composition
            + 0.10 * self.ink_cleanliness,
            3,
        )

    def to_dict(self) -> dict[str, float]:
        return {
            "readability": self.readability,
            "anatomy_logic": self.anatomy_logic,
            "character_count": self.character_count,
            "composition": self.composition,
            "ink_cleanliness": self.ink_cleanliness,
            "overall": self.overall,
        }

    @classmethod
    def from_dict(cls, data: Any) -> AxisScores:
        if not isinstance(data, dict):
            raise ValueError("scores must be an object")
        scores = cls(
            readability=float(data.get("readability", 0.0)),
            anatomy_logic=float(data.get("anatomy_logic", 0.0)),
            character_count=float(data.get("character_count", data.get("count", 0.0))),
            composition=float(data.get("composition", 0.0)),
            ink_cleanliness=float(
                data.get("ink_cleanliness", data.get("ink", 0.0))
            ),
        )
        scores.validate()
        return scores


@dataclass(frozen=True)
class PixelQA:
    width: int
    height: int
    mean_saturation: float
    colorful_fraction: float  # pixels with saturation > 0.15
    mean_value: float
    contrast_std: float
    ink_fraction: float  # pixels darker than 80
    white_fraction: float  # pixels brighter than 240
    hard_fails: tuple[HardFail, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "mean_saturation": round(self.mean_saturation, 4),
            "colorful_fraction": round(self.colorful_fraction, 4),
            "mean_value": round(self.mean_value, 2),
            "contrast_std": round(self.contrast_std, 2),
            "ink_fraction": round(self.ink_fraction, 4),
            "white_fraction": round(self.white_fraction, 4),
            "hard_fails": [fail.value for fail in self.hard_fails],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PixelQA:
        return cls(
            width=int(data.get("width", 0)),
            height=int(data.get("height", 0)),
            mean_saturation=float(data.get("mean_saturation", 0.0)),
            colorful_fraction=float(data.get("colorful_fraction", 0.0)),
            mean_value=float(data.get("mean_value", 0.0)),
            contrast_std=float(data.get("contrast_std", 0.0)),
            ink_fraction=float(data.get("ink_fraction", 0.0)),
            white_fraction=float(data.get("white_fraction", 0.0)),
            hard_fails=tuple(
                HardFail(str(item)) for item in data.get("hard_fails", [])
            ),
        )


def analyze_pixel_qa(
    image_path: Path,
    expected_size: tuple[int, int] | None = None,
    max_mean_saturation: float = 0.06,
    max_colorful_fraction: float = 0.10,
) -> PixelQA:
    """Side-gate pixel checks. Never sufficient to pass a panel alone."""
    with Image.open(image_path) as source:
        width, height = source.size
        sample = source.convert("RGB")
        sample.thumbnail((208, 304))
        pixels = list(sample.getdata())
    saturations: list[float] = []
    values: list[float] = []
    for red, green, blue in pixels:
        top, bottom = max(red, green, blue), min(red, green, blue)
        saturations.append(0.0 if top == 0 else (top - bottom) / top)
        values.append((red + green + blue) / 3.0)
    count = max(1, len(pixels))
    mean_sat = sum(saturations) / count
    colorful = sum(1 for sat in saturations if sat > 0.15) / count
    mean_value = sum(values) / count
    variance = sum((value - mean_value) ** 2 for value in values) / count
    contrast = variance**0.5
    ink = sum(1 for value in values if value < 80) / count
    white = sum(1 for value in values if value > 240) / count
    black = sum(1 for value in values if value < 15) / count
    hard: list[HardFail] = []
    if expected_size is not None and (width, height) != expected_size:
        hard.append(HardFail.WRONG_SIZE)
    if mean_sat > max_mean_saturation or colorful > max_colorful_fraction:
        hard.append(HardFail.COLOR_RESIDUE)
    if white > 0.98 or black > 0.98 or contrast < 2.0:
        hard.append(HardFail.BLANK_IMAGE)
    return PixelQA(
        width=width,
        height=height,
        mean_saturation=mean_sat,
        colorful_fraction=colorful,
        mean_value=mean_value,
        contrast_std=contrast,
        ink_fraction=ink,
        white_fraction=white,
        hard_fails=tuple(hard),
    )


def image_hash(image_path: Path) -> str:
    digest = hashlib.sha256()
    with open(image_path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def panel_context_hash(board: Storyboard, panel: StoryPanel, prompt: str) -> str:
    """Binds a verdict to storyboard content + panel intent + prompt."""
    payload = json.dumps(
        {
            "storyboard": board.content_hash(),
            "panel": panel.to_dict(),
            "prompt": prompt,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def derive_verdict(
    scores: AxisScores | None,
    hard_fails: tuple[HardFail, ...],
    source: ReviewSource,
) -> Verdict:
    """Hard fails win over any score; pixel-only can never pass."""
    if hard_fails:
        return Verdict.FAIL
    if scores is None or source is ReviewSource.PIXEL:
        return Verdict.NEEDS_HUMAN
    if scores.readability < 5.0 or scores.anatomy_logic < 5.0:
        return Verdict.FAIL
    if (
        scores.readability >= 6.5
        and scores.anatomy_logic >= 6.5
        and scores.character_count >= 6.0
        and scores.composition >= 6.0
        and scores.ink_cleanliness >= 5.0
        and scores.overall >= 6.5
    ):
        return Verdict.PASS
    return Verdict.NEEDS_HUMAN


@dataclass
class PanelQA:
    panel_id: str
    variant_id: str
    image_path: str
    image_hash: str
    context_hash: str
    source: ReviewSource
    scores: AxisScores | None = None
    hard_fails: tuple[HardFail, ...] = ()
    notes: str = ""
    pixel: PixelQA | None = None
    expected_characters: int = 0
    reroll_index: int = 0
    seed: int = -1
    cost_generations: int = 1
    cost_seconds: float = 0.0
    override_reason: str = ""
    override_by: str = ""
    human_decision: str = ""  # "" | "override" | "rejected"

    @property
    def verdict(self) -> Verdict:
        if self.human_decision == "rejected":
            return Verdict.FAIL
        return derive_verdict(self.scores, self.hard_fails, self.source)

    @property
    def gate_b_ok(self) -> bool:
        if self.verdict is Verdict.PASS:
            return True
        return bool(
            self.human_decision == "override" and self.override_reason.strip()
        )

    def is_current(self, image_path: Path, context_hash: str) -> bool:
        return (
            self.context_hash == context_hash
            and Path(image_path).exists()
            and self.image_hash == image_hash(Path(image_path))
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "panel_id": self.panel_id,
            "variant_id": self.variant_id,
            "image_path": self.image_path,
            "image_hash": self.image_hash,
            "context_hash": self.context_hash,
            "source": self.source.value,
            "verdict": self.verdict.value,
            "scores": self.scores.to_dict() if self.scores else None,
            "hard_fails": [fail.value for fail in self.hard_fails],
            "notes": self.notes,
            "pixel": self.pixel.to_dict() if self.pixel else None,
            "expected_characters": self.expected_characters,
            "reroll_index": self.reroll_index,
            "seed": self.seed,
            "cost_generations": self.cost_generations,
            "cost_seconds": self.cost_seconds,
            "override_reason": self.override_reason,
            "override_by": self.override_by,
            "human_decision": self.human_decision,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PanelQA:
        scores = data.get("scores")
        pixel = data.get("pixel")
        return cls(
            panel_id=str(data["panel_id"]),
            variant_id=str(data.get("variant_id", "")),
            image_path=str(data.get("image_path", "")),
            image_hash=str(data.get("image_hash", "")),
            context_hash=str(data.get("context_hash", "")),
            source=ReviewSource(str(data.get("source", "human"))),
            scores=AxisScores.from_dict(scores) if scores else None,
            hard_fails=tuple(
                HardFail(str(item)) for item in data.get("hard_fails", [])
            ),
            notes=str(data.get("notes", "")),
            pixel=PixelQA.from_dict(pixel) if pixel else None,
            expected_characters=int(data.get("expected_characters", 0)),
            reroll_index=int(data.get("reroll_index", 0)),
            seed=int(data.get("seed", -1)),
            cost_generations=int(data.get("cost_generations", 1)),
            cost_seconds=float(data.get("cost_seconds", 0.0)),
            override_reason=str(data.get("override_reason", "")),
            override_by=str(data.get("override_by", "")),
            human_decision=str(data.get("human_decision", "")),
        )


@dataclass
class QAReport:
    chapter_id: str
    records: list[PanelQA] = field(default_factory=list)
    revision: int = 0
    schema_version: int = QA_SCHEMA_VERSION

    def for_panel(self, panel_id: str) -> list[PanelQA]:
        return [record for record in self.records if record.panel_id == panel_id]

    def selected(self, panel_id: str) -> PanelQA | None:
        """Best passing variant (highest overall, earliest on tie)."""
        passing = [r for r in self.for_panel(panel_id) if r.gate_b_ok]
        if not passing:
            return None
        return max(
            passing,
            key=lambda r: (
                r.scores.overall if r.scores else 0.0,
                -r.reroll_index,
            ),
        )

    def exceptions(self, panel_ids: list[str] | None = None) -> list[dict[str, Any]]:
        """Panels with no passing variant: the human exception queue."""
        ids = panel_ids or sorted({r.panel_id for r in self.records})
        queue: list[dict[str, Any]] = []
        for panel_id in ids:
            if self.selected(panel_id) is not None:
                continue
            records = self.for_panel(panel_id)
            queue.append(
                {
                    "panel_id": panel_id,
                    "variants_tried": len(records),
                    "rerolls": max((r.reroll_index for r in records), default=0),
                    "hard_fails": sorted(
                        {fail.value for r in records for fail in r.hard_fails}
                    ),
                    "verdicts": [r.verdict.value for r in records],
                    "cost_generations": sum(r.cost_generations for r in records),
                    "cost_seconds": round(
                        sum(r.cost_seconds for r in records), 1
                    ),
                    "notes": [r.notes for r in records if r.notes],
                }
            )
        return queue

    def summary(self) -> dict[str, Any]:
        panels = sorted({r.panel_id for r in self.records})
        return {
            "chapter_id": self.chapter_id,
            "panels": len(panels),
            "records": len(self.records),
            "passing_panels": sum(
                1 for panel_id in panels if self.selected(panel_id)
            ),
            "exceptions": self.exceptions(),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "chapter_id": self.chapter_id,
            "revision": self.revision,
            "records": [record.to_dict() for record in self.records],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> QAReport:
        if int(data.get("schema_version", 0)) != QA_SCHEMA_VERSION:
            raise ValueError(
                f"unsupported QA schema_version {data.get('schema_version')!r}"
            )
        return cls(
            chapter_id=str(data.get("chapter_id", "")),
            records=[PanelQA.from_dict(item) for item in data.get("records", [])],
            revision=int(data.get("revision", 0)),
        )


class QAStore:
    """Atomic + CAS persistence for qa.json (phase-1 discipline)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def load(self) -> QAReport:
        return QAReport.from_dict(json.loads(self.path.read_text(encoding="utf-8")))

    def save(self, report: QAReport, expected_revision: int) -> int:
        with self._lock:
            current: int | None = self.load().revision if self.path.exists() else None
            expected = None if expected_revision < 0 else expected_revision
            if current != expected:
                raise RuntimeError(
                    f"{self.path} is at revision {current}, save expected {expected}"
                )
            report.revision = expected_revision + 1
            payload = json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n"
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(f".{self.path.name}.tmp-{os.getpid()}")
            try:
                with open(tmp, "w", encoding="utf-8") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp, self.path)
            finally:
                tmp.unlink(missing_ok=True)
            return report.revision


def require_gate_b(
    board: Storyboard,
    report: QAReport,
    images: dict[str, Path],
    prompts: dict[str, str] | None = None,
    page_number: int | None = None,
) -> dict[str, PanelQA]:
    """Every panel (or one page's panels) must pass or carry an override.

    Verdicts are bound to image + storyboard/prompt hashes: editing the
    storyboard, prompt or image after review invalidates the verdict.
    There is no default bypass.
    """
    prompts = prompts or {}
    if page_number is None:
        panel_ids = [panel.id for panel in board.panels]
    else:
        pages = [p for p in board.pages if p.page_number == page_number]
        if not pages:
            raise GateBError(f"page {page_number} not in storyboard")
        panel_ids = list(pages[0].panel_ids)
    chosen: dict[str, PanelQA] = {}
    blocked: list[str] = []
    for panel_id in panel_ids:
        panel = board.panel(panel_id)
        image_path = images.get(panel_id)
        if image_path is None or not Path(image_path).exists():
            blocked.append(f"{panel_id}: no image")
            continue
        context = panel_context_hash(board, panel, prompts.get(panel_id, panel.prompt))
        current = [
            record
            for record in report.for_panel(panel_id)
            if record.is_current(Path(image_path), context)
        ]
        passing = [record for record in current if record.gate_b_ok]
        if not passing:
            reasons = sorted(
                {fail.value for r in current for fail in r.hard_fails}
            )
            stale = len(report.for_panel(panel_id)) - len(current)
            detail = ",".join(reasons) or "no current verdict"
            if stale:
                detail += f"; {stale} stale verdict(s) invalidated"
            blocked.append(f"{panel_id}: {detail}")
            continue
        chosen[panel_id] = max(
            passing,
            key=lambda r: (r.scores.overall if r.scores else 0.0, -r.reroll_index),
        )
    if blocked:
        raise GateBError(
            "Gate B blocked assembly/export:\n" + "\n".join(blocked)
        )
    return chosen


# --- Reviewers -----------------------------------------------------------


@dataclass(frozen=True)
class ReviewResult:
    scores: AxisScores | None
    hard_fails: tuple[HardFail, ...] = ()
    notes: str = ""
    source: ReviewSource = ReviewSource.VISION


class PanelReviewer(Protocol):
    def review(
        self, panel: StoryPanel, image_path: Path, prompt: str = ""
    ) -> ReviewResult: ...


_HARD_ALIASES = {
    "action": HardFail.ACTION_UNREADABLE,
    "unreadable_action": HardFail.ACTION_UNREADABLE,
    "anatomy": HardFail.ANATOMY_LOGIC,
    "pose": HardFail.POSE_POSITION_LOGIC,
    "position": HardFail.POSE_POSITION_LOGIC,
    "character_count": HardFail.WRONG_CHARACTER_COUNT,
    "count": HardFail.WRONG_CHARACTER_COUNT,
    "extra_people": HardFail.EXTRA_OBJECTS,
    "extra_object": HardFail.EXTRA_OBJECTS,
    "color": HardFail.COLOR_RESIDUE,
    "colour_residue": HardFail.COLOR_RESIDUE,
    "text": HardFail.TEXT_OR_FRAME,
    "frame": HardFail.TEXT_OR_FRAME,
    "border": HardFail.TEXT_OR_FRAME,
    "blank": HardFail.BLANK_IMAGE,
    "size": HardFail.WRONG_SIZE,
}


def _parse_hard_fails(raw: Any) -> tuple[HardFail, ...]:
    fails: list[HardFail] = []
    for item in raw or []:
        name = str(item).strip().lower().replace(" ", "_").replace("-", "_")
        try:
            fail = HardFail(name)
        except ValueError:
            fail = _HARD_ALIASES.get(name)  # type: ignore[assignment]
        if fail is not None and fail not in fails:
            fails.append(fail)
    return tuple(fails)


def parse_vision_verdict(text: str) -> ReviewResult:
    """Tolerant parser: fences/prose around one JSON object are OK."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise VisionResponseError("vision reply contained no JSON object")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise VisionResponseError(f"vision reply is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise VisionResponseError("vision verdict must be a JSON object")
    raw_scores = data.get("scores", data)
    try:
        scores = AxisScores.from_dict(raw_scores)
    except (ValueError, TypeError) as exc:
        raise VisionResponseError(f"vision scores invalid: {exc}") from exc
    return ReviewResult(
        scores=scores,
        hard_fails=_parse_hard_fails(data.get("hard_fails", [])),
        notes=str(data.get("notes", "")),
        source=ReviewSource.VISION,
    )


@dataclass
class OpenAICompatibleVisionReviewer:
    """Vision review via an OpenAI-compatible chat endpoint.

    Env: MANGAFORCE_VISION_BASE_URL / _MODEL / _API_KEY, falling back to
    the MANGAFORCE_LLM_* settings from phase 3. The key is never logged
    or persisted.
    """

    base_url: str = ""
    model: str = ""
    api_key: str = field(default="", repr=False)
    timeout: float = 120.0
    calls: int = 0

    def __post_init__(self) -> None:
        self.base_url = (
            self.base_url
            or os.environ.get("MANGAFORCE_VISION_BASE_URL", "")
            or os.environ.get("MANGAFORCE_LLM_BASE_URL", "https://api.openai.com/v1")
        ).rstrip("/")
        self.model = (
            self.model
            or os.environ.get("MANGAFORCE_VISION_MODEL", "")
            or os.environ.get("MANGAFORCE_LLM_MODEL", "")
        )
        if not self.api_key:
            self.api_key = (
                os.environ.get("MANGAFORCE_VISION_API_KEY", "")
                or os.environ.get("MANGAFORCE_LLM_API_KEY", "")
                or os.environ.get("OPENAI_API_KEY", "")
            )

    def review(
        self, panel: StoryPanel, image_path: Path, prompt: str = ""
    ) -> ReviewResult:
        if not self.model:
            raise VisionError(
                "no vision model configured (set MANGAFORCE_VISION_MODEL)"
            )
        encoded = base64.b64encode(Path(image_path).read_bytes()).decode("ascii")
        intent = (
            f"Panel intent: beat={panel.intent.beat!r} "
            f"must_show={list(panel.intent.must_show)} "
            f"characters={list(panel.characters)} "
            f"expected_character_count={len(panel.characters)} "
            f"location={panel.location!r} shot={panel.shot!r}"
        )
        user_text = (
            f"{intent}\nGeneration prompt: {prompt or panel.prompt}\n"
            "Reply with ONLY JSON: {\"scores\": {\"readability\": 0-10, "
            "\"anatomy_logic\": 0-10, \"character_count\": 0-10, "
            "\"composition\": 0-10, \"ink_cleanliness\": 0-10}, "
            "\"hard_fails\": [..], \"notes\": \"..\"}. Hard fail names: "
            + ", ".join(fail.value for fail in HardFail)
        )
        payload = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": RUBRIC},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": user_text},
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:image/png;base64,{encoded}"
                                },
                            },
                        ],
                    },
                ],
                "temperature": 0.0,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                **(
                    {"Authorization": f"Bearer {self.api_key}"}
                    if self.api_key
                    else {}
                ),
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise VisionHTTPError(
                exc.code, exc.read().decode("utf-8", "replace")
            ) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise VisionTimeoutError(
                f"vision review timed out after {self.timeout}s"
            ) from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise VisionTimeoutError(
                    f"vision review timed out after {self.timeout}s"
                ) from exc
            raise VisionConnectionError(
                f"cannot reach vision API at {self.base_url}: {exc}"
            ) from exc
        self.calls += 1
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise VisionResponseError(
                f"unexpected vision response shape: {str(data)[:300]}"
            ) from exc
        return parse_vision_verdict(str(text))


def review_panel(
    board: Storyboard,
    panel: StoryPanel,
    image_path: Path,
    result: ReviewResult,
    prompt: str = "",
    variant_id: str = "",
    reroll_index: int = 0,
    seed: int = -1,
    cost_seconds: float = 0.0,
    expected_size: tuple[int, int] | None = None,
) -> PanelQA:
    """Combine pixel side-gate + reviewer verdict into one QA record."""
    pixel = analyze_pixel_qa(Path(image_path), expected_size=expected_size)
    hard = tuple(dict.fromkeys([*result.hard_fails, *pixel.hard_fails]))
    return PanelQA(
        panel_id=panel.id,
        variant_id=variant_id or Path(image_path).stem,
        image_path=str(image_path),
        image_hash=image_hash(Path(image_path)),
        context_hash=panel_context_hash(board, panel, prompt or panel.prompt),
        source=result.source,
        scores=result.scores,
        hard_fails=hard,
        notes=result.notes,
        pixel=pixel,
        expected_characters=len(panel.characters),
        reroll_index=reroll_index,
        seed=seed,
        cost_seconds=cost_seconds,
    )


def load_manual_verdicts(path: Path) -> list[dict[str, Any]]:
    """Manual/agent verdicts from JSON: a list, or {"verdicts": [...]}.

    Each entry: panel_id, image_path, scores, hard_fails, notes, source
    (human|agent), seed, reroll_index. This lets a human or the agent
    record an eyeball verdict without any vision API key.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = data.get("verdicts", []) if isinstance(data, dict) else data
    if not isinstance(entries, list):
        raise ValueError("manual verdicts must be a list or {verdicts: [...]}")
    return [dict(entry) for entry in entries]


def apply_manual_verdict(
    board: Storyboard, entry: dict[str, Any], base_dir: Path | None = None
) -> PanelQA:
    panel = board.panel(str(entry["panel_id"]))
    image_path = Path(str(entry["image_path"]))
    if base_dir is not None and not image_path.is_absolute():
        image_path = Path(base_dir) / image_path
    source = ReviewSource(str(entry.get("source", "human")))
    if source is ReviewSource.PIXEL:
        raise ValueError("manual verdict source must be human or agent")
    result = ReviewResult(
        scores=AxisScores.from_dict(entry["scores"]) if entry.get("scores") else None,
        hard_fails=_parse_hard_fails(entry.get("hard_fails", [])),
        notes=str(entry.get("notes", "")),
        source=source,
    )
    return review_panel(
        board,
        panel,
        image_path,
        result,
        prompt=str(entry.get("prompt", panel.prompt)),
        variant_id=str(entry.get("variant_id", "")),
        reroll_index=int(entry.get("reroll_index", 0)),
        seed=int(entry.get("seed", -1)),
        cost_seconds=float(entry.get("cost_seconds", 0.0)),
    )


# --- Reroll loop ---------------------------------------------------------

ReviewerFn = Callable[[StoryPanel, Path, GenerationRequest], ReviewResult]


@dataclass(frozen=True)
class RerollConfig:
    max_rerolls_per_panel: int = 2  # extra generations after the first
    max_total_generations: int = 64
    max_estimated_gpu_seconds: float = 3600.0
    estimated_seconds_per_generation: float = 40.0
    seed_stride: int = 1000


def run_reroll_loop(
    board: Storyboard,
    requests: list[GenerationRequest],
    provider: ImageProvider,
    reviewer: ReviewerFn,
    out_dir: Path,
    config: RerollConfig | None = None,
    existing: QAReport | None = None,
) -> QAReport:
    """Generate -> review -> reroll failed panels within hard caps.

    Panels that already pass (in ``existing``) are never regenerated.
    Failed variants are kept for comparison. When the reroll/budget cap
    is hit the panel lands in the exception queue; nothing spends past
    the cap.
    """
    config = config or RerollConfig()
    report = existing or QAReport(chapter_id=board.chapter_id)
    out_dir = Path(out_dir)
    budget = Budget(
        max_variants_per_panel=config.max_rerolls_per_panel + 1,
        max_rerolls_per_panel=config.max_rerolls_per_panel + 1,
        max_total_generations=config.max_total_generations,
        max_estimated_gpu_seconds=config.max_estimated_gpu_seconds,
        estimated_seconds_per_generation=config.estimated_seconds_per_generation,
    )
    batch = JobBatch(batch_id=f"{board.chapter_id}-gate-b", items=[], budget=budget)
    store = JobStore(out_dir / "jobs.json")
    engine = JobEngine(provider, store, out_dir / "assets")
    spent = sum(record.cost_generations for record in report.records)
    for request in requests:
        panel = board.panel(request.panel_id)
        if report.selected(request.panel_id) is not None:
            continue
        prior = report.for_panel(request.panel_id)
        attempt = max((r.reroll_index for r in prior), default=-1) + 1
        while attempt <= config.max_rerolls_per_panel:
            if spent + 1 > config.max_total_generations:
                break
            estimated = (spent + 1) * config.estimated_seconds_per_generation
            if estimated > config.max_estimated_gpu_seconds:
                break
            seed = request.seed
            if seed >= 0:
                seed = request.seed + attempt * config.seed_stride
            variant = replace(request, seed=seed, variant_index=attempt)
            item = JobItem(
                item_id=f"{request.panel_id}-v{attempt}", request=variant
            )
            batch.items.append(item)
            if store.path.exists():
                store.save(batch, expected_revision=batch.revision)
            engine.run(batch)
            spent += 1
            if item.state is not JobState.SUCCEEDED:
                report.records.append(
                    PanelQA(
                        panel_id=request.panel_id,
                        variant_id=item.item_id,
                        image_path=item.output_path,
                        image_hash="",
                        context_hash=panel_context_hash(
                            board, panel, request.prompt
                        ),
                        source=ReviewSource.PIXEL,
                        hard_fails=(HardFail.BLANK_IMAGE,),
                        notes=f"generation failed: {item.error}",
                        expected_characters=len(panel.characters),
                        reroll_index=attempt,
                        seed=seed,
                        cost_seconds=item.duration_seconds,
                    )
                )
                attempt += 1
                continue
            result = reviewer(panel, Path(item.output_path), variant)
            record = review_panel(
                board,
                panel,
                Path(item.output_path),
                result,
                prompt=request.prompt,
                variant_id=item.item_id,
                reroll_index=attempt,
                seed=seed,
                cost_seconds=item.duration_seconds,
                expected_size=(request.width, request.height),
            )
            report.records.append(record)
            if record.verdict is Verdict.PASS:
                break
            attempt += 1
    return report


# --- Calibration fixture: the user's four complex scenes -----------------

COMPLEX_SCENES: tuple[dict[str, Any], ...] = (
    {
        "panel_id": "fight",
        "seed": 200,
        "beat": "two swordsmen clash katanas on a ruined rooftop",
        "characters": ("swordsman", "rival"),
        "scores": {
            "readability": 3.0,
            "anatomy_logic": 3.0,
            "character_count": 6.0,
            "composition": 8.0,
            "ink_cleanliness": 8.0,
        },
        "hard_fails": [
            "action_unreadable",
            "anatomy_logic",
            "pose_position_logic",
        ],
        "notes": "User verdict: FAIL. Cannot tell it is a fight; one figure "
        "is unrecognisable, limbs are wrong. Dynamic ink does not save it.",
    },
    {
        "panel_id": "two_people",
        "seed": 201,
        "beat": "a boy and a girl stand together on the school rooftop at night",
        "characters": ("boy", "girl"),
        "scores": {
            "readability": 8.0,
            "anatomy_logic": 8.0,
            "character_count": 9.0,
            "composition": 9.0,
            "ink_cleanliness": 8.0,
        },
        "hard_fails": [],
        "notes": "User verdict: PASS. Tells its own story on its own.",
    },
    {
        "panel_id": "studying",
        "seed": 202,
        "beat": "three students study together at classroom desks",
        "characters": ("girl_long", "girl_short", "boy_glasses"),
        "scores": {
            "readability": 6.0,
            "anatomy_logic": 3.0,
            "character_count": 3.0,
            "composition": 7.0,
            "ink_cleanliness": 9.0,
        },
        "hard_fails": [
            "anatomy_logic",
            "pose_position_logic",
            "wrong_character_count",
        ],
        "notes": "User verdict: FAIL. Short-haired girl's hand is missing/"
        "illogical; the boy behind sits impossibly high. Five people "
        "were drawn instead of three.",
    },
    {
        "panel_id": "playing",
        "seed": 203,
        "beat": "three friends play soccer on the school field",
        "characters": ("boy", "girl_ponytail", "friend"),
        "scores": {
            "readability": 3.0,
            "anatomy_logic": 2.0,
            "character_count": 5.0,
            "composition": 4.0,
            "ink_cleanliness": 8.0,
        },
        "hard_fails": [
            "action_unreadable",
            "anatomy_logic",
            "pose_position_logic",
            "extra_objects",
        ],
        "notes": "User verdict: FAIL at first glance. Stiff, wrong logic, "
        "wrong poses, image errors (extra person, multiple warped balls).",
    },
)


def complex_scene_board() -> Storyboard:
    """Storyboard matching the four calibration scenes (one page)."""
    from mangaforce_core.models import PanelIntent
    from mangaforce_core.storyboard import Character, PagePlan, Scene

    characters: dict[str, Character] = {}
    panels: list[StoryPanel] = []
    for scene in COMPLEX_SCENES:
        for char_id in scene["characters"]:
            characters.setdefault(
                char_id, Character(id=char_id, name=char_id)
            )
        panels.append(
            StoryPanel(
                id=scene["panel_id"],
                scene_id="complex",
                beat_id=scene["panel_id"],
                source_ref="complex_scenes",
                intent=PanelIntent(
                    beat=scene["beat"], must_show=(scene["beat"],)
                ),
                characters=tuple(scene["characters"]),
                seed=int(scene["seed"]),
            )
        )
    return Storyboard(
        chapter_id="complex-scenes-calibration",
        title="Complex scenes calibration (user verdicts 2026-12-17)",
        characters=tuple(characters.values()),
        scenes=(
            Scene(
                id="complex",
                title="Complex scenes",
                panel_ids=tuple(p.id for p in panels),
            ),
        ),
        panels=tuple(panels),
        pages=(
            PagePlan(
                page_number=1,
                template="grid4",
                panel_ids=tuple(p.id for p in panels),
            ),
        ),
    )


def complex_scene_report(root: Path) -> tuple[Storyboard, QAReport, dict[str, Path]]:
    """User verdicts + pixel QA over the real generated scene images."""
    board = complex_scene_board()
    report = QAReport(chapter_id=board.chapter_id)
    images: dict[str, Path] = {}
    for scene in COMPLEX_SCENES:
        image_path = (
            Path(root) / scene["panel_id"] / "assets" / "panel-1-v0.png"
        )
        images[scene["panel_id"]] = image_path
        entry = {
            "panel_id": scene["panel_id"],
            "image_path": str(image_path),
            "scores": scene["scores"],
            "hard_fails": scene["hard_fails"],
            "notes": scene["notes"],
            "source": "human",
            "seed": scene["seed"],
        }
        report.records.append(apply_manual_verdict(board, entry))
    return board, report, images
