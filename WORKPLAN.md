# WORKPLAN — Epic 2: Cải thiện Pipeline v1.2 & Thử nghiệm Chương 1 Trang 1

> **Quy tắc vòng đời:** File này chỉ áp dụng cho **1 Epic / 1 nhóm issue**. Khi hoàn thành toàn bộ Epic, xoá file này và tạo mới cho Epic tiếp theo.

## Trạng thái tổng quan
- **Epic hiện tại:** Epic 2 — Khắc phục lỗi P0/P1 từ thực nghiệm Chương 1, khóa cổng duyệt 2 bước (Gate A/B), chuyển Draft sang phác thảo sạch và thử nghiệm Trang 1 (`chuong_1`).
- **Nguồn kiến trúc:** [SPEC.md](SPEC.md) · **Báo cáo kỹ thuật:** [CHUONG_1_TRANG_1_BAO_CAO_CAI_THIEN.md](docs/CHUONG_1_TRANG_1_BAO_CAO_CAI_THIEN.md) · **Bài học:** [lessons.md](docs/lessons.md)

## Checklist công việc
- [x] Kiểm chứng thực nghiệm lỗi P0/P1 trên dữ liệu Chương 1 cũ (`draft_review/`, `panels/p01_01.png`, độ méo khung, `validate_prompt_detail`, lệch `SKILL.md`).
- [x] **P0.1 — Cổng duyệt 2 bước (Gate A/B) & Điều phối**: tạo `scripts/pipeline_core.py`, khóa Gate A/B ở `comfy_client.py` / `run_chapter.py` / `reviewer_server.py`, đồng nhất `resolve_drafts_dir`, `/api/reroll` transactional + lưu `revisions/`.
- [x] **P0.2 — Hình học khung tỉ lệ thật & SFX Halo**: `fit_image_proportional` chống kéo giãn méo hình, `crop="center"` trong `workflows/manga_refine_api.json`, chặn fallback mock ngầm khi thiếu PNG (`mock=False`), thêm viền trắng cho SFX.
- [x] **P0.3 — Auto-QA 4 lớp**: bắt thiếu panel & thư mục rỗng (`exit 1`), bắt ảnh tối đen/cháy sáng (`extreme_dark_exposure >= 95%`), truyền `regions` + `must_show` + `face_expected` vào VLM prompt, chuẩn hóa trạng thái `unavailable` (`passed=False`).
- [x] **P1 — Schema, Đồng bộ Skill & Bộ Test `T01`–`T17`**: nâng cấp `schemas/storyboard.schema.json`, đồng bộ byte-identical 2 file `SKILL.md`, khóa `Story_State.md` acceptance guard.
- [x] **Nâng cấp Draft Phác Thảo & `docs/lessons.md`**: chuyển `mode="draft"` sang phác thảo nét đơn giản trên nền trắng (bỏ `screentone`/mảng tối), chặn bơm tag khuôn mặt khi `face_expected: false`, ghi `docs/lessons.md`, pass `117 pytest` + `ruff` + `mypy`.
- [x] **Trang 1 (`chuong_1`) — Sinh Nēmu 5 khung RTL & Duyệt Gate A**: lập `Plot_1.md` (`Đ1`–`Đ5`), `storyboard_page1_v2.json`, xuất `nemu/page_01_nemu.png` & `nemu/Nemu_1.html`, đã duyệt `nemu_approval`.
- [ ] **Trang 1 (`chuong_1`) — Render Bản Thô (Draft) & Điểm dừng B (Gate B)**: đã chạy thử Draft phác thảo trên Kaggle (`5/5` pass `auto_qa --mode basic`), đang dừng chờ duyệt hoặc reroll riêng `p01_01`–`p01_02` trước khi khóa `draft_approval`.
- [ ] **Trang 1 (`chuong_1`) — Render Hoàn Thiện (Img2Img Refine) & Page QA**: sau khi duyệt bản thô, chạy `--stage refine --page 1` lên nét mực hoàn thiện.
