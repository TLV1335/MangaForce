# Audit TT_AutoManga — Góc 8: Chất lượng code, maintainability, test, CI

- **Đối tượng:** `~/workspace/mangaforce-audit/repos/TT_AutoManga` (master@5f4bfb753e4239ac1d0711327002d7b6dbe59f95 theo đề bài). Chỉ soi TT_AutoManga, không đọc MangaForce.
- **Phương pháp:** audit tĩnh, chỉ đọc text + `wc`/`grep`/đếm AST. Không chạy code/test/lint, không install, không git, không sửa repo. Mọi con số độ phủ dưới đây là suy từ số dòng/số test/ánh xạ import, **không phải coverage đo thật**.
- **Điểm tổng: 6,5/10** (độ tin cậy: cao về kích thước/cấu trúc/CI; trung bình về độ phủ thực tế vì không chạy test/coverage).

## 1. Phạm vi và kích thước (wc -l)

| Vùng | Số dòng | Ghi chú |
|---|---:|---|
| Backend Python (không test) | 8.765 | 44 file `.py` |
| Backend tests | 5.563 | 31 file `test_*.py` + `_fixtures.py`, **265** hàm `test_*`, ~830 `assert` |
| Frontend TS/TSX | 10.614 | gồm 62 dòng test duy nhất |
| Frontend CSS | 2.595 | `composer.css` 1.540 + `globals.css` 870 + `App.css` 184 |
| CI | 47 | `.github/workflows/ci.yml` |

Module lớn nhất:

- Backend: `backend/api/agent.py` **1.664** (19% toàn bộ backend, gấp ~3,9 lần module lớn thứ hai `backend/mcp_tools.py` 429), rồi `tagger.py` 372, `api/settings.py` 303, `api/archive.py` 292, `composer_builtins.py` 273, `assembly.py` 269. Phần còn lại phần lớn 50–270 dòng — phân rã khá đều, trừ một "god module".
- Frontend: `store/composerStore.ts` **1.134**, `components/composer/ComposerTab.tsx` 1.063, `settings/SettingsTab.tsx` 1.012, `assets/AssetTab.tsx` 952, `composer/Canvas.tsx` 794, `composer/PropertiesPanel.tsx` 683, `i18n/index.ts` 671, `prompt/PromptLabTab.tsx` 648. Tức 8 file >600 dòng chiếm phần lớn logic UI.
- Hàm Python dài ≥60 dòng: chỉ 15/357 hàm; dài nhất `agent_cli.py:60 main` 157 dòng, `core/swarmui_client.py:117 generate_image` 141, `api/characters.py:87 extract_appearance` 111, `api/agent.py:521 _do_generate` 111. Không có hàm quái vật kiểu 400+ dòng.

File đã soi kỹ: toàn bộ cây thư mục; `ci.yml`, `frontend/package.json`, `tsconfig*.json`, `eslint.config.js`, `vite.config.ts`, `backend/requirements*.txt`; cấu trúc `api/agent.py`, `store/composerStore.ts`, `types/index.ts`; cặp render `frontend/.../pageRenderer.ts` (391) + test của nó, `backend/render/{renderer,bubbles,vtext,pagelayout,export_service}.py`, `Canvas.tsx`/`composer.css` (phần bubble); `composer_builtins.py` đối chiếu `composerStore.ts`; danh sách test backend + mẫu `test_e2e_agent.py`, `test_docs_consistency.py`, `test_builtins.py`, `_fixtures.py`; đếm `any`/`ts-ignore`/`eslint-disable`/`console.*`/`except Exception`/`Dict[str, Any]`/annotation bằng grep+AST.

## 2. Hiện trạng

Kiến trúc hai tầng rõ: FastAPI (`backend/main.py` mount 13 router, `main.py:128-140`) + React 19/Vite/Zustand. Backend tách `api/`, `core/`, `render/`, `storage/`; render server-side (Pillow) là bản port có chủ đích từ render frontend (Canvas 2D), và editor sống lại render bằng DOM/CSS — tức **cùng một ngữ nghĩa trang truyện được cài ba lần**. Test backend dày và chạy trong CI cùng lint/test/build frontend; nhưng test frontend gần như không có, và backend không có lint/typecheck/coverage trong CI.

## 3. Điểm mạnh

