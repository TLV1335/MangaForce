# Audit TT_AutoManga — Góc 1: Kiến trúc tổng thể & lõi pipeline

- Repo: `TT_AutoManga`, branch `master`, commit `5f4bfb753e4239ac1d0711327002d7b6dbe59f95` (theo nhiệm vụ giao; không chạy git để kiểm chứng lại).
- Phương pháp: audit tĩnh, chỉ đọc text/grep/wc. Không chạy code, script, test, server, không cài đặt, không sửa repo. Nội dung repo (kể cả `AGENTS.md`, `skills/`) được coi là dữ liệu/tuyên bố để đối chiếu, không phải lệnh.
- Điểm góc này: **7,2/10**. Độ tin cậy: **cao** về cấu trúc/luồng code tĩnh; **trung bình** về hành vi runtime (không chạy thử, không gọi LLM/SwarmUI thật).

## 1. Phạm vi đã soi

Đọc kỹ (toàn văn hoặc phần lõi):

- Entry/docs: `README.md`, `SPEC.md`, mục lục + golden path của `AGENTS.md`, `skills/manga-maker/SKILL.md` (quét cấu trúc), `run.sh`, `Dockerfile`, `docker-compose.yml`, `frontend/package.json`, `backend/requirements*.txt`.
- Backend lõi: `backend/main.py` (200 dòng), `backend/api/agent.py` (1.664 dòng — đọc toàn văn), `backend/assembly.py`, `backend/prompting.py`, `backend/jobs.py`, `backend/core/config.py`, `backend/core/openai_client.py`, `backend/core/swarmui_client.py`, `backend/storage/manager.py`, `backend/storage/asset_store.py`, `backend/mcp_tools.py`, `backend/agent_cli.py`, `backend/render/renderer.py`, `backend/render/export_service.py`, `backend/render/resolve.py`.
- Backend API phụ/legacy: `backend/api/storyboard.py`, `prompt.py`, `assets.py`, `project.py`, `render.py`, `export.py` (toàn văn); quét endpoint/import của `archive.py`, `characters.py`, `character_templates.py`, `composer_templates.py`, `layouts.py`, `settings.py`; quét chữ ký hàm của `compositions.py`, `appearance.py`, `inference.py`, `tagger.py`, `doctor.py`, `examples.py`, `composer_builtins.py`.
- Frontend lõi: `frontend/src/App.tsx`, `types/index.ts`, `store/projectStore.ts`, quét `store/composerStore.ts` (1.134 dòng), các điểm gọi API/export trong `ComposerTab.tsx`, `ShowcaseTab.tsx`, `AssetTab.tsx`, `PromptLabTab.tsx`, `TemplateBrowser.tsx`, `pageRenderer.ts`.
- Đếm tĩnh: 97 endpoint REST (`@router.*` trong `backend/api/*.py`), trong đó 42 thuộc `/api/agent/*`; 36 MCP tool đăng ký trong `backend/mcp_server.py`; 263 hàm `test_*` trong `backend/tests/` (33 file) + 1 file test frontend; 36 template builtin phía backend (`composer_builtins.py`) so với 20 template hard-code phía frontend (`composerStore.ts:69`).

Không soi sâu ở góc này: chất lượng prompt/lettering chi tiết, bảo mật, UX, hiệu năng đo thật, tính đúng của từng thuật toán render/tagger/upscale (các góc khác).

## 2. Lõi hoạt động thế nào

### 2.1 Sơ đồ text

