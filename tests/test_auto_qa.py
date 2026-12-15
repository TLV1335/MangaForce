"""Unit tests for scripts.auto_qa panel analysis."""

from __future__ import annotations

import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from scripts import auto_qa
from scripts.auto_qa import analyze_panel, evaluate_panel_vlm


def test_analyze_panel_passes_clean_monochrome(tmp_path: Path) -> None:
    """A crisp 300x300 black-and-white checkerboard PNG passes all checks."""
    panel = tmp_path / "clean_bw.png"
    img = Image.new("RGB", (300, 300), (255, 255, 255))
    pixels = img.load()
    assert pixels is not None
    for y in range(300):
        for x in range(300):
            if (x // 20 + y // 20) % 2 == 0:
                pixels[x, y] = (16, 16, 16)
    img.save(panel)

    result = analyze_panel(panel)

    assert result["passed"] is True
    assert result["width"] == 300
    assert result["height"] == 300
    assert result["issues"] == []


def test_analyze_panel_fails_blank_image(tmp_path: Path) -> None:
    """A 300x300 solid white PNG fails due to near-zero luma standard deviation."""
    panel = tmp_path / "blank.png"
    Image.new("RGB", (300, 300), (255, 255, 255)).save(panel)

    result = analyze_panel(panel)

    assert result["passed"] is False
    issues = result["issues"]
    assert isinstance(issues, list)
    assert len(issues) >= 1


def test_analyze_panel_flags_strong_color_cast(tmp_path: Path) -> None:
    """A 300x300 bright red/green patterned PNG fails with a color-related issue."""
    panel = tmp_path / "color_cast.png"
    img = Image.new("RGB", (300, 300), (255, 0, 0))
    pixels = img.load()
    assert pixels is not None
    for y in range(300):
        for x in range(300):
            if (x // 20 + y // 20) % 2 == 0:
                pixels[x, y] = (0, 255, 0)
    img.save(panel)

    result = analyze_panel(panel)

    assert result["passed"] is False
    issues = result["issues"]
    assert isinstance(issues, list)
    assert "color" in " ".join(str(item) for item in issues).lower()


def test_analyze_panel_missing_file(tmp_path: Path) -> None:
    """A non-existent file returns passed=False without raising."""
    missing = tmp_path / "does_not_exist.png"

    result = analyze_panel(missing)

    assert result["passed"] is False
    issues = result["issues"]
    assert isinstance(issues, list)
    assert len(issues) >= 1


def _make_clean_bw_png(path: Path) -> Path:
    img = Image.new("RGB", (300, 300), (255, 255, 255))
    pixels = img.load()
    assert pixels is not None
    for y in range(300):
        for x in range(300):
            if (x // 20 + y // 20) % 2 == 0:
                pixels[x, y] = (16, 16, 16)
    img.save(path)
    return path


class _MockOllamaState:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.content_response: str = json.dumps(
            {
                "character_count_ok": True,
                "action_anchor_ok": True,
                "visual_clean_ok": True,
                "reason": "clean panel",
            }
        )


@pytest.fixture()
def mock_ollama() -> Iterator[tuple[_MockOllamaState, str]]:
    state = _MockOllamaState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/api/chat":
                self.send_response(404)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            state.requests.append(payload)
            body = json.dumps(
                {
                    "model": payload.get("model", "qwen2.5vl:3b"),
                    "message": {"role": "assistant", "content": state.content_response},
                    "done": True,
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    try:
        yield state, f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)


def test_evaluate_panel_vlm_pass(tmp_path: Path, mock_ollama: tuple[_MockOllamaState, str]) -> None:
    state, ollama_url = mock_ollama
    panel = _make_clean_bw_png(tmp_path / "p01_01.png")

    result = evaluate_panel_vlm(
        panel,
        panel_spec={"characters": ["minh_quan"], "prompt_tags": "rooftop, rain"},
        ollama_url=ollama_url,
    )

    assert result["passed"] is True
    assert result["vlm_available"] is True
    assert result["checks"] == {
        "character_count_ok": True,
        "action_anchor_ok": True,
        "visual_clean_ok": True,
    }
    assert result["reason"] == "clean panel"
    assert len(state.requests) == 1
    assert state.requests[0]["stream"] is False
    assert state.requests[0]["format"] == "json"
    assert len(state.requests[0]["messages"][0]["images"]) == 1


def test_evaluate_panel_vlm_fail_visual_clean(
    tmp_path: Path, mock_ollama: tuple[_MockOllamaState, str]
) -> None:
    state, ollama_url = mock_ollama
    state.content_response = json.dumps(
        {
            "character_count_ok": True,
            "action_anchor_ok": True,
            "visual_clean_ok": False,
            "reason": "severe hand distortion and black blob",
        }
    )
    panel = _make_clean_bw_png(tmp_path / "p01_02.png")

    result = evaluate_panel_vlm(panel, ollama_url=ollama_url)

    assert result["passed"] is False
    assert result["vlm_available"] is True
    assert result["checks"]["visual_clean_ok"] is False
    assert "distortion" in result["reason"]


def test_evaluate_panel_vlm_markdown_fenced_json(
    tmp_path: Path, mock_ollama: tuple[_MockOllamaState, str]
) -> None:
    state, ollama_url = mock_ollama
    state.content_response = (
        '```json\n{"character_count_ok": true, "action_anchor_ok": false, '
        '"visual_clean_ok": true, "reason": "missing dagger"}\n```'
    )
    panel = _make_clean_bw_png(tmp_path / "p01_03.png")

    result = evaluate_panel_vlm(panel, ollama_url=ollama_url)

    assert result["passed"] is False
    assert result["vlm_available"] is True
    assert result["checks"]["action_anchor_ok"] is False
    assert result["reason"] == "missing dagger"


def test_evaluate_panel_vlm_includes_oc_ref_image(
    tmp_path: Path, mock_ollama: tuple[_MockOllamaState, str]
) -> None:
    state, ollama_url = mock_ollama
    state.content_response = json.dumps(
        {
            "character_count_ok": True,
            "action_anchor_ok": True,
            "visual_clean_ok": True,
            "oc_match_ok": False,
            "reason": "wrong hairstyle vs OC ref",
        }
    )
    panel = _make_clean_bw_png(tmp_path / "p01_04.png")
    oc_ref = _make_clean_bw_png(tmp_path / "oc_ref.png")

    result = evaluate_panel_vlm(panel, oc_ref_path=oc_ref, ollama_url=ollama_url)

    assert len(state.requests[0]["messages"][0]["images"]) == 2
    assert result["vlm_available"] is True
    assert result["checks"]["oc_match_ok"] is False
    assert result["passed"] is False


def test_evaluate_panel_vlm_offline_fallback(tmp_path: Path) -> None:
    panel = _make_clean_bw_png(tmp_path / "p01_05.png")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        unused_port = sock.getsockname()[1]

    result = evaluate_panel_vlm(panel, ollama_url=f"http://127.0.0.1:{unused_port}", timeout=2.0)

    assert result["passed"] is True
    assert result["vlm_available"] is False
    assert result["checks"] == {}
    assert "unavailable" in result["reason"].lower()


def test_cli_full_mode_merges_vlm_failures(
    tmp_path: Path, mock_ollama: tuple[_MockOllamaState, str]
) -> None:
    state, ollama_url = mock_ollama
    state.content_response = json.dumps(
        {
            "character_count_ok": True,
            "action_anchor_ok": True,
            "visual_clean_ok": False,
            "oc_match_ok": True,
            "reason": "accidental split border",
        }
    )
    panels_dir = tmp_path / "panels"
    panels_dir.mkdir()
    _make_clean_bw_png(panels_dir / "p01_01.png")
    oc_ref = _make_clean_bw_png(tmp_path / "minh_quan_ref.png")

    sb_path = tmp_path / "storyboard.json"
    sb_path.write_text(
        json.dumps(
            {
                "chapter_id": "ch01",
                "pages": [
                    {
                        "page_number": 1,
                        "panels": [
                            {
                                "panel_id": "p01_01",
                                "characters": ["minh_quan"],
                                "prompt_tags": "rooftop",
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    reg_path = tmp_path / "registry.json"
    reg_path.write_text(
        json.dumps(
            {
                "characters": {
                    "minh_quan": {"kind": "oc", "ref_image": str(oc_ref)},
                }
            }
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "qa_report.json"

    exit_code = auto_qa.main(
        [
            "--mode",
            "full",
            "--storyboard",
            str(sb_path),
            "--registry",
            str(reg_path),
            "--ollama-url",
            ollama_url,
            "--json-out",
            str(report_path),
            str(panels_dir),
        ]
    )

    assert exit_code == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["mode"] == "full"
    assert report["failed"] == 1
    panel_entry = report["results"][0]
    assert panel_entry["passed"] is False
    assert "vlm" in panel_entry
    assert panel_entry["vlm"]["checks"]["visual_clean_ok"] is False
    assert any("visual_clean_ok" in issue for issue in panel_entry["issues"])
    assert len(state.requests[0]["messages"][0]["images"]) == 2
