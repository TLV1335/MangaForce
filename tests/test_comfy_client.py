from __future__ import annotations

import io
import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from scripts import comfy_client as comfy_client_module
from scripts import pipeline_core
from scripts.comfy_client import (
    DEFAULT_NEGATIVE_BASE,
    MANGA_STYLE_TAGS,
    ROOT,
    apply_regional_conditioning,
    build_panel_prompt,
    build_region_prompt,
    check_server_health,
    compute_panel_dimensions,
    ensure_manga_style_tags,
    is_vpred_workflow,
    render_storyboard,
    request_with_retry,
    resolve_drafts_dir,
    select_primary_oc_ref,
    select_regional_oc_refs,
    validate_prompt_detail,
    validate_storyboard_semantics,
)
from scripts.generate_char_ref import generate_char_ref
from scripts.pipeline_core import approve_gate_a, approve_gate_b, read_run_record, sha256_file


def test_p0_structured_prompt_compilation_mutations_and_validation() -> None:
    base_panel: dict[str, Any] = {
        "panel_id": "p01_01",
        "characters": ["hero"],
        "action": {"actor": "hero", "verb": "click", "object": "computer_mouse"},
        "environment": {
            "place": "rented_room",
            "fixed_landmarks": ["desk_edge"],
            "light": "side_light",
        },
        "state": {"outfit": "linen_shirt", "pose": "seated", "position": "on_right"},
        "acting": {"gaze_target": "monitor", "mouth": "half_smile"},
        "must_show": ["lit_screen"],
        "prompt_tags": (
            "hero clicks computer_mouse in rented_room, desk_edge, linen_shirt, seated, "
            "on_right, gaze at monitor, half_smile, lit_screen"
        ),
    }
    modes = ("draft", "final", "refine")
    mutations = (
        ("action", "verb", "lift"),
        ("action", "object", "coffee_cup"),
        ("environment", "place", "train_station"),
        ("environment", "light", "overhead_light"),
        ("state", "outfit", "raincoat"),
        ("state", "position", "on_left"),
        ("acting", "mouth", "pressed_lips"),
        ("acting", "gaze_target", "doorway"),
    )

    assert validate_prompt_detail(base_panel) == []
    for mode in modes:
        baseline = build_panel_prompt(base_panel, mode=mode)
        structured_only = {**base_panel, "prompt_tags": ""}
        assert validate_prompt_detail(structured_only) == []
        for field, key, value in mutations:
            changed = json.loads(json.dumps(base_panel))
            changed[field][key] = value
            assert build_panel_prompt(changed, mode=mode) != baseline, (mode, field, key)

        changed_must_show = {**base_panel, "must_show": ["lit_screen", "portal_flash"]}
        assert build_panel_prompt(changed_must_show, mode=mode) != baseline

        prompt = build_panel_prompt(structured_only, mode=mode).lower()
        for tag in (
            "click",
            "computer mouse",
            "rented room",
            "desk edge",
            "side light",
            "linen shirt",
            "seated",
            "on right",
            "monitor",
            "half smile",
            "lit screen",
        ):
            assert tag in prompt, (mode, tag, baseline)

    invalid_panels = (
        {**base_panel, "action": {"actor": "hero", "verb": "", "object": ""}},
        {**base_panel, "environment": {"place": "", "fixed_landmarks": [], "light": ""}},
        {**base_panel, "environment": {"unknown_cue": "lost"}},
        {**base_panel, "state": {}},
        {**base_panel, "acting": {"mouth": "  "}},
        {**base_panel, "must_show": []},
        {
            **base_panel,
            "characters": ["hero", "friend"],
            "action": {"verb": "click", "object": "computer_mouse"},
        },
    )
    for invalid in invalid_panels:
        assert validate_prompt_detail(invalid), invalid


def test_draft_word_budget_preserves_required_tags_and_removes_duplicates() -> None:
    panel = {
        "action": {"verb": "pressing", "object": "computer_mouse"},
        "environment": {"place": "dark_room"},
        "must_show": ["button_seam", "computer_desk"],
        "prompt_tags": ", ".join(
            ["Dark Room", "button seam", "pressing computer mouse"]
            + [f"spare detail {i}" for i in range(40)]
        ),
    }
    prompt = build_panel_prompt(panel, mode="draft")
    tags = prompt.lower().split(", ")
    assert len(prompt.split()) <= 55
    for required in ("pressing computer mouse", "dark room", "button seam", "computer desk"):
        assert tags.count(required) == 1
    assert "visible" not in prompt
    panel["must_show"] = [" ".join(f"landmark{i}" for i in range(60))]
    with pytest.raises(ValueError, match="55"):
        build_panel_prompt(panel, mode="draft")


def test_p0_state_and_acting_invalidate_nemu_approval() -> None:
    base_page: dict[str, Any] = {
        "page_number": 1,
        "layout": "custom",
        "reading_order": "rtl",
        "panels": [
            {
                "panel_id": "p01_01",
                "box": [0.0, 0.0, 1.0, 1.0],
                "characters": ["hero"],
                "action": {"actor": "hero", "verb": "read", "object": "monitor"},
                "environment": {"place": "room", "fixed_landmarks": ["desk"]},
                "state": {"outfit": "linen_shirt"},
                "acting": {"mouth": "neutral"},
                "must_show": ["monitor"],
                "prompt_tags": "hero reading monitor in room",
            }
        ],
    }
    for field, key, value in (
        ("state", "outfit", "armor"),
        ("acting", "mouth", "half_smile"),
    ):
        changed_page = json.loads(json.dumps(base_page))
        changed_page["panels"][0][field][key] = value
        assert pipeline_core.compute_nemu_hash(changed_page) != pipeline_core.compute_nemu_hash(
            base_page
        )
        assert pipeline_core.classify_storyboard_change(base_page, changed_page) == "visual_changed"


