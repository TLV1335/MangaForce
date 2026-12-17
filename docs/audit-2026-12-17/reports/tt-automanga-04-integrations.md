# Audit TT_AutoManga — Góc 4: Tích hợp ngoài

- **Đối tượng:** `TT_AutoManga` tại `master@5f4bfb753e4239ac1d0711327002d7b6dbe59f95` (theo nhiệm vụ giao).
- **Phương pháp:** audit tĩnh, chỉ đọc text. Không chạy code/test, không cài đặt, không gọi mạng, không dùng git, không sửa repo. Mọi nhận định về hành vi là suy luận từ mã nguồn.
- **Secret:** không ghi giá trị secret nào; chỉ nêu loại + đường dẫn khi cần.

## 1. Phạm vi / file đã soi

Lõi tích hợp đọc kỹ:

- `backend/core/config.py`, `backend/core/openai_client.py`, `backend/core/swarmui_client.py`
- `backend/inference.py` (ONNX upscale), `backend/tagger.py` (WD14), `backend/render/alpha_fallback.py` (rembg/threshold)
- `backend/mcp_server.py`, `backend/mcp_tools.py`, `backend/agent_cli.py` (mức grep), `backend/doctor.py`, `backend/main.py`
- `backend/api/settings.py`, `backend/api/prompt.py`, `backend/api/storyboard.py`, `backend/api/characters.py` (phần extract-appearance), `backend/api/assets.py` + `backend/api/agent.py` (phần generate/upscale/tagger/doctor/jobs, qua đọc đoạn + grep), `backend/jobs.py` (mức grep)
- Dependency/cấu hình: `backend/requirements.txt`, `requirements-inference.txt`, `requirements-mcp.txt`, `requirements-dev.txt`, `frontend/package.json`, `frontend/package-lock.json` (mức kiểm tra cấu trúc), `frontend/vite.config.ts`, `Dockerfile`, `docker-compose.yml`, `.github/workflows/ci.yml`, `run.sh`, `run.bat`/`build.bat`/`start-swarmui.bat` (mức grep), `README.md` (phần tích hợp)
- Test liên quan (đọc/grep để đánh giá mock): `backend/tests/test_mcp_tools.py`, `test_tagger.py`, `test_settings_test_llm.py`, `test_config_overrides.py`, `test_unified_generation.py`, `test_security_regression.py`
- Frontend: grep toàn bộ import thư viện ngoài và các điểm `fetch(` trong `frontend/src`.

Không soi sâu: logic truyện/render/composer (ngoài góc 4), nội dung `docs/`, `examples/`.

## 2. Lõi hoạt động thế nào

Kiến trúc tích hợp gồm 5 mặt ngoài, tất cả đều "tùy chọn suy giảm dần" (degraded mode) trừ SwarmUI cho khâu sinh ảnh:

1. **LLM OpenAI-compatible** (`backend/core/openai_client.py`): client tự viết bằng `httpx`, không dùng SDK `openai`. Một singleton `client` (dòng 265) giữ endpoint/api_key/model/temperature/max_tokens/system-prompts, nạp từ `settings.json` qua `reload_from_settings()` (dòng 13–22); API layer ghi đè theo từng request bằng `update_config()` rồi gọi `chat_completion()` POST `{endpoint}/chat/completions` với Bearer key (dòng 40–100), timeout cố định 300s, `trust_env=False`. Các tác vụ phía trên: storyboard/outline/expand, enhance prompt (turbo/tags), vision appearance (content part `image_url`). Kết quả JSON được moi bằng regex `\[[\s\S]*\]` rồi `json.loads` (ví dụ `generate_storyboard`, dòng 102 trở đi). Cấu hình mặc định endpoint OpenAI + `gpt-4o-mini` (`backend/core/config.py:24-35`), đổi được trong Settings; có probe `POST /api/settings/test-llm` (text/vision) trả lỗi có cấu trúc thay vì 500 (`backend/api/settings.py:220-303`).

