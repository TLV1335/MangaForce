# Audit MangaForce — Góc 1: Kiến trúc tổng thể & lõi pipeline

- Repo: `MangaForce`, branch `main`, commit `d148b2197b887efd7ce7c264005140bc4218dbcb` (theo nhiệm vụ giao; không chạy git để kiểm chứng).
- Phương pháp: audit tĩnh, chỉ đọc text. Không chạy code/test/script của repo, không sửa repo. Không đọc repo đối chứng.
- Quy ước: đường dẫn tương đối tính từ gốc repo; `file:dòng` là bằng chứng tĩnh.

## (a) Phạm vi đã soi

Đọc kỹ lõi: `scripts/run_chapter.py` (1010 dòng), `scripts/pipeline_core.py` (1488), `scripts/comfy_client.py` (2112, trọng tâm `render_storyboard`/bind/validate), `scripts/manga_compositor.py` (776), `scripts/reviewer_server.py` (1578, trọng tâm route/handler/coupling), `scripts/auto_qa.py` (810, phần đầu + vai trò), `scripts/bootstrap_registry.py`, `scripts/generate_char_ref.py` (qua import graph). Đối chiếu hợp đồng dữ liệu: `schemas/storyboard.schema.json`, `schemas/character_registry.schema.json`, `skills/manga-storyboard/SKILL.md`, `pyproject.toml`, `plugin.json`, `README.md`, `SPEC.md`, `WORKPLAN.md`. Liệt kê toàn bộ cây file (106 file) và import graph giữa các `scripts/*.py`; kiểm tra nơi các validator/helper được gọi bằng grep. Không soi sâu: nội dung `Chapter/`, notebook Kaggle, chi tiết thuật toán QA/pose, bảo mật server (thuộc góc khác).

## (b) Lõi hoạt động thế nào

Điểm quan trọng nhất: **code không chuyển chương truyện thành storyboard**. Khâu chapter → storyboard nằm ngoài code, do agent LLM thực hiện theo `skills/manga-storyboard/SKILL.md:8-19` (đọc chương `.md`, chọn `pose_id`, tự viết `storyboard.json`). Code bắt đầu từ storyboard JSON đã có sẵn: `run_chapter()` nhận `storyboard: Path` (`scripts/run_chapter.py:331-356`) và chỉ kiểm tra tối thiểu `chapter_id` không rỗng (`:360-362`).

```text
[ngoài code] chương .md ──agent + SKILL.md──▶ storyboard.json (+ registry.json qua bootstrap_registry)
                                                    │
scripts/run_chapter.py (orchestrator, 4 stage)      ▼
  nemu   : pipeline_core.render_nemu_page (wireframe PNG/HTML, 0 GPU) ──▶ Gate A (hash nēmu/layout)
  draft  : comfy_client.render_storyboard(mode=draft) ─▶ drafts/*.png ─▶ auto_qa (+reroll ≤2)
           ─▶ manga_compositor.compose_page ─▶ draft_pages/ ──▶ Gate B (hash + SHA từng draft)
  refine : verify Gate B + SHA draft ─▶ comfy_client(mode=refine, img2img từ draft đã duyệt)
           ─▶ panels/*.png ─▶ auto_qa ─▶ compose_page ─▶ pages/ ─▶ export PDF/CBZ
  direct : bỏ qua cả hai gate, render final thẳng (mặc định của CLI)
                                                    │
  review : reviewer_server.py (HTTP local) + web/reviewer.html — sửa storyboard/thoại,
           approve Gate A/B, select revision, reroll/refine gọi thẳng comfy_client, ghép lại trang
Trạng thái: filesystem dưới <workspace>/.mangaforge/out/<chapter_id>/
  storyboard.json, drafts/, panels/ (+revisions/), pages/, draft_pages/, approvals/page_XX.json,
  run records, qa_report.json; registry ở .mangaforge/characters/registry.json
```

Module boundaries thực tế (import graph): `pipeline_core` là tầng dùng chung thấp nhất (hình học, hash, gate, ledger, nēmu render); `comfy_client`, `manga_compositor`, `auto_qa` chỉ phụ thuộc `pipeline_core`; `generate_char_ref` phụ thuộc `comfy_client`; `reviewer_server` phụ thuộc cả ba (`comfy_client`, `manga_compositor`, `pipeline_core` — `scripts/reviewer_server.py:32-39`); `run_chapter` là orchestrator duy nhất import tất cả 6 module (`scripts/run_chapter.py:14-38`). Không có vòng import. Mỗi script cũng là CLI độc lập (`if __name__ == "__main__"` ở cả 10 script) — entry point phân tán, không có console-script trong `pyproject.toml`.

## (c) Điểm mạnh

