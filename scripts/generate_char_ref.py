#!/usr/bin/env python3
"""
Generate an OC portrait reference image via ComfyUI API and update registry.json.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import comfy_client
else:
    try:
        from scripts import comfy_client
    except ImportError:
        import comfy_client

PORTRAIT_FRAMING_TAGS = (
    "solo, portrait, upper body, front view, looking at viewer, "
    "clean face, simple background, white background"
)
DEFAULT_OC_NEGATIVE = (
    "color, 3d, photorealistic, blurry, bad anatomy, extra limbs, watermark, text, multiple views"
)


def build_char_ref_prompts(
    char_id: str,
    char_entry: dict[str, Any],
    content_rating: str = "sfw",
) -> tuple[str, str]:
    """Build positive and negative portrait prompts for an OC character entry."""
    char_tags = comfy_client.merge_tags(
        str(char_entry.get("prompt_tags", "")),
        str(char_entry.get("appearance_tags", "")),
        str(char_entry.get("default_outfit", "")),
    )
    if not char_tags:
        char_tags = str(char_entry.get("name") or char_id)

    positive = comfy_client.ensure_manga_style_tags(
        comfy_client.merge_tags(PORTRAIT_FRAMING_TAGS, char_tags, "masterpiece, best quality")
    )
    rating = content_rating.lower()
    if rating == "nsfw":
        positive = comfy_client.merge_tags(positive, "nsfw")
        negative = DEFAULT_OC_NEGATIVE
    else:
        negative = comfy_client.merge_tags(DEFAULT_OC_NEGATIVE, "nsfw")
    return positive, negative


def bind_oc_ref_workflow(
    workflow: dict[str, Any],
    char_id: str,
    positive_prompt: str,
    negative_prompt: str,
    seed: int,
) -> dict[str, Any]:
    """Deep-copy oc_ref_api workflow and bind prompt, seed, and SaveImage nodes."""
    wf = copy.deepcopy(workflow)
    wf["2"]["inputs"]["text"] = positive_prompt
    wf["3"]["inputs"]["text"] = negative_prompt
    wf["5"]["inputs"]["seed"] = seed
    wf["7"]["inputs"]["filename_prefix"] = f"mangaforge_oc_ref_{char_id}"
    return wf


def generate_char_ref(
    char_id: str,
    server_url: str,
    workspace_dir: Path = Path("."),
    registry_path: Path | None = None,
    workflow_path: Path = Path("workflows/oc_ref_api.json"),
    seed: int | None = None,
    content_rating: str = "sfw",
    dry_run: bool = False,
    timeout_s: float = 120.0,
    poll_interval: float = 1.0,
) -> Path:
    """Render an OC portrait reference PNG via ComfyUI and record ref_image in registry.json."""
    reg_path = (
        registry_path
        if registry_path is not None
        else workspace_dir / ".mangaforge" / "characters" / "registry.json"
    )
    if not reg_path.is_file():
        raise FileNotFoundError(f"Character registry not found: {reg_path}")

    registry = json.loads(reg_path.read_text(encoding="utf-8"))
    if not isinstance(registry, dict) or not isinstance(registry.get("characters"), dict):
        raise ValueError(f"Invalid character registry JSON: {reg_path}")

    characters: dict[str, Any] = registry["characters"]
    char_entry = characters.get(char_id)
    if not isinstance(char_entry, dict):
        raise ValueError(f"Character {char_id!r} not found in {reg_path}")

    positive_prompt, negative_prompt = build_char_ref_prompts(
        char_id, char_entry, content_rating=content_rating
    )
    resolved_seed = (
        seed if seed is not None else comfy_client.deterministic_seed(f"oc_ref:{char_id}")
    )
    rel_ref = f".mangaforge/characters/refs/{char_id}.png"
    dest = workspace_dir / rel_ref

    wf_template = comfy_client.load_workflow_template(
        comfy_client.resolve_workflow_path(workflow_path)
    )
    bound_wf = bind_oc_ref_workflow(
        workflow=wf_template,
        char_id=char_id,
        positive_prompt=positive_prompt,
        negative_prompt=negative_prompt,
        seed=resolved_seed,
    )

    if dry_run:
        print(f"[{char_id}] seed={resolved_seed} dest={dest} | prompt={positive_prompt}")
        return dest

    comfy_client.check_server_health(server_url)
    queued = comfy_client.queue_prompt(server_url, bound_wf)
    prompt_id = str(queued["prompt_id"])
    history_entry = comfy_client.poll_history(
        server_url,
        prompt_id,
        timeout_s=timeout_s,
        poll_interval=poll_interval,
    )
    img_info = comfy_client.extract_output_image(history_entry, preferred_node_id="7")
    comfy_client.download_output_image(
        server_url,
        filename=img_info["filename"],
        subfolder=img_info["subfolder"],
        image_type=img_info["type"],
        dest=dest,
    )

    char_entry["ref_image"] = rel_ref
    reg_path.write_text(
        json.dumps(registry, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"[{char_id}] saved ref -> {dest} (updated {reg_path})")
    return dest


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate OC portrait reference PNG via ComfyUI API and update registry.json."
    )
    parser.add_argument("--char-id", required=True, help="Target character ID in registry.json")
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path("."),
        help="Story workspace directory (default: .)",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        default=None,
        help="Optional explicit path to registry.json",
    )
    parser.add_argument(
        "--server",
        default=os.environ.get("KAGGLE_COMFY_URL", "http://127.0.0.1:8188"),
        help="ComfyUI server URL (default: $KAGGLE_COMFY_URL or http://127.0.0.1:8188)",
    )
    parser.add_argument(
        "--workflow",
        type=Path,
        default=Path("workflows/oc_ref_api.json"),
        help="ComfyUI OC ref workflow JSON (default: workflows/oc_ref_api.json)",
    )
    parser.add_argument("--seed", type=int, default=None, help="Optional KSampler seed override")
    parser.add_argument(
        "--content-rating",
        choices=["sfw", "nsfw"],
        default="sfw",
        help="Prompt content rating (default: sfw)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print compiled prompt without calling ComfyUI or modifying registry.json",
    )
    return parser


def main() -> None:
    """CLI entry point for OC portrait reference generation."""
    args = _build_parser().parse_args()
    generate_char_ref(
        char_id=args.char_id,
        server_url=args.server,
        workspace_dir=args.workspace,
        registry_path=args.registry,
        workflow_path=args.workflow,
        seed=args.seed,
        content_rating=args.content_rating,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