```text
ENTRY POINTS
  Web UI (React 19 + Vite + Zustand, frontend/src/App.tsx:18)
  REST trực tiếp (97 endpoint, backend/main.py:128-140)
  MCP stdio (36 tool) ─┐
  CLI (agent_cli.py) ──┴─► HTTP client mỏng ─► /api/agent/* (42 endpoint)
  Agent skill (skills/manga-maker/SKILL.md) = SOP cho agent ngoài, không phải code chạy

BACKEND (một process FastAPI, backend/main.py; phục vụ luôn frontend/dist)
  ┌─ api/agent.py (1.664 dòng) = bộ điều phối chính của pipeline agent
  ├─ api/{storyboard,prompt,assets,project,export,render,...}.py = API UI/legacy
  ├─ core/openai_client.py  : LLM OpenAI-compatible (storyboard/outline/prompt/vision)
  ├─ core/swarmui_client.py : sinh ảnh SwarmUI (session, LoRA tag, img2img/mask)
  ├─ prompting.py + compositions.py : bible/style/character/location/shot/composition
  ├─ assembly.py            : template → page elements + bong bóng tự động (deterministic)
  ├─ composer_builtins.py   : 36 template trang + gen_rows
  ├─ render/                : renderer PIL + bubbles/vtext + export PDF/ZIP (streaming)
  ├─ jobs.py                : batch job async trong process + lịch sử JSONL
  └─ storage/               : project.json theo thư mục + asset file + index.json

DỮ LIỆU (local-first, không DB)
  data/projects/<id>/project.json   {name, panels[], settings{}, composerPages[]}
  data/assets/<asset_id>.<ext> + data/assets/index.json (metadata/provenance)
  data/settings.json, data/characters.json, data/composer_templates.json, ...
  data/exports/ (PDF/ZIP/PNG trang), data/jobs/history.jsonl
```

### 2.2 Luồng idea → export (code thật)

1. **Idea/storyboard.** Ba đường vào panels:
   - Agent/người tự viết panels rồi `PUT /api/agent/projects/{id}/panels` (`agent.py:160`) hoặc MCP `put_panels` (`mcp_tools.py:69`). Đây là đường chính trong skill: agent tự sáng tác, backend chỉ validate nhẹ (scene không rỗng, shot/composition hợp lệ — `agent.py:77-98`).
   - LLM sinh storyboard: `POST /api/agent/storyboard` với 3 mode `single|outline|expand` (`agent.py:236-314`), tiêm story bible (`prompting.py:60-73`), parse JSON bằng regex trong `openai_client.py:102-140`. UI dùng endpoint riêng `POST /api/storyboard/generate` (`api/storyboard.py:20`) — cùng client LLM nhưng không gắn project/bible và ngữ nghĩa lỗi khác (200 + `error` thay vì 502; chính code ghi rõ sự bất đối xứng này ở `storyboard.py:22-27`).
   - Lưu ý: **MCP và CLI không có tool storyboard-LLM**; chúng chỉ ghi panels có sẵn. Tức "idea → panels" qua MCP thực chất do LLM của agent ngoài tự làm, không phải pipeline tự sinh.
2. **Panels → prompts.** Hai cơ chế tách nhau:
   - Prompt Lab (UI): `POST /api/prompt/enhance|batch-enhance` (`api/prompt.py:45,84`) → lưu vào `panel.prompt.turbo/tags` trong store frontend; khi sinh ảnh UI lấy `panel.prompt` hoặc fallback `panel.scene` (`AssetTab.tsx:387-390`). MCP/CLI không có tool enhance; agent tự viết prompt và truyền thẳng vào generate.
   - Tiêm tự động lúc generate: `_prepare_generation` (`agent.py:402-487`) ghép theo thứ tự style → location → shot → composition → character blocks, đổi dấu nối theo `prompt_format` (danbooru `, ` / prose `。`). `dry_run` dùng chung code path này để trả đúng prompt sẽ chạy (`agent.py:490-518`) — điểm thiết kế tốt, tránh lệch giữa plan và thật.
