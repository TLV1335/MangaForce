# Audit TT_AutoManga — Góc 10: Độ hoàn thiện tính năng, hướng sản phẩm, mở rộng/plugin, chi phí vận hành

- **Đối tượng:** `TT_AutoManga` tại `master@5f4bfb753e4239ac1d0711327002d7b6dbe59f95` (theo nhiệm vụ giao; không kiểm chứng git theo quy tắc audit).
- **Phương pháp:** audit tĩnh, chỉ đọc text. Không chạy code/test, không cài đặt, không sửa repo, không đọc MangaForce.
- **Độ tin cậy tổng thể:** Cao về “có code/endpoint/UI hay không”; trung bình về chất lượng đầu ra thật (không chạy SwarmUI/LLM/GPU nên không đo được tỉ lệ panel dùng được, thời gian/chương, chi phí thực).

## 1. Phạm vi / file đã soi

- Định hướng & tuyên bố sản phẩm: `README.md`, `SPEC.md`, `AGENTS.md`, `docs/USER_GUIDE.md`, `docs/PLAN-2026-11-15-chapter-support-eval.md`, `docs/PLAN-2026-11-15-character-consistency-production.md`, `docs/AUDIT-2026-11-15-moss-paradigm-gaps.md`, `skills/manga-maker/SKILL.md` (đếm dòng/mục đích).
- Backend: toàn bộ cây `backend/` (79 file `.py` trong repo), soi kỹ `backend/api/agent.py` (1.664 dòng), `backend/assembly.py`, `backend/composer_builtins.py`, `backend/compositions.py`, `backend/render/export_service.py`, `backend/core/config.py`, `backend/core/swarmui_client.py`, `backend/core/openai_client.py`, `backend/inference.py`, `backend/tagger.py`, `backend/jobs.py`, `backend/doctor.py`, `backend/mcp_tools.py`, `backend/mcp_server.py`, `backend/main.py`, các router còn lại qua danh sách route.
- Frontend: `frontend/src/App.tsx`, `Sidebar.tsx`, danh sách tab/component và kích thước file; `frontend/package.json`, `frontend/src/i18n/index.ts`.
- Vận hành: `Dockerfile`, `docker-compose.yml`, `run.sh`, `backend/requirements*.txt`, ví dụ đóng gói `examples/wei-zheng/project.json` + assets.
- Đếm tĩnh: 260 file, ~61 MB; 263 hàm `def test_` trong `backend/tests/`; 42 route trong `backend/api/agent.py`; 36 template builtin; 35 composition preset; 1 file test frontend (`pageRenderer.test.ts`, 6 test).

## 2. Kết luận ngắn

Đây **không phải demo rỗng**: pipeline ý tưởng → storyboard → sinh ảnh → lắp trang → lettering → preview/QC → PDF/ZIP có code thật ở cả UI, REST, MCP, CLI và skill, kèm một truyện mẫu hoàn chỉnh 19 panel / 9 trang đóng gói sẵn. Điểm nghẽn sản phẩm không nằm ở thiếu tính năng bề mặt, mà ở **chi phí/ngưỡng vận hành của khâu sinh ảnh** (SwarmUI + GPU + model/LoRA tự quản là đường duy nhất), **thiếu lớp chương (chapter) cho sản xuất dài kỳ**, và **bề mặt tính năng đã bắt đầu phình** (nhiều hệ song song/legacy) trong khi các nhu cầu “dùng hằng ngày” như khôi phục job, đo chi phí, plugin provider, export chuẩn truyện tranh vẫn mỏng.

**Điểm: 7,5/10** cho độ hoàn thiện sản phẩm ở quy mô công cụ cá nhân/agent-first chạy local. Lý do và độ tin cậy ở mục 6.

## 3. Bảng tính năng: chạy thật vs kế hoạch/thiếu

Quy ước: **Thật** = có code backend + đường dùng (UI/API/MCP) + thường có test; **Thật nhưng có điều kiện** = code có nhưng cần dịch vụ/model ngoài; **Kế hoạch/thiếu** = chỉ có tài liệu, chỗ dành sẵn, hoặc không tìm thấy trong code đã soi.

