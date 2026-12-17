# Audit TT_AutoManga — Góc 7: Bảo mật, secret, an toàn đầu vào, license/quyền tái sử dụng

- **Đối tượng:** `TT_AutoManga` tại `master@5f4bfb753e4239ac1d0711327002d7b6dbe59f95` (theo thông tin giao việc).
- **Phạm vi:** chỉ repo này; không đọc MangaForce.
- **Phương pháp:** audit tĩnh, chỉ đọc text. Không chạy code/test, không cài đặt, không dùng git, không sửa repo, không thử khai thác. Mọi kết luận khai thác được dưới đây là suy luận từ luồng code, chưa kiểm chứng runtime.
- **Điểm tổng góc này: 6,0/10.** Tách ra: bảo mật khi chạy đúng mô hình loopback một người dùng khoảng **6,5/10**; nếu lộ ra LAN/Internet qua Docker mặc định khoảng **3/10**; độ rõ ràng license của code khoảng **8,5/10**, nhưng asset/model/font kéo xuống.
- **Độ tin cậy:** cao về những gì code ghi rõ (bind, auth, validation, LICENSE); trung bình về mức khai thác thực tế vì không chạy thử và không soi lịch sử git/binary.

## 1. Phạm vi/file đã soi

Đã liệt kê toàn bộ cây file (trừ `.git`) và đọc kỹ các nhóm sau:

- License/quyền: `LICENSE`, `README.md`, `README.zh-CN.md`, `docs/MODEL_COMPLIANCE_AUDIT.md`, `docs/PLAN-2026-11-15-character-consistency-production.md`, `backend/inference.py`, `backend/tagger.py`, `backend/render/fonts.py`, `Dockerfile`, `backend/examples.py`, danh sách asset trong `examples/`, `docs/screenshots/`, `docs/video/`, `frontend/public/`, `frontend/src/assets/`.
- Bind/auth/CORS: `backend/main.py`, `Dockerfile`, `docker-compose.yml`, `run.sh`, `frontend/vite.config.ts`, toàn bộ route trong `backend/api/*.py` (97 route decorator).
- Secret/cấu hình: `.gitignore`, `.dockerignore`, `backend/core/config.py`, `backend/api/settings.py`, `backend/core/openai_client.py`, quét pattern secret trên toàn bộ text của snapshot (chỉ ghi loại + đường dẫn, không trích giá trị).
- Đầu vào/path/upload/SSRF: `backend/api/{agent,archive,assets,characters,export,project,prompt,render,settings,storyboard}.py`, `backend/storage/{manager,asset_store}.py`, `backend/render/resolve.py`, `backend/render/renderer.py`, `backend/core/swarmui_client.py`, `backend/inference.py`, `backend/tagger.py`, `backend/tests/test_security_regression.py`.
- Supply chain bề mặt: `backend/requirements*.txt`, `frontend/package.json`, `.github/workflows/ci.yml`, `Dockerfile`.

Không soi: lịch sử commit (theo ràng buộc không dùng git), nội dung binary ảnh/video (không OCR/trích xuất metadata), license thực tế trên trang của từng model/dependency bên ngoài (chỉ kiểm tra những gì repo tự khai).

## 2. Cơ chế hiện tại

### 2.1 Mô hình tin cậy ngầm định: app local một người dùng

- Backend FastAPI phục vụ luôn UI, mặc định bind `127.0.0.1:5180` (`backend/main.py:181-182`), launcher cũng dùng loopback (`run.sh:9`).
- **Không có auth ở bất kỳ đâu:** không middleware xác thực, không token/session/API-key cho chính API của app; `backend/main.py:124-140` gắn thẳng 13 router. Ai gọi được HTTP tới cổng là dùng được toàn bộ API: đọc/sửa/xoá project, sửa settings (kể cả đổi endpoint LLM/SwarmUI), upload, export, generate.
- **Không có CORS middleware, và đây là chủ đích có ghi chú rõ** (`backend/main.py:121-123`): UI cùng origin, Vite dev proxy `/api` (`frontend/vite.config.ts:10-16`). Trang web lạ không đọc được response cross-origin và request JSON sẽ vướng preflight.
- Docker thì ngược lại: `AUTOMANGA_HOST=0.0.0.0` (`Dockerfile:29`), compose publish `"5180:5180"` (`docker-compose.yml:5-6`) — cú pháp này bind mọi interface của host, không chỉ loopback — kèm volume `./data:/app/data` chứa cả `settings.json`. README chỉ nói "also on http://localhost:5180" (`README.md:144-147`), không cảnh báo LAN.

### 2.2 Secret