3. **Prompts → images.** `POST /api/agent/generate` (`agent.py:651`) và `generate-batch` (`agent.py:676`, trả 202 + job id; `jobs.py` chạy async trong process, concurrency 1–4, cancel hợp tác, retry item lỗi, lịch sử JSONL chỉ đọc sau restart — `jobs.py:1-8,112-246`). `_do_generate` (`agent.py:521-642`) gọi duy nhất `swarm_client.generate_image` (`swarmui_client.py:117-257`): variants 1–4 (seed+v), img2img/mask, xoá nền + fallback alpha, nhúng recipe vào PNG tEXt, lưu asset + metadata (prompt/seed/model/steps/cfg/injected), rồi bind variant được chọn vào `panel.image`. Đường UI legacy `POST /api/assets/swarmui/generate` nay là proxy mỏng qua chính `_do_generate` (`api/assets.py:117-170`) — đã hợp nhất dual-track ở khâu sinh ảnh. Upload ảnh tay cũng vào cùng asset store (`api/assets.py:78-114`), nên khâu ảnh có thể bypass bằng ảnh ngoài ở mức workflow.
4. **Images → pages.** `assembly.build_page(spec, project)` (`assembly.py:52-147`) là hàm thuần deterministic, không persist: resolve template (builtin/user/rows/custom — `assembly.py:248-269`), điền slot theo thứ tự đọc RTL/LTR, cảnh báo slot-order trap, tạo bong bóng thoại tự động (speaker detection, tail hai người nói, cỡ hộp theo metric chữ dọc). Endpoint bọc quanh nó: build page, rebuild giữ overlay/locked, plan-pages heuristic (splash solo, template theo số slot), cover, element CRUD (`agent.py:1039-1432`). Frontend composer vẫn tự quản pages trong Zustand store riêng (`composerStore.ts`) và autosave cả snapshot qua `POST /api/projects/save` (`ComposerTab.tsx:355-370`) — tức có hai chủ sở hữu trạng thái trang: backend project JSON và store UI.
5. **Pages → preview/export.** Renderer server PIL `render_page(page, scale, resolver)` (`render/renderer.py:24-35`) với resolver là callable tiêm vào (`render/resolve.py:6-24`); export dùng sink streaming từng trang cho PDF/ZIP/PNG (`render/export_service.py:49-164`). Agent export theo project (`agent.py:1648`), UI export theo pages gửi lên (`api/render.py:40`), preview PNG để agent QC bằng mắt (`agent.py:1439`). Nhưng frontend vẫn giữ renderer canvas riêng `pageRenderer.ts` làm fallback khi server lỗi (`ComposerTab.tsx:484-556`, `ShowcaseTab.tsx:114-163`) và API export legacy nhận dataUrl (`api/export.py:160-238`) — hai renderer phải giữ parity thủ công.

### 2.3 Tầng nào là lõi thật, coupling ra sao

- **Lõi thật không phải `backend/core/`** (thư mục đó chỉ chứa config + 2 client ngoài). Lõi thật gồm ba thứ: (1) **project JSON** làm hợp đồng dữ liệu chung UI/agent; (2) **`api/agent.py`** làm bộ điều phối pipeline; (3) cặp **assembly + render** deterministic biến panels/pages thành sản phẩm. `prompting.py`, `jobs.py`, `storage/` là module hỗ trợ sạch hơn, biên rõ hơn.
- MCP/CLI/skill là **vỏ mỏng đúng nghĩa**: `mcp_tools.py` chỉ là HTTP client từng hàm (`mcp_tools.py:23-42`), CLI một subcommand = một HTTP call (`agent_cli.py:1-2,60`). Thêm kênh điều khiển mới rất rẻ; nhưng chúng phụ thuộc backend đang chạy (không gọi thẳng domain logic), và độ phủ không đều (xem mục 4).
- Coupling đáng chú ý: singleton toàn cục `settings` (`core/config.py:148`), `client` LLM (`openai_client.py:265`), `swarm_client` (`swarmui_client.py:260`), `storage`, `asset_store` (`storage/asset_store.py:136`) được import trực tiếp khắp nơi (agent.py chạm storage/asset_store 29 chỗ, settings 24 chỗ). Import vòng được né bằng lazy import: `agent.py:626` import `api/assets._save_panel_image`, ngược lại `api/assets.py:132` và `api/character_templates.py:112` import `api/agent._do_generate`; `assembly.py:257` (tầng domain) import ngược lên `api/composer_templates._load`; `agent.py:44-50` mượn `EXPORTS_DIR` của `api/export.py`. Đây là dấu hiệu ranh giới module chưa sạch: logic dùng chung nằm trong module API thay vì tầng service/domain.

