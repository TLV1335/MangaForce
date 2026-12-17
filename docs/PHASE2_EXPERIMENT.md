# Giai đoạn 2 — Job engine + provider SwarmUI (thí nghiệm)

Theo `docs/audit-2026-12-17/REBUILD_PLAN.md`: batch sinh panel có cô lập
lỗi, cancel/retry/resume, dry-run, provenance và trần ngân sách cứng, với
SwarmUI là provider chính trên máy local. Nhánh thí nghiệm riêng, chưa
merge vào `main`.

## Kiến trúc (`mangaforce_core/`, chỉ stdlib + Pillow)

- `providers.py` — interface typed: `capabilities / doctor / submit /
  poll / cancel / fetch`, `GenerationRequest/Result`, `Provenance`, lỗi
  phân loại rõ (không kết nối, timeout, HTTP kèm body, phản hồi sai dạng).
- `swarmui.py` — adapter SwarmUI qua HTTP stdlib. Endpoint/payload theo API
  SwarmUI như tích hợp của TT_AutoManga đã dùng: `POST /API/GetNewSession`,
  `POST /API/ListModels`, `POST /API/GenerateText2Image` kèm `session_id`,
  tự lấy session mới và gửi lại một lần khi `invalid_session_id`. Code viết
  mới, không copy code TT_AutoManga nên chưa cần attribution MIT.
  `GenerateText2Image` chặn tới khi có ảnh nên `submit` chạy thread riêng;
  cancel là cooperative (kết quả bị bỏ, request HTTP đang chạy không bị cắt).
- `fake_provider.py` — provider giả deterministic, chạy toàn bộ job engine
  không cần GPU cho demo/test.
- `jobs.py` — job engine tuần tự (concurrency 1 cho RTX 4050 6GB): trạng
  thái từng item, một panel lỗi không sập batch, cancel cooperative, retry
  chỉ item lỗi/được chọn, resume sau restart không chạy lại item đã xong,
  trạng thái lưu atomic + revision/CAS sau mỗi chuyển trạng thái, ảnh và
  provenance lưu theo từng panel, thời gian thật từng item được ghi lại.
- `cli.py` — `doctor`, `demo` (fake), `run` (provider thật).

## Trần ngân sách cứng

`Budget` cấu hình được: `max_variants_per_panel`, `max_rerolls_per_panel`,
`max_total_generations`, `max_estimated_gpu_seconds` với
`estimated_seconds_per_generation`. Vượt trần bị chặn **trước** khi sinh
tiếp và báo rõ lý do. Số mặc định chỉ là chỗ giữ chỗ; trần thật đặt sau khi
đo chương thử đầu tiên trên máy thật.

## Cấu hình SwarmUI qua Tailscale

SwarmUI chạy trên máy vẽ (`thang-g6-mf`), Muse gọi qua mạng riêng
Tailscale, không phơi cổng ra internet:

1. Trên máy vẽ: bật Tailscale, chạy SwarmUI và cho nó nghe trên địa chỉ
   Tailscale của máy (không chỉ `127.0.0.1`, không mở ra LAN/internet).
   Cổng mặc định của SwarmUI là 7801.
2. Kiểm tra kết nối (không tốn GPU):

   ```bash
   python -m mangaforce_core.cli doctor --url http://thang-g6-mf:7801
   # hoặc: MANGAFORCE_SWARMUI_URL=http://thang-g6-mf:7801 \
   #       python -m mangaforce_core.cli doctor
   ```

   Doctor lấy session và liệt kê model đã cài; không tới được máy thì báo
   `ok=False` kèm lý do thay vì sập.
3. Sinh thử một panel (kích thước vừa 6GB VRAM, upscale khi assembly):

   ```bash
   python -m mangaforce_core.cli run --url http://thang-g6-mf:7801 \
       --model NoobAI-XL-v1.1 --seed 42 \
       --prompt "1girl, manga panel, black and white" \
       --out out/phase2_run
   ```

## Demo và test (không GPU)

```bash
python -m mangaforce_core.cli demo --out out/phase2_demo
python -m unittest tests.test_phase1_core tests.test_phase2_jobs
uv run pytest tests/test_phase2_jobs.py   # khi có uv như AGENTS.md
uv run ruff check mangaforce_core tests/test_phase2_jobs.py
uv run mypy mangaforce_core
```

Test phase 2 dùng mock HTTP server mô phỏng SwarmUI (session, list model,
generate, hết session, lỗi HTTP) và kiểm chứng cô lập lỗi, cancel, retry
subset, resume, trần ngân sách, variants và dry-run deterministic.

## Giới hạn và phần chưa kiểm chứng máy thật

- Chưa gọi được SwarmUI thật qua Tailscale (cổng 7801 từng timeout; người
  dùng đang kiểm tra tunnel/host). Adapter mới kiểm chứng bằng mock đúng
  endpoint/payload; cần một lượt doctor + sinh một panel thật để chốt.
- Chưa có storyboard engine, Gate A/B, QA "trang đọc được", reviewer
  (giai đoạn 3–4). Chưa có adapter ComfyUI trực tiếp (đường dự phòng).
- Cancel không cắt được request HTTP đang chạy trên GPU; job vẫn tiêu
  thời gian tới khi SwarmUI trả về, chỉ là kết quả bị bỏ.
- Ước tính GPU trong ngân sách là hằng số cấu hình, chưa đo theo model/
  kích thước; thời gian thật đã được ghi theo item để hiệu chỉnh sau.
