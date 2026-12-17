# Audit TT_AutoManga — Góc 5: Concurrency, hàng đợi, hiệu năng, khả năng mở rộng

- **Đối tượng:** `TT_AutoManga` tại `master@5f4bfb753e4239ac1d0711327002d7b6dbe59f95` (theo nhiệm vụ giao).
- **Phương pháp:** audit tĩnh, chỉ đọc text. Không chạy code/test/benchmark, không cài đặt, không dùng git, không sửa repo. Mọi nhận định hiệu năng dưới đây là **suy luận tĩnh từ cấu trúc code**, không phải số đo.
- **Bối cảnh đánh giá:** code tự định vị là app local một tiến trình (uvicorn không khai báo `workers`, mặc định loopback — `backend/main.py:182-200`; Docker/compose cũng một container một tiến trình — `Dockerfile`, `docker-compose.yml`). Tôi chấm theo cả hai thước: (a) dùng local 1 người dùng/1 agent, (b) mở rộng nhiều project/người dùng như góc nhìn yêu cầu. Điểm cuối nghiêng về (b) nhưng có ghi rõ phần nào chỉ là nợ khi vượt khỏi (a).

## 1. Phạm vi / file đã soi

Đọc kỹ (core liên quan trực tiếp):

- Hàng đợi/batch: `backend/jobs.py` (toàn bộ), `backend/api/agent.py:314-745` (generate/batch/jobs), `backend/api/prompt.py`, `backend/agent_cli.py` (bề mặt batch), `backend/mcp_tools.py:178-210` (qua grep).
- Lưu trữ/khóa/race: `backend/storage/manager.py`, `backend/storage/asset_store.py`, `backend/api/project.py`, `backend/api/assets.py`, `backend/api/archive.py`, `backend/core/config.py:100-150`, các JSON store phụ (`characters.py`, `layouts.py`, `composer_templates.py`, `character_templates.py` — qua grep + đọc đoạn liên quan), `frontend/src/components/composer/ComposerTab.tsx:320-415` và `frontend/src/store/projectStore.ts:100-175` (autosave phía client).
- Render/export nặng: `backend/render/renderer.py`, `backend/render/export_service.py`, `backend/render/resolve.py`, `backend/render/thumbnails.py`, `backend/render/fonts.py`, `backend/render/alpha_fallback.py`, `backend/api/render.py`, `backend/api/export.py`, `backend/api/agent.py:790-900,1435-1664` (thumbnail/preview/upscale/tagger/QC/export).
- Client upstream + inference: `backend/core/swarmui_client.py`, `backend/core/openai_client.py`, `backend/inference.py`, `backend/tagger.py` (khóa/session qua grep + đoạn liên quan), `backend/main.py` (lifespan, cleanup, cách chạy server).
- Test liên quan (chỉ đọc tên/khẳng định, không chạy): `backend/tests/test_job_control.py`, `test_export_streaming.py`, `test_save_guard.py`.

Không soi sâu: logic nghiệp vụ storyboard/composer, UI rendering phía frontend (ngoài autosave), bảo mật (góc khác).

## 2. Lõi hoạt động thế nào

