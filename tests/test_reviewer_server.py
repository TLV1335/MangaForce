from __future__ import annotations

import http.client
import io
import json
import shutil
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from scripts import reviewer_server
from scripts.manga_compositor import PAGE_H, PAGE_W

ROOT = Path(__file__).resolve().parents[1]
DEMO_PAGE_PATH = ROOT / "examples" / "demo_page.json"


def _http_request(
    base_url: str,
    method: str,
    path: str,
    json_body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    data: bytes | None = None
    headers: dict[str, str] = {}
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers.items()), exc.read()


@pytest.fixture()
def reviewer_env(tmp_path: Path) -> Iterator[dict[str, Any]]:
    sb_path = tmp_path / "storyboard.json"
    panels_dir = tmp_path / "panels"
    pages_dir = tmp_path / "pages"
    panels_dir.mkdir()
    pages_dir.mkdir()
    shutil.copy2(DEMO_PAGE_PATH, sb_path)

    server = reviewer_server.create_server(
        storyboard_path=sb_path,
        panels_dir=panels_dir,
        pages_dir=pages_dir,
        host="127.0.0.1",
        port=0,
        mock=True,
        workspace_dir=ROOT,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    try:
        yield {
            "base_url": f"http://{host}:{port}",
            "host": host,
            "port": port,
            "sb_path": sb_path,
            "panels_dir": panels_dir,
            "pages_dir": pages_dir,
        }
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)


@pytest.mark.parametrize("bad_host", ["0.0.0.0", "192.168.1.10", "example.com"])
def test_non_loopback_host_raises_value_error(tmp_path: Path, bad_host: str) -> None:
    sb_path = tmp_path / "storyboard.json"
    shutil.copy2(DEMO_PAGE_PATH, sb_path)
    with pytest.raises(ValueError, match="loopback"):
        reviewer_server.create_server(
            storyboard_path=sb_path,
            panels_dir=tmp_path / "panels",
            pages_dir=tmp_path / "pages",
            host=bad_host,
            port=0,
            mock=True,
        )


def test_get_index_storyboard_poses_and_page_png(reviewer_env: dict[str, Any]) -> None:
    base_url = reviewer_env["base_url"]

    status, headers, body = _http_request(base_url, "GET", "/")
    assert status == 200
    assert "text/html" in headers.get("Content-Type", "")
    assert "MangaForge" in body.decode("utf-8")

    status, _, body = _http_request(base_url, "GET", "/api/storyboard")
    assert status == 200
    sb = json.loads(body.decode("utf-8"))
    assert sb["chapter_id"] == "demo_ch18_breakout"
    assert len(sb["pages"]) == 1

    status, _, body = _http_request(base_url, "GET", "/api/poses")
    assert status == 200
    poses_payload = json.loads(body.decode("utf-8"))
    assert len(poses_payload["poses"]) == 30

    status, headers, png_bytes = _http_request(base_url, "GET", "/pages/page_01.png")
    assert status == 200
    assert headers.get("Content-Type") == "image/png"
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(png_bytes)) as img:
        assert img.size == (PAGE_W, PAGE_H)


def test_post_storyboard_persists_bubble_drag_and_recomposes(reviewer_env: dict[str, Any]) -> None:
    base_url = reviewer_env["base_url"]
    sb_path: Path = reviewer_env["sb_path"]
    page_path: Path = reviewer_env["pages_dir"] / "page_01.png"
    before_bytes = page_path.read_bytes()

    sb = json.loads(sb_path.read_text(encoding="utf-8"))
    bubble = sb["pages"][0]["panels"][0]["speech_bubbles"][0]
    bubble["x"] = 0.35
    bubble["y"] = 0.25
    bubble["tail_x"] = 0.55
    bubble["tail_y"] = 0.65
    bubble["pos"] = "custom"

    status, _, body = _http_request(base_url, "POST", "/api/storyboard", sb)
    assert status == 200
    resp_data = json.loads(body.decode("utf-8"))
    assert resp_data["ok"] is True
    assert resp_data["pages"] == ["page_01.png"]

    persisted = json.loads(sb_path.read_text(encoding="utf-8"))
    saved_bubble = persisted["pages"][0]["panels"][0]["speech_bubbles"][0]
    assert saved_bubble["x"] == pytest.approx(0.35)
    assert saved_bubble["y"] == pytest.approx(0.25)
    assert saved_bubble["tail_x"] == pytest.approx(0.55)
    assert saved_bubble["tail_y"] == pytest.approx(0.65)
    assert saved_bubble["pos"] == "custom"

    after_bytes = page_path.read_bytes()
    assert after_bytes != before_bytes
    with Image.open(io.BytesIO(after_bytes)) as img:
        assert img.size == (PAGE_W, PAGE_H)