- API key LLM lưu **plaintext** trong `data/settings.json` qua `save_settings` (`backend/core/config.py:141-144`), không đặt quyền file (chmod/ACL) riêng; `data/` được gitignore (`.gitignore:9-11`) và dockerignore (`.dockerignore:4`).
- Khi trả settings ra API, key được mask chỉ còn 4 ký tự cuối (`backend/core/config.py:98-103`, `backend/api/settings.py:72-75`); client echo bản mask về thì bị bỏ qua, không ghi đè key thật (`backend/core/config.py:106-111`, `backend/api/settings.py:101-105`). Cùng cơ chế ở storyboard/prompt/agent/test-llm.
- Lỗi test-llm và extract-appearance được lọc key khỏi thông điệp (`backend/api/settings.py:282-284`, `backend/api/characters.py:157-158`); log của OpenAI client ghi URL/model/số message, không ghi header Authorization (`backend/core/openai_client.py:68-86`).
- Quét pattern trên snapshot: **không thấy secret thật bị commit** — không file `.env`/`.pem`/`.key`/credential, không pattern GitHub/AWS/Slack/Google/private-key/Bearer dài. Chỉ có chuỗi dạng `sk-...` giả lập làm fixture trong `backend/tests/test_security_regression.py` và `backend/tests/test_settings_test_llm.py` (loại: fake test key; không trích giá trị). `.gitignore:27-32` chặn `.env*`, `*.pem`, `*.key`, `secrets/`.

### 2.3 Path traversal / id validation

- Project id và archive folder id dùng allowlist regex `^[A-Za-z0-9_-]{1,128}$` trước khi thành tên thư mục (`backend/storage/manager.py:14-26`, dùng ở save/load/delete dòng 86/104/115; `backend/api/archive.py:28-36`, dùng ở dòng 112/141/164).
- Static catch-all resolve rồi kiểm tra `is_relative_to(frontend_root)` (`backend/main.py:164-173`); export download kiểm tra containment trong `data/exports` (`backend/api/export.py:240-250`); archive serve/download/delete kiểm tra path metadata nằm trong `data/archive` (`backend/api/archive.py:39-45`).
- Asset id do server sinh bằng `uuid4().hex`, đuôi file bị ép về allowlist png/jpg/jpeg/webp (`backend/storage/asset_store.py:53-62`); `path_for` tra index chứ không ghép id thành path (`backend/storage/asset_store.py:105-109`).
- Tham chiếu ảnh ở agent/archive/characters bị giới hạn ở `data:` URL hoặc `/api/assets/file/...`, từ chối path filesystem tuỳ ý, kèm comment giải thích đúng rủi ro (`backend/api/agent.py:349-372`, `backend/api/archive.py:185-196`, `backend/api/characters.py:117`). Có bộ test regression riêng cho các chuỗi tấn công này (`backend/tests/test_security_regression.py:1-6` và toàn file).
- **Nhưng còn hai đường legacy chưa đóng:** export và render resolver vẫn nhận path local tuỳ ý (mục 4.3).

### 2.4 Upload / data URL / render

- Upload multipart đọc toàn bộ file vào RAM rồi lưu nguyên bytes (`backend/api/assets.py:78-115`); đuôi lấy từ `content_type` phía client nhưng bị allowlist hoá ở asset store. Không kiểm tra magic bytes/nội dung ảnh thật, không giới hạn kích thước file, số lượng, hay tổng dung lượng.
- Data URL base64 được decode và lưu ở nhiều nơi (`backend/storage/asset_store.py:75-79`, `backend/api/archive.py:174-182` — chỗ này có `validate=True`, tốt hơn các chỗ decode không validate). Không có trần kích thước payload ở tầng API (không thấy `max_length`/Field constraint nào trong backend), không rate limit.
- Render: `scale` được kẹp 0,5–8 (`backend/api/render.py:24-30`) nhưng `page.width/height` lấy thẳng từ JSON nhân scale để cấp phát canvas (`backend/render/renderer.py:24-27`), không trần pixel. Không thấy cấu hình `MAX_IMAGE_PIXELS` cho Pillow ở đâu.
- Điểm cộng: upscale có ngân sách output 64 MP (`backend/inference.py:157-163`), variants kẹp 1–4, một số range settings agent được validate (`backend/api/agent.py:924-962`).

### 2.5 SSRF / endpoint do client chỉ định

