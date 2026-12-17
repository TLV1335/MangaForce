# Audit TT_AutoManga — Góc 9: UX/DX, tài liệu, onboarding, đóng gói

- **Đối tượng:** `TT_AutoManga` tại `master@5f4bfb753e4239ac1d0711327002d7b6dbe59f95` (theo nhiệm vụ giao).
- **Phương pháp:** audit tĩnh, chỉ đọc text. Không chạy code/install/server, không dùng git, không sửa repo, không đọc MangaForce. Mọi nhận định về hành vi runtime đều suy từ code/docs và được ghi rõ là suy luận tĩnh.
- **Điểm tổng: 7,5/10** — độ tin cậy **trung bình-cao** cho docs/cấu trúc/đóng gói (đọc trực tiếp), **trung bình** cho cảm nhận UX thực tế (không chạy thử UI, không đo thời gian cài thật).

## 1. Phạm vi / file đã soi

**Tài liệu & đóng gói:** `README.md` (254 dòng), `README.zh-CN.md` (191), `docs/USER_GUIDE.md` (69, chỉ tiếng Trung), `AGENTS.md` (414), `skills/manga-maker/SKILL.md` (367), `SPEC.md` (502), `frontend/README.md`, `docs/frontend-design-language.md` (đầu file), danh mục `docs/` (audit/plan nội bộ, screenshots, video), `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.gitignore`, `run.bat` (155), `run.sh` (54), `build.bat`, `start-swarmui.bat`, `.github/workflows/ci.yml`, `backend/requirements*.txt` (4 file), `frontend/package.json`.

**Code liên quan UX/DX:** `backend/core/config.py`, `backend/main.py`, `backend/examples.py`, `backend/doctor.py`, `backend/agent_cli.py`, `backend/mcp_server.py`, `backend/mcp_tools.py` (đầu), `backend/api/settings.py`, `backend/api/agent.py` (thông điệp lỗi + đếm route), `frontend/src/App.tsx`, `store/projectStore.ts`, `i18n/index.ts`, `hooks/useTranslation.ts`, `components/{layout/Sidebar,onboarding/OnboardingPanel,help/HelpDrawer,settings/SettingsTab,showcase/ShowcaseTab,storyboard/StoryboardTab,Toast,ErrorBoundary}.tsx`, `frontend/vite.config.ts`, `frontend/index.html`, `backend/tests/test_docs_consistency.py`. Đếm tĩnh: 42 route trong `backend/api/agent.py`, 100 route toàn backend, 35 `_tool(...)` + 1 `render_page_preview` = 36 MCP tool, 263 `def test_` backend, 36 template builtin trong `backend/composer_builtins.py`, ví dụ mẫu 19 panel / 9 trang.

## 2. Hành trình người dùng / agent (số bước tới trang đầu tiên)

### 2.1 Người dùng mới, chỉ xem truyện mẫu (không GPU)
1. Cài sẵn Python 3.10+ **và** Node 22+ (điều kiện tiên quyết, README.md:132) → clone → `./run.sh` hoặc `run.bat` (README.md:137). Lần đầu script tự tạo `.venv`, cài backend deps, `npm ci` + build UI.
2. **Tự mở trình duyệt** tới `http://localhost:5180` — script không tự mở ở lần chạy đầu (run.sh:54 chỉ `exec` server; run.bat:25-26 chỉ mở UI khi server *đã* chạy sẵn).
3. Màn hình đầu là tab **Storyboard trống** (`activeTab: 'storyboard'`, `currentProject: null` — frontend/src/store/projectStore.ts:90,93), kèm panel onboarding liệt kê các mục chưa sẵn sàng. Truyện mẫu đã được seed vào data (backend/examples.py) nhưng **không tự nạp, không tự mở**.
4. Phải tự đoán bấm icon Showcase (sidebar chỉ có icon + tooltip — frontend/src/components/layout/Sidebar.tsx) → mở truyện mẫu → xem/composer/export.

→ Thực tế khoảng **6–8 thao tác + 2 lần cài runtime** để *thấy* trang mẫu đầu tiên, trái với tuyên bố “You land on a finished comic” (README.md:150) / “首次打开就能看到成品” (README.zh-CN.md:115). Seed ví dụ là ý tưởng rất tốt, nhưng bước cuối (đưa người dùng tới nó) bị thiếu.

