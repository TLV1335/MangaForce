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
    select_primary_oc_ref,
)
from scripts.generate_char_ref import generate_char_ref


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
    assert selected == ref1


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
    assert state.uploaded_files == ["hero_stance.png", "hieu_oc.png"]
    assert state.fail_prompt_count == 0
    assert len(state.queued_payloads) == 1

    wf = state.queued_payloads[0]["prompt"]
    assert wf["5"]["inputs"]["image"] == "hero_stance.png"
    assert wf["7"]["inputs"]["strength"] == 0.85
    assert wf["10"]["inputs"]["image"] == "hieu_oc.png"
    assert wf["11"]["inputs"]["weight"] == 0.45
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
