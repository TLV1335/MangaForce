from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS_DIR = ROOT / "workflows"

FORBIDDEN_STRING_PATTERNS = (
    re.compile(r"/home/"),
    re.compile(r"/Users/"),
    re.compile(r"/kaggle/"),
    re.compile(r"[A-Za-z]:\\"),
    re.compile(r"https?://", re.IGNORECASE),
    re.compile(r"trycloudflare\.com", re.IGNORECASE),
    re.compile(r"ngrok", re.IGNORECASE),
    re.compile(r"NGROK_AUTHTOKEN"),
    re.compile(r"HF_TOKEN"),
    re.compile(r"\bhf_[A-Za-z0-9]{10,}"),
    re.compile(r"\bsk-[A-Za-z0-9]{10,}"),
)


def _load_workflow(filename: str) -> dict[str, dict[str, Any]]:
    path = WORKFLOWS_DIR / filename
    assert path.exists(), f"Missing workflow file: {path}"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and data, f"Workflow {filename} must be a non-empty JSON object"
    for node_id, node in data.items():
        assert isinstance(node_id, str)
        assert isinstance(node, dict)
        assert isinstance(node.get("class_type"), str) and node["class_type"]
        assert isinstance(node.get("inputs"), dict)
    return data


def _iter_links(inputs: dict[str, Any]) -> list[tuple[str, str, int]]:
    links: list[tuple[str, str, int]] = []
    for input_name, value in inputs.items():
        if isinstance(value, list):
            assert len(value) == 2, f"Invalid ComfyUI link format for {input_name}: {value}"
            src_id, slot = value
            assert isinstance(src_id, str), f"Link source ID must be str: {value}"
            assert isinstance(slot, int) and not isinstance(slot, bool) and slot >= 0, (
                f"Link slot must be non-negative int: {value}"
            )
            links.append((input_name, src_id, slot))
    return links


def _assert_acyclic(workflow: dict[str, dict[str, Any]]) -> None:
    visiting: set[str] = set()
    visited: set[str] = set()

    def dfs(node_id: str) -> None:
        if node_id in visited:
            return
        assert node_id not in visiting, f"Cycle detected involving node {node_id}"
        visiting.add(node_id)
        for _, src_id, _ in _iter_links(workflow[node_id]["inputs"]):
            dfs(src_id)
        visiting.remove(node_id)
        visited.add(node_id)

    for nid in workflow:
        dfs(nid)


@pytest.mark.parametrize(
    "filename",
    ["manga_panel_api.json", "manga_refine_api.json", "oc_ref_api.json"],
)
def test_workflow_structure_links_and_safety(filename: str) -> None:
    raw_text = (WORKFLOWS_DIR / filename).read_text(encoding="utf-8")
    for pattern in FORBIDDEN_STRING_PATTERNS:
        assert not pattern.search(raw_text), (
            f"Forbidden path/URL/secret pattern {pattern.pattern!r} found in {filename}"
        )

    workflow = _load_workflow(filename)
    for node_id, node in workflow.items():
        for input_name, src_id, _ in _iter_links(node["inputs"]):
            assert src_id in workflow, (
                f"{filename} node {node_id}.{input_name} points to missing node {src_id!r}"
            )
            assert src_id != node_id, f"{filename} node {node_id}.{input_name} links to itself"

    _assert_acyclic(workflow)