def test_post_storyboard_invalid_payload_returns_400(reviewer_env: dict[str, Any]) -> None:
    base_url = reviewer_env["base_url"]
    invalid_sb = {
        "chapter_id": "bad_ch",
        "reading_order": "top_to_bottom",
        "pages": [
            {
                "page_number": 1,
                "layout": "2x2",
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "box": [0.0, 0.0, 1.5, 0.5],
                        "prompt_tags": "manga",
                        "characters": [],
                        "speech_bubbles": [
                            {
                                "speaker": "A",
                                "text": "Hi",
                                "pos": "custom",
                                "x": 1.2,
                                "tail_y": -0.1,
                            }
                        ],
                    }
                ],
            }
        ],
    }

    status, _, body = _http_request(base_url, "POST", "/api/storyboard", invalid_sb)
    assert status == 400
    payload = json.loads(body.decode("utf-8"))
    assert payload["ok"] is False
    assert len(payload["errors"]) >= 3


def test_post_reroll_updates_panel_and_handles_unknown_panel(reviewer_env: dict[str, Any]) -> None:
    base_url = reviewer_env["base_url"]
    sb_path: Path = reviewer_env["sb_path"]

    status, _, body = _http_request(
        base_url,
        "POST",
        "/api/reroll",
        {
            "panel_id": "p01_02",
            "pose_id": "dialogue_closeup_portrait",
            "prompt_tags": "monochrome, manga, close up face, sharp gaze",
            "seed": 424242,
        },
    )
    assert status == 200
    resp_data = json.loads(body.decode("utf-8"))
    assert resp_data == {
        "ok": True,
        "panel_id": "p01_02",
        "seed": 424242,
        "mode": "mock",
    }

    saved = json.loads(sb_path.read_text(encoding="utf-8"))
    panel = saved["pages"][0]["panels"][1]
    assert panel["pose_id"] == "dialogue_closeup_portrait"
    assert panel["prompt_tags"] == "monochrome, manga, close up face, sharp gaze"
    assert panel["seed"] == 424242

    status_404, _, body_404 = _http_request(
        base_url,
        "POST",
        "/api/reroll",
        {"panel_id": "does_not_exist"},
    )
    assert status_404 == 404
    assert json.loads(body_404.decode("utf-8"))["ok"] is False


def test_post_reroll_live_mode_invokes_comfy_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sb_path = tmp_path / "storyboard.json"
    panels_dir = tmp_path / "panels"
    pages_dir = tmp_path / "pages"
    panels_dir.mkdir()
    pages_dir.mkdir()
    shutil.copy2(DEMO_PAGE_PATH, sb_path)

    captured: dict[str, Any] = {}

    def fake_render_storyboard(**kwargs: Any) -> list[Path]:
        captured.update(kwargs)
        out = Path(kwargs["out_dir"]) / f"{kwargs['panel_id_filter']}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 64), (220, 220, 220)).save(out)
        return [out]

    monkeypatch.setattr(reviewer_server.comfy_client, "render_storyboard", fake_render_storyboard)

    server = reviewer_server.create_server(
        storyboard_path=sb_path,
        panels_dir=panels_dir,
        pages_dir=pages_dir,
        host="127.0.0.1",
        port=0,
        mock=False,
        comfy_server="http://127.0.0.1:8188",
        workspace_dir=ROOT,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    try:
        status, _, body = _http_request(
            f"http://{host}:{port}",
            "POST",
            "/api/reroll",
            {"panel_id": "p01_01", "seed": 777},
        )
        assert status == 200
        assert json.loads(body.decode("utf-8")) == {
            "ok": True,
            "panel_id": "p01_01",
            "seed": 777,
            "mode": "live",
        }
        assert captured["panel_id_filter"] == "p01_01"
        assert captured["seed_override"] == 777
        assert captured["server_url"] == "http://127.0.0.1:8188"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)


@pytest.mark.parametrize(
    "raw_path",
    [
        "/pages/../../pyproject.toml",
        "/pages/%2e%2e/%2e%2e/pyproject.toml",
        "/pages/../storyboard.json",
    ],
)
def test_pages_path_traversal_rejected(reviewer_env: dict[str, Any], raw_path: str) -> None:
    conn = http.client.HTTPConnection(reviewer_env["host"], reviewer_env["port"], timeout=5.0)
    try:
        conn.request("GET", raw_path)
        resp = conn.getresponse()
        resp.read()
        assert resp.status in {403, 404}
    finally:
        conn.close()


