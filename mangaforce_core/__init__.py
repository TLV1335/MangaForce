"""MangaForce core experiment: data, assembly, jobs, storyboard, Gate A."""

from mangaforce_core.fake_provider import FakeProvider
from mangaforce_core.gate import approve, prepare_requests, reject, require_gate_a
from mangaforce_core.heuristic import build_storyboard_heuristic, parse_character_table
from mangaforce_core.jobs import (
    Budget,
    BudgetExceeded,
    JobBatch,
    JobEngine,
    JobItem,
    JobStore,
    build_batch,
)
from mangaforce_core.llm import OpenAICompatibleLLM, build_storyboard_llm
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
from mangaforce_core.prompts import build_prompt, forbidden_words_in
from mangaforce_core.providers import (
    GenerationRequest,
    GenerationResult,
    ImageProvider,
    JobState,
    ProviderError,
)
from mangaforce_core.render import render_page
from mangaforce_core.storage import ProjectStore, RevisionConflict
from mangaforce_core.storyboard import (
    Character,
    DialogueLine,
    GateError,
    GateStatus,
    PagePlan,
    Scene,
    StoryPanel,
    Storyboard,
    StoryboardStore,
)
from mangaforce_core.swarmui import SwarmUIProvider
from mangaforce_core.templates import TEMPLATE_NAMES, panel_count, slots_for
from mangaforce_core.validate import ValidationReport, validate_storyboard

__all__ = [
    "PAGE_HEIGHT",
    "PAGE_WIDTH",
    "SCHEMA_VERSION",
    "TEMPLATE_NAMES",
    "Anchor",
    "Bubble",
    "Budget",
    "BudgetExceeded",
    "Character",
    "DialogueLine",
    "FakeProvider",
    "GateError",
    "GateStatus",
    "GenerationRequest",
    "GenerationResult",
    "ImageProvider",
    "JobBatch",
    "JobEngine",
    "JobItem",
    "JobState",
    "JobStore",
    "OpenAICompatibleLLM",
    "Page",
    "PagePlan",
    "Panel",
    "PanelIntent",
    "Project",
    "ProjectStore",
    "ProviderError",
    "RevisionConflict",
    "Scene",
    "StoryPanel",
    "Storyboard",
    "StoryboardStore",
    "SwarmUIProvider",
    "ValidationError",
    "ValidationReport",
    "approve",
    "build_batch",
    "build_prompt",
    "build_storyboard_heuristic",
    "build_storyboard_llm",
    "forbidden_words_in",
    "panel_count",
    "parse_character_table",
    "prepare_requests",
    "reject",
    "render_page",
    "require_gate_a",
    "slots_for",
    "validate_storyboard",
]