def test_manga_panel_api_nodes_and_bindings() -> None:
    wf = _load_workflow("manga_panel_api.json")

    expected_types = {
        "1": "CheckpointLoaderSimple",
        "2": "CLIPTextEncode",
        "3": "CLIPTextEncode",
        "4": "EmptyLatentImage",
        "5": "LoadImage",
        "6": "ControlNetLoader",
        "7": "ControlNetApplyAdvanced",
        "8": "IPAdapterModelLoader",
        "9": "CLIPVisionLoader",
        "10": "LoadImage",
        "11": "IPAdapterAdvanced",
        "12": "KSampler",
        "13": "VAEDecode",
        "14": "UltralyticsDetectorProvider",
        "15": "FaceDetailer",
        "16": "SaveImage",
        "17": "ModelSamplingDiscrete",
        "18": "RescaleCFG",
    }
    assert set(wf.keys()) == set(expected_types.keys())
    for node_id, class_type in expected_types.items():
        assert wf[node_id]["class_type"] == class_type

    # v1.0 guardrail: at most 1 primary OC IP-Adapter reference per panel.
    ipadapter_nodes = [n for n in wf.values() if n["class_type"] == "IPAdapterAdvanced"]
    assert len(ipadapter_nodes) == 1

    assert wf["1"]["inputs"]["ckpt_name"] == "noobaiXLNAIXL_vPred10Version.safetensors"
    assert wf["2"]["inputs"] == {
        "text": "monochrome, greyscale, manga, ink, screentone, masterpiece, best quality",
        "clip": ["1", 1],
    }
    assert wf["3"]["inputs"] == {
        "text": (
            "color, colorful, 3d, photorealistic, blurry, lowres, worst quality, bad quality, "
            "bad anatomy, extra limbs, messy lines, abstract, dark blob, oversaturated, "
            "watermark, text, signature"
        ),
        "clip": ["1", 1],
    }
    assert wf["4"]["inputs"] == {"width": 896, "height": 1152, "batch_size": 1}
    assert wf["5"]["inputs"]["image"] == "dialogue_stand_front.png"
    assert wf["6"]["inputs"]["control_net_name"] == "controlnet-openpose-sdxl.safetensors"

    assert wf["7"]["inputs"] == {
        "positive": ["2", 0],
        "negative": ["3", 0],
        "control_net": ["6", 0],
        "image": ["5", 0],
        "strength": 0.0,
        "start_percent": 0.0,
        "end_percent": 0.85,
    }

    assert wf["8"]["inputs"]["ipadapter_file"] == "ip-adapter-plus-face_sdxl_vit-h.safetensors"
    assert wf["9"]["inputs"]["clip_name"] == "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"
    assert wf["10"]["inputs"]["image"] == "placeholder_oc.png"

    assert wf["11"]["inputs"] == {
        "model": ["18", 0],
        "ipadapter": ["8", 0],
        "image": ["10", 0],
        "clip_vision": ["9", 0],
        "weight": 0.0,
        "weight_type": "linear",
        "combine_embeds": "concat",
        "start_at": 0.0,
        "end_at": 0.75,
        "embeds_scaling": "V only",
    }

    assert wf["12"]["inputs"] == {
        "seed": 42,
        "steps": 28,
        "cfg": 5.0,
        "sampler_name": "euler",
        "scheduler": "normal",
        "denoise": 1.0,
        "model": ["11", 0],
        "positive": ["7", 0],
        "negative": ["7", 1],
        "latent_image": ["4", 0],
    }

    assert wf["13"]["inputs"] == {"samples": ["12", 0], "vae": ["1", 2]}
    assert wf["14"]["inputs"]["model_name"] == "bbox/face_yolov8m.pt"

    face_detailer = wf["15"]["inputs"]
    assert face_detailer["image"] == ["13", 0]
    assert face_detailer["model"] == ["11", 0]
    assert face_detailer["clip"] == ["1", 1]
    assert face_detailer["vae"] == ["1", 2]
    assert face_detailer["positive"] == ["7", 0]
    assert face_detailer["negative"] == ["7", 1]
    assert face_detailer["bbox_detector"] == ["14", 0]
    assert face_detailer["seed"] == 42
    assert face_detailer["steps"] == 14
    assert face_detailer["cfg"] == 6.0
    assert face_detailer["denoise"] == 0.35

    assert wf["16"]["inputs"] == {
        "filename_prefix": "mangaforge_panel",
        "images": ["15", 0],
    }
    assert wf["17"]["inputs"] == {
        "model": ["1", 0],
        "sampling": "v_prediction",
        "zsnr": True,
    }
    assert wf["18"]["inputs"] == {
        "model": ["17", 0],
        "multiplier": 0.7,
    }


def test_oc_ref_api_nodes_and_bindings() -> None:
    wf = _load_workflow("oc_ref_api.json")

    expected_types = {
        "1": "CheckpointLoaderSimple",
        "2": "CLIPTextEncode",
        "3": "CLIPTextEncode",
        "4": "EmptyLatentImage",
        "5": "KSampler",
        "6": "VAEDecode",
        "7": "SaveImage",
        "8": "ModelSamplingDiscrete",
        "9": "RescaleCFG",
    }
    assert set(wf.keys()) == set(expected_types.keys())
    for node_id, class_type in expected_types.items():
        assert wf[node_id]["class_type"] == class_type

    assert wf["1"]["inputs"]["ckpt_name"] == "noobaiXLNAIXL_vPred10Version.safetensors"
    assert wf["2"]["inputs"]["clip"] == ["1", 1]
    assert "monochrome" in wf["2"]["inputs"]["text"]
    assert "front" in wf["2"]["inputs"]["text"]
    assert wf["3"]["inputs"]["clip"] == ["1", 1]
    assert wf["4"]["inputs"] == {"width": 896, "height": 1152, "batch_size": 1}
    assert wf["5"]["inputs"] == {
        "seed": 1001,
        "steps": 28,
        "cfg": 5.0,
        "sampler_name": "euler",
        "scheduler": "normal",
        "denoise": 1.0,
        "model": ["9", 0],
        "positive": ["2", 0],
        "negative": ["3", 0],
        "latent_image": ["4", 0],
    }
    assert wf["6"]["inputs"] == {"samples": ["5", 0], "vae": ["1", 2]}
    assert wf["7"]["inputs"] == {
        "filename_prefix": "mangaforge_oc_ref",
        "images": ["6", 0],
    }
    assert wf["8"]["inputs"] == {
        "model": ["1", 0],
        "sampling": "v_prediction",
        "zsnr": True,
    }
    assert wf["9"]["inputs"] == {
        "model": ["8", 0],
        "multiplier": 0.7,
    }


