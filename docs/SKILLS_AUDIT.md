# Kiểm Toán Hệ Thống Skills — MangaForge `[ĐÃ CHỐT — 2026-12-15]`

Tài liệu tổng hợp toàn bộ các skill hiện có (local, built-in, plugin, project-local) và các nguồn tham khảo trực tuyến, kèm bảng chuẩn hóa quyết định áp dụng đã chốt cho dự án **MangaForge**.
> Tất cả skill nội bộ của workspace (`manga-storyboard`, `harness-verify`, `comfyui-kaggle-ops`) đã được cài đặt tại `.agents/skills/` để Antigravity tự động nạp theo cơ chế *progressive disclosure* (tiết kiệm token).

---

### Phần 1 — Danh Sách Toàn Bộ Skill Liên Quan Đã Tìm Thấy (Thô)

- **A. Local Global (`~/.agents/skills/`, 16 skills):**
  `fast-debug`, `git-workflow`, `grill-me`, `handoff`, `novel-toolkit`, `optimization`, `ponytail`, `ponytail-audit`, `ponytail-debt`, `ponytail-gain`, `ponytail-help`, `ponytail-review`, `prompt-master`, `skill-creator`, `web-test`, `write-a-skill`.

- **B. Antigravity Built-in (`~/.gemini/antigravity/builtin/skills/`):**
  `agy-customizations`, `plugin`, `run-workflow`, `document_deliverables`, `generative_ui`, `permissioned-github`, `native_swarm*`, `automation`, `conversations`, `mcp-app-development`, `theme`, `migrate-workflows`.

- **C. Local Plugins (`~/.gemini/config/plugins/`):**
  - `modern-web-guidance-plugin`: `modern-web-guidance`, `chrome-extensions`.
  - `chrome-devtools-plugin`: `chrome-devtools`, `inspect-in-devtools`, `a11y-debugging`, `cookie-debugging`, `debug-optimize-lcp`, `memory-leak-debugging`, `troubleshooting`.
  - `data-agent-kit-plugin`: `managing-python-dependencies`, `notebook-guidance`, `accidental-data-loss-prevention`, cùng nhóm GCP/BigQuery/Spark/Dataflow/MLflow.
  - `firebase`: 13 skills Firebase/Firestore/Xcode.

- **D. Project-Local (`MangaForge` — đã cài tại `.agents/skills/`):**
  `manga-storyboard`, `harness-verify`, `comfyui-kaggle-ops`.

- **E. External / Online (`skills.sh` & GitHub):**
  - `Comfy-Org/comfy-skills` (official ComfyUI/Comfy Cloud agent skills)
  - `MCKRUZ/ComfyUI-Expert` (`comfyui-prompt-engineer`)
  - `twwch/comfyui-workflow-skill` (ComfyUI workflow JSON generation)
  - `wshobson/agents` (`python-testing-patterns`, `python-performance-optimization`, `python-design-patterns`)
  - `practicajs/the-frontend-testing-skill` (Playwright/Vitest testing)
  - `anthropics/skills` (`frontend-design`)
  - `addyosmani/agent-skills` (spec/plan/build/test/ship lifecycle)

---

### Phần 2 — Bảng Chuẩn Hóa Cho Dự Án MangaForge (`GIỮ` / `THAM KHẢO-TỰ VIẾT` / `BỎ` + `Tại sao`)