1. **Hợp đồng trung tâm rõ và thay thế được từng khâu bằng file.** `storyboard.json` (schema Page→Panel→Bubble, `schemas/storyboard.schema.json:5,14,42`), `registry.json`, `pose_bank/pose_index.json`, workflow ComfyUI JSON, và quy ước `panels/<panel_id>.png` → `pages/page_XX.png`. Nhờ đó compositor chạy độc lập với `--mock` không cần GPU (`scripts/manga_compositor.py:711-775`), render/QA/compose/review đều chạy riêng lẻ được, và thay backend sinh ảnh về lý thuyết chỉ cần ghi đúng `panels/*.png`.
2. **Gate A/B bằng hash là thiết kế lõi tốt.** `compute_nemu_hash`/`compute_layout_hash` (`scripts/pipeline_core.py:538-545`), `classify_storyboard_change` phân loại thay đổi `visual/layout/dialogue_only/none` để invalidate đúng phạm vi (`:595-632`), Gate B khóa SHA-256 từng draft đã duyệt và refine kiểm tra lại trước khi chạy (`scripts/run_chapter.py:264-297`). Đây là cơ chế chống "duyệt một đằng, render một nẻo" thật sự nằm trong code, không chỉ docs.
3. **Preflight trước khi tốn GPU.** `render_storyboard` validate toàn bộ panel được chọn (prompt detail, hình học, crop anchor, trùng `panel_id`) trước mọi network request (`scripts/comfy_client.py:1637-1672`), và `require_approval` kiểm gate trước khi queue (`:1676-1723`).
4. **QA có răng trong luồng chính.** QA fail/unavailable/thiếu panel → chặn export PDF/CBZ và bỏ qua compose trang thiếu panel thay vì trám mock ngầm (`scripts/run_chapter.py:720-767`); reroll tự động có giới hạn cứng `min(max_rerolls, 2)` (`:201-233`).
5. **Tách dữ liệu truyện khỏi tài nguyên dùng chung** (`.mangaforge/` trong workspace truyện vs `pose_bank/`, `workflows/`, `scripts/` của plugin) — đúng tuyên bố `SPEC.md:14` và code thực thi qua `registry_path`/`chapter_out_dir` (`scripts/run_chapter.py:367-375`).
6. **Phụ thuộc runtime tối thiểu**: chỉ `pillow` trong `pyproject.toml:7-9`; HTTP dùng stdlib `urllib`. Dễ cài, ít vỡ vì dependency.

## (d) Điểm yếu / sai lầm

### Cao

1. **Khâu đầu pipeline (chapter → storyboard) không tồn tại trong code.** Toàn bộ chất lượng phân trang/thoại phụ thuộc agent đọc `SKILL.md` và tự viết JSON; không có module, không có kiểm chứng đầu ra bắt buộc ở cửa vào. `run_chapter` chỉ kiểm `chapter_id` (`scripts/run_chapter.py:360-362`). Hệ quả: "pipeline tự động ~80%" (README/SPEC) thực chất là "agent tự biên kịch + code render/ghép"; khâu khó nhất không tái lập được, không test được, không thay thế được bằng chương trình khác mà không viết lại từ đầu.
2. **Schema và validator ngữ nghĩa không được thực thi trong luồng production.** Không script nào đọc `schemas/*.json` (grep `schemas/` trong `scripts/` = 0 kết quả), không có dependency `jsonschema` (`pyproject.toml:7-9`). `validate_storyboard_semantics` — kiểm tra chồng khung, thứ tự RTL/LTR, anchor — được định nghĩa ở `scripts/comfy_client.py:627` nhưng chỉ được gọi trong test (`tests/test_comfy_client.py:1339`), không nơi nào trong `scripts/` gọi nó. `SKILL.md:18-19,56-59` dặn agent tự validate, tức là việc kiểm chứng bị đẩy cho LLM. Storyboard chồng khung/sai thứ tự đọc vẫn đi thẳng tới render và compose.
3. **Gate bị vòng qua mặc định.** Stage mặc định là `direct` (`scripts/run_chapter.py:345`, CLI `:949-953`) — bỏ qua cả Gate A lẫn B. Thêm nữa `--approve-nemu`/`--approve-draft` cho phép tự duyệt trong cùng lần chạy (`:413-414`, `:554-566`, `:633-646`), nên "người dùng duyệt" chỉ là quy ước vận hành: agent gọi CLI hoàn toàn có thể tự approve rồi refine. Kiến trúc gate tốt nhưng không phải hàng rào bắt buộc.

### Trung