def test_manga_refine_api_nodes_and_bindings() -> None:
    wf = _load_workflow("manga_refine_api.json")

    expected_types = {
        "1": "CheckpointLoaderSimple",
        "2": "CLIPTextEncode",
        "3": "CLIPTextEncode",
        "4": "LoadImage",
        "5": "ImageScale",
        "6": "VAEEncode",
        "7": "ModelSamplingDiscrete",
        "8": "RescaleCFG",
        "9": "KSampler",
        "10": "VAEDecode",
        "11": "SaveImage",
        "14": "UltralyticsDetectorProvider",
        "15": "FaceDetailer",
    }
    assert set(wf.keys()) == set(expected_types.keys())
    for node_id, class_type in expected_types.items():
        assert wf[node_id]["class_type"] == class_type

    assert wf["4"]["inputs"]["image"] == "draft_panel.png"
    assert wf["5"]["inputs"]["image"] == ["4", 0]
    assert wf["5"]["inputs"]["upscale_method"] == "lanczos"
    assert wf["5"]["inputs"]["crop"] == "center"
    assert wf["6"]["inputs"] == {"pixels": ["5", 0], "vae": ["1", 2]}
    assert wf["7"]["inputs"] == {
        "model": ["1", 0],
        "sampling": "v_prediction",
        "zsnr": True,
    }
    assert wf["8"]["inputs"] == {"model": ["7", 0], "multiplier": 0.7}
    assert wf["9"]["inputs"]["model"] == ["8", 0]
    assert wf["9"]["inputs"]["latent_image"] == ["6", 0]
    assert wf["9"]["inputs"]["denoise"] == 0.5
    assert wf["11"]["inputs"]["images"] == ["15", 0]


def test_bound_draft_and_refine_workflow_graphs() -> None:
    from scripts.comfy_client import _bypass_eps_adapters, bind_panel_workflow, bind_refine_workflow

    panel_tpl = _load_workflow("manga_panel_api.json")
    panel = {"panel_id": "p01_01"}
    draft_wf = bind_panel_workflow(
        panel_tpl,
        panel=panel,
        positive_prompt="monochrome, manga, 1boy sitting at desk, dark room",
        negative_prompt="color",
        width=1536,
        height=640,
        seed=42,
    )
    _bypass_eps_adapters(draft_wf)
    draft_wf.pop("14", None)
    draft_wf.pop("15", None)
    draft_wf["12"]["inputs"]["steps"] = 28
    draft_wf["16"]["inputs"]["images"] = ["13", 0]
    assert "14" not in draft_wf and "15" not in draft_wf
    assert draft_wf["16"]["inputs"]["images"] == ["13", 0]
    assert draft_wf["12"]["inputs"]["model"] == ["18", 0]

    refine_tpl = _load_workflow("manga_refine_api.json")
    refine_wf = bind_refine_workflow(
        refine_tpl,
        panel=panel,
        positive_prompt="monochrome, manga, 1boy sitting at desk, dark room",
        negative_prompt="color",
        draft_filename="approved_r01.png",
        width=1472,
        height=640,
        seed=42,
    )
    assert refine_wf["4"]["inputs"]["image"] == "approved_r01.png"
    assert refine_wf["5"]["inputs"]["crop"] == "center"
    assert refine_wf["6"]["inputs"]["pixels"] == ["5", 0]
    assert refine_wf["11"]["inputs"]["images"] == ["15", 0]

    # Without detector, bypass FaceDetailer and route SaveImage directly from VAEDecode ("10")
    refine_wf.pop("14", None)
    refine_wf.pop("15", None)
    refine_wf["11"]["inputs"]["images"] = ["10", 0]
    assert refine_wf["11"]["inputs"]["images"] == ["10", 0]