| Skill | Nguồn | Trạng thái | Lý do & Vai trò trong MangaForge |
| :--- | :--- | :--- | :--- |
| `manga-storyboard` | Project-Local (`MangaForge`) | **GIỮ** | Lõi chuyển thể `.md` → `storyboard.json` + auto-bootstrap `registry.json`. |
| `harness-verify` | Project-Local (`MangaForge`) | **GIỮ** | Chạy cảm biến cục bộ (`ruff`/`mypy`/`pytest`/`harness-score`) trước khi kết thúc task. |
| `plugin` | Antigravity Built-in | **GIỮ** | Đóng gói MangaForge thành Antigravity Plugin toàn cục đúng chuẩn `plugin.json`. |
| `agy-customizations` | Antigravity Built-in | **GIỮ** | Bảo đảm `.agents/rules`, `skills`, `hooks` đúng cơ chế nạp của Antigravity. |
| `managing-python-dependencies` | `data-agent-kit-plugin` | **GIỮ** | Ép dùng `uv`/venv, cấm `pip install` global. |
| `modern-web-guidance` | `modern-web-guidance-plugin` | **GIỮ** | Chuẩn HTML/CSS/Canvas JS khi xây `web/reviewer.html`. |
| `web-test` | `~/.agents/skills/` | **GIỮ** | Kiểm thử E2E giao diện `reviewer.html` bằng Playwright headless siêu tiết kiệm token. |
| `git-workflow` | `~/.agents/skills/` | **GIỮ** | Tạo commit conventional gọn, atomic, không dài dòng. |
| `fast-debug` | `~/.agents/skills/` | **GIỮ** | Debug lỗi script Python / ComfyUI API theo stacktrace, tránh đọc lan man tốn token. |
| `ponytail` & `ponytail-review` | `~/.agents/skills/` | **GIỮ** | Giữ code `v1.0` tối giản (tránh over-engineering) và review chất lượng trước khi đóng Phase. |
| `grill-me` | `~/.agents/skills/` | **GIỮ** | Phỏng vấn chốt spec mỗi khi mở rộng tính năng/Epic mới (VD `v1.1`). |
| `handoff` | `~/.agents/skills/` | **GIỮ** | Tóm tắt chuyển phiên khi context dài hoặc đổi Epic. |
| `skill-creator` | `~/.agents/skills/` | **GIỮ** | Thiết kế, tinh chỉnh và kiểm thử các `SKILL.md` của dự án. |
| `optimization` | `~/.agents/skills/` | **GIỮ** | Đo đạc tối ưu tốc độ Pillow compositor và độ trễ render Kaggle. |
| `comfyui-kaggle-ops` (`Comfy-Org/comfy-skills` + `twwch/comfyui-workflow-skill`) | Project-Local (`.agents/skills/comfyui-kaggle-ops`) | **GIỮ (ĐÃ ĐÓNG GÓI)** | Đã trích lọc thành skill nội bộ gọn chuyên xử lý Kaggle Tunnel, upload pose/OC ref, polling và retry timeout thay vì cài repo ngoài nặng context. |
| Nhóm `firebase` (13 skills) | `firebase` plugin | **BỎ** | Không dùng Firebase/Firestore/Xcode trong kiến trúc MangaForge. |
| Nhóm GCP Data (`bigquery-*`, `dbt`, `dataform`, `gcp-spark*`, `gcp-dataflow`, `mlflow`, `notebook-guidance`, ...) | `data-agent-kit-plugin` | **BỎ** | Chuyên về BigQuery/GCP, không hợp Kaggle ComfyUI, gây nhiễu context. |
| `chrome-extensions`, `cookie-debugging`, `debug-optimize-lcp`, `memory-leak-debugging` | `modern-web-guidance-plugin` / `chrome-devtools-plugin` | **BỎ** | Dư thừa vì Web Reviewer là local tool đơn giản. |
| `write-a-skill` | `~/.agents/skills/` | **BỎ** | Trùng lặp chức năng với `skill-creator`. |
| `ponytail-gain`, `ponytail-help`, `ponytail-debt` | `~/.agents/skills/` | **BỎ** | Tiện ích tra cứu phụ, không cần gắn vào workflow. |
| `prompt-master` | `~/.agents/skills/` | **BỎ** | Dễ trộn văn phong prompt LLM vào chuẩn Danbooru tags của Illustrious/NoobAI-XL. |
| `practicajs/the-frontend-testing-skill`, `anthropics/skills/frontend-design`, `wshobson/agents`, `addyosmani/agent-skills` | External / Online | **BỎ** | Trùng lặp với các skill đã có sẵn ở local (`web-test`, `modern-web-guidance`, `ponytail`, `grill-me`, `HARNESS_SETUP.md`) → cài thêm sẽ làm loãng trigger & tốn token. |
| `native_swarm*`, `automation`, `conversations`, `theme`, `mcp-app-development` | Antigravity Built-in | **BỎ** | Ngoài phạm vi `v1.0`. |

> **Ghi chú:** `novel-toolkit` (`~/.agents/skills/`) giữ ở mức **tùy chọn** khi cần đọc/kiểm tra dữ liệu truyện chữ đầu vào.