2. **SwarmUI** (`backend/core/swarmui_client.py`): singleton `swarm_client` (dòng 260), địa chỉ mặc định `http://127.0.0.1:7801` (`config.py:56-67`). Luồng: `GetNewSession` (retry 3 lần, timeout 10s, dòng 15–35) → `GenerateText2Image` (timeout 300s) với payload khóa cứng theo schema SwarmUI: model/steps/cfg/width/height/seed/`donotsave`/`removebackground`, LoRA nhúng dạng `<lora:name:weight>` vào prompt (dòng 42–51), img2img/inpaint qua `initimage`/`maskimage` (dòng 173–178). Hết session (`invalid_session_id`) thì lấy session mới và **phát lại nguyên payload** một lần (dòng 192–215). Ảnh trả về dạng data URL hoặc đường dẫn tương đối để tải tiếp (dòng 220–254). Có hiệu chỉnh riêng cho họ model MOSS (turbo vs SFT) và trả `effective_steps/effective_cfg_scale/effective_model` để metadata tái lập đúng (dòng 137–152, 223–229). Liệt kê model có hai đường: `get_models()` (dòng 68–90) và `list_models()` qua `ListModels` kèm metadata kiến trúc (dòng 92–115).

3. **ONNX cục bộ** — hai module song sinh cùng một hợp đồng "optional dependency": `backend/inference.py` (Real-ESRGAN upscale ×4, tiling overlap-blend, giữ alpha, chặn output 64MP) và `backend/tagger.py` (WD14 tagger, tiền xử lý sao chép sd-scripts). Cả hai: import lười `onnxruntime`/`numpy`, thiếu thì ném exception riêng → API trả 503 kèm lệnh cài; model khai báo manifest pin theo revision URL + SHA-256 + dung lượng, tải lười về `data/models/` bằng httpx trực tiếp (không `huggingface_hub`), kiểm SHA sau tải, cache session theo model dưới một lock, chọn provider CUDA→DirectML→CPU, chạy trong executor để không chặn event loop (phía API). Tagger còn tái dùng thư mục model ngoài (kiểu kohya_ss) ở chế độ chỉ-đọc và verify SHA lần đầu nạp (`tagger.py:113-201`).

4. **rembg / tách nền**: ưu tiên `removebackground` của SwarmUI; nếu kết quả vẫn đục, `backend/render/alpha_fallback.py:21-50` thử `rembg` (U2Net) nếu import được, cuối cùng ngưỡng luminance nền trắng; phương pháp thực dùng luôn được báo về (`alpha_method`) để caller quyết định sinh lại.

5. **MCP + CLI + REST agent**: `backend/mcp_tools.py` là lớp HTTP mỏng không phụ thuộc SDK MCP (một hàm/tool, `AUTOMANGA_URL` mặc định `http://127.0.0.1:5180`, timeout 600s, `trust_env=False`, có khe tiêm `httpx.MockTransport` cho test, dòng 1–41). `backend/mcp_server.py` bọc các hàm đó thành tool MCP qua stdio, tương thích cả SDK 1.x (FastMCP) lẫn 2.x (MCPServer) bằng try-import + lọc kwargs theo chữ ký constructor (dòng 27–65); tool preview trả ảnh PNG thật cho client đa phương thức (dòng 199–212). Backend FastAPI (`backend/main.py`) phục vụ luôn frontend đã build (same-origin, cố ý không CORS, dòng 122–126), mặc định bind loopback, Docker thì `0.0.0.0:5180`.

Cấu hình tập trung một file `data/settings.json` (api/swarmui/defaults/tagger), api_key lưu plaintext trong file đó, GET chỉ trả bản mask `****`+4 ký tự cuối và cơ chế nhận diện mask echo để không ghi đè key thật (`config.py:100-111`, `api/settings.py:65-105`). Env var chỉ có `AUTOMANGA_HOST` và `AUTOMANGA_URL`. `backend/doctor.py` kiểm tra python/dependency/font/SwarmUI/LLM/vision/tagger và đưa lệnh sửa cụ thể, chỉ đọc.