1. **Test backend là điểm sáng thật sự.** 5.563 dòng test / 8.765 dòng code (tỉ lệ 0,63), 265 test, phủ đúng vùng lõi: render (`test_renderer.py` 218 dòng/14 test: clip corners, alpha composite, bubble dọc, scale, rotation), `vtext` (141/12), `pagelayout` (159/14), assembly, jobs, export streaming, security regression (192/14), bible injection, MCP tools, tagger (527/22, fake ONNX session thay vì cần runtime thật — ghi rõ trong `requirements-dev.txt`). Có test e2e golden path thật (`test_e2e_agent.py:1-7`: project → panels → batch jobs → assembly → preview → export, mock SwarmUI, storage redirect tmp). Chỉ 3 module không được nhắc tên trong test: `agent_cli`, `mcp_server` (có smoke riêng trong CI), `api/character_templates`.
2. **Kỷ luật parity khi buộc phải trùng lặp.** Docstring ghi rõ nguồn port và checklist ngữ nghĩa: `backend/render/renderer.py:1-11`, `backend/render/bubbles.py:1-12` (kể cả quirk tail top/bottom và giới hạn italic), `pageRenderer.ts:295` "must mirror backend/render/vtext.py". Có test ghim drift: `test_builtins.py:26-42` parse cả file frontend để so tập id template; `test_docs_consistency.py` ghim đường dẫn trong tài liệu agent phải tồn tại (bài học từ sự cố thật, ghi trong docstring); `test_vtext.py:86 test_make_bubble_metrics_match_vtext`.
3. **Type safety frontend nghiêm túc.** `tsconfig.app.json`: `strict`, `noUnusedLocals`, `noUnusedParameters`, `verbatimModuleSyntax`, `erasableSyntaxOnly`. Grep toàn `frontend/src`: **0** `any`, **0** `@ts-ignore/@ts-expect-error`, **0** `eslint-disable`. `types/index.ts` (345 dòng) dùng discriminated union cho element (`types/index.ts:208` `ComposerElement = ImageSlotElement | ImageElement | ...`). Build chạy `tsc -b && vite build` (`package.json`) nên type error chặn được ở CI.
4. **Backend annotation khá, validation có lớp.** AST: 316/357 hàm (89%) annotate đủ tham số, 213/357 (60%) có return annotation. 55 class `BaseModel` Pydantic, 97 route `@router.*`. Không có bare `except:` (0), không TODO/FIXME/HACK nào trong code (0) — nợ kỹ thuật được ghi thành comment giải thích thay vì TODO treo.
5. **CI có thật và đúng trọng tâm tối thiểu.** `.github/workflows/ci.yml`: hai job song song; backend cài đủ requirements + dev + mcp, chạy `pytest backend/tests -q` và smoke import MCP server đếm tool; frontend `npm ci` (lockfile có, 131K) → lint → vitest → build, Node 22, Python 3.10 (đúng mức tối thiểu khai trong README/doctor, nên bắt được lỗi dùng syntax mới). Requirements chính pin cứng `==` cả 8 gói (`backend/requirements.txt:1-8`); dependency tùy chọn tách file riêng (mcp/inference) kèm giải thích.
6. **Comment/docstring chất lượng cao, giải thích "vì sao".** Ví dụ `_cleanup_orphan_assets` (`main.py:18-…`) nêu luật an toàn "không chứng minh được orphan thì không xoá"; `bubbles.py:156-…` ghi `_text_layout` là single source of truth cho cả fit-check lẫn vẽ. Đây là thứ giúp người/agent sau sửa không phá invariant.

## 4. Điểm yếu / sai lầm

### 4.1 [Cao] Render trang truyện cài ba lần, parity dựa vào kỷ luật thủ công

Cùng ngữ nghĩa bubble/text dọc/cover-crop tồn tại ở: (a) editor DOM/CSS — `Canvas.tsx:552-584`, `composer.css:437-534` (kể cả `clip-path: polygon(...)` 24 điểm cho shout ở `composer.css:473`, `writing-mode: vertical-rl` ở `:432,:530`); (b) Canvas 2D frontend — `pageRenderer.ts` 391 dòng (`drawBubbleEl:162`, `drawShoutShape:217` 12 gai, `drawTail:264`, `layoutVertical:312`, `wrapText:373`); (c) Pillow backend — `render/renderer.py` 202 + `render/bubbles.py` 261 + `render/vtext.py` 105 (`draw_bubble:64`, shout 12 gai `bubbles.py:112-…`, `_wrap_text:44` "mirroring pageRenderer.ts"). Hằng số nhân bản nguyên văn: `VCHAR_ADV=1.06/VCOL_ADV=1.14` ở `pageRenderer.ts:296-297` và `CHAR_ADV/COL_ADV` ở `vtext.py:19-20`, lại được nhắc lần ba trong comment `assembly.py:197`. Bảng dấu câu dọc cũng hai bản (`pageRenderer.ts:299-310` vs `vtext.py:56-…`).