- LLM endpoint là **cấu hình tự do** (đúng nhu cầu "any OpenAI-compatible endpoint", kể cả Ollama local — `README.md:212`), và còn override được **theo từng request**: `backend/api/settings.py:240-247` (test-llm), `backend/api/storyboard.py:33-38`, `backend/api/prompt.py:52-57` và `:91-96`, `backend/api/agent.py:256-260`. Không validate scheme/host/IP nào; `http://` nội bộ cũng nhận.
- Nếu request không kèm key mới (hoặc kèm bản mask), **key đã lưu được giữ nguyên** và `chat_completion` gắn `Authorization: Bearer <key đã lưu>` rồi POST tới `{endpoint}/chat/completions` (`backend/core/openai_client.py:43-45,68,75-80`). `trust_env=False` (proxy env không chen vào được) và httpx mặc định không follow redirect ở client này — hai điểm cộng nhỏ, nhưng không cứu được URL đích ban đầu.
- SwarmUI address cũng override được theo request (`backend/api/assets.py:129-130`) và qua settings (`backend/api/settings.py:126-133`); client POST tới `{address}/API/...` với `follow_redirects=True` ở mọi call (`backend/core/swarmui_client.py:20,55,72,97,193`), và còn GET `{address}/{image_path}` theo path do server SwarmUI trả về (`backend/core/swarmui_client.py:240-246`), không giới hạn kích thước response ảnh.
- Ngược lại, **URL ảnh từ client không được fetch**: không có tính năng "tải ảnh từ URL" — ảnh vào qua upload/data URL/asset nội bộ. Đây là điểm tốt, loại bỏ hẳn một lớp SSRF.
- Tải model ONNX thì pin URL theo revision + SHA-256 + dung lượng, verify trước khi dùng (`backend/inference.py:36-55,94-123`; `backend/tagger.py:45-71,184-224`). Tagger còn verify lại cả file có sẵn/external mỗi lần load đầu trong process (`backend/tagger.py:155-175,227-238`); inference thì file có sẵn chỉ kiểm tra dung lượng, không verify lại hash (`backend/inference.py:106-107`).

## 3. Điểm mạnh

1. **Mặc định loopback + không CORS là quyết định có ý thức, có comment, có test** (`backend/main.py:121-123,181-182`; `backend/tests/test_security_regression.py:19-24`). Với app local một người dùng, đây là baseline đúng.
2. **Đã có một đợt hardening thật** chứ không chỉ nói: allowlist id, containment check ở static/export/archive, từ chối path tuỳ ý ở agent/archive, mask API key + chống echo-mask ghi đè, và test regression mô phỏng từng chuỗi tấn công (`backend/tests/test_security_regression.py` toàn file; README cũng ghi nhận ở `README.md:108`).
3. **Secret hygiene trong repo sạch** ở snapshot này: gitignore/dockerignore chặn data/env/key, fixture key là giả, key không vào log, lỗi probe được lọc key.
4. **Supply chain model làm cẩn thận:** pin revision + SHA-256, verify trước khi nạp ONNX, model id tra manifest cố định chứ không nhận URL từ client (`backend/inference.py:99-103`, `backend/tagger.py:179-183`). Backend requirements pin version chính xác (`backend/requirements.txt`), frontend có `package-lock.json` và CI dùng `npm ci`.
5. **Không có bề mặt nguy hiểm thừa:** không `eval/exec/subprocess/shell/pickle/yaml.load` trong backend/frontend src; không `dangerouslySetInnerHTML`/`innerHTML` trong frontend src; không fetch URL ảnh do người dùng đưa.
6. **License code rõ ràng, chuẩn MIT, một file duy nhất** — xem mục 5.

## 4. Điểm yếu / sai lầm

Mức nghiêm trọng tính theo hai bối cảnh: **(L)** chỉ loopback như thiết kế gốc; **(X)** lộ ra LAN/Internet (Docker compose mặc định, `AUTOMANGA_HOST=0.0.0.0`, reverse proxy, port-forward). Nhiều lỗi chỉ "ngủ yên" ở (L) và thành nghiêm trọng ở (X) — mà chính repo lại ship đường Docker dẫn tới (X) mà không cảnh báo.

### 4.1 [Cao ở X / Thấp ở L] Docker mặc định phơi API không auth ra mọi interface

- Bằng chứng: `Dockerfile:29` bind `0.0.0.0`; `docker-compose.yml:5-6` publish `5180:5180` (mọi interface host); không auth trong `backend/main.py:118-140`; README giới thiệu Docker như cách chạy tiện lợi, không cảnh báo (`README.md:144-147`). Container còn chạy root (không `USER` trong `Dockerfile`) và mount `./data` ghi được (`docker-compose.yml:7-8`).
- Hệ quả ở (X): bất kỳ ai trong LAN (quán cà phê, mạng công ty, máy bị nhiễm trong nhà) đều xoá project (`backend/api/project.py:99-110`), sửa settings, upload đầy đĩa, gọi generate đốt quota/GPU, và dùng các lỗi 4.2/4.3 bên dưới. Đây là lỗi thiết kế triển khai, không phải lỗi code từng endpoint.
- Khắc phục tối thiểu: compose bind `127.0.0.1:5180:5180`, cảnh báo rõ trong README; nếu muốn dùng từ xa thì thêm token auth + Host/Origin check trước khi khuyến khích.

