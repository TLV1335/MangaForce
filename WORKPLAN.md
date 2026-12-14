# WORKPLAN — Epic 1: MangaForge v1.0 End-to-End Pipeline

> **Quy tắc vòng đời:** File này chỉ áp dụng cho **1 Epic / 1 nhóm issue**. Khi hoàn thành toàn bộ Epic, xoá file này và tạo mới cho Epic tiếp theo.
> **GitHub Milestone:** [v1.0 — End-to-End Manga Pipeline (Epic 1)](https://github.com/TLV1335/MangaForce/milestone/1)
> **Nguồn kiến trúc:** [SPEC.md](SPEC.md)

## Trạng thái tổng quan
- **Đích đến:** Chuyển thể thật **1 chương truyện chữ (`.md`)** thành bộ trang Manga đen trắng Nhật Bản hoàn chỉnh (`pages/*.png`, `chX.pdf`, `chX.cbz`) qua Kaggle ComfyUI, Compositor v1.0 và Web Reviewer Level 2.
- **Có thể chạy song song ngay bây giờ:** `#1` (`model:neon`) + `#3` (`model:hydrogen`).

## Checklist Issues (Theo thứ tự phụ thuộc)
- [ ] **[#1](https://github.com/TLV1335/MangaForce/issues/1)** `[Phase 1]` Nâng cấp `storyboard.schema.json` & tạo `character_registry.schema.json` · `model:neon` · Nhánh `feat/phase-1-schemas`
- [ ] **[#2](https://github.com/TLV1335/MangaForce/issues/2)** `[Phase 1]` Nâng cấp skill `manga-storyboard` & script auto-bootstrap `registry.json` · `model:neon` · Phụ thuộc `#1` · Nhánh `feat/phase-1-bootstrap-registry`
- [ ] **[#3](https://github.com/TLV1335/MangaForce/issues/3)** `[Phase 2]` Dựng script sinh 30 mẫu pose OpenPose COCO-18 & `pose_index.json` · `model:hydrogen` · *(song song Phase 1)* · Nhánh `feat/phase-2-pose-bank`
- [ ] **[#4](https://github.com/TLV1335/MangaForce/issues/4)** `[Phase 3]` Thiết kế ComfyUI API Workflows (`manga_panel_api.json` & `oc_ref_api.json`) · `model:neon` · Phụ thuộc `#1` · Nhánh `feat/phase-3-comfy-workflows`
- [ ] **[#5](https://github.com/TLV1335/MangaForce/issues/5)** `[Phase 3]` Dựng Kaggle 1-Click Notebook (`kaggle/comfy_tunnel.ipynb`) · `model:hydrogen` · Phụ thuộc `#4` · Nhánh `feat/phase-3-kaggle-notebook`
- [ ] **[#6](https://github.com/TLV1335/MangaForce/issues/6)** `[Phase 3]` Nâng cấp `comfy_client.py` & tạo `generate_char_ref.py` · `model:neon` · Phụ thuộc `#2, #3, #4` · Nhánh `feat/phase-3-comfy-client`
- [ ] **[#7](https://github.com/TLV1335/MangaForce/issues/7)** `[Phase 4]` Nâng cấp `manga_compositor.py` v1.0 (Khung chéo, 4 kiểu bong bóng + đuôi, B&W, PDF/CBZ) · `model:neon` · Phụ thuộc `#1` · Nhánh `feat/phase-4-compositor-v1`
- [ ] **[#8](https://github.com/TLV1335/MangaForce/issues/8)** `[Phase 5]` Dựng Web Reviewer Level 2 (`reviewer_server.py` & `web/reviewer.html`) · `model:hydrogen` · Phụ thuộc `#6, #7` · Nhánh `feat/phase-5-web-reviewer`
- [ ] **[#9](https://github.com/TLV1335/MangaForce/issues/9)** `[Phase 6]` Đóng gói & Cài Đặt MangaForge thành Global Antigravity Plugin · `model:neon` · Phụ thuộc `#2, #3, #6, #7, #8` · Nhánh `feat/phase-6-global-plugin`
- [ ] **[#10](https://github.com/TLV1335/MangaForce/issues/10)** `[Phase 6 — Đích Cuối]` Chạy Thật End-to-End 1 Chương Truyện (`.md`) Ra Bộ Trang Manga Hoàn Chỉnh · `model:neon` · Phụ thuộc `#5, #6, #7, #8, #9` · Nhánh `feat/phase-6-e2e-demo`