def test_p0_vpred_adapter_status_is_reported_before_submit(
    tmp_path: Path,
    mock_comfy: tuple[_MockComfyState, str],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state, server_url = mock_comfy
    pose_file = tmp_path / "pose_bank" / "hero_stance.png"
    pose_file.parent.mkdir(parents=True)
    pose_file.write_bytes(_make_png_bytes())
    storyboard_path = tmp_path / "p0_adapter_storyboard.json"
    storyboard_path.write_text(
        json.dumps(
            {
                "chapter_id": "p0_adapter",
                "reading_order": "rtl",
                "pages": [
                    {
                        "page_number": 1,
                        "panels": [
                            {
                                "panel_id": "p0_adapter_panel",
                                "box": [0.0, 0.0, 1.0, 1.0],
                                "pose_id": "hero_stance",
                                "characters": ["hero"],
                                "action": {"actor": "hero", "verb": "wait", "object": "desk"},
                                "environment": {"place": "room", "fixed_landmarks": ["desk"]},
                                "must_show": ["desk"],
                                "face_expected": False,
                                "prompt_tags": "empty room with a desk",
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    original_queue_prompt = comfy_client_module.queue_prompt

    def check_adapter_warning_before_submit(
        server: str, workflow: dict[str, Any], client_id: str | None = None
    ) -> dict[str, Any]:
        warning = capsys.readouterr().err
        assert "V-pred" in warning
        assert "ControlNet=bypassed" in warning
        assert "IP-Adapter=not_requested" in warning
        assert "p0_adapter_panel" in warning
        assert "wait desk" in workflow["2"]["inputs"]["text"]
        assert "visible desk" in workflow["2"]["inputs"]["text"]
        return original_queue_prompt(server, workflow, client_id=client_id)

    monkeypatch.setattr(comfy_client_module, "queue_prompt", check_adapter_warning_before_submit)
    rendered = render_storyboard(
        storyboard_path=storyboard_path,
        server_url=server_url,
        workflow_path=ROOT / "workflows" / "manga_panel_api.json",
        workspace_dir=tmp_path,
        out_dir=tmp_path / "p0_adapter_output",
        poll_interval=0.01,
    )
    assert len(rendered) == 1
    assert state.queued_payloads


def _make_png_bytes(
    width: int = 64,
    height: int = 64,
    color: tuple[int, int, int] = (240, 240, 240),
) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


class _MockComfyState:
    def __init__(self, fail_prompt_count: int = 0) -> None:
        self.lock = threading.Lock()
        self.fail_prompt_count = fail_prompt_count
        self.health_calls = 0
        self.uploaded_files: list[str] = []
        self.queued_payloads: list[dict[str, Any]] = []
        self.prompt_ids: list[str] = []
        self.history_polls: dict[str, int] = {}
        self.view_requests: list[dict[str, list[str]]] = []
        self.png_bytes = _make_png_bytes(64, 64)


def _start_mock_comfy_server(state: _MockComfyState) -> tuple[ThreadingHTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def _send_json(self, code: int, payload: object) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/system_stats":
                with state.lock:
                    state.health_calls += 1
                self._send_json(200, {"system": {"os": "linux"}, "devices": [{"name": "T4"}]})
                return

            if parsed.path.startswith("/history/"):
                prompt_id = urllib.parse.unquote(parsed.path.removeprefix("/history/"))
                with state.lock:
                    count = state.history_polls.get(prompt_id, 0)
                    state.history_polls[prompt_id] = count + 1
                    idx = state.prompt_ids.index(prompt_id) if prompt_id in state.prompt_ids else -1
                    workflow = state.queued_payloads[idx]["prompt"] if idx >= 0 else {}
                if count == 0:
                    self._send_json(200, {})
                    return
                out_node = "16" if "16" in workflow else "7"
                self._send_json(
                    200,
                    {
                        prompt_id: {
                            "status": {"completed": True, "status_str": "success"},
                            "outputs": {
                                out_node: {
                                    "images": [
                                        {
                                            "filename": f"{prompt_id}.png",
                                            "subfolder": "",
                                            "type": "output",
                                        }
                                    ]
                                }
                            },
                        }
                    },
                )
                return

            if parsed.path == "/view":
                qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
                with state.lock:
                    state.view_requests.append(qs)
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(state.png_bytes)))
                self.end_headers()
                self.wfile.write(state.png_bytes)
                return

            self._send_json(404, {"error": f"Unknown GET path: {parsed.path}"})

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)

            if self.path == "/upload/image":
                match = re.search(rb'filename="([^"]+)"', body)
                filename = match.group(1).decode("utf-8") if match else "uploaded.png"
                with state.lock:
                    state.uploaded_files.append(filename)
                self._send_json(200, {"name": filename, "subfolder": "", "type": "input"})
                return

            if self.path == "/prompt":
                with state.lock:
                    if state.fail_prompt_count > 0:
                        state.fail_prompt_count -= 1
                        self._send_json(502, {"error": "Transient tunnel 502"})
                        return
                    payload = json.loads(body.decode("utf-8"))
                    state.queued_payloads.append(payload)
                    prompt_id = f"mock-prompt-{len(state.queued_payloads)}"
                    state.prompt_ids.append(prompt_id)
                self._send_json(200, {"prompt_id": prompt_id, "number": len(state.queued_payloads)})
                return

            self._send_json(404, {"error": f"Unknown POST path: {self.path}"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}"


@pytest.fixture
def mock_comfy() -> Iterator[tuple[_MockComfyState, str]]:
    state = _MockComfyState()
    server, url = _start_mock_comfy_server(state)
    try:
        yield state, url
    finally:
        server.shutdown()
        server.server_close()


def test_build_panel_prompt_with_registry_and_select_primary_oc(tmp_path: Path) -> None:
    ref1 = tmp_path / ".mangaforge" / "characters" / "refs" / "hieu_oc.png"
    ref2 = tmp_path / ".mangaforge" / "characters" / "refs" / "second_oc.png"
    ref1.parent.mkdir(parents=True, exist_ok=True)
    ref1.write_bytes(_make_png_bytes())
    ref2.write_bytes(_make_png_bytes())

    registry = {
        "story_title": "Test Story",
        "characters": {
            "hyuga_hinata": {
                "name": "Hinata",
                "kind": "anime_tag",
                "danbooru_tag": "hyuga_hinata",
                "prompt_tags": "hyuga_hinata, lavender eyes",
                "appearance_tags": "dark blue hair",
            },
            "hieu_oc": {
                "name": "Hieu",
                "kind": "oc",
                "prompt_tags": "1boy, glowing visor",
                "appearance_tags": "dark coat",
                "ref_image": ".mangaforge/characters/refs/hieu_oc.png",
            },
            "second_oc": {
                "name": "Second OC",
                "kind": "oc",
                "prompt_tags": "1girl, silver hair",
                "ref_image": ".mangaforge/characters/refs/second_oc.png",
            },
        },
    }
    panel = {
        "panel_id": "p01_01",
        "characters": ["hyuga_hinata", "hieu_oc", "second_oc"],
        "camera": "low_angle",
        "prompt_tags": "rainy rooftop",
    }

    prompt = build_panel_prompt(panel, registry=registry)
    assert "ink" not in MANGA_STYLE_TAGS
    for tag in (
        "masterpiece",
        "best quality",
        "monochrome",
        "greyscale",
        "manga",
        "screentone",
        "clean lineart",
    ):
        assert tag in prompt
    assert "hyuga_hinata" in prompt
    assert "lavender eyes" in prompt
    assert "dark blue hair" not in prompt
    assert "glowing visor" in prompt
    assert "dark coat" in prompt
    assert "rainy rooftop" in prompt

    selected = select_primary_oc_ref(panel, registry, tmp_path)
    assert selected is None  # Multi-character panels must not use IP-Adapter.


def test_prompt_dedup_and_solo_vs_multi_character_tags() -> None:
    registry = {
        "characters": {
            "nami": {
                "kind": "anime_tag",
                "danbooru_tag": "nami_(one_piece)",
                "prompt_tags": "1girl, orange hair",
                "appearance_tags": "bikini top, log pose",
            },
            "hieu_oc": {
                "kind": "oc",
                "prompt_tags": "1boy, glowing visor",
                "appearance_tags": "dark coat, sharp eyes",
            },
        }
    }
    solo_panel = {
        "characters": ["nami"],
        "prompt_tags": "1girl, Monochrome, stormy sea",
    }
    solo_prompt = build_panel_prompt(solo_panel, registry=registry)
    solo_tags = [t.strip().lower() for t in solo_prompt.split(",")]
    assert solo_tags.count("1girl") == 1
    assert solo_tags.count("monochrome") == 1
    assert "bikini top" in solo_tags
    assert "clean lineart" in solo_tags

    multi_panel = {
        "characters": ["hieu_oc", "nami"],
        "prompt_tags": "1boy, Dark Coat, monochrome, clean lineart, deck",
    }
    multi_prompt = ensure_manga_style_tags(build_panel_prompt(multi_panel, registry=registry))
    multi_tags = [t.strip().lower() for t in multi_prompt.split(",")]
    assert multi_tags.count("1boy") == 1
    assert multi_tags.count("dark coat") == 1
    assert multi_tags.count("monochrome") == 1
    assert multi_tags.count("clean lineart") == 1
    assert "bikini top" not in multi_tags
    assert "sharp eyes" in multi_tags


@pytest.mark.parametrize(
    ("box", "expected"),
    [
        ([0.0, 0.0, 1.0, 0.15], (1344, 768)),
        ([0.0, 0.0, 1.0, 0.35], (1344, 768)),
        ([0.0, 0.0, 0.8, 0.45], (1152, 896)),
        ([0.0, 0.0, 0.5, 0.35], (1024, 1024)),
        ([0.0, 0.0, 0.5, 0.5], (896, 1152)),
        ([0.0, 0.0, 0.15, 1.0], (768, 1344)),
    ],
)
def test_compute_panel_dimensions_sdxl_buckets(
    box: list[float],
    expected: tuple[int, int],
) -> None:
    width, height = compute_panel_dimensions({"box": box})
    assert (width, height) == expected
    assert width < 1536
    assert height < 1536


def test_request_with_retry_handles_502_and_does_not_retry_404(
    mock_comfy: tuple[_MockComfyState, str],
) -> None:
    state, server_url = mock_comfy
    state.fail_prompt_count = 1

    health = check_server_health(server_url)
    assert health["devices"] == [{"name": "T4"}]

    req = urllib.request.Request(
        f"{server_url}/prompt",
        data=json.dumps({"prompt": {"1": {}}}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    raw = request_with_retry(req, max_retries=3, backoff_base=0.01)
    assert json.loads(raw.decode("utf-8"))["prompt_id"] == "mock-prompt-1"
    assert state.fail_prompt_count == 0

    bad_req = urllib.request.Request(f"{server_url}/nonexistent", method="GET")
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        request_with_retry(bad_req, max_retries=2, backoff_base=0.01)
    assert exc_info.value.code == 404


def test_render_storyboard_end_to_end_with_pose_oc_ref_and_502_retry(
    tmp_path: Path,
    mock_comfy: tuple[_MockComfyState, str],
) -> None:
    state, server_url = mock_comfy
    state.fail_prompt_count = 1

    pose_file = tmp_path / "pose_bank" / "hero_stance.png"
    pose_file.parent.mkdir(parents=True, exist_ok=True)
    pose_file.write_bytes(_make_png_bytes())

    oc_ref = tmp_path / ".mangaforge" / "characters" / "refs" / "hieu_oc.png"
    oc_ref.parent.mkdir(parents=True, exist_ok=True)
    oc_ref.write_bytes(_make_png_bytes())

    registry = {
        "story_title": "Test",
        "characters": {
            "hieu_oc": {
                "name": "Hieu",
                "kind": "oc",
                "prompt_tags": "1boy, glowing visor",
                "appearance_tags": "black cloak",
                "ref_image": ".mangaforge/characters/refs/hieu_oc.png",
            },
            "hyuga_hinata": {
                "name": "Hinata",
                "kind": "anime_tag",
                "danbooru_tag": "hyuga_hinata",
                "prompt_tags": "hyuga_hinata, white eyes",
            },
        },
    }
    reg_path = tmp_path / ".mangaforge" / "characters" / "registry.json"
    reg_path.write_text(json.dumps(registry), encoding="utf-8")

    storyboard = {
        "chapter_id": "ch01",
        "reading_order": "rtl",
        "content_rating": "sfw",
        "pages": [
            {
                "page_number": 1,
                "layout": "2x2",
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "box": [0.0, 0.0, 1.0, 0.35],
                        "camera": "wide_action",
                        "pose_id": "hero_stance",
                        "characters": ["hieu_oc", "hyuga_hinata"],
                        "prompt_tags": "windy cliff",
                        "seed": 12345,
                    }
                ],
            }
        ],
    }
    sb_path = tmp_path / "storyboard.json"
    sb_path.write_text(json.dumps(storyboard), encoding="utf-8")

    out_dir = tmp_path / "out" / "panels"
    rendered = render_storyboard(
        storyboard_path=sb_path,
        server_url=server_url,
        workflow_path=ROOT / "workflows" / "manga_panel_api.json",
        registry_path=reg_path,
        workspace_dir=tmp_path,
        out_dir=out_dir,
        poll_interval=0.01,
        enable_eps_adapters=True,
    )

    assert len(rendered) == 1
    out_png = out_dir / "p01_01.png"
    assert rendered[0] == out_png
    assert out_png.is_file()
    with Image.open(out_png) as img:
        assert img.size == (64, 64)

    assert state.health_calls == 1
    assert state.uploaded_files == ["hero_stance.png"]
    assert state.fail_prompt_count == 0
    assert len(state.queued_payloads) == 1

    wf = state.queued_payloads[0]["prompt"]
    assert wf["5"]["inputs"]["image"] == "hero_stance.png"
    assert wf["7"]["inputs"]["strength"] == 0.85
    assert wf["10"]["inputs"]["image"] == "hero_stance.png"
    assert wf["11"]["inputs"]["weight"] == 0.0
    assert wf["12"]["inputs"]["seed"] == 12345
    assert wf["15"]["inputs"]["seed"] == 12345
    assert wf["16"]["inputs"]["filename_prefix"] == "mangaforge_p01_01"
    assert wf["4"]["inputs"]["width"] % 64 == 0
    assert wf["4"]["inputs"]["height"] % 64 == 0
    assert "monochrome" in wf["2"]["inputs"]["text"]
    assert "glowing visor" in wf["2"]["inputs"]["text"]


def test_render_storyboard_single_panel_reroll_and_seed_override(
    tmp_path: Path,
    mock_comfy: tuple[_MockComfyState, str],
) -> None:
    state, server_url = mock_comfy

    storyboard = {
        "chapter_id": "ch01",
        "reading_order": "rtl",
        "pages": [
            {
                "page_number": 1,
                "layout": "2x2",
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "box": [0.0, 0.0, 0.5, 0.5],
                        "characters": [],
                        "prompt_tags": "monochrome, manga, forest",
                        "seed": 111,
                    },
                    {
                        "panel_id": "p01_02",
                        "box": [0.5, 0.0, 0.5, 0.5],
                        "characters": [],
                        "prompt_tags": "monochrome, manga, close up sword",
                        "seed": 222,
                    },
                ],
            }
        ],
    }
    sb_path = tmp_path / "storyboard.json"
    sb_path.write_text(json.dumps(storyboard), encoding="utf-8")

    out_dir = tmp_path / "out" / "panels"
    rendered = render_storyboard(
        storyboard_path=sb_path,
        server_url=server_url,
        workflow_path=ROOT / "workflows" / "manga_panel_api.json",
        workspace_dir=tmp_path,
        out_dir=out_dir,
        panel_id_filter="p01_02",
        seed_override=9999,
        poll_interval=0.01,
        enable_eps_adapters=True,
    )

    assert rendered == [out_dir / "p01_02.png"]
    assert not (out_dir / "p01_01.png").exists()
    assert (out_dir / "p01_02.png").is_file()
    assert len(state.queued_payloads) == 1

    wf = state.queued_payloads[0]["prompt"]
    assert wf["7"]["inputs"]["strength"] == 0.0
    assert wf["11"]["inputs"]["weight"] == 0.0
    assert wf["12"]["inputs"]["seed"] == 9999
    assert wf["15"]["inputs"]["seed"] == 9999


def test_render_storyboard_solo_oc_uses_higher_weight(
    tmp_path: Path,
    mock_comfy: tuple[_MockComfyState, str],
) -> None:
    state, server_url = mock_comfy

    oc_ref = tmp_path / ".mangaforge" / "characters" / "refs" / "hieu_oc.png"
    oc_ref.parent.mkdir(parents=True, exist_ok=True)
    oc_ref.write_bytes(_make_png_bytes())

    reg_path = tmp_path / ".mangaforge" / "characters" / "registry.json"
    reg_path.write_text(
        json.dumps(
            {
                "story_title": "Solo OC Test",
                "characters": {
                    "hieu_oc": {
                        "name": "Hieu",
                        "kind": "oc",
                        "prompt_tags": "1boy, glowing visor",
                        "ref_image": ".mangaforge/characters/refs/hieu_oc.png",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    sb_path = tmp_path / "storyboard.json"
    sb_path.write_text(
        json.dumps(
            {
                "chapter_id": "ch01",
                "reading_order": "rtl",
                "pages": [
                    {
                        "page_number": 1,
                        "layout": "2x2",
                        "panels": [
                            {
                                "panel_id": "p01_01",
                                "box": [0.0, 0.0, 0.5, 0.5],
                                "characters": ["hieu_oc"],
                                "prompt_tags": "rooftop portrait",
                                "seed": 42,
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    render_storyboard(
        storyboard_path=sb_path,
        server_url=server_url,
        workflow_path=ROOT / "workflows" / "manga_panel_api.json",
        registry_path=reg_path,
        workspace_dir=tmp_path,
        out_dir=tmp_path / "out" / "panels",
        poll_interval=0.01,
        enable_eps_adapters=True,
    )

    assert len(state.queued_payloads) == 1
    wf = state.queued_payloads[0]["prompt"]
    assert wf["11"]["inputs"]["weight"] == 0.75


def test_generate_char_ref_updates_registry_and_downloads_png(
    tmp_path: Path,
    mock_comfy: tuple[_MockComfyState, str],
) -> None:
    state, server_url = mock_comfy

    reg_path = tmp_path / ".mangaforge" / "characters" / "registry.json"
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    registry = {
        "story_title": "Test Story",
        "characters": {
            "hieu_titan": {
                "name": "Hieu",
                "kind": "oc",
                "prompt_tags": "1boy, sharp eyes",
                "appearance_tags": "messy black hair, scar",
                "default_outfit": "tattered dark coat",
            }
        },
    }
    reg_path.write_text(json.dumps(registry), encoding="utf-8")

    # Dry run must not hit the server or mutate registry.json
    dry_dest = generate_char_ref(
        char_id="hieu_titan",
        server_url=server_url,
        workspace_dir=tmp_path,
        workflow_path=ROOT / "workflows" / "oc_ref_api.json",
        dry_run=True,
    )
    assert not dry_dest.exists()
    assert state.health_calls == 0

    dest = generate_char_ref(
        char_id="hieu_titan",
        server_url=server_url,
        workspace_dir=tmp_path,
        workflow_path=ROOT / "workflows" / "oc_ref_api.json",
        seed=777,
        poll_interval=0.01,
    )

    expected_rel = ".mangaforge/characters/refs/hieu_titan.png"
    assert dest == tmp_path / expected_rel
    assert dest.is_file()
    with Image.open(dest) as img:
        assert img.size == (64, 64)

    updated_registry = json.loads(reg_path.read_text(encoding="utf-8"))
    assert updated_registry["characters"]["hieu_titan"]["ref_image"] == expected_rel

    assert len(state.queued_payloads) == 1
    wf = state.queued_payloads[0]["prompt"]
    assert "tattered dark coat" in wf["2"]["inputs"]["text"]
    assert "monochrome" in wf["2"]["inputs"]["text"]
    assert "multiple views" in wf["3"]["inputs"]["text"]
    assert wf["5"]["inputs"]["seed"] == 777
    assert wf["7"]["inputs"]["filename_prefix"] == "mangaforge_oc_ref_hieu_titan"


def test_cli_entrypoints_and_demo_dry_run(
    tmp_path: Path,
    mock_comfy: tuple[_MockComfyState, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts.comfy_client import main as comfy_main
    from scripts.generate_char_ref import main as char_ref_main

    state, server_url = mock_comfy

    monkeypatch.setattr(
        "sys.argv",
        [
            "comfy_client.py",
            str(ROOT / "examples" / "demo_page.json"),
            "--dry-run",
        ],
    )
    comfy_main()
    captured = capsys.readouterr()
    assert "[p01_01]" in captured.out
    assert "[p01_04]" in captured.out
    assert state.health_calls == 0

    reg_path = tmp_path / ".mangaforge" / "characters" / "registry.json"
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    reg_path.write_text(
        json.dumps(
            {
                "story_title": "CLI Test",
                "characters": {
                    "nova_oc": {
                        "name": "Nova",
                        "kind": "oc",
                        "prompt_tags": "1girl, short silver hair",
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "sys.argv",
        [
            "generate_char_ref.py",
            "--char-id",
            "nova_oc",
            "--workspace",
            str(tmp_path),
            "--server",
            server_url,
            "--seed",
            "555",
        ],
    )
    char_ref_main()
    assert (tmp_path / ".mangaforge" / "characters" / "refs" / "nova_oc.png").is_file()
    updated = json.loads(reg_path.read_text(encoding="utf-8"))
    assert (
        updated["characters"]["nova_oc"]["ref_image"] == ".mangaforge/characters/refs/nova_oc.png"
    )


def test_style_tags_negative_base_and_vpred_bypass(
    tmp_path: Path,
    mock_comfy: tuple[_MockComfyState, str],
) -> None:
    assert "ink" not in MANGA_STYLE_TAGS
    for expected in ("masterpiece", "best quality", "monochrome", "clean lineart"):
        assert expected in MANGA_STYLE_TAGS
    for neg in (
        "sketch",
        "messy",
        "ink wash",
        "watercolor",
        "dark blob",
        "multiple views",
        "split screen",
        "panel border",
        "4koma",
        "comic",
    ):
        assert neg in DEFAULT_NEGATIVE_BASE

    vpred_wf = json.loads((ROOT / "workflows" / "manga_panel_api.json").read_text(encoding="utf-8"))
    assert is_vpred_workflow(vpred_wf) is True
    assert is_vpred_workflow({"1": {"class_type": "CheckpointLoaderSimple", "inputs": {}}}) is False

    state, server_url = mock_comfy
    pose_file = tmp_path / "pose_bank" / "hero_stance.png"
    pose_file.parent.mkdir(parents=True, exist_ok=True)
    pose_file.write_bytes(_make_png_bytes())

    oc_ref = tmp_path / ".mangaforge" / "characters" / "refs" / "hieu_oc.png"
    oc_ref.parent.mkdir(parents=True, exist_ok=True)
    oc_ref.write_bytes(_make_png_bytes())

    reg_path = tmp_path / ".mangaforge" / "characters" / "registry.json"
    reg_path.write_text(
        json.dumps(
            {
                "story_title": "VPred Bypass",
                "characters": {
                    "hieu_oc": {
                        "name": "Hieu",
                        "kind": "oc",
                        "prompt_tags": "1boy, glowing visor",
                        "ref_image": ".mangaforge/characters/refs/hieu_oc.png",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    sb_path = tmp_path / "storyboard.json"
    sb_path.write_text(
        json.dumps(
            {
                "chapter_id": "ch01",
                "reading_order": "rtl",
                "pages": [
                    {
                        "page_number": 1,
                        "layout": "2x2",
                        "panels": [
                            {
                                "panel_id": "p01_01",
                                "box": [0.0, 0.0, 0.5, 0.5],
                                "pose_id": "hero_stance",
                                "characters": ["hieu_oc"],
                                "prompt_tags": "windy rooftop",
                                "seed": 77,
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    rendered = render_storyboard(
        storyboard_path=sb_path,
        server_url=server_url,
        workflow_path=ROOT / "workflows" / "manga_panel_api.json",
        registry_path=reg_path,
        workspace_dir=tmp_path,
        out_dir=tmp_path / "out" / "panels",
        poll_interval=0.01,
    )
    assert len(rendered) == 1
    assert state.uploaded_files == []

    wf = state.queued_payloads[0]["prompt"]
    for popped in ("5", "6", "7", "8", "9", "10", "11"):
        assert popped not in wf
    assert wf["12"]["inputs"]["model"] == ["18", 0]
    assert wf["12"]["inputs"]["positive"] == ["2", 0]
    assert wf["12"]["inputs"]["negative"] == ["3", 0]
    assert wf["15"]["inputs"]["model"] == ["18", 0]
    assert wf["15"]["inputs"]["positive"] == ["2", 0]
    assert wf["15"]["inputs"]["negative"] == ["3", 0]


def test_regional_conditioning_dag_and_render_storyboard(
    tmp_path: Path,
    mock_comfy: tuple[_MockComfyState, str],
) -> None:
    registry = {
        "story_title": "Regional Test",
        "characters": {
            "hieu_oc": {
                "name": "Hieu",
                "kind": "oc",
                "prompt_tags": "1boy, glowing visor",
                "appearance_tags": "black coat",
            },
            "hinata": {
                "name": "Hinata",
                "kind": "anime_tag",
                "danbooru_tag": "hyuuga_hinata",
                "prompt_tags": "1girl, lavender eyes",
                "appearance_tags": "purple hoodie",
            },
        },
    }
    region_left = {
        "area": [0.0, 0.0, 0.48, 1.0],
        "characters": ["hieu_oc", "hieu_oc"],
        "prompt_tags": "holding sword",
        "strength": 1.25,
    }
    left_prompt = build_region_prompt(region_left, registry=registry)
    assert "glowing visor" in left_prompt
    assert "black coat" in left_prompt
    assert "holding sword" in left_prompt
    assert "lavender eyes" not in left_prompt
    assert "clean lineart" in left_prompt
    assert [t.strip().lower() for t in left_prompt.split(",")].count("1boy") == 1

    # Direct DAG check with tiny region clamped to min 64 and multiples of 8
    wf_base = json.loads((ROOT / "workflows" / "manga_panel_api.json").read_text(encoding="utf-8"))
    for nid in ("5", "6", "7", "8", "9", "10", "11"):
        wf_base.pop(nid, None)
    regions = [
        region_left,
        {
            "area": [0.98, 0.98, 0.02, 0.02],
            "characters": ["hinata"],
            "prompt_tags": "looking back",
        },
    ]
    final_id = apply_regional_conditioning(wf_base, regions, registry, width=1024, height=1024)
    assert final_id == "201"
    assert wf_base["100"]["class_type"] == "ConditioningSetArea"
    assert wf_base["100"]["inputs"]["strength"] == 0.6
    assert wf_base["100"]["inputs"]["conditioning"] == ["2", 0]

    for area_id in ("102", "104"):
        node = wf_base[area_id]
        assert node["class_type"] == "ConditioningSetArea"
        inp = node["inputs"]
        assert inp["x"] % 8 == 0 and inp["y"] % 8 == 0
        assert inp["width"] % 8 == 0 and inp["height"] % 8 == 0
        assert inp["width"] >= 64 and inp["height"] >= 64
        assert 0 <= inp["x"] and inp["x"] + inp["width"] <= 1024
        assert 0 <= inp["y"] and inp["y"] + inp["height"] <= 1024

    assert wf_base["102"]["inputs"]["strength"] == 1.25
    assert wf_base["104"]["inputs"]["strength"] == 1.0
    assert wf_base["200"]["class_type"] == "ConditioningCombine"
    assert wf_base["200"]["inputs"] == {"conditioning_1": ["100", 0], "conditioning_2": ["102", 0]}
    assert wf_base["201"]["class_type"] == "ConditioningCombine"
    assert wf_base["201"]["inputs"] == {"conditioning_1": ["200", 0], "conditioning_2": ["104", 0]}
    assert wf_base["12"]["inputs"]["positive"] == ["201", 0]
    assert wf_base["15"]["inputs"]["positive"] == ["201", 0]

    # End-to-end render_storyboard wiring with panel.regions
    state, server_url = mock_comfy
    reg_path = tmp_path / ".mangaforge" / "characters" / "registry.json"
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    reg_path.write_text(json.dumps(registry), encoding="utf-8")
    sb_path = tmp_path / "storyboard.json"
    sb_path.write_text(
        json.dumps(
            {
                "chapter_id": "ch_reg",
                "reading_order": "rtl",
                "pages": [
                    {
                        "page_number": 1,
                        "layout": "2x2",
                        "panels": [
                            {
                                "panel_id": "p01_01",
                                "box": [0.0, 0.0, 1.0, 0.35],
                                "characters": ["hieu_oc", "hinata"],
                                "prompt_tags": "rooftop standoff",
                                "regions": regions,
                                "seed": 88,
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    render_storyboard(
        storyboard_path=sb_path,
        server_url=server_url,
        workflow_path=ROOT / "workflows" / "manga_panel_api.json",
        registry_path=reg_path,
        workspace_dir=tmp_path,
        out_dir=tmp_path / "out" / "panels",
        poll_interval=0.01,
    )
    queued_wf = state.queued_payloads[0]["prompt"]
    assert queued_wf["12"]["inputs"]["positive"] == ["201", 0]
    assert queued_wf["201"]["class_type"] == "ConditioningCombine"


def test_t01_gate_ab_enforcement_and_preflight_blocks_before_network(
    tmp_path: Path,
    mock_comfy: tuple[_MockComfyState, str],
) -> None:
    state, server_url = mock_comfy
    chapter_out = tmp_path / ".mangaforge" / "out" / "ch01"
    drafts_dir = chapter_out / "drafts"
    panels_dir = chapter_out / "panels"
    chapter_out.mkdir(parents=True, exist_ok=True)

    # Pre-flight prompt check on last panel stops before any network call
    bad_last_sb = {
        "chapter_id": "ch01",
        "reading_order": "rtl",
        "pages": [
            {
                "page_number": 1,
                "layout": "2x2",
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "box": [0.0, 0.0, 1.0, 0.48],
                        "characters": ["hieu"],
                        "prompt_tags": "1boy, sitting at desk, clicking mouse, small dark room",
                    },
                    {
                        "panel_id": "p01_02",
                        "box": [0.0, 0.50, 1.0, 0.50],
                        "characters": ["hieu"],
                        "prompt_tags": "solo, room, manga, monochrome",
                    },
                ],
            }
        ],
    }
    bad_sb_path = chapter_out / "bad_storyboard.json"
    bad_sb_path.write_text(json.dumps(bad_last_sb), encoding="utf-8")

    with pytest.raises(ValueError, match=r"\[p01_02\].*action"):
        render_storyboard(
            storyboard_path=bad_sb_path,
            server_url=server_url,
            workspace_dir=tmp_path,
            out_dir=panels_dir,
            mode="draft",
            poll_interval=0.01,
        )
    assert state.health_calls == 0
    assert state.queued_payloads == []

    # Gate A & Gate B enforcement with require_approval=True
    good_sb = {
        "chapter_id": "ch01",
        "reading_order": "rtl",
        "pages": [
            {
                "page_number": 1,
                "layout": "2x2",
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "box": [0.0, 0.0, 1.0, 0.48],
                        "characters": ["hieu"],
                        "prompt_tags": "1boy, sitting at desk, clicking mouse, small dark room",
                        "seed": 42,
                    }
                ],
            }
        ],
    }
    sb_path = chapter_out / "storyboard.json"
    sb_path.write_text(json.dumps(good_sb), encoding="utf-8")

    # Missing Gate A blocks draft before network
    with pytest.raises(ValueError, match="Gate A"):
        render_storyboard(
            storyboard_path=sb_path,
            server_url=server_url,
            workspace_dir=tmp_path,
            out_dir=panels_dir,
            mode="draft",
            require_approval=True,
            chapter_out_dir=chapter_out,
            poll_interval=0.01,
        )
    assert state.health_calls == 0

    # Approve Gate A -> draft succeeds and writes to drafts_dir
    approve_gate_a(chapter_out, 1, good_sb["pages"][0], chapter_id="ch01")
    drafts = render_storyboard(
        storyboard_path=sb_path,
        server_url=server_url,
        workspace_dir=tmp_path,
        out_dir=panels_dir,
        mode="draft",
        require_approval=True,
        chapter_out_dir=chapter_out,
        poll_interval=0.01,
    )
    assert drafts == [drafts_dir / "p01_01.png"]
    assert len(state.queued_payloads) == 1

    # Missing Gate B blocks refine before network
    health_before = state.health_calls
    with pytest.raises(ValueError, match="Gate B"):
        render_storyboard(
            storyboard_path=sb_path,
            server_url=server_url,
            workspace_dir=tmp_path,
            out_dir=panels_dir,
            mode="refine",
            require_approval=True,
            chapter_out_dir=chapter_out,
            poll_interval=0.01,
        )
    assert state.health_calls == health_before

    # Approve Gate B with exact draft PNG
    draft_sha = sha256_file(drafts_dir / "p01_01.png")
    approve_gate_b(
        chapter_out,
        1,
        good_sb["pages"][0],
        approved_sources={"p01_01": "drafts/p01_01.png"},
    )

    # Mismatched approved_sources hash blocks refine before network
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        render_storyboard(
            storyboard_path=sb_path,
            server_url=server_url,
            workspace_dir=tmp_path,
            out_dir=panels_dir,
            mode="refine",
            require_approval=True,
            chapter_out_dir=chapter_out,
            approved_sources={
                "p01_01": {"source_png": "drafts/p01_01.png", "source_sha256": "0" * 64}
            },
            poll_interval=0.01,
        )
    assert state.health_calls == health_before

    # Valid Gate B + matching approved_sources succeeds
    refined = render_storyboard(
        storyboard_path=sb_path,
        server_url=server_url,
        workspace_dir=tmp_path,
        out_dir=panels_dir,
        mode="refine",
        require_approval=True,
        chapter_out_dir=chapter_out,
        approved_sources={
            "p01_01": {"source_png": "drafts/p01_01.png", "source_sha256": draft_sha}
        },
        poll_interval=0.01,
    )
    assert refined == [panels_dir / "p01_01.png"]
    assert len(state.queued_payloads) == 2

    # Modifying draft PNG after Gate B approval blocks refine
    (drafts_dir / "p01_01.png").write_bytes(_make_png_bytes(64, 64, (10, 10, 10)))
    with pytest.raises(ValueError, match="hash mismatch"):
        render_storyboard(
            storyboard_path=sb_path,
            server_url=server_url,
            workspace_dir=tmp_path,
            out_dir=panels_dir,
            mode="refine",
            require_approval=True,
            chapter_out_dir=chapter_out,
            poll_interval=0.01,
        )


def test_t03_validate_prompt_detail_and_storyboard_semantics() -> None:
    # Reject style-only / vague prompts even with 4+ tags and "room"
    for bad_tags in (
        "solo, room, manga, monochrome",
        "solo, 1boy, dark room, wooden table, manga, monochrome, screentone, masterpiece, score_9",
        (
            "manga, monochrome, screentone, ink, lineart, comic, "
            "black and white, greyscale, best quality"
        ),
    ):
        issues = validate_prompt_detail({"panel_id": "p01_01", "prompt_tags": bad_tags})
        assert issues, f"Expected failure for {bad_tags!r}"

    # Reject missing environment
    no_env_issues = validate_prompt_detail(
        {"panel_id": "p01_02", "prompt_tags": "1boy, running fast, smiling, jumping, monochrome"}
    )
    assert any("environment" in msg for msg in no_env_issues)

    # Accept rich action + environment prompt
    assert (
        validate_prompt_detail(
            {
                "panel_id": "p01_01",
                "prompt_tags": (
                    "monochrome, manga, 1boy sitting at desk, clicking computer mouse, "
                    "glowing monitor, small dark bedroom"
                ),
            }
        )
        == []
    )

    # Accept structured action + environment
    assert (
        validate_prompt_detail(
            {
                "panel_id": "p01_02",
                "characters": ["hieu"],
                "action": {"actor": "hieu", "verb": "click", "object": "computer_mouse"},
                "environment": {"place": "small_room", "fixed_landmarks": ["desk_edge"]},
                "prompt_tags": "hand closeup, mouse button, desk edge",
            }
        )
        == []
    )

    # Storyboard semantics: RTL order, bounds, actor/anchors
    bad_rtl_sb = {
        "chapter_id": "ch01",
        "reading_order": "rtl",
        "pages": [
            {
                "page_number": 1,
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "box": [0.0, 0.0, 0.45, 0.5],
                        "characters": ["hieu"],
                        "action": {"actor": "other_char", "verb": "sit", "object": "chair"},
                        "environment": {"place": "room"},
                        "prompt_tags": "1boy sitting at desk, small room, chair",
                    },
                    {
                        "panel_id": "p01_02",
                        "box": [0.55, 0.0, 0.60, 0.5],
                        "characters": ["hieu"],
                        "prompt_tags": "1boy standing by window, small room, dusk",
                    },
                ],
            }
        ],
    }
    sem_errors = validate_storyboard_semantics(bad_rtl_sb)
    assert any("RTL reading order" in err for err in sem_errors)
    assert any("out of [0, 1] bounds" in err for err in sem_errors)
    assert any("action.actor" in err for err in sem_errors)


def test_t04_resolve_drafts_dir_and_aspect_dimensions(
    tmp_path: Path,
    mock_comfy: tuple[_MockComfyState, str],
) -> None:
    # Consistent drafts_dir resolution for stage vs direct directories
    ch_dir = tmp_path / ".mangaforge" / "out" / "ch01"
    assert resolve_drafts_dir(ch_dir / "panels") == ch_dir / "drafts"
    assert resolve_drafts_dir(ch_dir / "refine") == ch_dir / "drafts"
    assert resolve_drafts_dir(ch_dir / "final") == ch_dir / "drafts"
    assert resolve_drafts_dir(ch_dir / "draft_review") == ch_dir / "draft_review"
    custom_drafts = tmp_path / "custom_drafts"
    assert resolve_drafts_dir(ch_dir / "panels", custom_drafts) == custom_drafts

    state, server_url = mock_comfy
    sb = {
        "chapter_id": "ch01",
        "reading_order": "rtl",
        "pages": [
            {
                "page_number": 1,
                "layout": "custom",
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "box": [0.0, 0.0, 1.0, 0.25],
                        "characters": ["hieu"],
                        "prompt_tags": "1boy sitting at desk, clicking mouse, small dark room",
                        "seed": 11,
                    },
                    {
                        "panel_id": "p01_02",
                        "box": [0.0, 0.30, 0.48, 0.34],
                        "characters": ["hieu"],
                        "prompt_tags": (
                            "1boy looking at glowing monitor, small dark room, bookshelf"
                        ),
                        "seed": 12,
                    },
                ],
            }
        ],
    }
    sb_path = ch_dir / "storyboard.json"
    sb_path.parent.mkdir(parents=True, exist_ok=True)
    sb_path.write_text(json.dumps(sb), encoding="utf-8")

    # Draft writes to ch_dir/drafts automatically when out_dir=ch_dir/panels
    drafts = render_storyboard(
        storyboard_path=sb_path,
        server_url=server_url,
        workspace_dir=tmp_path,
        out_dir=ch_dir / "panels",
        mode="draft",
        poll_interval=0.01,
    )
    assert drafts == [ch_dir / "drafts" / "p01_01.png", ch_dir / "drafts" / "p01_02.png"]

    # The queued latent must obey the same area and aspect limits as preflight.
    wf_wide_draft = state.queued_payloads[0]["prompt"]
    wf_sq_draft = state.queued_payloads[1]["prompt"]
    assert wf_wide_draft["4"]["inputs"]["width"] > wf_wide_draft["4"]["inputs"]["height"]
    for queued in (wf_wide_draft, wf_sq_draft):
        latent = queued["4"]["inputs"]
        width, height = latent["width"], latent["height"]
        assert width % 64 == height % 64 == 0
        assert 950_000 <= width * height <= 1_050_000
        assert max(width, height) / min(width, height) <= 2.4
    assert wf_sq_draft["4"]["inputs"]["width"] == wf_sq_draft["4"]["inputs"]["height"]

    # Refine reads from the exact same ch_dir/drafts without passing drafts_dir
    refined = render_storyboard(
        storyboard_path=sb_path,
        server_url=server_url,
        workspace_dir=tmp_path,
        out_dir=ch_dir / "panels",
        mode="refine",
        poll_interval=0.01,
    )
    assert refined == [ch_dir / "panels" / "p01_01.png", ch_dir / "panels" / "p01_02.png"]
    wf_wide_refine = state.queued_payloads[2]["prompt"]
    wf_sq_refine = state.queued_payloads[3]["prompt"]
    assert wf_wide_refine["5"]["inputs"]["width"] > wf_wide_refine["5"]["inputs"]["height"]
    assert wf_wide_refine["5"]["inputs"]["width"] < 1536
    assert wf_sq_refine["5"]["inputs"]["width"] == wf_sq_refine["5"]["inputs"]["height"]


def test_t12_atomic_revisions_select_revision_and_4state_adapters(
    tmp_path: Path,
    mock_comfy: tuple[_MockComfyState, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    state, server_url = mock_comfy
    pose_file = tmp_path / "pose_bank" / "hero_stance.png"
    pose_file.parent.mkdir(parents=True, exist_ok=True)
    pose_file.write_bytes(_make_png_bytes())

    oc_ref = tmp_path / ".mangaforge" / "characters" / "refs" / "hieu_oc.png"
    oc_ref.parent.mkdir(parents=True, exist_ok=True)
    oc_ref.write_bytes(_make_png_bytes())

    registry = {
        "story_title": "T12",
        "characters": {
            "hieu_oc": {
                "kind": "oc",
                "prompt_tags": "1boy, glowing visor",
                "ref_image": ".mangaforge/characters/refs/hieu_oc.png",
            },
            "hinata": {
                "kind": "anime_tag",
                "danbooru_tag": "hyuga_hinata",
                "prompt_tags": "1girl, lavender eyes",
            },
        },
    }
    reg_path = tmp_path / ".mangaforge" / "characters" / "registry.json"
    reg_path.write_text(json.dumps(registry), encoding="utf-8")

    # Multi-character panel with regions resolves regional OC ref cleanly
    reg_panel = {
        "panel_id": "p_reg",
        "characters": ["hieu_oc", "hinata"],
        "regions": [
            {"area": [0.0, 0.0, 0.5, 1.0], "characters": ["hieu_oc"], "prompt_tags": "standing"},
            {"area": [0.5, 0.0, 0.5, 1.0], "characters": ["hinata"], "prompt_tags": "smiling"},
        ],
    }
    assert select_regional_oc_refs(reg_panel, registry, tmp_path) == {0: oc_ref}
    assert select_primary_oc_ref(reg_panel, registry, tmp_path) == oc_ref
    assert (
        select_primary_oc_ref(
            {"characters": ["hieu_oc", "hinata"]}, registry, tmp_path, allow_multi_char=True
        )
        == oc_ref
    )

    # 4-state adapter dry-run reporting
    sb_adapters = {
        "chapter_id": "ch_t12",
        "reading_order": "rtl",
        "pages": [
            {
                "page_number": 1,
                "panels": [
                    {
                        "panel_id": "p_found",
                        "box": [0.5, 0.0, 0.5, 0.5],
                        "pose_id": "hero_stance",
                        "characters": ["hieu_oc"],
                        "prompt_tags": "1boy standing at window, dark bedroom, moonlight",
                    },
                    {
                        "panel_id": "p_missing_and_none",
                        "box": [0.0, 0.0, 0.5, 0.5],
                        "pose_id": "nonexistent_pose",
                        "characters": [],
                        "prompt_tags": "empty desk beside window, small room, moonlight",
                    },
                    {
                        "panel_id": "p_not_req",
                        "box": [0.0, 0.5, 1.0, 0.5],
                        "characters": ["hinata"],
                        "prompt_tags": "1girl walking down street, evening sky, lantern",
                    },
                ],
            }
        ],
    }
    sb_path = tmp_path / "sb_t12.json"
    sb_path.write_text(json.dumps(sb_adapters), encoding="utf-8")

    # V-pred bypass active -> existing files must say (bypassed), never (FOUND)
    render_storyboard(
        storyboard_path=sb_path,
        server_url=server_url,
        workflow_path=ROOT / "workflows" / "manga_panel_api.json",
        registry_path=reg_path,
        workspace_dir=tmp_path,
        dry_run=True,
    )
    out_bypass = capsys.readouterr().out
    assert "FOUND" not in out_bypass
    assert "pose=hero_stance(bypassed)" in out_bypass
    assert "oc_ref=hieu_oc.png(bypassed)" in out_bypass
    assert "pose=nonexistent_pose(missing)" in out_bypass
    assert "oc_ref=none(not_requested)" in out_bypass
    assert "pose=none(not_requested)" in out_bypass

    # enable_eps_adapters=True -> applied
    render_storyboard(
        storyboard_path=sb_path,
        server_url=server_url,
        workflow_path=ROOT / "workflows" / "manga_panel_api.json",
        registry_path=reg_path,
        workspace_dir=tmp_path,
        dry_run=True,
        enable_eps_adapters=True,
    )
    out_applied = capsys.readouterr().out
    assert "pose=hero_stance(applied)" in out_applied
    assert "oc_ref=hieu_oc.png(applied)" in out_applied

    # Revisions + select_revision=False + run ledger
    ch_out = tmp_path / "out_t12"
    panels_dir = ch_out / "panels"
    single_sb_path = tmp_path / "sb_rev.json"
    single_sb_path.write_text(
        json.dumps(
            {
                "chapter_id": "ch_t12",
                "reading_order": "rtl",
                "pages": [
                    {
                        "page_number": 1,
                        "panels": [sb_adapters["pages"][0]["panels"][0]],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    state.png_bytes = _make_png_bytes(64, 64, (200, 200, 200))
    res1 = render_storyboard(
        storyboard_path=single_sb_path,
        server_url=server_url,
        registry_path=reg_path,
        workspace_dir=tmp_path,
        out_dir=panels_dir,
        chapter_out_dir=ch_out,
        select_revision=True,
        run_id="run-1",
        poll_interval=0.01,
    )
    assert res1 == [panels_dir / "p_found.png"]
    rev1 = panels_dir / "revisions" / "p_found" / "r01.png"
    assert rev1.is_file()
    sha_r1 = sha256_file(panels_dir / "p_found.png")
    assert sha_r1 == sha256_file(rev1)

    # Render candidate revision 2 with select_revision=False -> active PNG untouched
    state.png_bytes = _make_png_bytes(64, 64, (50, 50, 50))
    res2 = render_storyboard(
        storyboard_path=single_sb_path,
        server_url=server_url,
        registry_path=reg_path,
        workspace_dir=tmp_path,
        out_dir=panels_dir,
        chapter_out_dir=ch_out,
        select_revision=False,
        run_id="run-2",
        poll_interval=0.01,
    )
    rev2 = panels_dir / "revisions" / "p_found" / "r02.png"
    assert res2 == [rev2]
    assert rev2.is_file()
    assert sha256_file(panels_dir / "p_found.png") == sha_r1
    assert sha256_file(rev2) != sha_r1

    # No leftover .tmp files
    assert list(panels_dir.rglob("*.tmp")) == []

    # Run ledger persisted via pipeline_core
    rec2 = read_run_record(ch_out, "run-2", 1)
    assert rec2["panels"][0]["revision"] == 2
    assert rec2["panels"][0]["selected"] is False


def test_draft_manga_style_and_face_expected_false(
    tmp_path: Path,
    mock_comfy: tuple[_MockComfyState, str],
) -> None:
    registry = {
        "story_title": "Draft Sketch Test",
        "characters": {
            "ho_anh_hieu": {
                "name": "Hieu",
                "kind": "oc",
                "prompt_tags": "1boy, handsome young man, short black hair, sharp eyes",
                "appearance_tags": "athletic build, confident expression",
            }
        },
    }

    char_panel = {
        "panel_id": "p01_01",
        "characters": ["ho_anh_hieu"],
        "face_expected": True,
        "prompt_tags": (
            "1boy sitting at desk, small dark bedroom, dramatic rim light, "
            "high contrast clean manga ink, screentone, clean lineart"
        ),
    }
    draft_prompt = build_panel_prompt(char_panel, registry=registry, mode="draft")
    draft_lower = draft_prompt.lower()
    assert draft_lower.startswith("masterpiece, best quality, ")
    for tag in (
        "manga",
        "monochrome",
        "greyscale",
        "ink lineart",
        "screentone",
        "dramatic lighting",
        "detailed background",
        "small dark bedroom",
    ):
        assert tag in draft_lower.split(", ")
    assert "rough manga sketch" not in draft_lower
    assert "white paper" not in draft_lower
    assert "minimal shading" not in draft_lower
    assert "handsome young man" in draft_lower
    assert "confident expression" not in draft_lower

    refine_prompt = build_panel_prompt(char_panel, registry=registry, mode="refine")
    assert "screentone" in refine_prompt.lower()
    assert "clean lineart" in refine_prompt.lower()
    assert "rough manga sketch" not in refine_prompt.lower()

    prop_panel = {
        "panel_id": "p01_02",
        "characters": ["ho_anh_hieu"],
        "face_expected": False,
        "prompt_tags": (
            "close-up of right hand clicking computer mouse on desk edge, "
            "glowing monitor screen, screentone, monochrome"
        ),
    }
    prop_draft = build_panel_prompt(prop_panel, registry=registry, mode="draft")
    prop_final = build_panel_prompt(prop_panel, registry=registry, mode="final")
    prop_no_reg = build_panel_prompt(prop_panel, registry=None, mode="draft")
    for compiled in (prop_draft, prop_final, prop_no_reg):
        lowered = compiled.lower()
        assert "1boy" not in lowered
        assert "handsome young man" not in lowered
        assert "short black hair" not in lowered
        assert "sharp eyes" not in lowered
        assert "athletic build" not in lowered
        assert "ho_anh_hieu" not in lowered
        assert "computer mouse" in lowered
    assert "screentone" in prop_draft.lower()
    assert "detailed background" not in prop_draft.lower()
    assert "screentone" in prop_final.lower()

    # Verify render_storyboard wires mode="draft" into ComfyUI positive/negative prompts
    state, server_url = mock_comfy
    reg_path = tmp_path / ".mangaforge" / "characters" / "registry.json"
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    reg_path.write_text(json.dumps(registry), encoding="utf-8")
    sb_path = tmp_path / "sb_draft.json"
    sb_path.write_text(
        json.dumps(
            {
                "chapter_id": "ch_draft",
                "reading_order": "rtl",
                "pages": [
                    {
                        "page_number": 1,
                        "panels": [
                            {
                                "panel_id": "p01_02",
                                "box": [0.0, 0.0, 0.5, 0.5],
                                "characters": ["ho_anh_hieu"],
                                "face_expected": False,
                                "prompt_tags": (
                                    "close-up of right hand, clicking computer mouse, "
                                    "desk edge, lit room, screentone"
                                ),
                                "seed": 123,
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    render_storyboard(
        storyboard_path=sb_path,
        server_url=server_url,
        registry_path=reg_path,
        workspace_dir=tmp_path,
        out_dir=tmp_path / "out" / "panels",
        mode="draft",
        poll_interval=0.01,
    )
    wf = state.queued_payloads[0]["prompt"]
    pos_text = wf["2"]["inputs"]["text"].lower()
    neg_text = wf["3"]["inputs"]["text"].lower()
    assert pos_text.startswith("masterpiece, best quality, ")
    assert "screentone" in pos_text
    assert wf["12"]["inputs"]["steps"] == 28
    assert "handsome young man" not in pos_text
    assert "sketch" not in [t.strip() for t in neg_text.split(",")]