1. **Một tiến trình, một event loop.** FastAPI + uvicorn một worker (`backend/main.py:200`). Hầu như mọi handler là `async def`, kể cả handler làm việc đồng bộ nặng (render PIL, zip, ghi JSON). Chỉ 5 chỗ dùng `run_in_executor` (upscale, doctor, tagger, QC, extract-appearance — `backend/api/agent.py:1481,1517,1551,1615`, `backend/api/characters.py:126`).
2. **Batch generation là hàng đợi trong bộ nhớ.** `POST /api/agent/generate-batch` tạo `Job` trong dict toàn cục, chạy bằng `asyncio.create_task` và trả 202 (`backend/api/agent.py:676-695`). Mỗi job có `asyncio.Semaphore` riêng, concurrency bị kẹp 1–4 (`backend/jobs.py:112-120`); `_run_items` tạo coroutine cho mọi item rồi `asyncio.gather` (`backend/jobs.py:227-246`). Cancel là hợp tác (kiểm tra cờ trước khi item bắt đầu), retry chỉ chạy lại item `error/cancelled` và có cờ `retrying` chống double-submit (`backend/jobs.py:165-224`). Job terminal được append snapshot vào JSONL history, khôi phục read-only khi khởi động, không resume được (`backend/jobs.py:1-8,56-109`). Bảng job được tỉa LRU ở mức 32 job terminal (`backend/jobs.py:50-54,123-136`).
3. **Một item generation** (`_do_generate`, `backend/api/agent.py:521-642`): chuẩn bị prompt đồng bộ (đọc project, đọc file ảnh init/mask thành base64), rồi với từng variant (1–4, chạy tuần tự) gọi SwarmUI qua httpx async, decode base64, có thể chạy alpha-fallback đồng bộ, nhúng metadata PNG bằng cách re-encode toàn bộ ảnh, encode lại base64, lưu asset (ghi file + ghi lại toàn bộ `index.json`), cuối cùng load lại project và ghi lại toàn bộ `project.json` để gắn ảnh vào panel.
4. **Lưu trữ là file JSON toàn cục, không DB.** Mỗi project một thư mục + `project.json` ghi đè toàn bộ (`backend/storage/manager.py:84-100`); asset là file phẳng + một `index.json` chung cho mọi project, giữ trong RAM và flush toàn bộ mỗi lần thêm/xóa (`backend/storage/asset_store.py:24-28,46-71`). Settings, characters, layouts, templates, archive metadata đều là file JSON ghi đè toàn bộ tương tự.
5. **Render/export đồng bộ trong handler.** `render_page` dựng canvas RGBA, mỗi element tạo một layer **toàn trang** rồi `alpha_composite` (`backend/render/renderer.py:24-38,72-81`). Export dùng generator render từng trang một, đẩy qua sink PDF/ZIP/PNG-dir trong một lượt (`backend/render/export_service.py:49-124`) — nhưng sink PDF/ZIP tích lũy toàn bộ output trong `BytesIO`, và handler gọi nó trực tiếp trong event loop (`backend/api/render.py:40-57`, `backend/api/agent.py:1648-1664`).
6. **Upstream client là singleton mutable dùng chung.** Một `swarm_client` (address + session_id dùng chung, không khóa — `backend/core/swarmui_client.py:5-45,260`), một `client` OpenAI (endpoint/api_key/model bị ghi đè theo từng request — `backend/core/openai_client.py:8-36,265`), một `settings` toàn cục (`backend/core/config.py:149-150`). Mỗi lần gọi upstream tạo `httpx.AsyncClient` mới (không pool dùng chung).

## 3. Điểm mạnh

