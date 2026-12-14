---
description: "Kaggle notebook and ComfyUI API workflow guardrails"
globs: ["kaggle/**/*", "workflows/**/*.json"]
alwaysApply: false
---

# Kaggle & ComfyUI Guardrails

- Keep Kaggle model footprint under `20 GB` (`~12 GB` target stack: Illustrious/NoobAI-XL, SDXL OpenPose, IP-Adapter Plus Face, FaceDetailer).
- Never hardcode `NGROK_AUTHTOKEN`, `HF_TOKEN`, or tunnel URLs in notebooks or workflow JSONs; read from environment/secrets.
- Always pull rendered panels immediately to local storage; never treat Kaggle temp disk as persistent storage.
- Support at most 1 primary OC IP-Adapter reference per panel in `v1.0`.