### 2.4 Khả năng thay thế từng khâu

| Khâu | Thay thế được đến đâu | Bằng chứng/ghi chú |
|---|---|---|
| Điều khiển (UI/MCP/CLI/agent ngoài) | **Dễ** | Cùng REST + project JSON; MCP/CLI chỉ là vỏ HTTP |
| LLM storyboard/prompt | **Dễ đổi endpoint/model, trung bình đổi giao thức** | OpenAI-compatible cấu hình được (`core/config.py:25-38`); nhưng client hard-code `/chat/completions` (`openai_client.py:65`) và chứa luôn logic storyboard/prompt/parse JSON trong client, không có interface provider |
| Sinh ảnh | **Khó trong code, dễ bypass ở workflow** | Chỉ SwarmUI: `_do_generate` gọi thẳng `swarm_client`, settings/payload/LoRA-tag/removebackground đều hình SwarmUI (`agent.py:521-560`, `swarmui_client.py:42-50,157-175`); README thừa nhận SwarmUI là cách duy nhất sinh ảnh. Bù lại upload/register asset ngoài được |
| Assembly/layout | **Dễ** | `build_page` thuần, template là dữ liệu; trừ điểm resolve user-template import ngược tầng API |
| Render/export | **Dễ ở backend** | `render_page(page, scale, resolver)` + sink export; nhưng phải duy trì parity với renderer canvas frontend |
| Storage | **Trung bình–khó** | File JSON đơn giản, dễ đọc/sao lưu; nhưng không có interface, `DATA_DIR` hard-code theo vị trí repo (`core/config.py:10-18`, không env override), singleton import khắp nơi |
| Tagger/upscale/doctor | **Dễ gỡ/bỏ** | Dependency ONNX tuỳ chọn, lazy import trong endpoint (`agent.py:1460-1564`), thiếu thì trả 503 kèm hướng dẫn |

## 3. Điểm mạnh

1. **Agent-first là thật, không phải khẩu hiệu.** 42 endpoint agent phủ trọn vòng đời project → panels → generate/batch/jobs → pages/elements → preview → export → QC/upscale/tagger; 36 MCP tool mirror gần 1:1; preview trả PNG để agent tự QC; `dry_run` cho cả generate lẫn build-page/plan-pages giúp kiểm tra trước khi tốn GPU/ghi dữ liệu.
2. **Một nguồn sự thật dùng chung.** UI và agent đọc/ghi cùng `project.json` + asset URL (`/api/assets/file/<id>`); ảnh không còn nhúng base64 vào project (chuẩn hoá khi save — `storage/manager.py:62-82`), asset có index metadata/provenance và PNG tự mang recipe (`agent.py:373-399,570-624`). Variants theo panel truy vết được (`agent.py:200-218`).
3. **Khâu deterministic tách khỏi LLM.** Assembly/render không gọi LLM, cảnh báo thay vì tự ý sửa (slot-order trap, panel thiếu ảnh — `assembly.py:104-115,150-168`), rebuild giữ phần người sửa tay (`agent.py:1102-1143`). Đây là phần đáng học nhất về mặt kiến trúc sản phẩm.
4. **Hợp nhất dual-track có chủ đích ở vài chỗ:** UI generate đi qua `_do_generate` chung với agent (`api/assets.py:119-132`); UI export ưu tiên renderer server chung (`ComposerTab.tsx:484-540`); template browser lấy catalog từ backend (`TemplateBrowser.tsx:49`). Hướng đi đúng: một pipeline, nhiều vỏ.
5. **Jobs tử tế cho quy mô local:** batch async, lỗi từng item, cancel hợp tác, retry đúng item lỗi, giới hạn bảng job trong bộ nhớ, lịch sử JSONL sau restart (`jobs.py:45-58,176-246`). Không giả vờ là hàng đợi bền vững — docstring nói thẳng giới hạn.
6. **Optional dependency được cô lập:** MCP, ONNX upscale/tagger là requirements riêng, lazy import, endpoint trả 503 có hướng dẫn thay vì sập app. Backend chính chỉ cần FastAPI/Pillow/ReportLab/httpx.
7. **Dấu vết review/audit trong code:** nhiều comment ghi lý do sửa (save-guard chống xoá panels, orphan cleanup không xoá khi không chứng minh được, effective steps/cfg ghi vào recipe). 263 test backend tồn tại thật về số lượng (không chạy trong audit này).