1. **Batch có kỷ luật cơ bản đúng chỗ đắt nhất.** Concurrency mỗi job kẹp 1–4 (`jobs.py:116`) — hợp lý vì bottleneck thật là GPU/SwarmUI, không phải CPU local. Cancel hợp tác + idempotent, retry có guard chống chạy trùng (`jobs.py:44-47,178-191`), snapshot không chứa base64 init/mask nên poll nhẹ (`jobs.py:139-160`), giữ strong-reference cho background task chống GC (`agent.py:672-674,690-692`). Test `test_job_control.py` bao phủ cancel/retry theo đúng các tính chất này.
2. **Chống phình bộ nhớ bảng job có ý thức.** `_MAX_JOBS=32` + evict job terminal cũ nhất, kèm comment rõ payload chứa base64 (`jobs.py:50-54,123-136`); history JSONL có rotate 5MB/giữ 200 snapshot (`jobs.py:56-94`).
3. **Export một lượt, một trang trong RAM.** `_iter_rendered` render lười từng trang, nhả tham chiếu sau mỗi trang, nhiều sink dùng chung một lượt render (`export_service.py:49-124`); comment lượng hóa đỉnh RAM một trang scale 8 (~138MB RGBA) cho thấy tác giả đã nghĩ về sách dài/in ấn. Đây là phần "streaming" thật ở tầng render, dù tầng output chưa stream (xem điểm yếu 4).
4. **Asset tách khỏi project.json + cache bất biến.** Ảnh không còn nhúng base64 vào project (chuẩn hóa khi save — `manager.py:63-82`), file asset phục vụ với `Cache-Control: immutable` 1 năm (`assets.py:63-76`), thumbnail template cache theo content-hash + ghi tmp-rồi-rename (`thumbnails.py:66-87`), URL thumbnail chứa fingerprint chống cache cũ (`agent.py:826-850`).
5. **Việc nặng local đúng chỗ được đẩy khỏi event loop.** Upscale/tagger ONNX chạy trong executor, session model cache dùng chung và tạo dưới `threading.Lock` (`inference.py:55-56,129-142`; `tagger.py:78,204-237`), upscale có trần 64MP đầu ra kèm ước lượng RAM (`inference.py:170-177`), tải model theo chunk 1MB + verify hash (`inference.py:96-127`). QC tag từng panel tuần tự trong executor thay vì song song tràn lan (`agent.py:1600-1635`) — chậm nhưng không tự DoS GPU/CPU.
6. **Gắn ảnh vào panel đọc lại project tươi.** Sau generation dài, `_save_panel_image` load lại project mới nhất rồi mới sửa một panel (`assets.py:39-60`), nên batch nhiều panel cùng project không ghi đè lẫn nhau bằng snapshot cũ ở bước gắn ảnh — điểm này quan trọng và làm đúng.
7. **Save-guard chống mất dữ liệu do client cũ** (panels rỗng không xóa storyboard, settings merge theo key — `project.py:28-53`) và orphan-cleanup khi khởi động có luật "không chứng minh được thì không xóa" (`main.py:19-110`). Không phải concurrency thuần, nhưng giảm hậu quả của race autosave.

## 4. Điểm yếu / sai lầm

Mức nghiêm trọng: **Cao** = mất dữ liệu/treo hệ khi dùng đúng tính năng đã quảng bá (batch, export, autosave + agent); **Trung bình** = suy giảm rõ khi scale project/người dùng; **Thấp** = lãng phí/đuôi dài.

### 4.1. [Cao] Không có giới hạn concurrency toàn cục — semaphore chỉ theo từng job

`create_job` tạo semaphore riêng cho mỗi job (`jobs.py:118`), nhưng không có trần cho: số job chạy đồng thời, số item mỗi batch, hay tổng request generation. `GenerateBatchRequest.jobs` không có `max_length` (`agent.py:666-669`), `create_job` không kiểm tra số job đang active; `_evict_old_jobs` chỉ tỉa job **terminal** khi tạo job mới, nên 100 job đang chạy thì bảng phình vô hạn bất chấp `_MAX_JOBS=32` (`jobs.py:123-136`). Đường single-generate (`agent.py:651-663`), legacy UI (`assets.py:117-171`) và character-image đều gọi thẳng `_do_generate` ngoài mọi hàng đợi. Hệ quả tĩnh: N client/agent cùng submit batch concurrency=4 → 4N request đồng thời dồn vào một SwarmUI/GPU, cộng N×(payload base64 giữ trong RAM). Không có backpressure, không 429, không hàng đợi FIFO toàn cục, không công bằng giữa project/người dùng. Với 1 người dùng local đây là "tự bắn chân"; với nhiều người dùng là sập upstream đầu tiên.