| Hạng mục | Trạng thái | Bằng chứng |
|---|---|---|
| Storyboard thủ công + LLM (detail 1–5, outline→expand, bible/locations/style injection) | Thật; phần LLM có điều kiện endpoint OpenAI-compatible | `backend/api/agent.py:236` (`POST /storyboard`), `backend/api/storyboard.py:20`, `AGENTS.md` §9; không LLM vẫn viết panel tay (`README.md:155-158`) |
| Prompt Lab / enhance + batch enhance, 2 họ prompt danbooru/prose | Thật, cần LLM cho enhance | `backend/api/prompt.py:45,84`; `README.md:82-84` |
| Sinh ảnh: batch, variants 1–4, seed, img2img, mask inpaint, overlay xoá nền + fallback matting, recipe nhúng PNG | Thật nhưng **chỉ qua SwarmUI** | `backend/api/agent.py:651,676`; `README.md:155` thừa nhận “it is the only way to produce images”; fallback alpha ở `backend/api/agent.py:567-578` |
| Job control: poll/cancel/retry từng item, dry-run prompt | Thật; job không resume sau restart | `backend/api/agent.py:698,706,722`; `backend/jobs.py:1-7` |
| Nhân vật: thư viện, prompt block, character template, trích ngoại hình WD14/vision-LLM (draft-confirm), thử tạo ảnh | Thật; trích xuất cần ONNX model hoặc vision LLM | `backend/api/characters.py:39-86`, `backend/api/character_templates.py:69-105`, `backend/api/agent.py:1521-1575` |
| Composition preset (góc/ quan hệ nhân vật) | Thật: 35 preset, inject theo họ prompt, id lạ bị 400 | `backend/compositions.py` (35 id `solo-*`/`duo-*`/`trio-*`/`crowd-*`), `backend/api/agent.py:748` |
| Template trang | Thật: 36 builtin (manga/grid/hero/photo/webtoon/diagonal/dynamic/legacy), rows tuỳ biến, template người dùng lưu, thumbnail, plan-pages, rebuild giữ overlay/locked | `backend/composer_builtins.py:40-180` (36 id), `backend/api/agent.py:756,826,1049,1102,1163`, `backend/api/composer_templates.py:89-136` |
| Composer thủ công: canvas, kéo chia khung, snap/auto-gap, undo/redo, properties | Thật (UI lớn: `ComposerTab.tsx` 1.063 dòng, `Canvas.tsx` 794, `PropertiesPanel.tsx` 683) | `frontend/src/components/composer/`; undo/redo `frontend/src/store/composerStore.ts:1016,1024` |
| Bong bóng thoại tự động: tách câu (tối đa 3), nhận speaker, đuôi đối nghịch 2 speaker, bóng mảnh cho close-up, ngân sách style (mặc định speech) | Thật, heuristic | `backend/assembly.py:27-51,120-140`; giới hạn thừa nhận ở `AGENTS.md` §10 (vẫn phải xem preview, tránh che mặt bằng tay/agent) |
| Lettering dọc CJK, dấu câu dọc, caption narration, 6 loại bubble | Thật, tối ưu CJK; Latin dài còn thô | `backend/render/vtext.py`, `backend/render/bubbles.py`; `AGENTS.md:361-363` |
| SFX | Thật nhưng mỏng: 18 preset chữ + style mặc định (fontSize/stroke/rotation); không có thư viện đồ hoạ SFX/hiệu ứng tốc độ | `backend/api/agent.py:1283-1307` |
| Cover, sắp xếp/xoá/rebuild trang, element CRUD | Thật | `backend/api/agent.py:1074,1102,1223,1310,1380-1439` |
| Preview/QC thị giác | Thật: `preview.png` mọi scale, MCP trả ảnh cho agent tự xem | `backend/api/agent.py:1439`, `backend/mcp_server.py:204` |
| QC nhất quán nhân vật | Thật nhưng hẹp: WD14 tag → Jaccard với `reference_tags`, liệt kê tag thiếu (tóc/mắt trước); cần ONNX + đã trích bằng WD14 | `backend/api/agent.py:1575-1645`; panel/nhân vật thiếu reference bị bỏ qua, không đoán |
| Upscale Real-ESRGAN ONNX local | Thật nhưng tuỳ chọn: thiếu `onnxruntime` → 503 kèm hint; model tải lần đầu | `backend/inference.py:1-7,40-49`, `backend/api/agent.py:1460,1470`, `backend/requirements-inference.txt` |
| Export PDF/ZIP/PNG, số trang (trừ bìa), scale ≤8× (4800×7200), render streaming từng trang | Thật | `backend/render/export_service.py:1-14,116-164`, `backend/api/agent.py:1648`; scale clamp `min(8.0, max(0.5, …))` |
| Export CBZ/EPUB, bleed/CMYK/print-ready, metadata sách | **Không tìm thấy** trong code đã soi (chỉ PDF/ZIP/PNG) | `backend/render/export_service.py:116-164`; `backend/api/export.py:59,124,160,215` |
| Agent-first: REST agent, MCP, CLI, skill | Thật: 42 endpoint agent, 36 MCP tool đăng ký, CLI, skill 367 dòng | `backend/api/agent.py` (42 `@router`), `backend/mcp_server.py:77-193`, `backend/agent_cli.py`, `skills/manga-maker/SKILL.md` |
| Onboarding/doctor/help/user guide, truyện mẫu mở là dùng | Thật: seed ví dụ 19 panel/9 trang/20 asset; doctor kiểm Python/deps/font/SwarmUI/LLM/vision/tagger | `examples/wei-zheng/project.json`, `backend/examples.py`, `backend/doctor.py:24-166`, `docs/USER_GUIDE.md` |
| Docker + launcher tự bootstrap | Thật; Docker không kèm SwarmUI/GPU/LLM | `Dockerfile`, `docker-compose.yml`, `run.sh`, `README.md:145-158` |
| Quản lý chương (chapter): duyệt theo chương, plan-pages tôn trọng ranh giới chương, export theo chương | **Kế hoạch, chưa làm**: tài liệu ghi “chỉ đánh giá không thi công”; grep `chapter` trong code chỉ còn bible/continuity, không có trường `chapter` trên panel | `docs/PLAN-2026-11-15-chapter-support-eval.md:1-20` |
| Plugin/provider mở rộng (image provider khác SwarmUI, tagger provider bên thứ ba) | **Chưa có**: chỉ có chỗ dành sẵn, cố ý không diễn giải | `backend/core/config.py:84-87`; `backend/api/settings.py:54` |
| Đo/đặt ngân sách chi phí LLM/GPU, token usage, quota | **Không tìm thấy** | grep `cost/budget/quota/token usage` trong `backend/`, `frontend/src/` không có kết quả ngoài test |
| Đa người dùng/auth/cộng tác/backup-versioning | **Không tìm thấy**; mô hình local-first một người, bind loopback mặc định | `backend/main.py:122-141,188-200`; `SPEC.md` §6 “Local-first” |
| i18n | Thật nhưng chỉ `en`/`zh` | `frontend/src/i18n/index.ts:2,355,670` |

