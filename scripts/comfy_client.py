#!/usr/bin/env python3
"""
ComfyUI Local API Client for Manga Plugin Lab.
Reads a storyboard.json and dispatches panel prompts (plus character & pose refs)
to a local ComfyUI instance running at http://127.0.0.1:8188.
"""

import argparse
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_workflow_template(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(
            f"Missing ComfyUI API workflow template: {path}\n"
            "Export your ComfyUI graph via 'Save (API Format)' "
            "into workflows/default_manga_api.json."
        )
    return json.loads(path.read_text(encoding="utf-8"))


def queue_prompt(server_url: str, workflow: dict) -> dict:
    payload = json.dumps({"prompt": workflow}).encode("utf-8")
    req = urllib.request.Request(
        f"{server_url.rstrip('/')}/prompt",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def build_panel_prompt(panel: dict) -> str:
    chars = ", ".join(panel.get("characters", []))
    tags = panel.get("prompt_tags", "")
    cam = panel.get("camera", "")
    return ", ".join(part for part in [chars, cam, tags] if part)


def main():
    parser = argparse.ArgumentParser(
        description="Dispatch manga storyboard panels to local ComfyUI API."
    )
    parser.add_argument("storyboard", help="Path to storyboard JSON")
    parser.add_argument("--server", default="http://127.0.0.1:8188", help="ComfyUI server URL")
    parser.add_argument(
        "--workflow",
        default="workflows/default_manga_api.json",
        help="ComfyUI API workflow JSON",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print compiled prompts without calling ComfyUI",
    )
    args = parser.parse_args()

    sb = json.loads(Path(args.storyboard).read_text(encoding="utf-8"))
    wf_path = ROOT / args.workflow

    for page in sb.get("pages", []):
        for panel in page.get("panels", []):
            pid = panel["panel_id"]
            prompt = build_panel_prompt(panel)
            pose_id = panel.get("pose_id", "")
            pose_file = ROOT / "pose_bank" / f"{pose_id}.png" if pose_id else None
            pose_status = "FOUND" if (pose_file and pose_file.exists()) else "NONE"
            if args.dry_run:
                print(f"[{pid}] pose={pose_id or '-'}({pose_status}) | prompt={prompt}")
            else:
                wf = load_workflow_template(wf_path)
                # Note: Bind positive prompt node IDs matching your exported workflow_api.json
                res = queue_prompt(args.server, wf)
                print(f"[{pid}] queued -> {res}")


if __name__ == "__main__":
    main()