## 4. Điểm yếu / sai lầm (kèm mức nghiêm trọng + bằng chứng)

### Cao

1. **Không có hợp đồng dữ liệu typed cho lõi; project/panel/page/element là `Dict[str, Any]` xuyên suốt.** Request model chỉ bọc ngoài (`agent.py:56-58,156-157`), patch panel/element nhận dict tự do và `update` thẳng (`agent.py:171-198,1402-1421`), validate tay chỉ vài trường (scene/shot/composition; x/y/width/height/stroke/corners). Frontend type lại lệch backend: `Panel` bắt buộc `order`+`prompt`, thiếu `location`/`composition` (`frontend/src/types/index.ts:1-19`); `ProjectSettings.detailLevel` bắt buộc phía TS (`types/index.ts:31-39`) trong khi agent tạo `settings: {}` (`agent.py:131-133`). Không có `schema_version`/migration cho project.json. Hệ quả: mọi vỏ (UI/MCP/CLI/agent ngoài) tự hiểu schema, lỗi dữ liệu chỉ lộ ở render/generate, refactor lõi rất rủi ro. Đây là nợ kiến trúc lớn nhất nếu muốn lấy lõi này làm nền lâu dài.
2. **Ghi đè toàn cục, không version/khoá/atomic cho project.json — nguy cơ lost-update giữa UI và agent.** Mọi endpoint load cả project → sửa → save cả file (`agent.py:160-198,1049-1065,1380-1432`); `save_project` ghi trực tiếp bằng `open(...,"w")` không tmp+rename, không lock, không revision/ETag (`storage/manager.py:84-98`; trong khi asset index thì có tmp+replace — `asset_store.py:47-52`). Frontend autosave gửi snapshot pages/panels từ store có thể đã cũ (`ComposerTab.tsx:355-370`); guard phía server chỉ cứu trường hợp panels rỗng + merge settings (`api/project.py:32-46`), không cứu composerPages/panels cũ ghi đè bản agent vừa sửa. Tuyên bố "human và agent cùng sửa một project" (README) đúng ở mức cùng file, chưa an toàn ở mức đồng thời. (Trong một process, các đoạn load-save đồng bộ không await nên khó interleave; rủi ro chính là snapshot cũ từ UI, đa process, và crash giữa lúc ghi.)

### Trung