Thêm: `_run_items` tạo coroutine cho **mọi** item ngay từ đầu (`jobs.py:242`) — batch 10.000 item thì 10.000 coroutine + payload cùng tồn tại dù semaphore chỉ cho 4 chạy. Và endpoint retry **await toàn bộ** quá trình retry trong HTTP request (`agent.py:722-735` gọi `retry_failed` → `_run_items`), khác hẳn batch trả 202: client/proxy timeout giữa chừng dễ khiến người gọi tưởng thất bại và submit lại, trong khi server vẫn chạy tiếp.

### 4.2. [Cao] Việc CPU/IO đồng bộ nặng chạy ngay trong event loop

Đây là bottleneck kiến trúc lớn nhất. Handler `async def` nhưng gọi thẳng code đồng bộ:

- Render trang + encode PNG: `api/render.py:24-32`, preview `agent.py:1439-1450`.
- Export toàn bộ sách: `api/render.py:40-57`, `agent.py:1648-1664`, và cả họ export legacy `api/export.py:59-239` (đọc ảnh, reportlab, zip deflate — tất cả đồng bộ).
- Trong mỗi item generation: đọc file + base64 init/mask (`agent.py:348-370`), alpha-fallback/rembg (`agent.py:577-580`, `alpha_fallback.py:20-49`), re-encode PNG nhúng metadata (`agent.py:373-399`), decode/encode base64 nhiều vòng (`agent.py:556,589-613`), ghi asset + flush index (`asset_store.py:53-71`), load+ghi toàn bộ project (`assets.py:39-60`).
- Mọi CRUD project/settings/templates/archive: load + dump toàn bộ file JSON đồng bộ (`manager.py:84-111`, `config.py:141-145`, `archive.py:71-87`...).
- Persist/rotate job history đồng bộ ngay trong vòng chạy job (`jobs.py:82-109,246`); `_load_history` đọc **toàn bộ** file rồi mới cắt 200 dòng cuối (`jobs.py:64-72`).

Suy luận tĩnh: trong lúc export một cuốn dài hoặc render scale 8, event loop bị chiếm trọn — health check, poll job, autosave, và cả việc nhận kết quả SwarmUI của batch đang chạy đều đứng chờ. Concurrency=4 của batch vì thế bị serialize ở mọi đoạn hậu xử lý ảnh; tăng concurrency không tăng throughput tương ứng, mà còn tăng tranh chấp. Tác giả đã biết mẫu đúng (executor cho ONNX) nhưng chưa áp cho render/export/hậu xử lý — đây là món nợ hiệu năng đáng trả nhất, và cũng là lý do hệ thống không thể phục vụ nhiều người dùng dù upstream còn rảnh.

### 4.3. [Cao] Ghi project: last-writer-wins, không version, không atomic

- `save_project` ghi thẳng vào `project.json` bằng `open(..., "w")` — truncate rồi dump, không tmp+rename, không fsync (`manager.py:96-99`). Crash/mất điện giữa chừng = project.json cụt. (Asset index và thumbnail thì có tmp+rename — `asset_store.py:46-51`, `thumbnails.py:83-87` — nên đây là thiếu nhất quán, không phải thiếu hiểu biết.) Các JSON store phụ cũng ghi thẳng tương tự (`config.py:143-145`, `archive.py:84-87`, `characters.py:33-36`...).
- Không có khóa theo project, không `updatedAt`/ETag/version check ở bất kỳ đường ghi nào. Trong **một** tiến trình, đoạn load-sửa-save đồng bộ không có `await` ở giữa (vd `agent.py:160-197`) thì thực tế được serialize bởi event loop — phần này an toàn hơn vẻ ngoài. Race thật nằm ở **snapshot cũ bắc qua `await`** và **client giữ bản sao cũ**:
  - Storyboard: load project, `await` LLM (có thể hàng chục giây–phút), rồi ghi đè `project["panels"]` lên bản snapshot cũ và save toàn bộ (`agent.py:260-311`). Mọi sửa đổi trong lúc chờ (autosave composer, patch panel, batch gắn ảnh) bị cuốn mất; chế độ append còn ghép panels cũ vào.
  - Extract-appearance: load characters, `await` tagger/LLM, rồi ghi đè toàn bộ file characters từ snapshot cũ (`characters.py:109-114,126-196`).
  - Autosave composer gửi **toàn bộ** project (panels + pages) mỗi 2 giây sau khi pages đổi, không kiểm tra version, lỗi thì nuốt im lặng (`ComposerTab.tsx:355-379`); phía server chỉ có save-guard cho panels-rỗng/settings (`project.py:35-46`), còn composerPages/name/panels-không-rỗng thì client cũ thắng tuyệt đối. Hai tab, hoặc UI + agent cùng sửa một project, là mất việc của bên ghi trước mà không ai được báo.
  - `_do_generate` kiểm tra panel tồn tại trên snapshot lúc bắt đầu (`agent.py:619-633`); nếu panel/project bị xóa trong lúc generate, `_save_panel_image` lặng lẽ không gắn gì nhưng vẫn trả `applied=True` (`assets.py:42-60`, `agent.py:630-635`) — sai lệch trạng thái, không phải mất dữ liệu, nhưng làm agent tin nhầm.