Hệ quả: sửa một hành vi render phải sửa 2–3 nơi và tự nhớ; test parity hiện có chỉ ghim vài điểm (id template, metric bubble, vài pixel-check trong `test_renderer.py`), không có golden-image diff FE↔BE. Đây là nợ cấu trúc lớn nhất của repo — dù được quản lý tốt hơn trung bình nhờ docstring parity (mục 3.2), nó vẫn là nơi drift sẽ xảy ra đầu tiên. Đáng chú ý: cả hai đường export frontend (Canvas `ComposerTab.tsx:502,540`, `ShowcaseTab.tsx:95,140`) và backend (`ComposerTab.tsx:488,526` gọi `/api/render/*`) cùng sống, nên không thể nói một bản là dead code — người dùng thật sự nhận hai kết quả render có thể lệch nhau.

### 4.2 [Cao] Test frontend gần như bằng không ở vùng lõi

Toàn frontend 10.614 dòng TS/TSX chỉ có **một** file test: `pageRenderer.test.ts` 62 dòng, 6 test — 5 test cho `wrapText`, 1 test `renderPageToImage` mà chính nó thừa nhận chỉ kiểm "resolves to a string, never rejects" vì jsdom không có canvas (`pageRenderer.test.ts:55-61`). Không test nào cho `composerStore.ts` (1.134 dòng chứa logic hình học lõi: `splitFrame`, `createSplitPair`, `autoGap`, `snapFramesToEdge`, undo/redo — interface ở `composerStore.ts:238-344`), không test component, không test store project, không test i18n. CI chạy `npm run test` nên có vẻ xanh, nhưng độ phủ thực chất ~0,6% theo dòng. Logic dễ vỡ nhất phía frontend (hình học frame, history) hoàn toàn không có lưới an toàn, trong khi backend tương đương (`pagelayout`, `assembly`) được test kỹ — bất đối xứng rõ.

### 4.3 [Trung bình–Cao] God module backend `api/agent.py` (1.664 dòng)

Một file ôm: CRUD project/panels (`:130-220`), storyboard LLM (`:237`), pipeline generate + batch + jobs (`:402-756`), templates/thumbnails (`:756-897`), settings (`:898-1034`), build/rebuild/plan pages + cover (`:1039-1328`), element CRUD (`:1336-1434`), preview/upscale/doctor/QC (từ `:1439`). 43/144 hàm thiếu return annotation toàn backend nằm ở file này. Nó cũng giữ state module-level (`_resolver:39`, `EXPORTS_DIR=None` cache lười `:41`, `_background_tasks:673`) khiến test phải monkeypatch từng singleton ở từng module import nó (thấy rõ trong fixture `test_e2e_agent.py:33-55`: patch `asset_store`/`_resolver`/`EXPORTS_DIR` ở 3 module). File này là điểm nghẽn merge/review và là nơi trách nhiệm API + orchestration + validation trộn lẫn; các router khác chỉ 50–303 dòng nên sự lệch này là do tăng trưởng dồn vào "agent API" chứ không phải phong cách chung.

### 4.4 [Trung bình] Component frontend phình, không có lớp API client

`ComposerTab.tsx` 1.063 dòng với 16 `useState`, 8 `useEffect`, 11 `fetch(`; `AssetTab.tsx` 952 dòng/12 fetch; `SettingsTab.tsx` 1.012; `PromptLabTab.tsx` 648 dòng/15 `useState`. Toàn frontend có **57 lời gọi `fetch(` rải ở 15 file**, URL `/api/...` viết tay từng nơi, không có module client dùng chung (không thấy file `api.ts`/service nào trong `frontend/src`), nên xử lý lỗi/header/parse lặp lại và đổi endpoint phải grep toàn cục. Kèm theo 190 `style={{...}}` inline (riêng `CharacterTab.tsx` 60) trộn với 2.595 dòng CSS — hai hệ style song song. `console.*` còn 43 chỗ trong code production (13 ở `composerStore.ts`), không qua logger.