### 4.2 [Cao ở X / Trung bình ở L] Override endpoint LLM + key đã lưu = SSRF kèm rò credential

- Bằng chứng: chuỗi ở mục 2.5 — `backend/api/settings.py:242-247` đổi endpoint nhưng giữ key đã lưu nếu key gửi lên trống/mask; `backend/core/openai_client.py:43-45,68-80` gửi Bearer key tới endpoint đó. Tương tự storyboard/prompt/agent. Không allowlist scheme/host, không chặn IP private/loopback/metadata.
- Hệ quả: ai gọi được API (ở X là bất kỳ ai; ở L là bất kỳ process local nào, hoặc trang web qua DNS rebinding — mục 4.5) chỉ cần POST test-llm với endpoint của mình là nhận được **API key thật trong header Authorization**, đồng thời biến backend thành máy POST nội bộ tới dịch vụ LAN/loopback khác (SSRF dạng POST JSON tới `{đích}/chat/completions`). SwarmUI address override cho SSRF POST tương tự tới `{đích}/API/GetNewSession` v.v. (`backend/api/assets.py:129-130`, `backend/core/swarmui_client.py:20-24`), lại còn follow redirect.
- Lưu ý công bằng: tính năng "endpoint tuỳ ý" là nhu cầu thật của người dùng local (Ollama/LM Studio). Lỗi nằm ở chỗ **key đã lưu tự động đi theo endpoint mới do request chỉ định**, và không có auth phân biệt chủ máy với kẻ gọi API. Khắc phục: chỉ gửi key đã lưu tới endpoint đã lưu trong settings; endpoint override theo request thì bắt buộc kèm key riêng hoặc không gửi key; cân nhắc chặn metadata IP.

### 4.3 [Cao ở X / Trung bình ở L] Export/render còn đường đọc file local tuỳ ý — hardening chưa nhất quán

- Bằng chứng: `backend/api/export.py:21-33` — `_panel_image_bytes` nhận `panels[].image` từ body request; nếu không phải `data:`/asset URL thì `Path(image).read_bytes()` bất kỳ path nào. `POST /api/export/images` ghi nguyên bytes đó vào zip (`backend/api/export.py:124-157`), rồi tải về qua `/api/export/download/{filename}` (`:240-250`). Tức là đọc được cả file không phải ảnh (ví dụ `data/settings.json` chứa key plaintext) chỉ bằng cách khai nó là "ảnh panel". `POST /api/export/pdf` cũng dùng chung hàm (`:83`) nhưng chỉ nhúng được nếu parse thành ảnh.
- `backend/render/resolve.py:16-20` cũng mở `Path(url)` tuỳ ý cho element `src` (legacy absolute path), dùng bởi `POST /api/render/page|export` (`backend/api/render.py:24-55`) và preview của agent. Đường này chỉ lộ nội dung nếu file là ảnh decode được và bị render vào trang, nên nhẹ hơn export, nhưng vẫn là đọc ảnh ngoài kho asset (ảnh riêng tư ở path khác trên máy).
- Đây chính là primitive mà agent/archive đã cố tình đóng và viết comment cảnh báo (`backend/api/agent.py:349-352`, `backend/api/archive.py:191-196`) — export/render bị sót. Khắc phục: dùng chung một resolver chỉ nhận `data:`/asset URL; nếu cần legacy path thì giới hạn trong `data/` bằng containment check.

### 4.4 [Trung bình] Upload/data URL/render không giới hạn kích thước và không kiểm chứng nội dung

- Bằng chứng: `backend/api/assets.py:84,103` đọc toàn bộ upload vào RAM, lưu nguyên bytes, không trần size; ext suy từ `content_type` client khai (`:85,104`) rồi allowlist hoá đuôi nhưng **nội dung không được kiểm tra là ảnh thật** (`backend/storage/asset_store.py:53-62`). Data URL cũng vậy (`backend/storage/asset_store.py:75-79`). File được serve lại với media type theo đuôi và `Cache-Control: public, immutable` (`backend/api/assets.py:63-75`), không có `X-Content-Type-Options: nosniff` hay Content-Disposition — bytes HTML/JS đội lốt `.png` có cơ hội bị browser sniff trong một số bối cảnh.
- Không trần payload/list ở pydantic model, không rate limit, canvas render không trần pixel (`backend/render/renderer.py:24-27`), không `MAX_IMAGE_PIXELS`: một request (hoặc vài request) đủ làm phình RAM/đĩa — decompression bomb, zip/PDF khổng lồ, generate hàng loạt đốt GPU/quota. Ở mô hình một người dùng tự hại mình thì nhẹ; ở (X) là DoS không cần auth, và kể cả ở (L) thì CSRF multipart (4.5) cũng ghi được file lên đĩa.
- Khắc phục: trần size upload/data URL/tổng request, verify ảnh bằng Pillow `verify()` + giới hạn pixel, nosniff, trần width×height×scale khi render.

