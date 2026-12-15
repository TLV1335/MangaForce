from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK_PATH = ROOT / "kaggle" / "comfy_tunnel.ipynb"
WORKFLOW_PATH = ROOT / "workflows" / "manga_panel_api.json"


def _load_notebook() -> dict[str, Any]:
    return json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))


def _cell_source(cell: dict[str, Any]) -> str:
    src = cell.get("source", "")
    if isinstance(src, list):
        return "".join(str(line) for line in src)
    return str(src)


def _strip_ipython_magics(source: str) -> str:
    cleaned_lines: list[str] = []
    for line in source.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("%") or stripped.startswith("!"):
            cleaned_lines.append("pass")
        else:
            cleaned_lines.append(line)
    return "\n".join(cleaned_lines)


def test_notebook_structure_and_nbformat() -> None:
    nb = _load_notebook()
    assert nb["nbformat"] == 4
    assert nb["nbformat_minor"] == 5

    cells = nb["cells"]
    assert isinstance(cells, list)
    assert len(cells) >= 5

    markdown_cells = [c for c in cells if c.get("cell_type") == "markdown"]
    code_cells = [c for c in cells if c.get("cell_type") == "code"]
    assert len(markdown_cells) >= 1
    assert len(code_cells) >= 4

    for cell in markdown_cells + code_cells:
        assert _cell_source(cell).strip() != ""


def test_code_cells_compile_cleanly() -> None:
    nb = _load_notebook()
    for idx, cell in enumerate(nb["cells"]):
        if cell.get("cell_type") != "code":
            continue
        source = _strip_ipython_magics(_cell_source(cell))
        compile(source, f"<kaggle_cell_{idx}>", "exec")


def test_workflow_model_filenames_present() -> None:
    workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
    expected_models = [
        workflow["1"]["inputs"]["ckpt_name"],
        workflow["6"]["inputs"]["control_net_name"],
        workflow["8"]["inputs"]["ipadapter_file"],
        workflow["9"]["inputs"]["clip_name"],
        Path(workflow["14"]["inputs"]["model_name"]).name,
    ]
    assert expected_models == [
        "noobaiXLNAIXL_vPred10Version.safetensors",
        "controlnet-openpose-sdxl.safetensors",
        "ip-adapter-plus-face_sdxl_vit-h.safetensors",
        "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors",
        "face_yolov8m.pt",
    ]

    raw_notebook = NOTEBOOK_PATH.read_text(encoding="utf-8")
    for filename in expected_models:
        assert filename in raw_notebook

    for rel_path in (
        "checkpoints/noobaiXLNAIXL_vPred10Version.safetensors",
        "controlnet/controlnet-openpose-sdxl.safetensors",
        "ipadapter/ip-adapter-plus-face_sdxl_vit-h.safetensors",
        "clip_vision/CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors",
        "ultralytics/bbox/face_yolov8m.pt",
    ):
        assert rel_path in raw_notebook


def test_config_cell_defaults_and_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("NGROK_AUTHTOKEN", raising=False)

    nb = _load_notebook()
    code_cells = [c for c in nb["cells"] if c.get("cell_type") == "code"]
    config_source = _cell_source(code_cells[0])

    ns: dict[str, Any] = {}
    exec(compile(config_source, "<config_cell>", "exec"), ns)

    assert ns["TUNNEL_PROVIDER"] == "cloudflare"
    assert ns["KAGGLE_INPUT_ROOT"] == "/kaggle/input"
    assert ns["COMFY_DIR"] == "/kaggle/working/ComfyUI"
    assert ns["HF_TOKEN"] is None
    assert ns["NGROK_AUTHTOKEN"] is None

    specs = ns["MODEL_SPECS"]
    assert len(specs) == 5
    total_gb = sum(float(spec["size_gb"]) for spec in specs)
    assert 0.0 < total_gb < 20.0


def test_no_hardcoded_secret_tokens() -> None:
    raw = NOTEBOOK_PATH.read_text(encoding="utf-8")

    secret_patterns = [
        re.compile(r"\bhf_[A-Za-z0-9]{16,}\b"),
        re.compile(r"\bgh[opsu]_[A-Za-z0-9]{20,}\b"),
        re.compile(r"\b\d[A-Za-z0-9]{20,}_[A-Za-z0-9]{15,}\b"),
        re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com"),
    ]
    for pattern in secret_patterns:
        assert pattern.search(raw) is None, f"Unexpected secret-like match: {pattern.pattern}"

    literal_secret_assign = re.compile(r'(HF_TOKEN|NGROK_AUTHTOKEN)\s*=\s*["\'][^"\']+["\']')
    assert literal_secret_assign.search(raw) is None


def test_notebook_contains_required_runtime_components() -> None:
    raw = NOTEBOOK_PATH.read_text(encoding="utf-8")
    for token in (
        "ComfyUI_IPAdapter_plus",
        "ComfyUI-Impact-Pack",
        "symlink_to",
        "/system_stats",
        "trycloudflare.com",
        "pyngrok",
        "UserSecretsClient",
        "scripts/comfy_client.py",
        "--server",
    ):
        assert token in raw