4. **God module, trộn tầng.** `comfy_client.py` (2112 dòng) gộp 5 vai: biên dịch prompt + validate ngữ nghĩa (`:479-745`), chọn OC ref/regional conditioning (`:899-994`), HTTP client ComfyUI (`:1019-1503`), bind workflow theo node-id cứng (`:1239-1305`), và orchestration render + revisions + run ledger (`:1573-1955`). `pipeline_core.py` (1488) gộp hình học + hash + gate + ledger + story-state + vẽ nēmu bằng Pillow (`:1246+`). `reviewer_server.py` (1578) có handler class dài ~840 dòng (`:575-1416`) chứa cả validate, sửa storyboard, approve, reroll, compose. `run_chapter.py` (1010) chứa 4 nhánh stage với logic QA/compose/ghi record lặp lại giữa draft và refine/direct (`:482-819`). Sửa một khâu dễ chạm khâu khác; thay backend sinh ảnh phải mổ `comfy_client` chứ không có interface.
5. **Không có domain model — `dict[str, Any]` xuyên suốt.** 152 lần xuất hiện `dict[str, Any]` trong các module lõi (comfy_client 43, pipeline_core 44, auto_qa 22, reviewer 20, run_chapter 15); chỉ có 3 dataclass trong toàn repo (`PoseSpec`, `PluginInfo`, `ReviewerContext`). Mọi truy cập field là chuỗi cứng (`panel["panel_id"]`, `pg.get("panels", [])`), lỗi cấu trúc chỉ lộ lúc chạy sâu trong pipeline. Đây là gốc của việc phải viết validator tay ở nhiều nơi (mục 6).
6. **Validate và helper bị nhân bản, lệch nhau.** Ba bộ validate storyboard khác nhau: JSON schema (không chạy), `validate_storyboard_semantics`/`validate_prompt_detail` trong comfy_client (một cái mồ côi), và `validate_storyboard_payload` viết tay trong reviewer (`scripts/reviewer_server.py:90-240`). Helper trùng lặp: `_atomic_write_*` ở 3 file (`pipeline_core.py:68,81`; `comfy_client.py:1395`; `reviewer_server.py:284,297`), `_resolve_user_path`/`_resolve_input_path` ở 3 file, `load_font` ở 2 file (`manga_compositor.py:37`, `pipeline_core.py:1150`), hằng `PAGE_W/PAGE_H` định nghĩa lại ở `comfy_client.py:40-41` thay vì lấy từ pipeline_core như compositor làm. Reviewer còn gọi hàm private của pipeline_core (`_utc_now_iso`, `reviewer_server.py:389,420`; run_chapter `:308`) — ranh giới module không được tôn trọng.
7. **Coupling cứng vào ComfyUI workflow cụ thể.** Bind bằng node-id số cứng (`wf["2"]`, `wf["16"]`... `comfy_client.py:1253-1276`; refine `:1293-1304`), logic bypass adapter/FaceDetailer theo node `14/15` (`:1730-1746`), regional conditioning chèn node `100+` (`:1167-1225`). Đổi workflow (thêm node, đổi thứ tự) là vỡ bind âm thầm hoặc KeyError; không có lớp trừu tượng "image backend" (protocol/ABC) nào.
8. **Trạng thái phân tán, nhiều nguồn sự thật.** Approval nằm ở `approvals/page_XX.json` nhưng đồng thời cờ `nemu_approval`/`draft_approval`/`page_approval` bị ghi ngược vào chính `storyboard.json` (`run_chapter.py:415,567-568` và reviewer phải strip transient fields khi lưu, `reviewer_server.py:426-449`); cộng thêm run records, `qa_report.json`, revisions, `Story_State.md`. Không có một state machine duy nhất mô tả vòng đời chương/trang — trạng thái suy ra từ tổ hợp file + hash, khó debug khi lệch.
9. **Guard story-state nổ sau khi đã gây side-effect.** Ở stage nemu/draft, `--accept-chapter` gọi `update_story_state(chapter_accepted=False)` (`run_chapter.py:467-473`, `:586-592`) trong khi hàm này luôn raise khi `chapter_accepted is not True` (`pipeline_core.py:1057-1058`) — và việc raise xảy ra *sau khi* đã render/compose/ghi record. Test khóa hành vi này (`tests/test_e2e_chapter.py:902-910`) nên đây là "từ chối có chủ đích", nhưng về kiến trúc là dùng exception làm control-flow ở cuối pipeline thay vì kiểm tra tham số ở đầu.

### Thấp

