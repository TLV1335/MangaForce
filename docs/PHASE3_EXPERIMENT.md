# Giai đoạn 3 — Storyboard engine + Gate A (thí nghiệm)

Theo `docs/audit-2026-12-17/REBUILD_PLAN.md`: chương truyện `.md` →
outline → panel có structured intent, validate ngữ nghĩa bắt buộc trước
render, Gate A bật mặc định. Nhánh thí nghiệm riêng, chưa merge `main`.
Giai đoạn này không gọi GPU; batch demo chạy bằng fake provider.

## Kiến trúc (`mangaforce_core/`, chỉ stdlib + Pillow)

- `storyboard.py` — mô hình typed `Storyboard/Scene/StoryPanel/
  DialogueLine/Character/PagePlan`, `schema_version`, lưu atomic + CAS.
  Gate A gắn với hash nội dung: sửa storyboard sau duyệt thì hash lệch,
  phải duyệt lại mới sinh ảnh được.
- `heuristic.py` — bộ chia deterministic không LLM (đường dự phòng/demo):
  cảnh theo heading, beat theo đoạn, thoại trong ngoặc kép hoặc gạch đầu
  dòng kiểu webnovel Việt, suy người nói từ ngữ cảnh đoạn kề, thoại dài
  tự tách theo giới hạn bong bóng 18 từ, gán trang/template dự kiến.
- `llm.py` — interface LLM cho storyboard (tách khỏi provider sinh ảnh)
  + adapter OpenAI-compatible qua HTTP stdlib. Đếm lượt gọi và token
  usage nếu API trả về để đo chi phí chương.
- `prompts.py` — prompt builder cho SwarmUI/NoobAI từ structured intent
  + character registry. Bài học từ panel thật đầu tiên: chữ "panel" làm
  model vẽ khung lồng nhau, nên prompt dùng cảnh đơn với
  `single scene, no border, no frame, no text, no speech bubble`;
  khung trang do assembly lo. Prompt sửa tay được trong storyboard.json.
- `validate.py` — validate ngữ nghĩa bắt buộc: thiếu beat/must_show,
  thoại quá dài, thoại không người nói, nhân vật/người nói lạ ngoài
  registry, trang vượt sức chứa template, panel không nằm trên trang,
  prompt chứa từ cấm khung/chữ (lỗi cứng); đứt continuity địa điểm/
  nhân vật trong cùng cảnh (cảnh báo). Báo cáo theo từng panel.
- `gate.py` — Gate A `draft → validated → approved/rejected`; chuẩn bị
  batch cho job engine giai đoạn 2 chỉ khi đã approved và hash còn khớp.
  Không có bypass mặc định; cờ bypass tường minh cho test được ghi vào
  gate note/provenance.
- `storyboard_cli.py` — CLI `create/validate/show/approve/reject/
  prepare/demo`.

## Chạy demo (không GPU, không LLM)

```bash
python -m mangaforce_core.storyboard_cli demo --out out/phase3_demo
# sample chapter: 3 cảnh, 19 panel, 5 trang dự kiến,
# validate ok, Gate A approved (giả lập), batch fake 19/19 succeeded
```

Luồng tay từng bước:

```bash
python -m mangaforce_core.storyboard_cli create \
    --chapter examples/sample_chapter_01.md \
    --characters examples/sample_character.md \
    --out out/storyboard.json
python -m mangaforce_core.storyboard_cli validate --board out/storyboard.json
python -m mangaforce_core.storyboard_cli show --board out/storyboard.json
python -m mangaforce_core.storyboard_cli approve --board out/storyboard.json
python -m mangaforce_core.storyboard_cli prepare \
    --board out/storyboard.json --out out/phase3_batch
```

Ước tính chi phí dùng số đo thật panel đầu tiên trên RTX 4050
(51,9 giây/panel gồm nạp model): 19 panel ≈ 986 giây GPU ước tính,
ghi rõ là ước tính, panel sau cùng model thường nhanh hơn.

## Cấu hình LLM (tùy chọn, đường chất lượng thật)

```bash
export MANGAFORCE_LLM_BASE_URL="https://api.openai.com/v1"  # hoặc endpoint tương thích
export MANGAFORCE_LLM_MODEL="<model>"
export MANGAFORCE_LLM_API_KEY="<key>"   # không log, không lưu vào file
python -m mangaforce_core.storyboard_cli create --llm \
    --chapter Chapter/chuong_1.md --out out/storyboard.json
```

## Test

```bash
python -m unittest tests.test_phase1_core tests.test_phase2_jobs \
    tests.test_phase3_storyboard
uv run pytest tests/test_phase3_storyboard.py   # khi có uv như AGENTS.md
uv run ruff check mangaforce_core tests/test_phase3_storyboard.py
uv run mypy mangaforce_core
```

Test phase 3 gồm: heuristic tách cảnh/thoại/người nói tiếng Việt trên
sample chapter, validator bắt từng loại lỗi, Gate A chặn khi chưa duyệt
và khi sửa sau duyệt, prompt không chứa từ cấm và có mô tả nhân vật,
LLM adapter bằng mock HTTP (usage, lỗi HTTP, key không bị lưu).

## Giới hạn

- Heuristic là đường dự phòng/demo: beat còn là văn xuôi gốc tiếng Việt,
  suy người nói/nhân vật theo tên nhắc trong đoạn, chưa hiểu hành động
  sâu như LLM/người. Chất lượng thật cần LLM hoặc sửa tay ở Gate A.
- Chưa gọi LLM thật và chưa sinh ảnh thật từ storyboard (batch demo là
  fake provider); kiểm chứng đầu-cuối với SwarmUI là bước sau khi duyệt.
- Chưa có Gate B/QA "trang đọc được"/reviewer (giai đoạn 4), chưa có
  pose bank/ControlNet/IP-Adapter trong prompt builder.

## Bước tiếp theo (giai đoạn 4)

Gate B + QA "trang đọc được" + reviewer: QA mạch đọc/bong bóng che mặt/
nhất quán nhân vật, reroll từng panel trong trần, hàng đợi ngoại lệ.
Kiểm chứng: bộ trang lỗi đã biết phải bị QA bắt trước export.