## 4. Điểm mạnh

1. **Pipeline khép kín thật, không phải mockup.** Cùng một `project.json` được UI và agent đọc/ghi (`AGENTS.md` §1, §3); golden path có đủ tạo project → panel → batch generate → plan/build page → preview → export. Truyện mẫu đóng gói (19 panel, 9 trang) cho phép người mới mở composer, tháo ra, export lại mà không cần GPU (`README.md:151-154`) — quyết định sản phẩm rất đúng cho onboarding.
2. **Template/composition là dữ liệu có cấu trúc, không phải ảnh mẫu.** 36 template gồm cả webtoon dọc 800×2400–4800, diagonal/dynamic có `corners` tứ giác, legacy transcription; cộng rows tuỳ biến và template người dùng (`backend/composer_builtins.py:40-180`). 35 composition preset tách theo tags/prose giúp đa nhân vật đỡ “đứng dàn hàng” — đúng nỗi đau thật của sinh ảnh truyện.
3. **Lettering là lợi thế cạnh tranh rõ.** Chữ dọc CJK native ở renderer server (không phụ thuộc CSS), bubble tự động có speaker/tail/style-budget, SFX stroke, caption. Đây là phần nhiều công cụ “AI comic” bỏ qua và là lý do sản phẩm trông như truyện thay vì slideshow.
4. **QC theo vòng lặp rẻ trước, đắt sau.** `dry_run` trả đúng prompt sẽ gửi mà không tốn GPU (`backend/api/agent.py:344,657`), preview PNG để agent/người nhìn rồi sửa element, QC nhất quán chỉ đọc (pure read) và báo `skipped` thay vì giả vờ sạch (`backend/api/agent.py:1575-1645`). Recipe nhúng trong PNG giúp tái lập ngoài hệ thống.
5. **Suy giảm duyên dáng (graceful degradation).** Không SwarmUI/LLM vẫn storyboard tay, lắp trang, export; thiếu ONNX thì 503 kèm hint thay vì sập; doctor + test-llm/vision probe + onboarding panel biến lỗi cấu hình thành checklist (`backend/doctor.py`, `docs/USER_GUIDE.md` §1-2, §5).
6. **Kỷ luật sản phẩm trong tài liệu nội bộ.** Các audit/plan trong `docs/` cho thấy vòng “soi → sửa → test” thật (263 test backend), và những chỗ chưa làm được ghi là chưa làm (chapter eval, reserved provider) thay vì quảng cáo quá tay trong code.