### 4.5 [Trung bình ở L] Không Host/Origin check, không CSRF token — loopback không phải là auth

- Bằng chứng: không middleware nào kiểm tra `Host`/`Origin` (`backend/main.py:118-140`). Không CORS giúp chặn đọc response và preflight JSON, nhưng: (a) **multipart upload là "simple request"**, trang web lạ POST form-data cross-site tới `127.0.0.1:5180/api/assets/upload/...` không cần preflight — không đọc được response nhưng side-effect (ghi file, gắn vào panel) vẫn xảy ra; (b) **DNS rebinding**: tên miền của kẻ tấn công resolve về 127.0.0.1 thì browser coi là cùng origin với trang tấn công và đọc được API, vì server không validate Host header; (c) một số GET có side-effect mạng (test SwarmUI tạo session `backend/api/assets.py:182-188`, doctor probe `backend/api/agent.py:1510-1518`).
- Đây là rủi ro kinh điển của app local không auth; mức thực tế phụ thuộc browser (Private Network Access đang siết dần) nhưng repo không có lớp phòng thủ nào của riêng mình. Khắc phục rẻ: validate Host thuộc loopback/tên đã cấu hình, kiểm tra Origin cho request ghi, hoặc token ngẫu nhiên sinh lúc khởi động và nhúng vào UI.

### 4.6 [Thấp–Trung bình] Lưu trữ secret và thông tin lộ phụ

- Key plaintext, không siết quyền file (`backend/core/config.py:141-144`); backup settings hỏng cũng chứa key (`:114-120`). Ai đọc được `data/` (backup, sync cloud, chia sẻ thư mục, volume Docker) là có key. Mask còn lộ 4 ký tự cuối (`:98-103`) — chấp nhận được cho UX, nhưng cộng với 4.3 thì không còn ý nghĩa.
- Lọc key khỏi lỗi chưa nhất quán: test-llm/characters có lọc, nhưng storyboard/prompt trả `str(e)` thẳng (`backend/api/storyboard.py:44-50` qua `generate_storyboard` trả `error`, `backend/api/prompt.py:72-74,106-108`), mà exception của OpenAI client chứa nguyên văn body lỗi 500 ký tự từ endpoint (`backend/core/openai_client.py:88-95`) — endpoint độc hại/lỗi có thể phản chiếu dữ liệu nhạy cảm vào response/log. Log cũng ghi full payload SwarmUI trừ ảnh nhúng (`backend/core/swarmui_client.py:183-188`) — prompt của người dùng vào log là chuyện riêng tư cần biết.
- `GET /api/agent/assets/{id}` trả cả entry metadata gồm **đường dẫn tuyệt đối** trên đĩa (`backend/api/agent.py:886-895`); archive add-image cũng trả path tuyệt đối (`backend/api/archive.py:208`). Lộ cấu trúc thư mục/tên user, hỗ trợ trinh sát cho 4.3.

### 4.7 [Thấp] Niềm tin vào index/metadata trên đĩa và vài chi tiết phụ