## 3. Điểm mạnh

- **Suy giảm dần có chủ đích, nhất quán:** thiếu SwarmUI vẫn làm storyboard/layout/export; thiếu LLM vẫn viết tay; thiếu onnxruntime chỉ mất upscale/tagger và nhận 503 + lệnh cài chính xác (`inference.py:1-19`, `tagger.py:20-22`, `doctor.py:52-67,94-133`). Đây là mẫu mực cho app local nhiều tích hợp nặng.
- **Pin model nghiêm túc:** cả upscale lẫn tagger đều pin revision URL + SHA-256 + byte size, tải về file `.part` rồi mới `replace`, verify trước khi dùng (`inference.py:36-53,94-118`; `tagger.py:47-76,165-201`). Tagger còn verify cả bản sao ngoài/same-size hỏng ở lần nạp đầu (`tagger.py:145-162`) và kiểm lệch số label/probability thay vì cắt cụt âm thầm (`tagger.py:330-335`).
- **Không khóa nhà cung cấp LLM:** chỉ dùng giao thức chat-completions + Bearer, endpoint/model/prompt đều cấu hình được, key rỗng vẫn gọi được (hợp LLM local không auth), có probe text/vision phân biệt "endpoint không hỗ trợ ảnh" với lỗi transport (`api/settings.py:220-303`). Viết tay bằng httpx tránh phụ thuộc SDK một hãng.
- **SwarmUI client có kinh nghiệm thực chiến:** retry lấy session, phát lại nguyên payload khi session hết hạn (không hạ cấp img2img/removebackground thành text2img), log payload nhưng che data URL nhiều MB (`swarmui_client.py:180-187`), trả effective params sau hiệu chỉnh MOSS để tái lập được.
- **Vệ sinh secret ở mặt API:** mask key khi GET, chống mask-echo ghi đè, xóa key khỏi thông điệp lỗi probe/vision (`api/settings.py:70-74,281-284`; `api/characters.py` phần vision), không CORS, loopback mặc định, `trust_env=False` cho LLM/MCP để proxy hệ thống không chặn localhost.
- **MCP thiết kế thay thế được:** lớp tool tách khỏi SDK, test bằng MockTransport không cần backend thật (`mcp_tools.py:1-16`; `tests/test_mcp_tools.py:20-50`), tương thích hai thế hệ SDK, mô tả tool đủ để agent tự lái, có `dry_run`, job cancel/retry hợp tác.
- **Fallback tách nền minh bạch:** ba tầng swarmui→rembg→threshold và luôn báo `alpha_method` thay vì giả vờ thành công (`alpha_fallback.py:1-12,21-50`).
- **Dependency frontend gọn và dùng thật:** runtime chỉ react/react-dom/react-icons/zustand/@dnd-kit (đều có import thật trong `frontend/src`), không thư viện HTTP/router thừa; `package-lock.json` đầy đủ `resolved`+`integrity` (262 mục) và mọi đường cài đều `npm ci` (Dockerfile, CI, run.sh).
- **Mock trong test đặt đúng tầng:** fake ONNX session + CSV nhãn giả cho tagger (`tests/test_tagger.py:33-93`), AsyncMock cho `chat_completion`/`generate_image`, patch `httpx.AsyncClient` cho client LLM (`tests/test_config_overrides.py:27-46`) — không cần mạng/model thật.

## 4. Điểm yếu / sai lầm

Mức nghiêm trọng: **Cao** = mất secret/hỏng chức năng chính khi dùng đúng cách được tài liệu hóa; **Trung bình** = hỏng/lệch trong tình huống thường gặp; **Thấp** = khó chịu, nợ kỹ thuật.

### Cao

