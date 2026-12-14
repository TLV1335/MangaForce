# Đề Xuất Cải Tiến Sau Thiết Lập — MangaForge

Lộ trình hành động ưu tiên sau khi hoàn tất phần khung nền, phân theo mức độ khẩn cấp và giá trị mang lại cho tiến độ `v1.0` → `v1.1`.

---

## 1. Ngay sau khi chốt Bước 4 & 5 (Quick Wins — Đã hoàn tất nền tảng)

1. **[Đã xong] Chốt rule & kích hoạt GitHub Actions CI:**
   - Đã chốt chính thức `.agents/rules/00-workflows.md` (xóa bản draft).
   - Nâng cấp `.github/workflows/ci.yml` lên cổng `--min-level 4 --references`.
2. **[Tùy chọn cài thêm trên máy] Kích hoạt Pre-commit Hooks cục bộ:**
   - Cài đặt `pre-commit` qua `uv tool install pre-commit` và chạy `pre-commit install` để chặn lỗi lint/format/type trước khi tạo commit.
3. **[Đã xong] Đóng gói skill nội bộ `comfyui-kaggle-ops`:**
   - Đã tạo `.agents/skills/comfyui-kaggle-ops/SKILL.md` (và `skills/comfyui-kaggle-ops/SKILL.md`) chuyên xử lý kết nối Kaggle Tunnel, upload ảnh reference/pose, polling queue và cơ chế retry khi timeout.

---

## 2. Chiến lược điều phối đa model tiết kiệm token (Multi-Brain)

Phân tầng nhiệm vụ theo năng lực model để tối ưu chi phí token mà vẫn giữ độ chính xác kiến trúc:

- **Model mạnh (Neon / Pro):**
  - Chốt `SPEC.md`, thiết kế kiến trúc tổng thể và schema JSON.
  - Review các đoạn logic phức tạp (ComfyUI workflow graph, Pillow compositor, đồng bộ state).
  - Duyệt chất lượng `storyboard.json` và đánh giá kết quả đầu ra.
- **Model nhẹ (Hydrogen / Flash):**
  - Thực thi theo checklist có sẵn trong `HARNESS_SETUP.md` và `WORKPLAN.md`.
  - Sinh dữ liệu mẫu (như 30 pose chuẩn trong `pose_bank/`), viết unit test, chỉnh sửa HTML/CSS đơn giản cho `web/reviewer.html`.
  - Chạy các sensor kiểm tra (`ruff`, `mypy`, `pytest`, `harness-score`) và sửa lỗi cơ học.
- **Vệ sinh context định kỳ:**
  - Kết thúc mỗi Epic → chạy `/handoff` để lưu trạng thái bàn giao, xóa `WORKPLAN.md` cũ và khởi tạo `WORKPLAN.md` mới gọn sạch cho Epic tiếp theo.

---

## 3. Nâng cấp chất lượng kỹ thuật cho `v1.0` & `v1.1`

- **Golden Visual Regression test cho `manga_compositor.py`:**
  - Chụp/lưu ảnh chuẩn (golden images) cho các layout khung truyện mẫu nhằm phát hiện sớm lỗi tràn chữ tiếng Việt, cắt ngắt dòng sai hoặc lệch đuôi bong bóng thoại (speech bubble tail).
- **Kaggle Dataset Sync helper:**
  - Xây dựng script/helper đồng bộ bộ model `~12GB` (checkpoint Illustrious/NoobAI-XL, ControlNet, IP-Adapter, Lora) lên Kaggle Dataset để tái sử dụng trực tiếp giữa các phiên, rút ngắn thời gian khởi động Kaggle worker từ ~4 phút xuống ~30 giây.
- **Harness Score Badge & CI Gate:**
  - Nâng ngưỡng kiểm soát chất lượng lên `--min-level 4` khi dự án ổn định; bật kiểm tra `--references` tự động trong CI để bảo đảm không tồn tại đường dẫn/liên kết chết trong tài liệu và cấu hình.
- **Local Auto-QA (`v1.1`) trên RTX 4050 6GB:**
  - Tích hợp **InsightFace** (kiểm tra độ nhất quán khuôn mặt nhân vật với `registry.json`) và **DWPose** (đối chiếu tư thế thực tế với pose gốc) thành sensor chạy tự động trước bước ghép trang cuối cùng.