- Xóa project là `shutil.rmtree` không khóa (`manager.py:114-120`): xóa trong lúc batch đang chạy → item xong sẽ load không thấy project (may là không tái tạo), nhưng export/preview đang đọc asset có thể lỗi giữa chừng; không có cơ chế "project đang bận".

### 4.4. [Trung bình–Cao] Bộ nhớ: base64 và BytesIO nhân bản ở mọi tầng

- Ảnh đi qua hệ thống dưới dạng data-URL base64 gần như toàn trình: SwarmUI trả base64 → decode → (alpha) → re-encode PNG → encode base64 thành dataurl → `save_dataurl` decode lại (`agent.py:556-613`, `asset_store.py:73-77`). Mỗi variant giữ đồng thời vài bản sao (bytes gốc, bản re-encode, chuỗi base64 ~+33%, PIL image). Upload cũng `await file.read()` toàn bộ vào RAM, không trần kích thước (`assets.py:78-115`); request export legacy chứa mọi trang dạng dataUrl trong một JSON (`export.py:48-57,160-239`).
- Export "streaming" chỉ stream ở tầng render: `_PdfSink`/`_ZipSink` tích lũy **toàn bộ** PDF/ZIP trong `BytesIO` (`export_service.py:66-99`), format `both` giữ cả hai, `export_pages` còn ghi thêm thư mục PNG từng trang và `write_bytes(sink.finish())` sao chép thêm một bản (`export_service.py:130-164`). `POST /api/render/export` trả `Response(content=bytes)` giữ toàn bộ trong RAM (`render.py:46-57`) thay vì `FileResponse`/streaming. Archive download cũng zip toàn bộ vào `BytesIO` rồi mới "StreamingResponse" trên buffer đã đầy (`archive.py:259-292`) — tên streaming, bản chất không.
- Export legacy còn để lại thư mục ảnh trung gian và file zip/pdf trong `data/exports` không dọn (`export.py:124-158`); agent export đặt tên theo giây (`agent.py:1657`) nên hai export cùng project trong cùng một giây ghi đè chung `pages_dir`/pdf/zip — race thật, dù hẹp.
- Không trần đầu vào ở các bề mặt nặng: số trang/element, `width/height` của page (scale kẹp 0.5–8 nhưng kích thước gốc từ dict tự do — `render.py:19-27`, `renderer.py:26-28`), số scenes batch-enhance (`prompt.py:24-30,84-119` chạy tuần tự từng scene, mỗi scene một LLM call tối đa 300s — request có thể treo hàng giờ), số jobs/payload. Một request render với page 100000×100000 scale 8 là yêu cầu cấp phát hàng chục GB — không có guard kiểu trần 64MP như inference đã làm (`inference.py:170-177`).