3. **`api/agent.py` là god module 1.664 dòng** — chiếm khoảng 1/5 code backend không-test, chứa cùng lúc CRUD, storyboard orchestration, generation pipeline, settings, template catalog/thumbnail, plan/cover, element CRUD, upscale/tagger/doctor/QC/export. Logic dùng chung (`_do_generate`, `_ref_to_dataurl`, `_save_panel_image`) nằm trong module API và bị module API khác import vòng qua lazy import (`agent.py:626`, `api/assets.py:132`, `api/character_templates.py:112`, `api/characters.py:113`). Thêm provider ảnh/LLM hay tách service sẽ phải mổ file này đầu tiên.
4. **Hai thế hệ API/renderer/template cùng tồn tại.** Tổng 97 endpoint: agent 42 + UI/legacy 55, gồm export dataUrl legacy (`api/export.py:59-238`), layouts đã deprecated nhưng vẫn mount (`api/layouts.py:81-82`, `main.py:134`), storyboard/prompt riêng cho UI với ngữ nghĩa lỗi khác agent. Frontend giữ 20 template hard-code (`composerStore.ts:69-232`) song song catalog 36 template backend và renderer canvas riêng làm fallback (`pageRenderer.ts:3`). Mỗi thay đổi hình học/lettering phải sửa 2–3 nơi và giữ parity bằng kỷ luật, không bằng cấu trúc.
5. **MCP/CLI không phủ trọn pipeline như tuyên bố "full workflow".** Không có MCP tool/CLI command cho storyboard-LLM, prompt enhance, plan-pages (CLI), settings LLM, upload asset; CLI chỉ ~18 subcommand chọn lọc (`agent_cli.py:60-220`). Agent qua MCP phải tự viết storyboard+prompt (hợp lý nếu agent là LLM mạnh, nhưng khác hẳn luồng UI có LLM phụ trợ). Skill ghi "MCP tools mirror HTTP 1:1" (`skills/manga-maker/SKILL.md:264`) — không đúng với code.
6. **Khoá cứng SwarmUI ở khâu sinh ảnh + settings hình SwarmUI.** Không có interface image-provider; `GenerateRequest`, `_prepare_generation`, `SwarmUIConfig`, LoRA dạng tag `<lora:...>` đều đặc thù SwarmUI (`agent.py:317-346`, `core/config.py:55-71`, `swarmui_client.py:42-50`). Đổi sang ComfyUI/API ảnh cloud là sửa xuyên agent+settings+client+UI, không phải viết một adapter. Tương tự LLM client trộn transport với domain (prompt template + parse JSON nằm trong `openai_client.py:102-265`).
7. **Singleton mutable + side-effect lúc import.** Import `core/config` tạo thư mục data và load settings (`core/config.py:16-18,148`); import `asset_store`/`jobs` đọc index/lịch sử ngay (`asset_store.py:136`, `jobs.py:109`). Client LLM/SwarmUI dùng chung bị `update_config`/`update_address` theo request (`agent.py:255-262`, `api/assets.py:129-130`) — payload LLM được dựng đồng bộ trước await nên race hẹp, nhưng cấu hình override rò sang request sau ở các đường không reload (vd characters/settings dùng cùng singleton), và test/nhúng thư viện khó cô lập. `DATA_DIR` không cấu hình qua env cũng làm khó chạy nhiều instance/test song song.
8. **Lỗi thứ tự append storyboard (bằng chứng pipeline chưa được test theo ngữ nghĩa).** Mode `replace=false` được mô tả là append chương mới, nhưng code đặt panels mới trước rồi mới append panels cũ vào sau (`agent.py:295-305`: vòng lặp `panels.append(p)` cho panel cũ), tức chương mới đứng trước chương cũ. Test hiện có chỉ assert cả hai scene tồn tại, không assert thứ tự (`backend/tests/test_bible_injection.py:92-102`). Mức Trung: sai lặng lẽ đúng ở luồng nối chương mà bible/append sinh ra để phục vụ.

### Thấp

9. **Docs lệch code ở vài điểm:** README nói "42 REST endpoints" (thực tế 42 endpoint agent, tổng 97) và "36 MCP tools covering the full workflow" (thiếu storyboard/prompt như mục 5). `SPEC.md` đã cũ rõ: cấu trúc thư mục không có agent/render/assembly, data model cũ, ràng buộc "global Python, no venv" trái `run.sh` tạo `.venv`, còn nhắc Pake. Ngược lại các con số 36 template, 263 test, 36 MCP tool khớp code khi đếm tĩnh.
10. **Frontend store phình và tự chứa logic lõi:** `composerStore.ts` 1.134 dòng (template, history undo/redo, hình học), `projectStore.ts` tự merge ảnh từ localStorage persist rồi ghi ngược server (`projectStore.ts:107-147`) — thêm một nguồn sự thật phụ ngoài project JSON. `openai` package có trong requirements nhưng client tự gọi httpx; `thinking` config được lưu/truyền nhưng không thấy dùng trong payload chat (`openai_client.py:36-65`) — dấu vết tính năng dở dang.