### 4.5 [Trung bình] Type safety backend dừng ở biên: dict thô ở lõi domain

Pydantic chỉ gác cổng vào; bên trong, project/page/element là `Dict[str, Any]`/`dict` trần: 159 lần xuất hiện `Dict[str, Any]`/`Any` (52 ở `mcp_tools.py`, 32 ở `api/agent.py`), 84 chữ ký `dict`/`List[dict]` trong `api/+render/+storage/`. Các hàm lõi nhất đều nhận dict không schema: `render_page(page: dict)` (`renderer.py:24`), `build_page(spec: dict, project: dict)` (`assembly.py:52`), `_do_generate(payload: Dict[str, Any])` (`agent.py:521`), endpoint nhận thẳng `updates: Dict[str, Any]` (`agent.py:171`, `characters.py:59`, `agent.py:1381,1404` — có `_validate_element_payload` thủ công ở `agent.py:1336` thay cho model). Hệ quả: schema element thực tế nằm rải trong code truy cập `.get(...)` hai phía FE/BE, đổi tên field không có compiler nào bắt phía Python; phía TS có union chặt (`types/index.ts:208`) nhưng không có cơ chế sinh/ghim schema chung (không OpenAPI codegen, không JSON Schema dùng chung). Cast phía FE cũng còn 67 chỗ `as <Type>` và 2 chỗ `as unknown as ComposerTemplate` (`composerStore.ts:462,489`) — dấu hiệu template backend trả về không khớp type frontend.

### 4.6 [Trung bình] CI thiếu lint/typecheck/coverage cho backend, một phiên bản Python

`ci.yml` không chạy ruff/flake8/mypy/pyright (cũng không có cấu hình nào trong repo: không `pyproject.toml`, `pytest.ini`, `conftest.py`, `.coveragerc`), không đo coverage nên test bị xoá/yếu đi không ai thấy, chỉ test Python 3.10 trong khi Dockerfile dùng 3.11 — không matrix. Không build Docker trong CI, không kiểm tra `run.sh`/`.bat`. Action pin theo major (`actions/checkout@v4`, `setup-python@v5`, `setup-node@v4`) chứ không pin SHA — chấp nhận được cho dự án nhỏ nhưng là điểm trừ supply-chain. Phía frontend lint dùng cấu hình recommended mặc định (`eslint.config.js`), chưa có rule cấm `console` hay import-order. Bù lại CI gọn, nhanh, và frontend có đủ lint+test+build — nên mức này là "thiếu lớp thứ hai" chứ không phải CI hình thức.

### 4.7 [Thấp–Trung bình] Template builtin nhân bản FE/BE, test parity chỉ ghim id

20 template đầu tồn tại hai bản: `composerStore.ts:69-232` (`genRows:25-61`) và `composer_builtins.py:36-102` (`gen_rows:14-31`, docstring `:1-8` thừa nhận "transcribed from frontend… The frontend keeps its own copy"). Backend còn thêm webtoon/dynamic/legacy (tổng 36 id) mà frontend không có, nên hai phía đã lệch tập tính năng một cách có chủ đích. Test ghim chỉ so **tập id** (`test_builtins.py:26-42`) và geometry của một template (`test_manga4_geometry:51`); sửa toạ độ một template ở một phía sẽ không bị bắt. Cùng mẫu với 4.1: nguồn sự thật kép được quản lý bằng test một phần.

### 4.8 [Thấp] Dead code và nợ legacy còn mang theo