1. **Không có auth ở bất kỳ mặt nào, nhưng Docker phơi ra mạng.** Backend không token/session nào; mặc định loopback là an toàn, song `Dockerfile:29` đặt `AUTOMANGA_HOST=0.0.0.0` và `docker-compose.yml:4-9` publish `5180:5180` + `restart: unless-stopped`, README mời dùng `docker compose up` như đường chính thức. Ai chạm được cổng 5180 (LAN, tunnel, máy dùng chung) đều: đọc/ghi settings, thay endpoint LLM, gọi sinh ảnh tốn GPU, xuất/xóa project qua REST/MCP-backend. Không CORS chỉ chặn trình duyệt cross-origin, không chặn client trực tiếp. Cần tối thiểu: token tùy chọn + cảnh báo rõ khi bind non-loopback, hoặc compose bind `127.0.0.1:5180:5180`.
2. **Key đã lưu bị gửi tới endpoint ghi đè theo request.** Mọi đường LLM đều theo mẫu: `reload_from_settings()` (nạp key đã lưu) → nếu request có `endpoint` thì ghi đè endpoint → chỉ ghi đè key khi request gửi key mới không-mask (`api/settings.py:236-249`, `api/prompt.py:50-59`, `api/storyboard.py:31-40`, `api/agent.py` phần storyboard). Nghĩa là một request chỉ đổi endpoint (key echo dạng mask, đúng cách frontend làm) sẽ gửi **Bearer key thật đã lưu** tới host mới. Kết hợp với (1) hoặc một client/agent bị prompt-injection, đây là đường rò key một phát. Quy tắc đúng: đổi host thì không mang theo key đã lưu trừ khi người dùng nhập lại key cho host đó.
3. **Singleton client bị mutate theo request → race xuyên request.** `client` LLM là một object toàn cục; mỗi request sửa endpoint/key/model/temperature ngay trên nó rồi `await` mạng tới 300s (`openai_client.py:13-38,265`; các API ở mục 2). Hai request đồng thời (UI + MCP/agent, hoặc batch) có thể đọc lẫn cấu hình của nhau — gửi prompt/key sang endpoint của request kia. `test_llm` còn save/restore thủ công không nguyên tử (`api/settings.py:237-240,302-303`). Tương tự `swarm_client.session_id` dùng chung không lock: `check_connection`/`get_session` của luồng này ghi đè session của luồng đang generate (`swarmui_client.py:15-40,53-66`), và batch concurrency tối đa 4 (`backend/jobs.py:112-118`) cùng chia một session. Đây là lỗi thiết kế, không phải lỗi gõ phím: cấu hình theo-request phải là tham số bất biến truyền vào, session phải có lock hoặc theo-luồng.

### Trung bình

