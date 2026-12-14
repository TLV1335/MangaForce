# WORKPLAN — Epic 0: Agent Harness, Skills Audit & Repo Bootstrap

> **Quy tắc vòng đời:** File này chỉ áp dụng cho **1 Epic / 1 nhóm issue**. Khi hoàn thành toàn bộ Epic, xoá file này và tạo mới cho Epic tiếp theo.

## Trạng thái tổng quan
- **Epic hiện tại:** Epic 0 — Thiết lập Git, Agent Harness (`L4`), rà soát Skill & quy trình làm việc.
- **Đích đến:** Repo sẵn sàng code `v1.0` tiết kiệm token, đạt chuẩn `npx harness-score` và chốt bảng Skill giữ/bỏ.

## Checklist
- [x] Chốt kiến trúc tổng thể `SPEC.md` (`v1.0`, 11/11 quyết định)
- [x] Khởi tạo Git local & gắn remote `https://github.com/TLV1335/MangaForce.git`
- [x] Tạo `WORKPLAN.md` theo quy tắc 1 file / 1 Epic
- [x] Nghiên cứu Agent Harness & tạo hướng dẫn `HARNESS_SETUP.md` (cho model nhẹ Hydrogen/Flash)
- [x] Thiết lập bộ khung Harness (`AGENTS.md`, scoped rules, skills, commands, subagents, hooks, sensors, CI, hygiene)
- [x] Tự chấm điểm Harness bằng `npx -y harness-score .` → **105/105 (100%) · L4 (Self-correcting)**
- [x] Tổng hợp & chuẩn hóa bảng Skill giữ/bỏ tại `docs/SKILLS_AUDIT.md`
- [x] Viết đề xuất cải thiện sau setup tại `docs/IMPROVEMENTS.md`
- [x] Chốt chính thức Rule phân chia Workflow bắt buộc / không bắt buộc & Multi-Brain tại `.agents/rules/00-workflows.md`
- [x] Đóng gói skill nội bộ `comfyui-kaggle-ops` + `sync_kaggle_dataset.py` + `auto_qa.py` + Golden Visual Regression test
- [x] Sẵn sàng commit & push lên `origin/main`