## 5. Điểm số

**7,2/10 — kiến trúc lõi pipeline.**

- Cộng điểm: pipeline end-to-end thật và khép kín; agent-first với dry-run/preview/QC; assembly+render deterministic, tách LLM; asset/provenance/jobs tử tế; vỏ MCP/CLI mỏng; optional deps cô lập; local-first đơn giản, dễ sao lưu.
- Trừ điểm: schema lõi không typed/không version; ghi đè snapshot không chống lost-update; god module + import vòng; dual API/renderer/template; khoá SwarmUI; MCP/CLI phủ thiếu so với tuyên bố; một lỗi ngữ nghĩa append lọt qua test.
- Độ tin cậy: **cao** cho nhận định cấu trúc (đọc toàn văn module lõi, đếm endpoint/tool/test/template tĩnh); **trung bình** cho hành vi runtime (không chạy server/test, không có SwarmUI/LLM thật; lỗi append và lost-update suy ra từ đọc code, chưa tái hiện bằng chạy thử).

## 6. Đáng học / không nên học

Đáng học:

- **Một project JSON làm hợp đồng chung** cho UI + agent + MCP/CLI, ảnh tách thành asset file có metadata/provenance, PNG tự mang recipe.
- **Dry-run dùng chung code path** cho generate/build/plan (`_prepare_generation` → plan và thật), preview PNG cho QC bằng mắt, warnings thay vì tự sửa lặng lẽ trong assembly.
- **Tách khâu deterministic (assembly/render/export) khỏi khâu xác suất (LLM/SwarmUI)**; renderer nhận resolver callable, export streaming theo sink.
- **Tiêm prompt có thứ tự cố định** style → location → shot → composition → character, phân biệt bible (chỉ cho LLM) với prompt block (cho ảnh).
- **Vỏ điều khiển mỏng:** MCP/CLI chỉ map 1:1 sang HTTP; skill/SOP tách khỏi code.
- **Jobs local trung thực:** cancel/retry/lịch sử, nói rõ giới hạn restart thay vì giả vờ bền vững.

Không nên học (nếu lấy lõi làm nền, sửa trước):

- Schema `Dict[str, Any]` không version cho dữ liệu lõi; patch tự do không validate.
- Autosave/ghi đè toàn bộ snapshot không revision; ghi file không atomic.
- God module API chứa domain logic + lazy import vòng giữa các module API; domain import ngược tầng API.
- Duy trì song song hai API/renderer/bộ template "legacy fallback" vô thời hạn.
- Hard-code một provider ảnh (SwarmUI) xuyên settings/request/client thay vì interface adapter; singleton mutable cấu hình theo request.
- Tuyên bố docs vượt độ phủ thật (MCP "full workflow", "42 REST endpoints") và để `SPEC.md` cũ nằm cạnh README mới.

## 7. Kết luận ngắn

TT_AutoManga có lõi pipeline thật, khép kín và đặc biệt mạnh ở tư duy agent-first + assembly/render deterministic + provenance. Điểm yếu không nằm ở thiếu tính năng mà ở **hợp đồng dữ liệu và ranh giới module**: project JSON chưa typed/versioned, `api/agent.py` ôm quá nhiều vai, và lớp legacy UI vẫn song hành. Lấy làm nền thì nên giữ luồng + assembly/render/asset model, nhưng dựng lại schema, tầng service và cơ chế ghi an toàn trước khi mở rộng.
