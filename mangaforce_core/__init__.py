"""MangaForce core experiment: typed data, storage, assembly, jobs."""

from mangaforce_core.fake_provider import FakeProvider
from mangaforce_core.jobs import Budget, BudgetExceeded, JobBatch, JobEngine, JobItem, JobStore
from mangaforce_core.jobs import build_batch
from mangaforce_core.models import (
    PAGE_HEIGHT,
    PAGE_WIDTH,
    SCHEMA_VERSION,
    Anchor,
    Bubble,
    Page,
    Panel,
    PanelIntent,
    Project,
    ValidationError,
)
from mangaforce_core.providers import (
    GenerationRequest,
    GenerationResult,
    ImageProvider,
    JobState,
    ProviderError,
)
from mangaforce_core.render import render_page
from mangaforce_core.storage import ProjectStore, RevisionConflict
from mangaforce_core.swarmui import SwarmUIProvider
from mangaforce_core.templates import TEMPLATE_NAMES, panel_count, slots_for

__all__ = [
    "PAGE_HEIGHT",
    "PAGE_WIDTH",
    "SCHEMA_VERSION",
    "TEMPLATE_NAMES",
    "Anchor",
    "Bubble",
    "Budget",
    "BudgetExceeded",
    "FakeProvider",
    "GenerationRequest",
    "GenerationResult",
    "ImageProvider",
    "JobBatch",
    "JobEngine",
    "JobItem",
    "JobState",
    "JobStore",
    "Page",
    "Panel",
    "PanelIntent",
    "Project",
    "ProjectStore",
    "ProviderError",
    "RevisionConflict",
    "SwarmUIProvider",
    "ValidationError",
    "build_batch",
    "panel_count",
    "render_page",
    "slots_for",
]