### 2.2 Người dùng tạo truyện của mình có sinh ảnh
Ngoài các bước trên: tự cài **SwarmUI** (repo không đóng gói, không hướng dẫn cài, không link tải, không gợi ý model đầu tiên — chỉ có `start-swarmui.bat` giả định đã cài và README.md:155-159 nói địa chỉ mặc định), tải model ảnh, chạy SwarmUI, vào Settings điền LLM endpoint/key/model + test connection, rồi Storyboard → Prompt Lab → Assets (Generate All) → Composer (template/Auto Pages) → Export. Đây là hành trình **nhiều giờ và nhiều điểm gãy ngoài repo**; tài liệu nói rõ phần nào không cần SwarmUI (phân cảnh/xếp trang/export) là điểm cộng lớn, nhưng “cài SwarmUI + chọn model” — bước khó nhất với người mới — hoàn toàn nằm ngoài tài liệu. Không có chế độ demo sinh ảnh giả/offline để thử trọn pipeline.

Đường không-GPU vẫn đi được: viết panel tay, upload ảnh ở Assets, xếp trang, export. USER_GUIDE §3 tóm 5 bước này khá gọn.

### 2.3 Agent
Ba lớp truy cập cùng một API: MCP (36 tool, `render_page_preview` trả ảnh để agent tự QC), HTTP (`AGENTS.md` golden path copy-paste, OpenAPI), CLI (`python -m backend.agent_cli --help`, 20 subcommand), cộng skill `skills/manga-maker/SKILL.md` chứa cả SOP lẫn “nghề” làm truyện (reader test, grammar phân cảnh, kỷ luật chữ). Đây là DX cho agent thuộc loại tốt nhất trong các repo cùng cỡ: tool description tự chứa hợp đồng, có `dry_run` xem prompt trước khi tốn GPU, job poll/cancel/retry, lỗi 400 nêu rõ giá trị hợp lệ.
Ma sát còn lại: agent phải tự khởi động backend trước (MCP không tự spawn backend; health tool chỉ báo phải chạy `python -m backend.main 5180`), phải cài thêm `requirements-mcp.txt` và tự sửa `cwd`/`PYTHONPATH` trong JSON đăng ký MCP (README.md:182-196), golden path trong AGENTS.md vẫn cần thay tay `JOB_ID`/`<PAGE_ID>`/`<EL_ID>`. Không có một lệnh “demo một phát” cho agent.

## 3. Điểm mạnh

1. **Agent-first thật, không phải khẩu hiệu.** 36 MCP tool / 42 agent endpoint / CLI / skill khớp nhau; số liệu quảng bá kiểm chứng tĩnh đều đúng: 36 tool (backend/mcp_server.py), 42 endpoint agent, 263 test backend, 36 template. Có cả test chống trôi tài liệu: `backend/tests/test_docs_consistency.py` bắt mọi đường dẫn repo được nhắc trong SKILL/AGENTS/USER_GUIDE phải tồn tại — hiếm và đáng học.
2. **Onboarding có “doctor” dùng chung ba nơi:** `python -m backend.doctor`, `GET /api/agent/doctor`, panel trong UI (backend/doctor.py; frontend/src/components/onboarding/OnboardingPanel.tsx). Doctor chỉ đọc, mỗi mục kèm lệnh sửa cụ thể, phân biệt rõ “không có SwarmUI vẫn làm được gì”. Probe LLM trả HTTP 200 `{connected:false,error}` thay vì 500 (backend/api/settings.py, `test_llm`) — degraded-mode UX đúng chuẩn; key được mask khi GET và không bị ghi đè bởi bản mask echo lại.
3. **Launcher Windows chăm chút hiếm thấy:** `run.bat` tránh bẫy WindowsApps alias, dò nhiều interpreter, phát hiện cổng bị chiếm bởi chương trình khác và gợi ý `run.bat 5181`, giữ file thuần ASCII để cmd không parse lỗi; `start-swarmui.bat` tự dò `SWARMUI_DIR` và xoá biến proxy phá loopback. `run.sh` tương đương phía Unix (tự bootstrap `.venv` + build UI lần đầu).
4. **Seed truyện mẫu 9 trang** vào data trống (backend/examples.py) + ảnh chụp/video demo trong README: người mới có vật thật để mổ xẻ, export thử không cần GPU.
5. **Tài liệu song ngữ Anh–Trung ở README** với cấu trúc gần như song song, cùng số liệu, cùng quick start; UI có i18n en/zh đầy đủ các mục chính (frontend/src/i18n/index.ts, 671 dòng), help drawer trong app song ngữ, USER_GUIDE tiếng Trung ngắn mà đủ (cài đặt, 5 bước, FAQ, vị trí dữ liệu).
6. **Frontend có các chi tiết UX trưởng thành:** ErrorBoundary giữ sidebar sống và có lối thoát reset tab đã persist; toast thay `alert()`; lỗi inline có hướng xử lý (Storyboard/Prompt Lab); empty state ở hầu hết tab; dark theme theo OS + chống flash; `focus-visible`, `prefers-reduced-motion`, responsive breakpoints; confirm trước khi xoá; preview = render export (WYSIWYG).
7. **Cấu hình tập trung, dễ sao lưu:** một `data/settings.json` (gitignored), dữ liệu project là JSON thuần sửa tay được, preset SwarmUI/LLM, test-connection + probe vision ngay trong Settings. Requirements tách lớp rõ: core / mcp / inference / dev, mỗi file có comment giải thích khi nào cần.
8. **CI khớp tài liệu:** `.github/workflows/ci.yml` chạy đúng những gì README hứa (pytest backend, smoke MCP, lint + test + build frontend, Node 22, Python 3.10).