10. **Không phải package Python đúng nghĩa.** `scripts/` không có `__init__.py`, `pyproject.toml` không có build-system/entry-points; mọi module phải dùng try/except import kép (`from scripts import X` / `import X`, ví dụ `run_chapter.py:22-38`). Chạy được nhờ namespace package + `pythonpath=["."]` cho pytest, nhưng đóng gói/cài đặt lại mong manh, phụ thuộc CWD.
11. **Docs lệch code rõ rệt.** `README.md` vẫn mô tả bản lab cũ: chỉ 2 script, thư mục `characters/`, `out/` (`README.md:7-24`) — không nhắc run_chapter/gate/QA/reviewer. `SPEC.md` cây thư mục (`:36-73`) thiếu `pipeline_core.py`, `run_chapter.py`, `auto_qa.py` (vốn là lõi hiện tại), checklist v1.0 vẫn toàn `[ ]` (`:116-123`), nhắc `fonts/` không tồn tại trong repo (compositor fallback font hệ thống, `manga_compositor.py:37-58`). Người mới đọc docs sẽ hiểu sai kiến trúc; SPEC tự nhận "đã chốt v1.0" nhưng code đã đi xa hơn mà không cập nhật.
12. **QA gọi qua CLI-string thay vì API.** `_run_qa_with_rerolls` dựng argv rồi gọi `auto_qa.main(qa_args)` và đọc lại file JSON (`run_chapter.py:145-167`) dù cùng process và `evaluate_panel` được gọi trực tiếp ngay dưới (`:223-230`). Lệch phong cách, khó truyền cấu trúc dữ liệu.

## (e) Điểm cho góc này: 6,0/10

Lý do: phần lõi *sau* storyboard có thiết kế đáng giữ — hợp đồng file rõ, gate bằng hash + invalidate theo loại thay đổi, preflight trước GPU, QA chặn export, mock mode, tách dữ liệu truyện. Nhưng kiến trúc tổng thể bị kéo xuống bởi ba lỗ hổng cấu trúc: khâu chapter→storyboard nằm ngoài code, schema/validator ngữ nghĩa không được thực thi, và gate bị vòng qua mặc định; cộng với god module + `dict[str, Any]` + coupling node-id khiến việc thay thế từng khâu (đặc biệt backend sinh ảnh và bộ biên kịch) đắt hơn nhiều so với vẻ ngoài "modular theo file". Đây là pipeline của một người vận hành kèm agent, chưa phải lõi tái sử dụng được độc lập.

Độ tin cậy: **Cao** cho các phát hiện tĩnh (import graph, nơi gọi validator, stage mặc định, nhân bản helper đều kiểm chứng bằng grep/đọc trực tiếp). **Trung bình** cho nhận định vận hành (gate có bị vòng qua trong thực tế hay không phụ thuộc quy ước người dùng/agent, không quan sát được từ code). Không chạy test nên không khẳng định hành vi runtime ngoài suy luận tĩnh.

## (f) Nên giữ / bỏ / cần học thêm

**Giữ:**
- Hợp đồng `storyboard.json` + `registry.json` + `panels/<panel_id>.png` → `pages/` làm ranh giới giữa các khâu; mock mode của compositor.
- Gate A/B bằng hash, `classify_storyboard_change` + invalidate theo phạm vi, khóa SHA draft đã duyệt, preflight toàn bộ panel trước network, QA chặn export, reroll có trần.
- Tách `.mangaforge/` (dữ liệu truyện) khỏi tài nguyên plugin; dependency runtime tối thiểu.

**Bỏ / sửa:**
- Bỏ mặc định `direct` (hoặc bắt buộc cờ tường minh kiểu `--skip-gates`); tách quyền approve khỏi lần chạy render (approve là hành động riêng, không phải flag kèm theo).
- Bỏ validator mồ côi: hoặc gọi `validate_storyboard_semantics` + validate schema thật ở cửa vào `run_chapter` (một điểm duy nhất), hoặc xoá để khỏi tưởng đã có kiểm chứng. Gộp ba bộ validate thành một.
- Bỏ nhân bản helper (`_atomic_write_*`, `_resolve_*_path`, `load_font`, hằng trang) về `pipeline_core` hoặc module util; cấm gọi hàm private xuyên module.
- Bỏ cờ approval ghi ngược vào `storyboard.json`; để `approvals/` là nguồn sự thật duy nhất.
- Cập nhật README/SPEC theo code hiện tại, hoặc đánh dấu rõ SPEC là lịch sử.

**Cần học thêm / quyết định trước khi viết lại lõi:**
- Khâu chapter→storyboard sẽ là gì trong kiến trúc mới: vẫn agent+skill (chấp nhận không tái lập) hay module gọi LLM có schema-enforced output + validate/repair loop? Đây là quyết định kiến trúc lớn nhất, quyết định mọi thứ còn lại.
- Domain model typed (dataclass/pydantic) cho Storyboard/Page/Panel thay `dict[str, Any]`, và một state machine vòng đời trang/chương duy nhất thay tổ hợp file+hash suy luận.
- Interface backend sinh ảnh (render panel → PNG) để ComfyUI chỉ là một implementation; bind workflow theo tên node/`class_type` thay node-id số.
- Đóng gói thành package thật (có `__init__.py`, entry points) nếu muốn lõi dùng lại ngoài repo này.