4. **Reset settings làm client lệch vĩnh viễn tới khi restart.** `POST /api/settings/reset` thay `config.settings` bằng object mới (`api/settings.py:190-195`), nhưng `openai_client.py:4`, `swarmui_client.py:3`, `doctor.py:13`, `tagger.py:38` đều `from ..core.config import settings` — giữ tham chiếu object cũ. Sau reset, UI thấy mặc định nhưng LLM/SwarmUI/doctor/tagger vẫn dùng cấu hình cũ (kể cả key/địa chỉ cũ). Cùng họ lỗi: `update_address()` không hủy session cũ (`swarmui_client.py:12-13`) nên đổi địa chỉ SwarmUI xong `list_models` vẫn mang session của server cũ và trả `[]` âm thầm; `check_connection()` đặt `session_id` nhưng không đặt `session_expired=False` (`swarmui_client.py:53-66` so với `37-40`).
5. **Sampler cấu hình gần như không bao giờ được gửi.** Client chỉ thêm `sampler` vào payload khi khác `currentSamplerName` (`swarmui_client.py:189-190`), trong khi đường agent chính luôn truyền đúng `currentSamplerName` (`api/agent.py:546`) → điều kiện luôn sai → SwarmUI dùng sampler mặc định phía server, nhưng metadata asset vẫn ghi sampler theo settings (`api/agent.py:508,580`). Tái lập từ metadata sẽ lệch. Cùng kiểu "0 bị nuốt": `steps/cfg/width/height` dùng `or` nên giá trị 0 hợp lệ (CFG 0 cho model turbo) không truyền được (`swarmui_client.py:151-167`), và fallback width/height 1024 mâu thuẫn mặc định cấu hình 512×768 (`config.py:64-65`).
6. **`thinking` là cấu hình chết.** Có trong config, Settings UI, request storyboard, `update_config` (`config.py:30`; `api/settings.py:18,112-113`; `api/storyboard.py:17,43-44`; `openai_client.py:19,26-38`) nhưng `chat_completion` không bao giờ đưa vào payload (`openai_client.py:52-63`). Người dùng tắt/bật không có tác dụng gì với bất kỳ provider nào. Tương tự `tagger.providers` là "extension point" không ai diễn giải (`config.py:84-87`) và docstring `inference.py:15-18` hứa `list_models()` không tồn tại (API tự dựng lại từ manifest).
7. **LLM client quá mỏng so với mặt bằng OpenAI-compatible thật:** không retry/backoff cho 429/5xx, không streaming, timeout 300s cố định kể cả cho probe "pong" (UI treo 5 phút khi endpoint chết lặng), `temperature=0` bị bỏ vì `if temp and temp > 0` (`openai_client.py:56-57`) nên probe không thực sự deterministic, `max_tokens` bị kẹp âm thầm ở 8192 và không có lựa chọn `max_completion_tokens` cho model OpenAI mới, không `response_format`/JSON mode (dựa regex moi mảng), không header phụ cấu hình được (một số gateway cần), endpoint có `/` cuối thành `//chat/completions` (`openai_client.py:65`), `trust_env=False` cố định nên LLM sau proxy doanh nghiệp không dùng được và không có công tắc. Lỗi provider chỉ còn chuỗi `API Error {status}: {500 ký tự}` (`openai_client.py:91-98`) — mất mã lỗi cấu trúc để phân biệt quota/auth/rate-limit ở tầng trên (phía trên phải dò chuỗi `"401" in msg`).
8. **SwarmUI là điểm khóa chặt duy nhất và không có đường thay thế:** README thừa nhận sinh ảnh "chỉ có một cách" là SwarmUI; không adapter ComfyUI/A1111/API ảnh đám mây, không auth cho SwarmUI (không cấu hình được token/basic-auth khi SwarmUI sau reverse-proxy), không đàm phán phiên bản (version lấy về ở `swarmui_client.py:63` rồi bỏ), payload khóa cứng khóa SwarmUI, hai đường liệt kê model chồng chéo (`get_models` POST `GenerateText2Image` kèm cờ `get_models` — hành vi phụ thuộc bản SwarmUI, dễ vỡ; `list_models` mới là đường chuẩn) và mọi lỗi liệt kê đều nuốt thành `[]` không phân biệt "chưa cài model" với "mất kết nối". Hủy job chỉ hợp tác: request SwarmUI đang chạy vẫn chạy hết (`api/agent.py:706-714`), không có hủy phía server hay theo dõi tiến độ websocket.
9. **rembg là dependency ma.** `alpha_fallback.py:31` import `rembg` nhưng không file requirements nào khai báo nó, không pin version, doctor không kiểm, README không hướng dẫn cài; ai tự cài thì lần đầu rembg còn tự tải model U2Net ngoài mọi kiểm soát SHA/pin của dự án. Hệ quả: tầng fallback "chất lượng tốt nhất" thực tế gần như không bao giờ có mặt, và nếu có thì không tái lập được. Hoặc đưa vào `requirements-inference.txt` có pin, hoặc ghi rõ là tùy chọn tự cài kèm rủi ro tải model.
10. **ONNX: bản sao upscale không verify lại, tải model không chặn dung lượng.** `inference.py:105` chỉ kiểm file tồn tại + đúng byte size thì dùng luôn — file hỏng/bị thay cùng kích thước sẽ được nạp (tagger đã sửa điểm này bằng `_verify_once`, upscale thì chưa). Cả hai module stream tải về không giới hạn tổng byte trong lúc tải (manifest có `bytes` nhưng không ép), timeout 600s cố định, không resume, không mirror/token HuggingFace (mạng chặn HF là chịu), model Real-ESRGAN lấy từ repo re-host của bên thứ ba (`inference.py:41,49` — SHA pin giảm rủi ro toàn vẹn nhưng không giảm rủi ro nguồn gốc/license). Provider CUDA/DirectML gần như chết: `requirements-inference.txt` cài `onnxruntime` bản CPU, không tài liệu nào chỉ cách thay bản GPU/DirectML, cũng không có CoreML/ROCm/OpenVINO.
11. **Pin version nửa vời phía Python.** `requirements.txt` pin `==` cho 8 gói trực tiếp nhưng không lock/hash cho transitive (starlette, anyio, httpx deps…), không `pyproject`/requires-python; CI chạy Python 3.10 còn Docker 3.11 — hai môi trường không ai đảm bảo giống nhau. Ngược lại optional thì thả nổi không trần: `onnxruntime>=1.18`, `numpy>=1.26` (`requirements-inference.txt:4-5`), `mcp>=1.30` (`requirements-mcp.txt:4`) — một bản major mới của mcp/onnxruntime có thể vỡ lúc cài mới, và lớp tương thích 1.x/2.x của MCP (try-import + inspect chữ ký, `mcp_server.py:27-65`) chính là nơi dễ vỡ nhất; CI chỉ cài bản mcp mới nhất và smoke `list_tools`, không test ma trận 1.x. Image Docker `node:22-slim`/`python:3.11-slim` và apt font đều floating; `build.bat:14` cài `pake-cli` global không pin.
12. **`openai==1.54.0` là dependency thừa.** Không một import nào của gói `openai` trong backend/frontend (client tự viết bằng httpx); README còn liệt kê nó trong stack. Thừa bề mặt tấn công/cài đặt và gây hiểu nhầm kiến trúc. Bỏ đi, hoặc dùng thật SDK.

