# HARNESS_SETUP.md — Runbook Thiết Lập Agent Harness (MangaForge)

Tài liệu vận hành tất định (deterministic runbook) giúp các model gọn nhẹ (Hydrogen / Flash) thiết lập Agent Harness chuẩn, tiết kiệm token và tự chấm điểm bằng `harness-score`.

---

## 1. Triết Lý Cốt Lõi: `Agent = Model + Harness`

- **`AGENTS.md` là bản đồ (< 100 dòng), không phải bách khoa toàn thư**: Chỉ ghi kiến trúc tổng quan, lệnh chạy nhanh và trỏ đường dẫn tới tài liệu/rules chi tiết. Tránh nhồi toàn bộ quy tắc vào context gốc.
- **Tải luật theo ngữ cảnh (`alwaysApply: false` + `globs`)**: Các file trong `.agents/rules/*.md` chỉ nạp khi agent chạm đúng file khớp `globs`, giảm tối đa token thừa.
- **Progressive Disclosure cho Skills**: Chỉ giữ metadata (`name`, `description`) trong chỉ mục; nội dung `SKILL.md` chỉ đọc khi tác vụ khớp trigger `"Use when..."`.
- **Cảm biến cục bộ thay cho LLM đoán mò**: Dùng công cụ tất định (`ruff`, `mypy`, `pytest`, `harness-score`) và hooks (`PreToolUse` / `PostToolUse`) để bắt lỗi ngay lập tức với 0 token suy luận.

---

## 2. Checklist 6 Chiều `harness-score` (105 điểm, L0 → L4)

### 1) Context & Guides
- [ ] `AGENTS.md` ở root: `< 100` dòng, đóng vai trò bản đồ điều hướng.
- [ ] Scoped rules đặt tại `.agents/rules/*.md`, mỗi file `<= 500` dòng.
- [ ] Frontmatter bắt buộc trên mỗi scoped rule:
  ```yaml
  ---
  description: Mô tả ngắn phạm vi áp dụng
  globs: ["scripts/**/*.py"]
  alwaysApply: false
  ---
  ```

### 2) Skills & Commands
- [ ] Skills đặt tại `.agents/skills/<name>/SKILL.md` với frontmatter:
  - `name`: khớp tên thư mục `<name>`
  - `description`: `>= 40` ký tự, bắt đầu bằng `"Use when..."`
- [ ] Slash commands đặt tại `.claude/commands/*.md`.
- [ ] Subagent definitions đặt tại `.claude/agents/*.md`.

### 3) Hooks & Guardrails
- [ ] `.claude/settings.json` cấu hình tối thiểu:
  - `PreToolUse`: gate hook chặn thao tác nguy hiểm (ví dụ chỉnh sửa `.env`, secret, hoặc lệnh phá hoại).
  - `PostToolUse`: feedback hook chạy kiểm tra nhanh sau khi sửa file (ví dụ lint/syntax check).
- [ ] Toàn bộ script hook được commit trong `scripts/hooks/` và cấp quyền thực thi (`chmod +x`).

### 4) Sensors & Feedback
- [ ] `pyproject.toml` cấu hình đầy đủ `[tool.pytest.ini_options]`, `[tool.ruff]` (`lint` + `format`), và `[tool.mypy]`.
- [ ] Bộ test thực tế nằm trong `tests/` và chạy pass bằng `uv run pytest`.

### 5) CI Feedback
- [ ] `.github/workflows/ci.yml` chạy trên `push` & `pull_request` nhánh `main`: lint, format check, `mypy`, `pytest`, và `npx -y harness-score . --min-level 3`.
- [ ] `.pre-commit-config.yaml` tích hợp `ruff`, `ruff-format`, `check-json` và local `pytest` hook.

### 6) Hygiene & Safety
- [ ] `.gitignore` bỏ qua `.env`, `.env.*` (giữ `!.env.example`), cache và output sinh ra.
- [ ] `LICENSE` hợp lệ ở root.
- [ ] `.env.example` chỉ chứa tên biến placeholder, không chứa giá trị thật.
- [ ] `uv.lock` được tạo và commit vào repository.
- [ ] Tuyệt đối **0 secrets / API tokens** trong toàn bộ file harness, rule, skill, hook hoặc config.

---

## 3. Lệnh Thực Thi & Tự Chấm Điểm (Verification Commands)

Chạy tuần tự các lệnh sau theo đúng thứ tự. Dừng lại và sửa ngay nếu bất kỳ bước nào trả về mã lỗi khác `0`:

```bash
uv lock && uv sync --dev
uv run ruff check . && uv run ruff format --check .
uv run mypy scripts/
uv run pytest
npx -y harness-score . --references
```

---

## 4. Ngưỡng Đạt Chuẩn (Pass Threshold)

- **Maturity Level**: `L4 (Self-correcting)`
- **Score**: `>= 95/105`
- **References**: `0` broken references khi chạy `npx -y harness-score . --references`
- **Sensors**: Tất cả `ruff check`, `ruff format --check`, `mypy scripts/`, `pytest` đều pass 100%.