## 4. Điểm yếu / sai lầm (kèm mức nghiêm trọng + bằng chứng)

### Cao
1. **Docker là đường cụt cho sinh ảnh/LLM local mà tài liệu không cảnh báo.** `docker compose up --build` được giới thiệu ngang hàng với run script (README.md:144-148), nhưng trong container, địa chỉ mặc định `127.0.0.1:7801` (SwarmUI) và LLM local (vd Ollama `127.0.0.1:11434` mà README gợi ý) đều trỏ vào chính container. Không một dòng nào nhắc `host.docker.internal` hay việc phải sửa địa chỉ trong Settings. Người dùng chọn Docker vì “không muốn động vào máy” sẽ kẹt ở bước sinh ảnh mà không hiểu vì sao. Đồng thời compose publish `5180:5180` trên mọi interface + `AUTOMANGA_HOST=0.0.0.0` (docker-compose.yml:4-9, Dockerfile:29) trong khi API không có auth — không có cảnh báo “chỉ dùng mạng tin cậy / đừng expose ra internet”.
2. **“Mở lên thấy truyện mẫu” không đúng như code.** Seed có thật, nhưng UI mở ở Storyboard trống, project mẫu không được nạp (projectStore.ts:90,93; App.tsx không có logic auto-load). Cộng với việc launcher lần đầu không mở trình duyệt, ấn tượng đầu tiên là một form trống + checklist cảnh báo — ngược hẳn lời hứa marketing ở README.md:150 và README.zh-CN.md:115.
3. **Onboarding/doctor chỉ đường tới cấu hình không tồn tại trong UI.** Panel và doctor đều bảo “vào Settings trỏ `tagger.model_dirs`…” (OnboardingPanel.tsx:28; backend/doctor.py:169), nhưng `SettingsTab.tsx` (1012 dòng) **không có trường tagger nào** — API có hỗ trợ (`backend/api/settings.py:53,173-174`) nhưng UI không expose. Người dùng bấm nút, tới Settings, rồi không biết làm gì tiếp. USER_GUIDE còn nói sai mặc định: “`tagger.model_dirs` mặc định trỏ tới thư mục kohya_ss” (docs/USER_GUIDE.md:25) trong khi code mặc định `[]` (backend/core/config.py:83).