## 5. Điểm yếu / sai lầm

Mức nghiêm trọng tính theo góc sản phẩm dùng hằng ngày (không phải bảo mật/code style).

### 5.1 [Cao] Sinh ảnh khoá cứng vào SwarmUI + GPU tự quản — chi phí vận hành dồn vào người dùng

- Bằng chứng: `README.md:155` (“the only way to produce images”); địa chỉ mặc định `http://127.0.0.1:7801` (`backend/core/config.py:57`); `AGENTS.md:363` “one SwarmUI backend at a time”; Docker/launcher chỉ dựng app, không dựng SwarmUI/model (`Dockerfile`, `docker-compose.yml`).
- Hệ quả: người dùng phải tự cài SwarmUI, tải model/LoRA (SDXL/Illustrious/NoobAI hoặc qwen-image), có GPU đủ VRAM, hiểu steps/CFG/sampler/prompt-format. Đây là ngưỡng cao nhất của sản phẩm và là điểm rơi rụng onboarding lớn nhất; máy yếu/không GPU thì sản phẩm rút thành trình lắp trang cho ảnh upload tay.
- Chi phí biên cũng không được quản trị: variants 1–4 nhân số lần sinh, concurrency tối đa 4 (`backend/jobs.py:119-124`), nhưng không có đo token/chi phí LLM, không ngân sách, không cảnh báo “chương này sẽ tốn ~N lần sinh”. LLM storyboard/enhance/vision đều tính tiền theo endpoint ngoài nếu dùng API trả phí (`backend/core/config.py:25` mặc định OpenAI), trong khi Ollama local lại đòi thêm phần cứng.

### 5.2 [Cao] Thiếu lớp “chương” — khoảng cách lớn nhất tới sản xuất dài kỳ hằng ngày

- Bằng chứng: `docs/PLAN-2026-11-15-chapter-support-eval.md:1` ghi rõ chỉ đánh giá; code không có trường `chapter`, export không lọc theo chương (`backend/api/agent.py:1648` chỉ nhận format/scale/page_numbers), plan-pages xếp toàn cục.
- Hệ quả: bible/locations/style hỗ trợ *nội dung* xuyên chương, nhưng *vận hành* một bộ truyện nhiều chương (duyệt, phân trang không tràn chương, xuất từng chương, bìa chương) phải xoay bằng cách tách project hoặc quản lý tay. Với truyện ngắn/one-shot thì không sao; với webtoon/serial hằng tuần đây là thiếu hụt cấu trúc, và tài liệu của chính dự án cũng xếp nó là việc nên làm.

### 5.3 [Trung bình–Cao] Bề mặt tính năng phình, nhiều hệ song song/legacy

