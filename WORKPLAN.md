# WORKPLAN — Epic 1: MangaForge v1.0 Core Pipeline

> **Quy tắc vòng đời:** File này chỉ áp dụng cho **1 Epic / 1 nhóm issue**. Khi hoàn thành toàn bộ Epic, xoá file này và tạo mới cho Epic tiếp theo.

## Trạng thái tổng quan
- **Epic hiện tại:** Epic 1 — Chuyển thể thực tế 1 chương truyện chữ (`.md`) thành bộ trang Manga đen trắng Nhật Bản hoàn chỉnh (`PNG` + `PDF/CBZ`).
- **GitHub Milestone:** [v1.0 — End-to-End Manga Pipeline (Epic 1)](https://github.com/TLV1335/MangaForce/milestone/1)
- **Nguồn kiến trúc:** [SPEC.md](SPEC.md)

## Checklist theo thứ tự phụ thuộc (Issues `#1` → `#10`)
- [x] **Phase 1** [#1](https://github.com/TLV1335/MangaForce/issues/1) (`Neon`) — Nâng cấp `storyboard.schema.json` & tạo `character_registry.schema.json` (`feat/phase-1-schemas`)
- [x] **Phase 1** [#2](https://github.com/TLV1335/MangaForce/issues/2) (`Neon`, sau `#1`) — Nâng cấp skill `manga-storyboard` & `scripts/bootstrap_registry.py` (`feat/phase-1-bootstrap-registry`)
- [x] **Phase 2** [#3](https://github.com/TLV1335/MangaForce/issues/3) (`Hydrogen`, *chạy song song Phase 1*) — Dựng `scripts/generate_pose_bank.py` sinh 30 mẫu OpenPose COCO-18 & `pose_index.json` (`feat/phase-2-pose-bank`)
- [x] **Phase 3** [#4](https://github.com/TLV1335/MangaForce/issues/4) (`Neon`, sau `#1`) — Thiết kế `workflows/manga_panel_api.json` & `workflows/oc_ref_api.json` (`feat/phase-3-comfy-workflows`)
- [x] **Phase 3** [#5](https://github.com/TLV1335/MangaForce/issues/5) (`Hydrogen`, sau `#4`) — Dựng Kaggle 1-Click Notebook `kaggle/comfy_tunnel.ipynb` (`feat/phase-3-kaggle-notebook`)
- [x] **Phase 3** [#6](https://github.com/TLV1335/MangaForce/issues/6) (`Neon`, sau `#2, #3, #4`) — Nâng cấp `scripts/comfy_client.py` & tạo `scripts/generate_char_ref.py` (`feat/phase-3-comfy-client`)
- [x] **Phase 4** [#7](https://github.com/TLV1335/MangaForce/issues/7) (`Neon`, sau `#1`) — Nâng cấp `scripts/manga_compositor.py` v1.0: khung chéo, 4 kiểu bong bóng + đuôi, chuẩn hóa B&W, xuất PDF/CBZ (`feat/phase-4-compositor-v1`)
- [x] **Phase 5** [#8](https://github.com/TLV1335/MangaForce/issues/8) (`Hydrogen`, sau `#6, #7`) — Dựng Web Reviewer Level 2 (`scripts/reviewer_server.py` & `web/reviewer.html`) (`feat/phase-5-web-reviewer`)
- [x] **Phase 6** [#9](https://github.com/TLV1335/MangaForce/issues/9) (`Neon`, sau `#2, #3, #6, #7, #8`) — Đóng gói & cài đặt MangaForge thành Global Antigravity Plugin (`feat/phase-6-global-plugin`)
- [ ] **Phase 6 — Đích Cuối** [#10](https://github.com/TLV1335/MangaForce/issues/10) (`Neon`, sau `#5–#9`) — Chạy thật End-to-End 1 chương truyện `.md` ra bộ trang Manga hoàn chỉnh (`PNG` + `PDF` + `CBZ`) (`feat/phase-6-e2e-demo`) *(Code `run_chapter.py` + E2E test đã xong; chỉ còn chạy thật với Kaggle GPU Tunnel URL)*