def _make_solid_png_bytes(color: tuple[int, int, int]) -> bytes:
    img = Image.new("RGB", (64, 64), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_t09_transactional_reroll_draft_and_error_preserves_storyboard_and_active_png(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sb_path = tmp_path / "storyboard.json"
    panels_dir = tmp_path / "panels"
    drafts_dir = tmp_path / "drafts"
    pages_dir = tmp_path / "pages"
    panels_dir.mkdir()
    drafts_dir.mkdir()
    pages_dir.mkdir()
    shutil.copy2(DEMO_PAGE_PATH, sb_path)

    initial_draft = _make_solid_png_bytes((200, 200, 200))
    initial_final = _make_solid_png_bytes((150, 150, 150))
    (drafts_dir / "p01_01.png").write_bytes(initial_draft)
    (panels_dir / "p01_01.png").write_bytes(initial_final)

    captured_modes: list[str] = []
    should_fail = False

    def fake_render_storyboard(**kwargs: Any) -> list[Path]:
        captured_modes.append(str(kwargs.get("mode")))
        if should_fail:
            raise RuntimeError("simulated ComfyUI tunnel drop")
        out = Path(kwargs["out_dir"]) / f"{kwargs['panel_id_filter']}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(_make_solid_png_bytes((90, 90, 90)))
        return [out]

    monkeypatch.setattr(reviewer_server.comfy_client, "render_storyboard", fake_render_storyboard)

    server = reviewer_server.create_server(
        storyboard_path=sb_path,
        panels_dir=panels_dir,
        pages_dir=pages_dir,
        host="127.0.0.1",
        port=0,
        mock=False,
        comfy_server="http://127.0.0.1:8188",
        workspace_dir=ROOT,
        drafts_dir=drafts_dir,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    base_url = f"http://{host}:{port}"
    try:
        # 1. Draft reroll stays in draft mode and leaves panels/p01_01.png untouched
        st_ok, _, body_ok = _http_request(
            base_url,
            "POST",
            "/api/reroll",
            {"panel_id": "p01_01", "mode": "draft", "seed": 505},
        )
        assert st_ok == 200
        resp_ok = json.loads(body_ok.decode("utf-8"))
        assert resp_ok["render_mode"] == "draft"
        assert resp_ok["selected"] is True
        assert captured_modes == ["draft"]
        assert (panels_dir / "p01_01.png").read_bytes() == initial_final
        assert (drafts_dir / "p01_01.png").read_bytes() != initial_draft

        # 2. Failed reroll does NOT mutate storyboard.json or active draft PNG
        sb_before = sb_path.read_text(encoding="utf-8")
        draft_before = (drafts_dir / "p01_01.png").read_bytes()
        should_fail = True
        st_err, _, body_err = _http_request(
            base_url,
            "POST",
            "/api/reroll",
            {
                "panel_id": "p01_01",
                "mode": "draft",
                "seed": 999999,
                "prompt_tags": "1girl, changed tags, forest, monochrome",
            },
        )
        assert st_err == 502
        assert json.loads(body_err.decode("utf-8"))["ok"] is False
        assert sb_path.read_text(encoding="utf-8") == sb_before
        assert (drafts_dir / "p01_01.png").read_bytes() == draft_before
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)


def test_t14_approval_invalidation_and_unselected_reroll_preserves_approvals(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sb_path = tmp_path / "storyboard.json"
    panels_dir = tmp_path / "panels"
    drafts_dir = tmp_path / "drafts"
    pages_dir = tmp_path / "pages"
    panels_dir.mkdir()
    drafts_dir.mkdir()
    pages_dir.mkdir()

    sb = json.loads(DEMO_PAGE_PATH.read_text(encoding="utf-8"))
    # Add intent so typo edits classify as dialogue_only while meaning changes invalidate A
    sb["pages"][0]["panels"][0]["speech_bubbles"][0]["intent"] = "shout_warning"
    sb_path.write_text(json.dumps(sb, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    for pan in sb["pages"][0]["panels"]:
        (drafts_dir / f"{pan['panel_id']}.png").write_bytes(_make_solid_png_bytes((180, 180, 180)))

    def fake_render_storyboard(**kwargs: Any) -> list[Path]:
        out = Path(kwargs["out_dir"]) / f"{kwargs['panel_id_filter']}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(_make_solid_png_bytes((40, 40, 40)))
        return [out]

    monkeypatch.setattr(reviewer_server.comfy_client, "render_storyboard", fake_render_storyboard)

    server = reviewer_server.create_server(
        storyboard_path=sb_path,
        panels_dir=panels_dir,
        pages_dir=pages_dir,
        host="127.0.0.1",
        port=0,
        mock=False,
        comfy_server="http://127.0.0.1:8188",
        workspace_dir=ROOT,
        drafts_dir=drafts_dir,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    base_url = f"http://{host}:{port}"
    try:
        # Approve Gate A and Gate B
        st_a, _, _ = _http_request(base_url, "POST", "/api/approve", {"gate": "nemu"})
        st_b, _, _ = _http_request(base_url, "POST", "/api/approve", {"gate": "draft"})
        assert st_a == 200 and st_b == 200

        _, _, sb_body = _http_request(base_url, "GET", "/api/storyboard")
        sb_get = json.loads(sb_body.decode("utf-8"))
        assert sb_get["nemu_approval"] is True
        assert sb_get["draft_approval"] is True
        assert sb_get["page_approval"] is True
        assert len(sb_get["nemu_hash"]) == 64
        assert len(sb_get["layout_hash"]) == 64

        # 1. Reroll with select=False keeps active PNG and both Gate A & Gate B approvals intact
        active_before = (drafts_dir / "p01_01.png").read_bytes()
        st_unsel, _, body_unsel = _http_request(
            base_url,
            "POST",
            "/api/reroll",
            {"panel_id": "p01_01", "mode": "draft", "select": False, "seed": 808},
        )
        assert st_unsel == 200
        assert json.loads(body_unsel.decode("utf-8"))["selected"] is False
        assert (drafts_dir / "p01_01.png").read_bytes() == active_before
        _, _, sb_after_unsel = _http_request(base_url, "GET", "/api/storyboard")
        parsed_unsel = json.loads(sb_after_unsel.decode("utf-8"))
        assert parsed_unsel["nemu_approval"] is True
        assert parsed_unsel["draft_approval"] is True

        # 2. Typo fix (dialogue_only, intent unchanged) keeps Gate A, invalidates Gate B
        edited = json.loads(sb_path.read_text(encoding="utf-8"))
        edited["pages"][0]["panels"][0]["speech_bubbles"][0]["text"] = "Bỏ Hinata xuống ngay!"
        st_typo, _, _ = _http_request(base_url, "POST", "/api/storyboard", edited)
        assert st_typo == 200
        _, _, sb_after_typo = _http_request(base_url, "GET", "/api/storyboard")
        parsed_typo = json.loads(sb_after_typo.decode("utf-8"))
        assert parsed_typo["nemu_approval"] is True
        assert parsed_typo["draft_approval"] is None

        # 3. Re-approve Gate B, then change dialogue intent -> invalidates BOTH Gate A and Gate B
        st_b2, _, _ = _http_request(base_url, "POST", "/api/approve", {"gate": "draft"})
        assert st_b2 == 200
        edited2 = json.loads(sb_path.read_text(encoding="utf-8"))
        edited2["pages"][0]["panels"][0]["speech_bubbles"][0]["intent"] = "whisper_secret"
        st_meaning, _, _ = _http_request(base_url, "POST", "/api/storyboard", edited2)
        assert st_meaning == 200
        _, _, sb_after_meaning = _http_request(base_url, "GET", "/api/storyboard")
        parsed_meaning = json.loads(sb_after_meaning.decode("utf-8"))
        assert parsed_meaning["nemu_approval"] is None
        assert parsed_meaning["draft_approval"] is None

        # 4. Re-approve Gate A & Gate B, then swap panel order (layout_changed) -> invalidates A & B
        _http_request(base_url, "POST", "/api/approve", {"gate": "nemu"})
        _http_request(base_url, "POST", "/api/approve", {"gate": "draft"})
        edited3 = json.loads(sb_path.read_text(encoding="utf-8"))
        panels = edited3["pages"][0]["panels"]
        panels[0], panels[1] = panels[1], panels[0]
        st_order, _, _ = _http_request(base_url, "POST", "/api/storyboard", edited3)
        assert st_order == 200
        _, _, sb_after_order = _http_request(base_url, "GET", "/api/storyboard")
        parsed_order = json.loads(sb_after_order.decode("utf-8"))
        assert parsed_order["nemu_approval"] is None
        assert parsed_order["draft_approval"] is None
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)