- Bằng chứng: 13 router được mount (`backend/main.py:11,127-141`) gồm cả `layouts` (hệ layout cũ), `archive`, `character_templates`, `composer_templates`, `render`, `export` song song với `agent`; `backend/api/agent.py` một mình 1.664 dòng; frontend có 7 tab (`frontend/src/App.tsx:47-64`) với Settings 1.012 dòng, Asset 952 dòng. Tài liệu nội bộ tự gọi `/api/layouts` là “hệ mồ côi” (`docs/PLAN-2026-11-15-chapter-support-eval.md` §2).
- Đánh giá: một phần phình là có chủ đích tốt (agent + human cùng API), nhưng archive/layouts/character-template/prompt-lab là các “phòng” phụ dễ làm loãng đường chính storyboard→assets→composer→export, tăng chi phí bảo trì và nguy cơ hai đường làm cùng một việc lệch nhau (lịch sử dự án đã có P0 “UI sinh ảnh không inject nhất quán” trong `docs/AUDIT-2026-11-15-moss-paradigm-gaps.md`).
- `SPEC.md` đã lỗi thời rõ (Pake WebView, layer system, checklist chưa tick, cấu trúc thư mục cũ) — người mới đọc SPEC sẽ hiểu sai sản phẩm hiện tại. Đây là nợ tài liệu, không phải nợ tính năng.

### 5.4 [Trung bình] QC mới chạm bề mặt “tag có mặt”, chưa chạm “trang đọc được”

- QC nhất quán là Jaccard trên tag WD14 (`backend/api/agent.py:1628-1645`): bắt được mất màu tóc/mắt, nhưng không bắt được mặt bị bong bóng che, thừa nhân vật, sai tay, chữ trong ảnh, nhịp đọc — những lỗi chính tài liệu craft tự liệt kê (`AGENTS.md` §10). Các lỗi đó vẫn dựa vào mắt người/agent xem `preview.png` từng trang.
- QC cũng có điều kiện kép: phải cài ONNX, tải model WD14 ~395 MB lần đầu (`backend/tagger.py:51`, `docs/USER_GUIDE.md` §2) và phải đã trích ngoại hình bằng WD14 để có `reference_tags`; trích bằng vision LLM thì không có reference cho QC. Người dùng không cài optional deps sẽ không có QC tự động nào ngoài preview.

### 5.5 [Trung bình] Export đủ dùng cho đọc số, chưa đủ cho xuất bản

- Có PDF/ZIP/PNG, số trang, scale 8×, streaming tránh tràn RAM (`backend/render/export_service.py:9-14`). Nhưng không CBZ/EPUB (chuẩn đọc truyện), không bleed/CMYK/ICC, PDF tính 1px = 1pt (`export_service.py:7`) nên kích thước vật lý phụ thuộc scale chọn. SFX chỉ là chữ preset, không có asset đồ hoạ. Với mục tiêu “đăng webtoon/PDF đọc” là đủ; “in ấn/phát hành” thì còn một lớp việc nữa.

### 5.6 [Trung bình] Độ bền vận hành dài hạn còn mỏng

- Job batch sống trong RAM, restart là mất khả năng resume/retry (chỉ còn snapshot lịch sử đọc-only) (`backend/jobs.py:1-7`). Với batch chương dài chạy GPU hàng chục phút, đây là điểm đau hằng ngày thật.
- Không auth/đa người dùng/backup/versioning tích hợp: hợp lý cho local-first một người, nhưng Docker bind `0.0.0.0` (`docker-compose.yml`) mà không có lớp xác thực thì không nên phơi ra mạng LAN/internet. Dữ liệu là JSON thuần sửa tay được — cứu hộ tốt, nhưng cũng không có lịch sử phiên bản khi agent ghi đè.
- Frontend chỉ 1 file test/6 test so với 263 test backend; `frontend/package.json:4` version vẫn `0.0.0` trong khi README nhắc release v0.2.0 — dấu hiệu quy trình phát hành chưa khép kín.

### 5.7 [Thấp–Trung bình] Thiên lệch CJK và thị trường hẹp

- Lettering dọc, SFX preset zh/ja/en, i18n en/zh, ví dụ và skill đều quanh truyện Trung/Nhật. Latin dài bị thừa nhận là “rough” (`AGENTS.md:362-363`), italic render thành regular. Đây là tập trung có chủ đích (điểm mạnh trong ngách), nhưng nếu mục tiêu là sản phẩm toàn cầu/tiếng Việt thì cần đầu tư lettering ngang, font, hyphenation và i18n thêm.

## 6. Điểm số

**7,5/10 — độ hoàn thiện sản phẩm (góc 10). Độ tin cậy: cao về tồn tại tính năng, trung bình về chất lượng/chi phí thực tế vì không chạy hệ thống.**

