"""Typed image-provider interface for the phase-2 experiment.

Written fresh. Endpoint/payload shapes for SwarmUI were learned from the
TT_AutoManga integration (see ``swarmui.py``); no code was copied.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol


class ProviderError(RuntimeError):
    """Base class for image-provider failures."""


class ProviderConnectionError(ProviderError):
    """The provider could not be reached at all."""


class ProviderTimeoutError(ProviderError):
    """The provider did not answer within the configured timeout."""


class ProviderHTTPError(ProviderError):
    """The provider answered with a non-200 HTTP status; body is kept."""

    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"HTTP {status}: {body[:500]}")
        self.status = status
        self.body = body


class ProviderResponseError(ProviderError):
    """The provider answered 200 but the payload was not usable."""


class JobState(Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class LoraSpec:
    name: str
    weight: float = 1.0


@dataclass(frozen=True)
class GenerationRequest:
    panel_id: str
    prompt: str
    negative_prompt: str = ""
    model: str = ""
    seed: int = -1
    width: int = 832
    height: int = 1216
    steps: int = 28
    cfg_scale: float = 7.0
    sampler: str = ""
    loras: tuple[LoraSpec, ...] = ()
    variant_index: int = 0
    prompt_meta: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        if not self.panel_id:
            raise ValueError("panel_id is empty")
        if not self.prompt.strip():
            raise ValueError(f"prompt for panel {self.panel_id!r} is empty")
        if self.width <= 0 or self.height <= 0:
            raise ValueError("width/height must be positive")
        if self.steps <= 0:
            raise ValueError("steps must be positive")
        if self.variant_index < 0:
            raise ValueError("variant_index must be >= 0")


@dataclass(frozen=True)
class Provenance:
    provider: str
    model: str
    seed: int
    prompt: str
    negative_prompt: str = ""
    width: int = 0
    height: int = 0
    steps: int = 0
    cfg_scale: float = 0.0
    sampler: str = ""
    loras: tuple[LoraSpec, ...] = ()
    duration_seconds: float = 0.0
    extra: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "model": self.model,
            "seed": self.seed,
            "prompt": self.prompt,
            "negative_prompt": self.negative_prompt,
            "width": self.width,
            "height": self.height,
            "steps": self.steps,
            "cfg_scale": self.cfg_scale,
            "sampler": self.sampler,
            "loras": [{"name": lora.name, "weight": lora.weight} for lora in self.loras],
            "duration_seconds": self.duration_seconds,
            "extra": dict(self.extra),
        }


@dataclass(frozen=True)
class GenerationResult:
    image_bytes: bytes
    provenance: Provenance


@dataclass(frozen=True)
class ProviderCapabilities:
    name: str
    max_concurrency: int = 1
    supports_dry_run: bool = False
    models: tuple[str, ...] = ()


@dataclass(frozen=True)
class HealthReport:
    provider: str
    ok: bool
    detail: str
    models: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProviderHandle:
    handle_id: str
    panel_id: str


class ImageProvider(Protocol):
    """One panel at a time; the job engine owns batching and budgets."""

    def capabilities(self) -> ProviderCapabilities: ...

    def doctor(self) -> HealthReport: ...

    def submit(self, request: GenerationRequest) -> ProviderHandle: ...

    def poll(self, handle: ProviderHandle) -> JobState: ...

    def cancel(self, handle: ProviderHandle) -> None: ...

    def fetch(self, handle: ProviderHandle) -> GenerationResult: ...