### Trung bình
4. **Launcher không bao giờ cập nhật.** Cả run.sh:38 và run.bat chỉ build UI khi `frontend/dist/index.html` *chưa tồn tại*, và chỉ cài deps khi bootstrap lần đầu. Sau `git pull`, người dùng chạy lại sẽ được phục vụ UI cũ + deps cũ một cách lặng lẽ — lỗi “sao tính năng mới không thấy” rất khó chẩn đoán. Tài liệu cũng không có mục “cập nhật”.
5. **Nhận diện môi trường của launcher còn hở.** run.sh/run.bat chỉ kiểm tra `import fastapi, uvicorn` để chọn interpreter — máy có sẵn hai gói đó nhưng thiếu pillow/reportlab/openai, hoặc Python <3.10, hoặc Node <22 (chỉ kiểm tra có `npm`) sẽ qua vòng gửi xe rồi crash muộn với traceback khó hiểu. `.venv` tồn tại nhưng hỏng/dở dang cũng được dùng luôn.
6. **Panel onboarding gây nhiễu và tự triệt tiêu.** (a) Mọi check fail đều hiện, kể cả tuỳ chọn (onnxruntime, tagger, LLM, SwarmUI) — lần đầu mở app người dùng thấy 3–4 cảnh báo dù chưa cần tới; doctor cũng gộp tuỳ chọn vào `all_ok` nên “体检” gần như không bao giờ xanh. (b) Nút hành động cho mục không có `tab` (SwarmUI, onnxruntime) bấm vào **không làm gì** (OnboardingPanel.tsx:85 chỉ xử lý khi có tab). (c) Trường `fix` của doctor không được hiển thị, chỉ hiện `detail`. (d) Dismiss là vĩnh viễn qua localStorage (OnboardingPanel.tsx:22,60) dù comment nói “for the session”; đóng một lần là mất luôn nhắc việc, không có chỗ mở lại.
7. **Settings báo “Saved!” kể cả khi lưu thất bại.** `handleSave` không kiểm tra `response.ok`, cứ await xong là hiện thành công (SettingsTab.tsx:60-76); reset/load cũng chỉ `console.error`. Mẫu này lặp lại nhiều nơi: Showcase/Assets/Composer nuốt lỗi vào console (vd ShowcaseTab.tsx:33-34,65-66,171-172; AssetTab.tsx:302-358) — người dùng bấm xoá/tạo/export, không thấy gì xảy ra, không biết vì sao. Ngược lại vài chỗ làm rất tốt (Storyboard, Prompt Lab, ConsistencyQc) nên trải nghiệm lỗi không đồng đều.
8. **Song ngữ chưa trọn.** USER_GUIDE chỉ có tiếng Trung; AGENTS.md/SKILL.md chỉ tiếng Anh; README tiếng Trung thiếu mục Tour ảnh, Configuration và Project Structure so với bản Anh (191 vs 254 dòng) nhưng lại có cảnh báo không commit `data/` mà bản Anh thiếu. Trong UI, SettingsTab còn ~44 chuỗi tiếng Anh hardcode (label “API Endpoint”, “Reset to Defaults”, confirm xoá/reset…) bất kể chọn zh; một chuỗi tiếng Trung lọt vào bộ `en` (i18n/index.ts:31); confirm xoá ở Assets/Showcase/Settings là tiếng Anh cứng. Ngôn ngữ mặc định luôn `en`, không theo locale trình duyệt — người dùng Trung mở lần đầu vẫn thấy tiếng Anh.
9. **Cấu hình thiếu đường cho người vận hành.** Không có `.env.example`; biến môi trường chỉ có `AUTOMANGA_HOST`, `AUTOMANGA_URL`, `SWARMUI_DIR` và không được liệt kê tập trung ở đâu. API key lưu plaintext trong `data/settings.json` (đã gitignore + mask khi trả về — chấp nhận được cho app local, nhưng tài liệu không nói rõ để người dùng tự bảo vệ thư mục data). Mặc định endpoint OpenAI + model `gpt-4o-mini` + key rỗng khiến doctor luôn báo LLM chưa sẵn sàng dù người dùng định dùng local.
10. **Đóng gói desktop là đồ thừa gây nhiễu.** `build.bat` (Pake) không được nhắc trong README/USER_GUIDE, comment còn ghi sai cổng 8080 (build.bat:24) trong khi code dùng 5180; SPEC.md mô tả app như “WebView Desktop App” (SPEC.md:6) và `frontend/README.md` vẫn là template Vite nguyên bản — người mới đọc nhầm sẽ hiểu sai kiến trúc. `docs/` trộn lẫn audit/plan nội bộ (728+222+336 dòng) với tài liệu người dùng, không có index phân loại.

