---
name: comfyui-kaggle-ops
description: Use when connecting to a Kaggle ComfyUI worker via Cloudflare or ngrok tunnel, uploading pose or OC reference images, queueing API workflows, polling history, or recovering from tunnel timeouts.
---

# ComfyUI Kaggle Worker Ops

Follow this checklist whenever dispatching MangaForge panels to a remote Kaggle ComfyUI worker:

1. **Preflight:** `GET <TUNNEL_URL>/system_stats` (timeout `10s`) to verify tunnel liveness and GPU VRAM before queueing.
2. **Upload Assets:** `POST /upload/image` (`multipart/form-data`) for `pose_bank/<pose_id>.png` and at most 1 primary OC ref (`.mangaforge/characters/refs/<char_id>.png`) per panel in `v1.0`.
3. **Queue & Poll:** `POST /prompt` with explicit `client_id` and deterministic `seed`; poll `GET /history/<prompt_id>` with exponential backoff (`1s -> 2s -> 4s`, cap `120s/panel`).
4. **Pull Immediately:** Download via `GET /view?filename=...&subfolder=...&type=output` straight to `.mangaforge/out/<ch>/panels/<panel_id>.png`; never rely on Kaggle ephemeral disk.
5. **Timeout & Tunnel Recovery:** Retry HTTP `502`/`504`/connection resets up to 3 times; on full session expiry, prompt user to re-run the 1-click Kaggle cell and pass the new `--server` URL.
6. **Budget & Secrets:** Keep total Kaggle model stack `< 20 GB` (`~12 GB` target); never hardcode `KAGGLE_COMFY_URL`, `NGROK_AUTHTOKEN`, or `HF_TOKEN`.