### 4.5. [Trung bình] Renderer lãng phí theo hệ số element × diện tích trang

Mỗi element cấp phát layer RGBA **toàn trang**, paste, có thể rotate toàn trang, rồi `alpha_composite` toàn trang (`renderer.py:36-38,72-81`): chi phí O(số element × W × H) cả CPU lẫn cấp phát, kể cả element nhỏ như một bong bóng thoại. Ảnh nguồn được `convert("RGBA")` ở độ phân giải gốc rồi mới crop/resize (`renderer.py:95-126`), không dùng `Image.draft`/thumbnail để giảm decode; cùng một asset dùng ở nhiều element/trang bị resolve + decode lại mỗi lần, không cache (`resolve.py:8-23`). Font cache không giới hạn và khóa theo `(path, round(size))` — size float từ vòng auto-shrink nhân thêm khóa, nhưng tệ hơn: `_find_font` quét thư mục font người dùng **mỗi lần** gọi `get_font` kể cả khi đã cache (`fonts.py:33-80`), và cache không khóa (an toàn thực tế vì render chạy trong event loop — nhưng sẽ thành race ngay khi ai đó đẩy render vào executor như nên làm ở 4.2). Suy luận tĩnh: trang nhiều element ở scale cao là nơi export chậm nhất, và nó chậm tuyến tính theo element chứ không theo diện tích thật của element.

### 4.6. [Trung bình] Chi phí O(N) toàn cục trên đường nóng: asset index, list project

- Mỗi asset lưu vào đều dump lại **toàn bộ** `index.json` (indent=2) dưới khóa (`asset_store.py:46-71`): batch 100 ảnh trên kho 10.000 asset = 100 lần ghi file index cỡ MB, tất cả đồng bộ trong event loop, serialize lẫn nhau qua `threading.Lock` (khóa này còn giữ trong lúc ghi đĩa). Đây là bottleneck tăng dần theo tuổi kho ảnh — đúng thứ sẽ đau nhất với sách dài/nhiều project. `find()` quét tuyến tính toàn bộ index rồi sort (`asset_store.py:82-99`); `get/find/ids/path_for` không lấy khóa trong khi `save/remove` sửa dict dưới khóa (`asset_store.py:79-135`) — hiện tại phần lớn chạy cùng event loop nên ít nổ, nhưng executor threads + startup cleanup (`main.py:77-98`) làm tính thread-safe này mong manh.
- `list_projects` load và parse **toàn bộ** mọi `project.json` (gồm panels/pages) chỉ để trả danh sách/covers (`manager.py:50-61`, dùng ở `project.py:19-25,70-85` và `agent.py:140-148`). Nhiều project lớn → mỗi lần mở UI là parse toàn bộ dữ liệu. Không có file metadata nhẹ, không cache theo mtime.
- Tương tự, mọi thao tác archive/characters/templates load+ghi toàn bộ file (`archive.py:71-87` và các store phụ); `load_metadata` được gọi lại ở từng request kể cả list.

### 4.7. [Trung bình] Singleton mutable dùng chung: session, cấu hình LLM, settings