### Thấp
11. Sidebar chỉ icon, nhãn nằm trong tooltip — người mới phải hover từng icon để học 7 tab; nút nav không có `aria-label` riêng (dựa vào text tooltip). Thứ tự tab đúng pipeline nhưng không có chỉ dấu tiến độ “đang ở bước mấy / project thiếu gì” trên sidebar.
12. `frontend/package.json` version `0.0.0`, backend `version="1.0.0"`, README nhắc release v0.2.0 — ba số phiên bản không khớp, khó báo lỗi/khó biết đang chạy bản nào; UI cũng không hiện version.
13. Dockerfile copy cả `backend/tests` vào image runtime, chạy root, không healthcheck; `.dockerignore` loại `skills/` nên trong container không có skill (hợp lý nhưng không được nói rõ). `docs/frontend-design-language.md` đã trôi: ghi React 18 (thực tế 19) và đường dẫn `frontend/src/assets/globals.css` không tồn tại (thực tế `frontend/src/styles/globals.css`).
14. CLI thiếu vài thao tác agent hay cần (list templates/models, plan-pages, cover, settings, storyboard) so với MCP/API — AGENTS.md §8 nói “mỗi lệnh map 1:1” nhưng thực tế CLI là tập con; lỗi CLI in nguyên dict Python thay vì JSON/detail gọn.

## 5. Chấm điểm theo trục

| Trục | Điểm | Lý do chính |
|---|---:|---|
| DX cho agent (API/CLI/MCP/skill) | 9,0 | Bốn lớp truy cập khớp nhau, dry-run, preview trả ảnh, lỗi 400 tự giải thích, skill chứa nghề thật |
| Tài liệu (độ khớp code) | 8,0 | Số liệu quảng bá đúng hết; trừ điểm vì USER_GUIDE sai mặc định tagger, SPEC/frontend README trôi, README song ngữ lệch mục |
| Onboarding người dùng | 6,5 | Doctor + seed mẫu + help drawer tốt, nhưng landing trống, SwarmUI ngoài tài liệu, nút onboarding dẫn vào ngõ cụt |
| Đóng gói/triển khai | 6,5 | Launcher hai OS chăm chút; Docker thiếu hướng dẫn host-gateway + cảnh báo expose; không có cơ chế update |
| UX frontend | 7,5 | Pipeline rõ, WYSIWYG, error boundary/toast/empty state; trừ sidebar icon-only, lỗi nuốt vào console, i18n sót |
| Thông điệp lỗi | 7,0 | Backend lỗi giàu ngữ cảnh; frontend không đồng đều, Settings báo thành công giả |
| **Tổng** | **7,5** | Mạnh rõ rệt phía agent, trung bình-khá phía người dùng cuối |

Độ tin cậy: cao ở các phát hiện có bằng chứng file:dòng và đếm tĩnh; trung bình ở ước lượng số bước/thời gian vì không chạy thử cài đặt thật trên Windows/macOS/Docker.

## 6. Đáng học / không nên học

**Đáng học:**
- Coi agent là người dùng hạng nhất: cùng một API cho UI và agent, MCP tool description tự chứa hợp đồng, `render_page_preview` trả ảnh để agent tự QC, `dry_run` trước khi tốn tài nguyên.
- Doctor dùng chung cho CLI/API/UI, chỉ đọc, mỗi lỗi kèm lệnh sửa và nói rõ phần nào vẫn dùng được khi thiếu thành phần tuỳ chọn.
- Seed dữ liệu mẫu thật vào lần chạy đầu; test tự động chống tài liệu trôi (đường dẫn trong docs phải tồn tại).
- Launcher tôn trọng bẫy nền tảng thật (WindowsApps alias, proxy phá loopback, cổng bị chiếm) thay vì script mẫu.
- Probe dịch vụ ngoài trả kết quả cấu trúc thay vì 500; mask secret và chống ghi đè bởi bản mask.
- Skill tách “cơ chế” khỏi “nghề”: quy tắc chất lượng đầu ra nằm cạnh hướng dẫn gọi API.

**Không nên học:**
- Hứa “mở lên là thấy thành phẩm” khi code mở ở màn hình trống; marketing đi trước một bước so với sản phẩm.
- Giới thiệu Docker ngang hàng mà không xử lý địa chỉ dịch vụ local trong container và không cảnh báo expose cổng không auth.
- Chỉ đường cấu hình trong UI cho thứ UI không có; tài liệu nói mặc định khác code.
- Launcher chỉ cài/build lần đầu, không có đường cập nhật — biến `git pull` thành nguồn lỗi lặng.
- Nuốt lỗi vào `console.error` và báo thành công không kiểm tra `response.ok`.
- Để tài liệu nội bộ/audit/template cũ (SPEC, frontend README, build.bat Pake) nằm lẫn với tài liệu người dùng mà không đánh dấu trạng thái.