- `asset_store.path_for` tin tuyệt đối `entry["path"]` trong `data/assets/index.json`, không containment check (`backend/storage/asset_store.py:105-109`); `remove` unlink theo path đó (`:125-131`), và `save_bytes` cho `meta` ghi đè cả `path`/`asset_id` vì `**(meta or {})` đặt cuối dict (`:63-70`) — hiện caller nội bộ không truyền meta độc, nhưng index bị sửa/import từ nguồn lạ thì thành đọc/xoá file tuỳ ý qua API asset. Archive đã làm đúng mẫu containment (`backend/api/archive.py:39-45`), asset store nên theo.
- Tên entry trong zip composer lấy từ `page.name` không sanitize (`backend/api/export.py:221-226`): name chứa `../` tạo entry kiểu zip-slip gây hại cho **người giải nén** bằng tool cẩu thả, không phải server. Ngược lại `project_id`/`format` trong tên file export (`:110,136,148`) tuy không validate nhưng bị tiền tố `manga_`/`panel_001.` chặn thành phần `..` thuần, nên traversal ghi file qua đó là không thực tế — ghi nhận để khỏi báo quá tay.
- Inference model có sẵn chỉ check size, không re-verify SHA như tagger (`backend/inference.py:106-107` so với `backend/tagger.py:155-175`); file model bị thay cùng dung lượng trong `data/models` sẽ được nạp ONNX không hỏi. Cần quyền ghi local trước nên mức thấp.
- Supply chain: Docker base image theo tag mutable (`node:22-slim`, `python:3.11-slim`, `Dockerfile:4,14`), apt/pip không pin hash, GitHub Actions dùng tag `@v4/@v5` thay vì commit SHA (`.github/workflows/ci.yml`), không thấy Dependabot/audit tự động. Backend requirements pin version là điểm cộng bù lại một phần.
- Không lọc nội dung sinh ảnh, và repo tự ghi nhận thẳng thắn điều này (`docs/MODEL_COMPLIANCE_AUDIT.md`, `README.md:250-254`): trách nhiệm pháp lý/nội dung dồn hết lên người vận hành, đặc biệt khi generate hàng loạt. Đây là lựa chọn sản phẩm đã công khai, không phải lỗi ẩn — nhưng ai fork để làm dịch vụ nhiều người dùng thì phải tự thêm lớp này.

## 5. License và quyền tái sử dụng — kết luận rõ ràng

*Phần này là đọc hiểu văn bản giấy phép trong repo, không phải tư vấn pháp lý.*

### 5.1 Giấy phép của code: MIT chuẩn, không copyleft

`LICENSE` là MIT License nguyên mẫu, copyright holder ghi `TTDiang2`, năm 2026 (`LICENSE:1-3`). Nội dung cốt lõi:

- **Được phép, miễn phí, không giới hạn:** dùng, sao chép, sửa đổi, hợp nhất, xuất bản, phân phối, cấp phép lại (sublicense), và **bán** bản sao phần mềm (`LICENSE:5-9`). Không điều kiện copyleft: không bắt mở mã nguồn bản sửa, không bắt giữ nguyên giấy phép MIT cho phần code của mình, không hạn chế thương mại/đóng gói proprietary, không điều khoản mạng (kiểu AGPL), không phí bản quyền.
- **Điều kiện duy nhất:** thông báo copyright và thông báo cấp phép phải được kèm trong **mọi bản sao hoặc phần đáng kể (substantial portions)** của phần mềm (`LICENSE:11-12`). Đây là attribution dạng giữ notice, không phải bắt ghi credit trên UI/README/trang giới thiệu.
- **Không bảo hành, miễn trách nhiệm** (`LICENSE:14-21`): dùng/thương mại hoá thì tự chịu rủi ro, kể cả rủi ro bảo mật ở mục 4.
- MIT **không cấp quyền nhãn hiệu** (tên TT_AutoManga, logo/icon) và **không có điều khoản cấp quyền sáng chế tường minh** kiểu Apache-2.0. Dùng tên/logo để gợi ý bảo trợ/chính chủ là ngoài phạm vi giấy phép này.
- README hai ngôn ngữ đều trỏ về MIT (`README.md:246-248`, `README.zh-CN.md:176`), nhất quán, không có điều khoản phụ nào khác trong repo mâu thuẫn với LICENSE.

### 5.2 Hệ quả thực tế theo ba cách làm

| Cách làm | Được không | Nghĩa vụ thực tế |
|---|---|---|
| **Fork** (giữ repo, phát triển tiếp, kể cả bán/đóng mã phần mình thêm) | Được | Giữ nguyên file `LICENSE` (copyright TTDiang2 + MIT notice) trong repo/bản phân phối. Code mới của mình có thể đặt giấy phép khác, kể cả proprietary; phần code gốc vẫn là MIT và người nhận vẫn có quyền MIT đối với phần đó. Không phải mở mã, không phải chia sẻ sửa đổi ngược lại. Nên đổi tên/branding nếu phát hành như sản phẩm riêng để tránh nhầm lẫn nhãn hiệu. |
| **Copy lõi / bê module đáng kể** sang dự án khác | Được, kể cả thương mại/closed-source | Kèm copyright + permission notice cho phần đã copy — cách an toàn và rẻ nhất là giữ một file `LICENSE`/`THIRD_PARTY_NOTICES` chứa nguyên văn MIT của TT_AutoManga, dù chỉ bê vài module. Đoạn snippet nhỏ lẻ khó coi là "substantial portion" thì về lý thuyết có thể không kích hoạt điều kiện, nhưng giữ notice vẫn là chuẩn mực và tránh tranh cãi. Không cần xin phép thêm, không cần ghi credit công khai ngoài notice đó. |
| **Clean-room / viết lại theo ý tưởng** (đọc để hiểu pipeline, API, hành vi; tự viết code mới) | Được, và nhẹ nghĩa vụ nhất | Ý tưởng/chức năng/quy trình tự thân không phải đối tượng copyright của MIT; code tự viết là của mình, không cần kèm MIT notice cho nó. Ranh giới nằm ở **biểu đạt**: copy nguyên văn/ gần nguyên văn code, comment, prompt hệ thống, template, tài liệu, cấu trúc biểu đạt đặc thù thì quay lại trường hợp "copy". Muốn sạch thật thì ghi lại quy trình độc lập, không bê text/prompt/template/asset. Tên gọi/mô tả tương tự gây nhầm lẫn thương hiệu vẫn nên tránh. |