- SwarmUI: `ensure_session`/`get_session` không khóa (`swarmui_client.py:15-45`); batch concurrency=4 khởi động lạnh → 4 lần `GetNewSession` đua nhau, ghi đè `session_id` lẫn nhau; `check_connection` cũng ghi đè session đang dùng (`swarmui_client.py:54-68`); một request gặp `invalid_session_id` đặt `session_expired=True` và xin session mới trong khi request khác đang bay với session cũ (`swarmui_client.py:193-219`) — cơ chế replay cứu được phần lớn, nhưng đây là race có thật và tốn request thừa. `update_address` từ một request legacy đổi địa chỉ SwarmUI cho **mọi** request sau đó (`assets.py:131-132`, `swarmui_client.py:11-12`).
- OpenAI: mỗi request `reload_from_settings()` rồi `update_config(endpoint/api_key/model)` lên singleton, sau đó mới `await` (`prompt.py:50-58,89-97`; `agent.py:263-270`). Hai request đồng thời với endpoint/model/key khác nhau sẽ giẫm nhau: request A có thể gửi bằng cấu hình của B — gồm cả **api_key của B gửi tới endpoint của A** trong trường hợp xấu. Đây là lỗi correctness/riêng tư khi nhiều người dùng, không chỉ hiệu năng. (Tôi chỉ nêu loại + đường dẫn, không trích giá trị secret nào.)
- Settings toàn cục bị đọc lại nhiều lần trong một generation (steps/cfg/width/height/sampler đọc ở từng variant — `agent.py:538-554,583-588`): đổi settings giữa batch làm các variant/item không nhất quán với nhau, metadata ghi lại cũng theo giá trị lúc đó. Không có snapshot cấu hình theo job.
- Mỗi upstream call tạo `httpx.AsyncClient` mới (`swarmui_client.py:20,55,72,97,193,240`; `openai_client.py:75`): không connection pool/keep-alive dùng chung, thêm chi phí TLS/handshake mỗi ảnh (nhỏ so với thời gian generate, nhưng đáng kể với LLM enhance hàng loạt và list models), và không có `Limits` để chặn số kết nối đồng thời ở tầng HTTP.

### 4.8. [Trung bình] Không mở rộng ngang được; trạng thái sống trong một tiến trình

Jobs, semaphore, asset index trong RAM, session, settings, font cache đều là trạng thái của một tiến trình (`jobs.py:49-60`, `asset_store.py:24-28,136`, `main.py:200` không workers). Chạy 2 worker/replica là vỡ ngay: job submit ở worker A poll ở worker B → 404; hai tiến trình cùng flush `index.json`/`project.json` từ bản RAM cũ → mất asset entry/ghi đè project; history JSONL append đua nhau. Restart giữa batch = mất job đang chạy, chỉ còn snapshot terminal để xem, phải submit lại từ đầu (`jobs.py:1-8`) — tác giả thừa nhận và chọn đánh đổi này cho app local, nhưng nó đặt trần cứng: **một máy, một tiến trình, một người dùng tại một thời điểm** là mô hình vận hành duy nhất đúng. Cũng không có hàng đợi bền (durable queue), không ưu tiên, không giới hạn theo project/người dùng, không metrics/độ sâu hàng đợi để vận hành.

### 4.9. [Thấp] Các điểm đuôi khác

- Cancel không ngắt được item đang chạy và không có timeout theo item ngoài httpx 300s/variant (`swarmui_client.py:193`); item 4 variant có thể giữ slot ~20 phút sau khi đã cancel job.
- Batch-enhance LLM chạy tuần tự tuyệt đối (`prompt.py:108-115`) trong khi batch ảnh có concurrency — hai chính sách ngược nhau cho cùng loại việc chờ upstream; không có concurrency kẹp kiểu 2–4 cho LLM.
- Thumbnail: hai request đầu tiên cùng template/scale ghi chung một tên tmp xác định `.{key}.tmp` (`thumbnails.py:81-87`) — trong một event loop thì serialize nên khó nổ, nhưng nếu render được đẩy sang thread như khuyến nghị 4.2 thì tmp cần tên duy nhất theo request.
- `_persist_snapshot` + `_rotate_history`: nếu 200 snapshot cuối vẫn >5MB, mỗi job terminal lại đọc+ghi toàn bộ file history (`jobs.py:82-109`).
- QC/upscale/tagger dùng executor mặc định không trần hàng đợi riêng: nhiều request upscale đồng thời (mỗi cái tới ~64MP đầu ra) xếp hàng trong thread pool mặc định và cùng giữ RAM; session ONNX dùng chung không khóa quanh `sess.run` (`inference.py:129-142,178-210`) — tính an toàn phụ thuộc onnxruntime, code không tự bảo đảm.