- Cộng điểm: pipeline end-to-end thật ở 4 bề mặt (UI/REST/MCP/CLI), template/composition/lettering sâu hơn mặt bằng, QC vòng lặp và dry-run tiết kiệm GPU, onboarding bằng truyện mẫu + doctor, 263 test backend, tài liệu vận hành cho agent rất kỹ.
- Trừ điểm: khoá cứng SwarmUI/GPU không có provider thay thế hay plugin thật (−1), thiếu chapter cho serial dài (−0,5), phình bề mặt/legacy + SPEC lỗi thời (−0,5), QC/export/vận hành dài hạn chưa tới mức xuất bản/đội nhóm (−0,5).
- Nếu chấm riêng “one-shot truyện ngắn, người dùng đã có GPU + SwarmUI + agent đa phương thức”: ~8,5/10. Nếu chấm “người mới không GPU muốn làm serial hằng tuần”: ~5,5/10. Khoảng cách đó chính là bài toán sản phẩm còn lại.

## 7. Đáng học / không nên học

**Đáng học:**

1. Agent-first nhưng không agent-only: một nguồn sự thật `project.json`, UI và agent sửa qua lại được; MCP preview trả ảnh để agent tự QC.
2. Tiết kiệm chi phí bằng thiết kế: dry-run prompt trước khi đốt GPU, variants có chủ đích 1–4, recipe nhúng PNG, seed cố định, QC pure-read báo cả phần bị bỏ qua.
3. Đầu tư vào phần “không AI” quyết định chất lượng truyện: template có hình học thật (kể cả tứ giác/diagonal/webtoon), composition preset, lettering dọc, style budget cho bong bóng, caption khi đổi cảnh — và ghi thành skill/craft rules thay vì để mỗi lần prompt lại từ đầu.
4. Onboarding bằng sản phẩm hoàn chỉnh đóng gói + doctor checklist + suy giảm duyên dáng khi thiếu SwarmUI/LLM/ONNX.
5. Trung thực trong code/tài liệu nội bộ: chỗ chưa làm ghi “reserved/chỉ đánh giá”, lỗi đã biết ghi ở `AGENTS.md` §7/§10.

**Không nên học:**

1. Khoá cứng một backend sinh ảnh duy nhất mà không có lớp provider/plugin ngay từ đầu — thêm provider sau sẽ phải mổ khắp settings/job/metadata.
2. Để hệ legacy (`layouts`, các router song song) sống lâu bên cạnh đường chính; mỗi hệ phụ là một bề mặt phải giữ nhất quán với agent API.
3. Phình tab/tính năng phụ (archive, template phụ, prompt lab) trước khi khép các nhu cầu lõi của sản xuất dài kỳ (chapter, resume job, đo chi phí).
4. Để `SPEC.md` lỗi thời trong repo như tài liệu chính thức; và version frontend `0.0.0` lệch release — tín hiệu trưởng thành sản phẩm bị trừ điểm không đáng.
5. Coi QC tag-Jaccard là “quality gate” đầy đủ; nó chỉ là một tín hiệu rẻ, vẫn cần vòng xem trang và tiêu chí đọc được.

## 8. Chi phí vận hành tóm tắt (ước lượng tĩnh, không đo thật)

| Khoản | Ai trả / điều kiện |
|---|---|
| App (FastAPI + React + PIL renderer) | Nhẹ, chạy local/Docker; export scale 8 tốn RAM đỉnh ~138 MB/trang theo ghi chú `export_service.py:12-14` |
| Sinh ảnh | GPU + điện + thời gian của người dùng qua SwarmUI; model/LoRA tự tải/quản lý; variants và retry nhân chi phí; không có bộ đếm ngân sách |
| LLM storyboard/enhance/vision | Tiền API nếu dùng endpoint trả phí, hoặc phần cứng nếu Ollama local; tuỳ chọn, viết tay thay được |
| WD14 tagger + Real-ESRGAN | Tuỳ chọn; ONNX runtime + tải model lần đầu (WD14 ~395 MB), chạy CPU được, có CUDA/DirectML nếu có (`backend/tagger.py:214-221`, `backend/inference.py:76-81`) |
| Lưu trữ | `data/projects|assets|exports|models` trên đĩa local; asset/variant tích luỹ theo số lần sinh, có dọn orphan lúc khởi động (`backend/main.py:19-110`) |