### Thấp

13. **MCP/CLI timeout một cỡ cho mọi việc:** `_call` timeout 600s kể cả `health` (`mcp_tools.py:23-30`) — backend treo thì tool health cũng treo 10 phút thay vì báo nhanh; id chèn thẳng vào path không quote (`mcp_tools.py:64-66` và khắp file); `AUTOMANGA_URL` nhận http bất kỳ không cảnh báo. Stdio-only là lựa chọn hợp lý cho local nhưng không có đường HTTP+auth cho client xa.
14. **Frontend gọi API thủ công khắp nơi:** hàng chục `fetch(` rải rác, không lớp client chung, không `AbortController`/timeout (grep không thấy), không chỗ gắn auth header nếu sau này thêm token — mỗi tính năng tự xử lý lỗi. `package.json` không khai `engines` dù script đòi Node 22+.
15. **Cấu hình thiếu đường env/secret:** ngoài host/URL không override được endpoint/key/địa chỉ SwarmUI bằng env (Docker/CI phải ghi settings.json chứa key plaintext, `config.py:141-144` ghi không atomic, không chmod 600); thư mục data khóa theo vị trí repo (`config.py:10-21`).
16. **Không có contract test với dịch vụ thật:** test mock rất tốt ở tầng đơn vị nhưng không có fixture ghi lại response thật của SwarmUI/LLM để bắt lệch schema; `inference.py` không có file test riêng; `get_models` kiểu cũ không ai kiểm chứng với SwarmUI hiện hành. `batch-enhance` gọi LLM tuần tự từng scene (`api/prompt.py:108-116`) — chậm và không giới hạn đồng thời/phí.
17. **Nhất quán proxy/redirect:** LLM và MCP `trust_env=False`, nhưng SwarmUI/doctor/tải model dùng mặc định httpx (ăn proxy env) và `follow_redirects=True` khắp nơi kể cả tải ảnh kết quả theo đường dẫn server trả (`swarmui_client.py:240-243`, nối chuỗi `f"{address}/{image_path}"` không urljoin, không kiểm content-type/kích thước, luôn gắn nhãn PNG).