### 5.3 Asset, font, model, dependency — phần MIT của repo KHÔNG tự động bao phủ

Đây là chỗ repo thiếu rõ ràng nhất: **chỉ có đúng một file LICENSE ở gốc, không có `NOTICE`/`THIRD_PARTY_NOTICES`, không ghi chú license riêng cho asset nào.**

- **Ảnh/video mẫu trong repo** (`examples/wei-zheng/assets/*.jpg` + `project.json`, `docs/screenshots/**`, `docs/assets/demo*`, `docs/video/assets/**`, `frontend/public/icons.svg`, `frontend/src/assets/hero.png`): không ghi nguồn gốc/license riêng. LICENSE nói về "this software and associated documentation files" (`LICENSE:5-6`) — có thể hiểu là tác giả định bao phủ toàn repo, nhưng ảnh truyện mẫu là tác phẩm tạo bằng model AI (README cho biết demo vẽ bằng `qwen-image`, `README.md:40-44`), quyền đối với output còn phụ thuộc điều khoản của model/dịch vụ sinh ảnh và luật sở hữu tác phẩm AI từng nơi. **Kết luận thực tế:** fork nguyên repo kèm LICENSE thì rủi ro thấp; nhưng tách riêng bộ ảnh demo/truyện mẫu để dùng thương mại, làm branding, hay đưa vào sản phẩm khác thì không nên dựa vào MIT của code — cần xác nhận riêng hoặc tự sinh asset thay thế. Logo/icon cũng vậy (nhãn hiệu).
- **Font:** repo **không đóng gói font nào** (không file ttf/otf/woff trong cây). Renderer dùng font hệ thống theo đường dẫn cứng — Microsoft YaHei/SimHei/SimSun/Arial trên Windows, PingFang trên macOS, Noto Sans CJK/DejaVu trên Linux (`backend/render/fonts.py:13-31`) — hoặc font người dùng tự bỏ vào `data/fonts/` (`docs/USER_GUIDE.md:57`). Docker cài `fonts-noto-cjk` từ apt (`Dockerfile:18-21`), license của gói đó đi theo distro (thường là OFL cho Noto), không nằm trong repo. Hệ quả: chạy/render tại chỗ bằng font hệ thống là bình thường; **nhúng/redistribute file font** (đặc biệt font Microsoft/Apple) vào bản đóng gói của mình là chuyện khác và MIT của TT_AutoManga không cấp quyền đó.
- **Model tải về lúc chạy** (không nằm trong repo, tải vào `data/models`): 
  - Real-ESRGAN upscale: repo ghi chú upstream là BSD-3-Clause (`backend/inference.py:9-11`) nhưng file ONNX lấy từ repo HuggingFace của bên thứ ba (`skillsafe-ai/...`, `backend/inference.py:41,49`) và repo không kèm text BSD/attribution. BSD-3 nếu áp dụng thì khi redistribute weights phải giữ copyright notice, điều kiện và disclaimer, và không dùng tên tác giả để quảng bá. Cần kiểm tra license thật trên trang model đó trước khi đóng gói sẵn weights.
  - WD14 tagger (SmilingWolf): repo chỉ pin repo/revision/hash (`backend/tagger.py:45-71`), **không ghi license của model hay của `selected_tags.csv`** (dữ liệu nhãn gốc Danbooru). Đây là khoảng trống tuân thủ rõ nhất ở mảng model: phải tự tra model card trước khi dùng thương mại/redistribute.
  - Model sinh ảnh qua SwarmUI (Qwen-Image, Moss, SDXL/Illustrious/NoobAI, LoRA…): hoàn toàn do người dùng cấu hình, repo không kèm và không cấp quyền gì; điều khoản từng model (kể cả hạn chế thương mại/nội dung và quyền với output) là trách nhiệm của người vận hành. `docs/MODEL_COMPLIANCE_AUDIT.md` cũng xác nhận chuỗi này không có lớp lọc nội dung.
