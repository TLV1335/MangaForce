---
description: "Official mandatory and optional workflows mapped to approved skills and Multi-Brain model routing"
alwaysApply: true
---

# Quy Trình Làm Việc (Workflows) & Multi-Brain Routing `[ĐÃ CHỐT]`

## 1. Quy Trình Bắt Buộc (Mandatory Workflows)

| Quy trình | Khi nào kích hoạt | Skill gắn kèm | Kiểm chứng bắt buộc |
| :--- | :--- | :--- | :--- |
| **Quản lý gói Python** | Cài đặt, thêm dependency hoặc chạy script Python | `managing-python-dependencies` | Dùng `uv sync --dev` / `uv run ...`, cấm `pip install` global |
| **Chuyển thể chương truyện** | User yêu cầu `"Tạo truyện chương X"` hoặc `.md` → `storyboard.json` | `manga-storyboard` | Hợp lệ `schemas/storyboard.schema.json`, ghép thử `--mock` |
| **Vận hành Kaggle & ComfyUI** | Kết nối Kaggle Tunnel, upload pose/OC ref, render hàng loạt | `comfyui-kaggle-ops` | Stack `< 20 GB`, tối đa 1 OC IP-Adapter/ô (`v1.0`), tải ảnh về local ngay |
| **Sửa giao diện Web Reviewer** | Tạo hoặc chỉnh `web/reviewer.html` và `scripts/reviewer_server.py` | `modern-web-guidance`, `web-test` | Kiểm tra console/API & layout bằng Playwright headless |
| **Nghiệm thu & Commit** | Trước khi báo hoàn thành task hoặc tạo commit Git | `harness-verify`, `git-workflow` | `ruff`, `mypy`, `pytest`, `npx -y harness-score . --min-level 4` |

## 2. Quy Trình Không Bắt Buộc (Optional Workflows)

| Quy trình | Khi nào nên dùng | Skill gắn kèm |
| :--- | :--- | :--- |
| **Thiết kế tính năng / Epic mới** | Khi mở rộng `v1.1` hoặc chưa rõ yêu cầu | `grill-me` |
| **Debug lỗi nhanh** | Khi script Python / ComfyUI API văng stacktrace | `fast-debug` |
| **Chống phình code & Review** | Trước khi đóng Phase / merge PR lớn | `ponytail`, `ponytail-review` |
| **Tối ưu hiệu năng** | Khi cần tăng tốc Pillow compositor hoặc giảm độ trễ Kaggle | `optimization` |
| **Chuyển giao phiên làm việc** | Khi context dài hoặc hết 1 Epic (xoá & tạo mới `WORKPLAN.md`) | `handoff` |
| **Đóng gói Plugin & Skill** | Khi cập nhật `plugin.json` hoặc thêm/sửa `SKILL.md` | `plugin`, `agy-customizations`, `skill-creator` |
| **Kiểm tra truyện chữ đầu vào** | Khi cần rà soát/đếm từ chương `.md` gốc | `novel-toolkit` |

## 3. Chiến Lược Điều Phối Đa Model (Multi-Brain)

- **High-Reasoning (`Neon` / `Pro`):** Chốt `SPEC.md` (`/grill-me`), thiết kế schema/ComfyUI graph, chia khung storyboard & nhịp đọc manga, review logic phức tạp (`ponytail-review`).
- **Fast / Low-Cost (`Hydrogen` / `Flash`):** Thực thi theo `HARNESS_SETUP.md` & `WORKPLAN.md`, sinh mẫu `pose_bank/`, viết `pytest` / golden regression test, chỉnh UI đơn giản, chạy sensor (`ruff`/`mypy`/`pytest`/`harness-score`) và sửa lỗi cơ học.
- **Vệ sinh Context:** Hết 1 Epic → chạy `/handoff`, xoá `WORKPLAN.md` cũ và tạo mới cho Epic tiếp theo.