## 5. Khóa chặt nhà cung cấp / thay thế — tổng kết

| Mặt | Mức khóa | Thay thế hiện có |
|---|---|---|
| LLM | Thấp | Bất kỳ endpoint chat-completions nào; nhưng chỉ subset tính năng (mục 7) |
| Sinh ảnh | **Cao** | Không có; SwarmUI là đường duy nhất, rembg/upscale/tagger chỉ phụ trợ |
| Tách nền | Thấp | SwarmUI → rembg → threshold |
| Tagger/upscale | Trung bình | Model manifest cứng trong code; tagger đổi provider wd14/llm được, upscale không |
| Agent | Thấp | MCP stdio chuẩn + REST + CLI cùng một backend |
| Frontend/backend lib | Thấp | React/Vite/zustand, FastAPI/httpx/Pillow/reportlab — đều phổ thông, ít và dùng thật |

Mock/thay thế khi phát triển: tốt ở tầng test (MockTransport, fake session, AsyncMock), nhưng **không có fake provider chạy được trong sản phẩm** (ví dụ SwarmUI giả để demo/CI e2e không GPU) — muốn thử toàn trình vẫn cần SwarmUI thật.

## 6. Điểm: 6,8/10 — độ tin cậy: cao về mã nguồn, trung bình về hành vi runtime

Lý do: nền tích hợp được nghĩ kỹ hơn mặt bằng dự án local cùng loại — optional dependency có hợp đồng rõ, pin SHA model, probe/doctor, fallback minh bạch, MCP tách lớp, mask key. Trừ điểm chủ yếu vì ba lỗi thiết kế ở mục Cao (không auth khi Docker phơi mạng; key theo endpoint ghi đè; singleton mutate gây race) và một loạt cấu hình chết/lệch metadata (sampler, thinking, reset) cho thấy mặt tích hợp thiếu test đồng thời + contract. Độ tin cậy cao cho các phát hiện đọc trực tiếp từ code (đặc biệt mục 2,4,5,6,9,12); trung bình cho hệ quả runtime của race/session vì không chạy code theo quy định audit.

## 7. Đáng học / không nên học

**Đáng học:**

- Hợp đồng optional-dependency: import lười + exception riêng + 503 kèm lệnh cài + doctor báo trạng thái và cách sửa.
- Manifest model pin revision + SHA-256 + size, tải `.part` rồi replace, verify cả bản sao ngoài, tái dùng thư mục model sẵn có kiểu chỉ-đọc.
- Probe tích hợp trả lỗi có cấu trúc (phân biệt không-hỗ-trợ-vision / sai key / mất mạng) thay vì 500; mask secret + chống mask-echo.
- Phát lại nguyên payload khi session hết hạn; báo `effective_*` params và `alpha_method` để tái lập/truy vết.
- Lớp MCP tool tách khỏi SDK + khe MockTransport; tương thích hai thế hệ SDK bằng lọc kwargs theo chữ ký.
- Same-origin + không CORS + loopback mặc định cho app local; `trust_env=False` cho kết nối localhost.

**Không nên học:**

- Singleton client bị mutate theo request (endpoint/key/session dùng chung) — hãy truyền cấu hình bất biến theo lời gọi.
- Mang key đã lưu sang endpoint ghi đè; phơi cổng Docker không auth; lưu key plaintext không quyền file.
- Cấu hình/UI chết (`thinking`, sampler không gửi, providers dự phòng) và metadata ghi giá trị không thực gửi.
- Dependency ma (rembg không khai báo) và dependency thừa (`openai` không dùng); optional thả nổi không trần, core pin không lock transitive.
- Nuốt lỗi tích hợp thành `[]`/chuỗi generic, timeout một cỡ cho mọi lời gọi, không retry 429/5xx.