- **Code bên thứ ba được nhắc tới:** tagger tuyên bố "replicates sd-scripts' WD14 ONNX inference exactly... verified line-by-line" (`backend/tagger.py:3-7,272`) và kế hoạch ghi rõ tránh import kohya vì "AGPL risk", chỉ tái dùng thư mục model dạng đọc (`docs/PLAN-2026-11-15-character-consistency-production.md:156`). Tránh phụ thuộc runtime vào kohya là quyết định đúng hướng; nhưng nếu phần "replicate exactly" chứa biểu đạt sao chép từ sd-scripts thì license của sd-scripts sẽ áp lên phần đó và repo hiện không ghi attribution/license nào cho nó. Audit tĩnh này không kết luận có sao chép biểu đạt hay không — chỉ đánh dấu là điểm cần diligence nếu định thương mại hoá.
- **Dependency** (FastAPI, React, Pillow, ReportLab, httpx… trong `backend/requirements*.txt`, `frontend/package.json`): không có bản kê license. Dùng qua package manager thì mỗi package mang license của nó; khi **phân phối bản đóng gói/Docker image** thì nghĩa vụ kèm notice của từng dependency (đa số permissive kiểu MIT/BSD/Apache) thuộc về người đóng gói. MIT của TT_AutoManga không thay thế việc đó.

## 6. Điểm số và lý do

**6,0/10** cho góc bảo mật + license.

- Cộng điểm: mặc định loopback, không CORS có chủ đích, đợt hardening path/id/key-mask có test regression, secret trong repo sạch, model pin hash, không fetch URL ảnh lạ, license MIT rõ ràng cho phép fork/copy/thương mại hoá với điều kiện tối thiểu.
- Trừ điểm nặng: Docker mặc định phơi API không auth ra LAN (4.1) biến mọi lỗi còn lại thành khai thác từ xa; override endpoint kéo theo key đã lưu (4.2); export đọc file local tuỳ ý phá vỡ chính hardening của repo (4.3). Ba lỗi này đều là "một chỗ sót" trong một hệ thống nhìn chung đã ý thức bảo mật, nên điểm không thấp hơn — nhưng chúng nằm đúng trên đường tiền/credential nên không thể cho điểm cao.
- Trừ điểm vừa: không giới hạn upload/render (4.4), không Host/Origin/CSRF (4.5), key plaintext (4.6), và khoảng trống license asset/model/font/dependency (5.3) khiến việc tái sử dụng an toàn phải tự diligence thêm.
- Nếu chỉ xét đúng mô hình "một người dùng, loopback, máy cá nhân" thì khoảng 6,5–7; nếu xét cấu hình Docker ship kèm như một đường chạy chính thức thì khoảng 3. Điểm 6,0 phản ánh cả hai.

## 7. Đáng học / không nên học

**Đáng học:**

- Tư duy threat model local-first viết thành comment ngay tại chỗ quyết định (không CORS, loopback mặc định, từ chối path tuỳ ý) kèm test regression mô phỏng chuỗi tấn công — `backend/main.py:121-123`, `backend/api/agent.py:349-352`, `backend/tests/test_security_regression.py`.
- Allowlist id + containment check `resolve()`/`is_relative_to` làm mẫu chung cho mọi id/path từ client (`backend/storage/manager.py:14-26`, `backend/api/archive.py:39-45`).
- Mask secret khi trả ra UI + nhận diện echo-mask để không ghi đè (`backend/core/config.py:98-111`).
- Pin model theo revision + SHA-256 + verify trước khi nạp, manifest cố định thay vì nhận URL từ client (`backend/tagger.py:45-71,155-175`).
- Chọn MIT và nói thẳng điều khoản vận hành (không lọc nội dung, trách nhiệm thuộc operator) trong README.

**Không nên học / phải sửa nếu bê lõi:**

- Ship Docker publish mọi interface cho API không auth mà không cảnh báo (4.1) — ít nhất bind loopback trong compose.
- Để request override endpoint mà vẫn tự động gửi credential đã lưu (4.2); và để sót đường legacy đọc path tuỳ ý trong export/render trong khi nơi khác đã đóng (4.3) — bài học là hardening phải rà theo **mọi** resolver, không theo từng endpoint.
- Upload/data URL/render không trần kích thước, không verify nội dung ảnh (4.4).
- Coi loopback là đủ thay cho auth/Host-check (4.5), lưu key plaintext không siết quyền (4.6).
- Một file MIT cho code nhưng im lặng về asset mẫu, font hệ thống, weights model và dependency (5.3): nếu fork để phát hành, tự bổ sung `THIRD_PARTY_NOTICES`, xác nhận license WD14/Real-ESRGAN weights, và thay asset demo bằng asset của mình.
