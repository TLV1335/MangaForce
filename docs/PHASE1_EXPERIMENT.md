# Giai đoạn 1 — Lõi dữ liệu + assembly (thí nghiệm)

Bản thử nhỏ theo `docs/audit-2026-12-17/REBUILD_PLAN.md`: chứng minh lõi mới
xuất được một trang manga đen trắng 1600×2260 đọc được từ ảnh panel có sẵn,
không cần GPU. Nhánh thí nghiệm riêng, chưa merge vào `main`.

## Chạy demo

```bash
python -m mangaforce_core.demo --out out/phase1_demo --repo-root .
# project: out/phase1_demo/project.json (revision ...)
# page: out/phase1_demo/page-1.png (1600x2260, mode L)
```

Demo dùng ảnh trong `pose_bank/` nếu có, không thì tự sinh placeholder.
Ảnh demo là skeleton pose nên chỉ chứng minh dây chuyền assembly, chưa phải
tranh hoàn thiện.

## Chạy test

```bash
python -m unittest tests.test_phase1_core -v   # không cần pytest
uv run pytest tests/test_phase1_core.py        # khi có uv như AGENTS.md
uv run ruff check mangaforce_core tests/test_phase1_core.py
uv run mypy mangaforce_core
```

## Kiến trúc lõi (`mangaforce_core/`, chỉ stdlib + Pillow)

- `models.py` — dataclass typed `Project/Page/Panel/Bubble`, `schema_version`,
  structured intent (`beat/continuity/must_show/anchor`), validate rõ ràng.
  Không `dict[str, Any]` tràn lan ở lõi mới.
- `storage.py` — một `project.json` nguồn sự thật, ghi atomic (tmp + fsync +
  `os.replace`), revision/CAS kèm lock file: writer cũ bị từ chối bằng
  `RevisionConflict`, không ghi đè mất dữ liệu.
- `templates.py` — template `splash1/rows2/rows3/grid4/hero3`, slot theo
  thứ tự đọc RTL (mặc định) hoặc LTR.
- `render.py` — ghép panel thành trang grayscale đúng 1600×2260, crop giữ
  anchor, bong bóng thoại wrap chữ + tự thu font, deterministic.
- `demo.py` — CLI tạo project mẫu và render một trang.

Ý tưởng (một nguồn sự thật, assembly deterministic) học từ audit so sánh với
TT_AutoManga, nhưng **code ở đây viết mới hoàn toàn, không copy code** từ
TT_AutoManga nên chưa cần attribution MIT. Khi copy module thật ở giai đoạn
sau phải ghi attribution trong file liên quan.

## Giới hạn hiện tại

- Chưa có job engine/provider sinh ảnh (SwarmUI qua Tailscale là giai đoạn 2).
- Chưa có storyboard engine, Gate A/B, QA "trang đọc được", reviewer.
- Bong bóng mới có một kiểu bo góc; chưa có đuôi chỉ người nói/SFX/dọc.
- Font phụ thuộc máy chạy (DejaVu/Liberation/Noto); deterministic trên cùng
  một máy, chưa đóng gói font riêng.
- Lock file là best-effort cho một máy, chưa phải khóa phân tán.

## Bước tiếp theo (giai đoạn 2)

Job engine batch/cancel/retry/resume từng panel + provider interface với
adapter SwarmUI trên máy local qua Tailscale (RTX 4050 6GB: concurrency 1,
sinh panel vừa VRAM rồi upscale khi assembly), dry-run và trần ngân sách.
Kiểm chứng: giết giữa batch rồi chạy lại không render lại panel đã xong;
một panel lỗi không sập cả chương.