- `frontend/src/App.css` 184 dòng không được import ở đâu (App import `styles/globals.css`, `App.tsx:16`); `frontend/src/index.css` 1 dòng comment "intentionally left empty" và cũng không được import (`main.tsx` không import CSS nào); `frontend/src/assets/{hero.png,react.svg,vite.svg}` không có tham chiếu — tàn dư scaffold Vite.
- Hệ layouts deprecated vẫn mount và phục vụ: `backend/api/layouts.py` 132 dòng (`_DEPRECATION:81-…`), `main.py:134` include router, frontend không gọi `/api/layouts` nữa (grep không thấy). Legacy template/transcription rải ở `composer_builtins.py:184-273`, `assembly.py:84`, `api/assets.py:119` ("thin proxy"), `render/resolve.py:20` (legacy absolute path). Mỗi thứ đều có lý do tương thích ngược và comment giải thích, nhưng chưa có mốc gỡ bỏ.
- Tên test theo sự kiện (`test_review_fixes_20261115.py`, `test_review_rework_20261115.py`, `test_m2.py`, `test_diag_legacy_templates.py`) làm khó tra cứu theo module khi sửa; 517 dòng test nằm trong hai file "review" thay vì file của module tương ứng. Không dùng `parametrize` (0 lần) dù nhiều test dạng bảng; fixture dùng chung chỉ có `_fixtures.py` 25 dòng (PNG data URL), còn lại mỗi file tự dựng client/monkeypatch (226 lần nhắc `monkeypatch`) — trùng lặp setup test đáng kể, và chính sự trùng lặp đó là triệu chứng của singleton module-level (4.3).
- `except Exception` 66 chỗ (8 ở `api/export.py`, 5 ở `api/project.py`, mỗi client 5): phần lớn có log/fallback hợp lý khi soi mẫu, nhưng mật độ cao + không lint nên khó phân biệt chỗ nuốt lỗi có chủ đích với chỗ che bug. `type: ignore`/`noqa` 47 chỗ, chủ yếu trong test.

## 5. Điểm và lý do

**6,5/10.** Tách theo vùng: backend code+test ~7,5 (phân rã tốt trừ một god module, test lõi dày, comment invariant tốt; trừ điểm dict-thô và thiếu typecheck/lint), frontend ~5 (type strict và không `any` là điểm cộng lớn, nhưng component phình, không API client, test ~0), CI ~6,5 (có thật, đúng việc tối thiểu, thiếu lớp lint/type/coverage backend và matrix), maintainability xuyên suốt bị kéo xuống bởi render ba bản + template hai bản — hai khoản nợ cấu trúc mà mọi thay đổi tính năng trang truyện đều phải trả lãi. Không thấp hơn vì nợ được *nhận diện và ghi lại* (parity docstring, test ghim drift, deprecation notice) chứ không phải nợ vô hình; không cao hơn vì lưới an toàn phía frontend và tính đơn nguồn sự thật của render là hai thứ một dự án ở quy mô ~19k dòng này lẽ ra đã phải có.

Độ tin cậy: **cao** cho kích thước, cấu trúc, CI, trùng lặp (đếm trực tiếp); **trung bình** cho nhận định độ phủ (suy từ số test/import, không chạy coverage theo ràng buộc audit tĩnh) và cho việc test có xanh hay không (không chạy).

## 6. Đáng học / không nên học

**Đáng học:**

- Test backend bám vùng lõi + e2e golden path với mock biên ngoài (SwarmUI/ONNX) và storage tmp — mẫu tốt cho pipeline nhiều bước.
- Khi buộc trùng lặp, viết parity checklist ngay trong docstring module đích (`renderer.py:1-11`, `bubbles.py:1-12`) và thêm test ghim drift rẻ tiền (so id, so metric, ghim đường dẫn tài liệu) — biến nợ vô hình thành nợ có biển báo.
- TS strict thật sự (0 `any`, 0 ts-ignore) + `tsc -b` trong build; pin cứng requirements; tách dependency tùy chọn kèm lý do; CI test đúng phiên bản Python tối thiểu đã khai.
- Comment giải thích invariant/lý do an toàn thay vì TODO treo (0 TODO/FIXME).

**Không nên học:**

- Để một router phình thành god module 1.664 dòng chứa cả orchestration; tách service layer sớm khi API thứ hai (MCP/CLI) xuất hiện — ở đây `mcp_tools.py` 429 dòng đã phải bọc lại logic nằm trong `api/agent.py`.
- Nhân bản ngữ nghĩa render/template qua FE/BE (ba bản render, hai bản template) mà chỉ ghim parity một phần; nếu cần cả hai phía, sinh từ một nguồn (schema/hằng số dùng chung) hoặc chọn một phía render duy nhất.
- Frontend không test ở store hình học lõi trong khi CI vẫn báo xanh nhờ 6 test util — cảm giác an toàn giả.
- `fetch` viết tay 57 chỗ không client chung; dict thô làm schema domain phía Python; giữ dead scaffold (`App.css`, assets Vite) và router deprecated không mốc gỡ.
