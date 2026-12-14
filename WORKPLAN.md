# WORKPLAN — Epic 1: MangaForge v1.0 Core Pipeline

> **Quy tắc vòng đời:** File này chỉ áp dụng cho **1 Epic / 1 nhóm issue**. Khi hoàn thành toàn bộ Epic, xoá file này và tạo mới cho Epic tiếp theo.

## Trạng thái tổng quan
- **Epic hiện tại:** Epic 1 — Xây dựng trọn bộ luồng chạy thật `v1.0` (Schema → `pose_bank/` → Kaggle ComfyUI → Compositor v1.0 → Web Reviewer Level 2).
- **Nguồn kiến trúc:** [SPEC.md](SPEC.md)

## Checklist
- [ ] **Phase 1 — Core Schema, Skill & Plugin Packaging:** Cập nhật `schemas/storyboard.schema.json` (hỗ trợ khung chéo & 4 kiểu bong bóng), thêm `schemas/character_registry.schema.json`, nâng cấp `manga-storyboard` hỗ trợ auto-bootstrap `.mangaforge/characters/registry.json`.
- [ ] **Phase 2 — Kho `pose_bank/` (30 mẫu COCO-18):** Viết `scripts/generate_pose_bank.py` sinh tự động 30 ảnh xương OpenPose COCO-18 (10 đời thường, 10 hành động, 10 thân mật 2 người) + `pose_bank/pose_index.json`.
- [ ] **Phase 3 — Kaggle Worker & ComfyUI Client:** Tạo `kaggle/comfy_tunnel.ipynb` (Dataset symlink + HF fallback + Cloudflare/ngrok), `workflows/manga_panel_api.json`, `workflows/oc_ref_api.json`, nâng cấp `scripts/comfy_client.py` và thêm `scripts/generate_char_ref.py`.
- [ ] **Phase 4 — Manga Page Compositor v1.0:** Nâng cấp `scripts/manga_compositor.py` (khung cắt chéo, 4 kiểu bong bóng + đuôi chỉ hướng, font Việt hóa, chuẩn hóa mực B&W, xuất PDF/CBZ).
- [ ] **Phase 5 — Web Reviewer Level 2:** Dựng `scripts/reviewer_server.py` + `web/reviewer.html` hỗ trợ kéo-thả bong bóng/đuôi và re-roll ô trực tiếp gọi Kaggle.
