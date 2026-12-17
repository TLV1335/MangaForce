"""LLM storyboard provider interface + OpenAI-compatible adapter (phase 3).

Configuration comes from the environment only:
``MANGAFORCE_LLM_BASE_URL``, ``MANGAFORCE_LLM_MODEL``, ``MANGAFORCE_LLM_API_KEY``
(or ``OPENAI_API_KEY``). The key is sent as a bearer header and is never
logged or written to storyboard files. Calls and token usage (when the
API returns it) are counted so chapter cost is measurable.
"""

from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Protocol

from mangaforce_core.heuristic import page_plans, slugify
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


class LLMError(RuntimeError):
    """Base class for LLM provider failures."""


class LLMConnectionError(LLMError):
    pass


class LLMTimeoutError(LLMError):
    pass


class LLMHTTPError(LLMError):
    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"HTTP {status}: {body[:500]}")
        self.status = status
        self.body = body


class LLMResponseError(LLMError):
    pass


@dataclass(frozen=True)
class LLMUsage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "calls": self.calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }


@dataclass(frozen=True)
class LLMResult:
    text: str
    model: str
    usage: LLMUsage


class StoryboardLLM(Protocol):
    def complete(self, system: str, user: str) -> LLMResult: ...


@dataclass
class OpenAICompatibleLLM:
    base_url: str = ""
    model: str = ""
    api_key: str = field(default="", repr=False)
    timeout: float = 120.0
    usage: LLMUsage = field(default_factory=LLMUsage)

    def __post_init__(self) -> None:
        self.base_url = (
            self.base_url
            or os.environ.get("MANGAFORCE_LLM_BASE_URL", "https://api.openai.com/v1")
        ).rstrip("/")
        self.model = self.model or os.environ.get("MANGAFORCE_LLM_MODEL", "")
        if not self.api_key:
            self.api_key = os.environ.get("MANGAFORCE_LLM_API_KEY", "") or os.environ.get(
                "OPENAI_API_KEY", ""
            )

    def complete(self, system: str, user: str) -> LLMResult:
        if not self.model:
            raise LLMError("no LLM model configured (set MANGAFORCE_LLM_MODEL)")
        payload = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0.4,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                **({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}),
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise LLMHTTPError(exc.code, exc.read().decode("utf-8", "replace")) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise LLMTimeoutError(f"LLM timed out after {self.timeout}s") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise LLMTimeoutError(f"LLM timed out after {self.timeout}s") from exc
            raise LLMConnectionError(f"cannot reach LLM at {self.base_url}: {exc}") from exc
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMResponseError(f"unexpected LLM response shape: {str(data)[:300]}") from exc
        raw_usage = data.get("usage", {}) if isinstance(data, dict) else {}
        call_usage = LLMUsage(
            calls=1,
            prompt_tokens=int(raw_usage.get("prompt_tokens", 0)),
            completion_tokens=int(raw_usage.get("completion_tokens", 0)),
            total_tokens=int(raw_usage.get("total_tokens", 0)),
        )
        self.usage = LLMUsage(
            calls=self.usage.calls + 1,
            prompt_tokens=self.usage.prompt_tokens + call_usage.prompt_tokens,
            completion_tokens=self.usage.completion_tokens + call_usage.completion_tokens,
            total_tokens=self.usage.total_tokens + call_usage.total_tokens,
        )
        return LLMResult(text=str(text), model=self.model, usage=call_usage)


_SYSTEM_PROMPT = """You convert a Vietnamese webnovel chapter into a manga storyboard.
Reply with ONLY a JSON object, no markdown fences:
{"title": str, "scenes": [{"title": str, "location": str, "summary": str,
"panels": [{"beat": str, "continuity": str, "must_show": [str],
"characters": [character_id], "location": str, "emotion": str,
"shot": "wide_establishing|medium_shot|close_up|medium_two_shot|action",
"dialogue": [{"speaker": character_id, "text": str, "kind": "speech"}]}]}]}
Rules: one clear action or emotion per panel; dialogue at most 18 words,
split longer lines across panels; every dialogue line needs a speaker;
beat/must_show/location in English visual terms; keep character ids from
the registry given by the user."""


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.startswith("json"):
            cleaned = cleaned[4:]
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise LLMResponseError("LLM reply contained no JSON object")
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LLMResponseError(f"LLM reply is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise LLMResponseError("LLM storyboard JSON must be an object")
    return data


def build_storyboard_llm(
    chapter_markdown: str,
    llm: StoryboardLLM,
    chapter_id: str = "",
    characters: tuple[Character, ...] = (),
    source_path: str = "",
) -> Storyboard:
    registry = "\n".join(
        f"- {char.id}: {char.name} ({char.appearance}; {char.outfit})"
        for char in characters
    ) or "(no registry; invent stable ids)"
    result = llm.complete(
        _SYSTEM_PROMPT,
        f"Character registry:\n{registry}\n\nChapter markdown:\n{chapter_markdown}",
    )
    data = _extract_json(result.text)
    panels: list[StoryPanel] = []
    scenes: list[Scene] = []
    for scene_index, raw_scene in enumerate(data.get("scenes", [])):
        scene_id = f"scene-{scene_index + 1}"
        scene_panels: list[StoryPanel] = []
        for raw_panel in raw_scene.get("panels", []):
            index = len(panels)
            panel = StoryPanel(
                id=f"p{index + 1:03d}",
                scene_id=scene_id,
                beat_id=f"{scene_id}-b{index + 1}",
                source_ref=scene_id,
                intent=PanelIntent(
                    beat=str(raw_panel.get("beat", "")),
                    continuity=str(raw_panel.get("continuity", "")),
                    must_show=tuple(str(item) for item in raw_panel.get("must_show", [])),
                    anchor=Anchor(0.5, 0.45),
                ),
                characters=tuple(str(item) for item in raw_panel.get("characters", [])),
                location=str(raw_panel.get("location", raw_scene.get("location", ""))),
                emotion=str(raw_panel.get("emotion", "")),
                shot=str(raw_panel.get("shot", "medium_shot")),
                dialogue=tuple(
                    DialogueLine(
                        speaker=str(line.get("speaker", "")),
                        text=str(line.get("text", "")),
                        kind=str(line.get("kind", "speech")),
                    )
                    for line in raw_panel.get("dialogue", [])
                ),
                seed=42000 + index,
            )
            scene_panels.append(panel)
            panels.append(panel)
        scenes.append(
            Scene(
                id=scene_id,
                title=str(raw_scene.get("title", scene_id)),
                location=str(raw_scene.get("location", "")),
                summary=str(raw_scene.get("summary", "")),
                panel_ids=tuple(panel.id for panel in scene_panels),
            )
        )
    if not panels:
        raise LLMResponseError("LLM storyboard contained no panels")
    title = str(data.get("title", chapter_id or "chapter"))
    board = Storyboard(
        chapter_id=chapter_id or slugify(title),
        title=title,
        characters=characters,
        scenes=tuple(scenes),
        panels=tuple(panels),
        pages=page_plans(panels),
        source_path=source_path,
        created_by=f"llm:{result.model}",
        llm_usage=result.usage.to_dict(),
    )
    return apply_prompts(board)