## 5. Điểm /10 + lý do + độ tin cậy

**Điểm: 5,0/10** cho góc concurrency/hiệu năng/mở rộng.

Lý do: nền móng cho app local một người dùng là tử tế và có ý thức — batch có semaphore kẹp, cancel/retry có guard, export render từng trang, asset tách file + cache bất biến, ONNX đẩy vào executor có trần bộ nhớ. Nếu chỉ chấm "một người dùng, một agent, sách vừa" tôi sẽ cho khoảng 6,5/10. Nhưng góc này hỏi cả nhiều project/người dùng và khả năng mở rộng, ở đó hệ thống chạm trần cứng ở nhiều tầng cùng lúc: không giới hạn toàn cục/backpressure (4.1), event loop bị việc đồng bộ chiếm trọn (4.2), ghi project last-writer-wins không atomic (4.3), bộ nhớ nhân bản base64/BytesIO không trần đầu vào (4.4), và trạng thái một-tiến-trình không chạy hai worker được (4.8). Đây không phải lỗi vụn — là giới hạn kiến trúc, dù là giới hạn có chủ đích cho local-first.

**Độ tin cậy: trung bình–cao** cho các kết luận cấu trúc (khóa, hàng đợi, atomicity, trạng thái tiến trình — đọc trực tiếp từ code, bằng chứng file:dòng ở trên). **Trung bình** cho mức độ đau hiệu năng thực tế (O(N) index, layer toàn trang, chặn event loop): hướng và hệ số tăng trưởng suy ra chắc từ code, nhưng ngưỡng "đau ở quy mô nào" cần benchmark với dữ liệu thật mới chốt được — audit này không chạy benchmark theo đúng phạm vi giao.

## 6. Đáng học / không nên học

**Đáng học:**

1. Kẹp concurrency theo bottleneck thật (GPU) thay vì theo CPU, cancel hợp tác + retry có guard chống double-submit, snapshot poll không chứa payload nặng (`jobs.py`).
2. Export một lượt qua nhiều sink, render lười từng trang và nhả tham chiếu — mẫu đúng cho sách dài (`export_service.py:49-124`), kể cả khi tầng output còn cần streaming thật.
3. Tách asset khỏi document JSON, URL bất biến + cache dài, thumbnail content-hash (`asset_store.py`, `assets.py:63-76`, `thumbnails.py`).
4. Trần bộ nhớ tường minh cho việc nặng (64MP upscale) và đẩy ONNX vào executor với session cache có khóa (`inference.py`).
5. Đọc lại trạng thái tươi ngay trước khi ghi điểm nhỏ (gắn ảnh panel — `assets.py:39-60`) và save-guard chống client cũ xóa dữ liệu (`project.py:35-46`).

**Không nên học:**

1. `async def` + việc đồng bộ nặng trong handler (render/export/zip/ghi JSON) — hoặc handler thường để framework đẩy threadpool, hoặc executor/process pool có trần cho CPU-bound.
2. Semaphore theo job mà không có trần toàn cục, không giới hạn số job/item/payload, không backpressure.
3. Ghi đè toàn bộ file JSON không atomic, không version/khóa theo project, autosave toàn-document last-writer-wins.
4. Singleton client mutable bị cấu hình lại theo từng request (đặc biệt khi cấu hình chứa khóa API) và session dùng chung không khóa.
5. Flush toàn bộ index mỗi lần thêm một asset; list bằng cách parse toàn bộ mọi document; base64 làm định dạng vận chuyển nội bộ giữa các tầng trong cùng tiến trình.
6. Đặt tên "streaming" cho buffer đã tích lũy đủ trong RAM — hoặc stream thật tới đĩa/socket, hoặc ghi rõ đỉnh bộ nhớ như export_service đã làm ở tầng render.
