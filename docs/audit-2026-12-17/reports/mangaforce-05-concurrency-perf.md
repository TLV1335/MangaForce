# Audit MangaForce — Góc 5: Concurrency, hàng đợi, hiệu năng, khả năng mở rộng

- **Đối tượng:** MangaForce `main@d148b2197b887efd7ce7c264005140bc4218dbcb` tại `~/workspace/mangaforce-audit/repos/MangaForce`.
- **Phương pháp:** audit tĩnh, chỉ đọc text; không chạy code/test/install/benchmark, không git, không sửa repo, không đọc TT_AutoManga. Mọi ước lượng hiệu năng/bộ nhớ dưới đây là **suy luận tĩnh** từ kích thước ảnh và cấu trúc vòng lặp, không phải số đo.
- **Điểm: 4,5/10. Độ tin cậy: trung-cao** cho kiến trúc luồng/khóa (đọc trực tiếp core), **trung bình** cho mức bottleneck thực tế vì chưa đo GPU/tunnel/ComfyUI và hành vi queue phía server nằm ngoài repo.

## 1. Phạm vi / file đã soi

Core: `scripts/run_chapter.py` (1010 dòng), `scripts/comfy_client.py` (2112), `scripts/pipeline_core.py` (1488), `scripts/reviewer_server.py` (1578), `scripts/manga_compositor.py` (776), `scripts/auto_qa.py` (810); lướt các điểm gọi phụ (`generate_char_ref.py`, `generate_pose_bank.py`, `bootstrap_registry.py`, `sync_kaggle_dataset.py`) và `pyproject.toml` (chỉ Pillow là dependency runtime — không có thư viện queue/async/job nào). Tìm kiếm toàn `scripts/` cho `asyncio/concurrent/multiprocessing/Queue/Semaphore/file-lock`: không có; `threading` chỉ xuất hiện ở reviewer.

## 2. Lõi hoạt động thế nào

Mô hình là **pipeline đồng bộ, đơn tiến trình, đơn luồng, chạy theo stage** — không có job model riêng:

1. `run_chapter.run_chapter()` chạy tuần tự từng stage (nemu → draft → refine/direct): render toàn bộ panel → QA toàn bộ → reroll panel fail → compose từng trang → export PDF/CBZ (`run_chapter.py:508,545-548,659,711-751`).
2. `comfy_client.render_storyboard()` là vòng lồng trang→panel; với **mỗi** panel: upload pose/OC/draft → `queue_prompt` (POST `/prompt`) → `poll_history` chặn chờ tới khi xong → download → copy sang file active → mới sang panel kế (`comfy_client.py:1754,1758,1889-1908`). Tức client không bao giờ có hơn 1 job trong hàng đợi ComfyUI.
3. QA (`auto_qa.evaluate_panels_dir`) chấm từng panel tuần tự, gồm VLM Ollama và InsightFace nếu mode full (`auto_qa.py:663,687-736`); reroll trong `run_chapter.py:201-224` cũng tuần tự từng panel fail, tối đa 2 lần/panel.
4. Reviewer là `ThreadingHTTPServer` nhưng mọi handler nghiệp vụ dùng **một `threading.Lock` toàn cục** (`reviewer_server.py:255,266-267`).
5. Trạng thái nằm hết trên filesystem của một chương: `storyboard.json`, `drafts/`, `panels/`, `revisions/rNN.png`, `approvals/page_NN.json`, `runs/<run_id>/page_NN.json`. Không DB, không hàng đợi bền, không worker.

## 3. Điểm mạnh

- **Tuần tự là lựa chọn hợp lý cho 1 GPU/1 người dùng:** ComfyUI tự serialize trên một GPU, nên không song song hóa phía client tránh được tranh VRAM, đổi thứ tự output và race revision. Đơn giản, dễ đoán, đúng quy mô công cụ cá nhân hiện tại.
- **Validate toàn bộ selection trước khi gọi mạng** (`comfy_client.py:1645-1671`): panel lỗi prompt không để lại trang submit dở dang; trùng `panel_id` bị chặn.
- **Atomic write đúng kỹ thuật ở các đường nóng:** ghi temp cùng thư mục bằng `mkstemp` + `os.replace`, dọn temp khi lỗi — lặp ở `pipeline_core.py:68-82`, `comfy_client.py:1395-1405`, `reviewer_server.py:284-299`. Reader không thấy file ghi dở.
- **Poll có backoff** 1s → tối đa 4s, deadline bằng `time.monotonic` (`comfy_client.py:1328-1359`); retry HTTP chỉ cho 502/503/504 + lỗi mạng, backoff lũy thừa (`comfy_client.py:1019-1037`).
- **Kích thước render bị chặn ~1 MP** cho cả draft lẫn final (`pipeline_core.py:239-272`: draft 0,95–1,05 MP, final quanh 1024²), trang cố định 1600×2260 (`pipeline_core.py:24-25`) → bộ nhớ mỗi panel/trang dự đoán được. Hash file theo chunk 64 KB (`pipeline_core.py:44-52`), QA thu nhỏ 128×128 trước khi tính color drift (`auto_qa.py:154`), CBZ ghi zip trực tiếp từ file (`manga_compositor.py:683-689`), face analyzer được cache trong biến module thay vì nạp lại mỗi panel (`auto_qa.py:28,50-60`).
- **Lọc theo trang/panel** (`page_filter`, `panel_id_filter`) cho phép reroll 1 panel mà không chạy lại chương; reroll QA có trần cứng 2 (`run_chapter.py:201-205`) nên chi phí GPU bị chặn.
- **Reviewer khóa nhất quán trong một tiến trình:** save/approve/select/reroll/refine/GET storyboard đều dưới cùng lock, nên không có lost-update giữa các tab của cùng server; body JSON bị chặn 10 MB (`reviewer_server.py:62,608`).

## 4. Điểm yếu / sai lầm

### 4.1 Không có job model: không resume, không hủy, timeout để lại job mồ côi — **Nghiêm trọng: Cao (khi chương dài/GPU thuê theo giờ)**

- `render_storyboard` không kiểm tra panel đã có/khớp hash để bỏ qua; chạy lại cùng stage là **render lại mọi panel đã chọn** từ đầu, kể cả panel vừa xong trước khi crash (`comfy_client.py:1754-1910` không có nhánh skip/resume). Revision cũ còn trên đĩa nhưng không được dùng làm checkpoint.
- `prompt_id` chỉ được ghi vào run record **sau khi cả trang xong** (`comfy_client.py:1918-1952`); crash giữa trang là mất dấu job đang chạy phía ComfyUI.
- `poll_history` timeout mặc định 120s (`comfy_client.py:1331`) thì ném `TimeoutError` và bỏ mặc job: không gọi interrupt/cancel, không kiểm tra `/queue`. Job vẫn chiếm GPU; người dùng chạy lại sẽ xếp thêm job trùng lên cùng server. Với panel final + FaceDetailer qua tunnel Kaggle, 120s là trần dễ chạm (suy luận tĩnh).
- Không có trạng thái bền per-panel (queued/running/done/failed), không ưu tiên, không giới hạn đồng thời cấu hình được, không nhiều server/GPU. Mở rộng "nhiều chương" hiện nghĩa là mở nhiều tiến trình CLI thủ công — và xem 4.3, chúng không an toàn khi chạm cùng thư mục/server.

### 4.2 Song song hóa bằng 0: GPU rảnh trong lúc client làm việc khác — **Nghiêm trọng: Trung bình**

Vì submit-chờ-tải là một khối chặn theo từng panel (`comfy_client.py:1889-1908`), trong lúc upload pose/OC, download PNG, hash, copy revision→active, GPU không có job kế tiếp để chạy. Tương tự QA VLM (timeout 45s/panel, `auto_qa.py:344`), compose và export chạy sau khi render xong hết thay vì chồng lấp. **Suy luận tĩnh:** nếu một panel tốn T giây GPU và t giây overhead client/mạng, tổng thời gian ≈ N×(T+t) thay vì ≈ N×T + t nếu submit trước cả hàng đợi; overhead càng đáng kể khi tunnel chậm hoặc panel draft nhanh. Đây không phải lỗi correctness — với 1 GPU, song song phía client chỉ giấu được latency, không tăng throughput GPU — nhưng là trần hiệu năng rõ nhất và chặn đường dùng 2 GPU/2 tunnel.

Kèm theo, **upload lặp không cache:** pose/OC ref được upload lại cho từng panel dù cùng file (`comfy_client.py:1855-1856`), draft cũng vậy ở refine (`:1829`); không dedup theo hash/tên. Chương nhiều panel dùng chung 1 OC ref là N lần truyền cùng một ảnh qua tunnel.

### 4.3 Race liên tiến trình: lock chỉ trong một process, không khóa file — **Nghiêm trọng: Cao nếu chạy song song thật, Thấp với 1 người dùng kỷ luật**

- Toàn repo không có file lock (`fcntl`/lockfile). Lock của reviewer (`reviewer_server.py:255`) không bảo vệ được CLI `run_chapter`/`comfy_client` chạy cùng lúc, hai reviewer cùng chương, hay hai CLI cùng `out_dir`.
- **Cấp số revision kiểu scan-max-rồi-ghi:** `_next_revision_path` quét thư mục lấy `max+1` rồi mới download vào đó (`comfy_client.py:1408-1419`); reviewer cũng vậy (`reviewer_server.py:352-362`). Hai tiến trình cùng panel sẽ chọn cùng `rNN.png` và ghi đè nhau — atomic replace chỉ đảm bảo không rách file, không đảm bảo không mất revision.
- **Load-modify-save không khóa:** approval (`pipeline_core.py:651-657` + các hàm approve/invalidate đọc-rồi-ghi), storyboard trong reviewer, registry trong `generate_char_ref.py:95,147` — hai writer đồng thời = lost update âm thầm. Hash gate phát hiện được một số hệ quả (draft bị sửa sau approve) nhưng không ngăn được.
- **Va chạm namespace phía ComfyUI:** upload đặt `overwrite=true` với tên file gốc (`comfy_client.py:1066,1078`), `filename_prefix` chỉ là `mangaforge_<panel_id>` (`:1276,1303`) — không có chapter/user/run. Hai chương/người dùng chung một ComfyUI server (kịch bản mở rộng) có thể ghi đè input pose/OC/draft của nhau giữa lúc job đang chờ; mức độ phụ thuộc cách server đặt tên output nên ghi nhận là rủi ro, không khẳng định chắc chắn.
- `run_id` của `run_chapter` chỉ có độ phân giải giây (`run_chapter.py:308`): hai run cùng stage trong cùng giây ghi đè run record của nhau. (Phía `comfy_client` dùng uuid 8 hex, tốt hơn: `:1746`.)
- Cập nhật đa file (revision + active + storyboard + approval + trang compose) không có transaction/journal; crash giữa chừng để lại trạng thái lệch mà chỉ hash gate mới bắt được ở lần chạy sau.

### 4.4 Reviewer: đa luồng trên danh nghĩa, khóa toàn cục giữ qua cả lần render — **Nghiêm trọng: Trung bình-Cao cho trải nghiệm, Thấp cho correctness**

`ThreadingHTTPServer` + `daemon_threads=True` (`reviewer_server.py:266-267`) nhưng một lock duy nhất bị giữ trong suốt reroll/refine, **bao gồm toàn bộ thời gian chờ ComfyUI** (`reviewer_server.py:813` mở lock, `:894` gọi render, lock chỉ nhả ở cuối handler; refine tương tự `:1294,1384`). Hệ quả: một reroll 1–2 phút đóng băng mọi request nghiệp vụ khác — tải storyboard, approve, select revision, save — dù chúng không liên quan panel đang render. Chỉ file trang tĩnh/pose index thoát được lock (`:656-693`). Thêm nữa:

- Save storyboard compose lại **toàn bộ trang, cả draft lẫn final**, dưới lock (`reviewer_server.py:735-761`, `_compose_pages_locked:513-533` với `only_missing=False`) — sửa một bong bóng thoại cũng render lại mọi trang.
- GET `/api/storyboard` hash SHA-256 **mọi revision của mọi panel, cả hai mode**, mỗi lần gọi, dưới lock (`reviewer_server.py:640-648,451-510,309-350`). **Suy luận tĩnh:** chi phí mỗi lần tải tăng tuyến tính theo tổng số revision tích lũy — chương càng reroll nhiều, reviewer càng chậm, và không có cache hash theo (path, mtime, size).
- Không giới hạn số thread/request chờ lock, không timeout cho lock, không hàng đợi job: nhiều tab bấm reroll là nhiều thread xếp hàng vô hạn, mỗi cái giữ kết nối HTTP mở suốt thời gian render. Đây là mô hình "request = job" — không có job id để poll trạng thái, đóng tab là mất dấu (dù render vẫn chạy tới cùng trong thread daemon).

### 4.5 Bộ nhớ: toàn file trong RAM ở nhiều điểm, PDF nạp mọi trang — **Nghiêm trọng: Trung bình (tăng theo độ dài chương)**

- `export_pdf` nạp **toàn bộ trang** thành list ảnh RGB rồi mới lưu (`manga_compositor.py:662-679`). **Suy luận tĩnh:** một trang 1600×2260 RGB ≈ 10,8 MB RAM thô; chương 50 trang ≈ 540 MB, 100 trang ≈ 1,1 GB, chưa kể bản sao của encoder PDF. Đây là điểm bộ nhớ tệ nhất và dễ sửa nhất (ghi tăng dần hoặc giảm dpi).
- Mọi đường mạng đều đọc trọn body vào RAM: `resp.read()` (`comfy_client.py:1029`), download ảnh thành `bytes` rồi ghi (`:1515-1519`), upload đọc trọn file + `b"".join` tạo bản sao thứ hai (`:1078-1080`), copy revision→active qua `read_bytes()` (`:1908` — có thể thay bằng copy file/hardlink), reviewer trả trang bằng `read_bytes()` (`reviewer_server.py:679,690`).
- VLM QA gửi ảnh gốc dạng base64 không thu nhỏ (`auto_qa.py:356-360`): +33% kích thước, cộng bản sao khi `json.dumps` payload; panel ~1 MP PNG vài MB thì chưa đau, nhưng ref lớn bất thường sẽ phình. Không có giới hạn kích thước ảnh đầu vào ở bất kỳ đâu (không đặt `Image.MAX_IMAGE_PIXELS`, không kiểm tra dimension trước `img.load()` ở `auto_qa.py:125-126` hay `convert("RGB")` ở `manga_compositor.py:575-576`) — ảnh panel/ref khổng lồ hoặc PNG "bomb" sẽ cấp phát theo kích thước khai báo; Pillow mặc định chỉ cảnh báo ở ngưỡng rất cao.
- Compose một trang giữ canvas 10,8 MB + vài bản sao trung gian mỗi panel (convert RGB → grayscale → autocontrast → convert RGB → resize → crop, `manga_compositor.py:61-68,575-588`, `pipeline_core.py:403-426`) và normalize ở độ phân giải gốc **trước khi** resize về khung trang — lãng phí nhưng bị chặn vì xử lý từng panel một. `load_font` quét thư mục font và nạp lại font cho mỗi trang/mỗi bong bóng (`manga_compositor.py:37-58,120-126,602`) — nhỏ, nhưng là I/O lặp không cache.
- Điểm cộng đã nêu: hash streaming, render ~1 MP, QA thu nhỏ — nên bộ nhớ thường trực của một chương cỡ vừa vẫn ổn; vấn đề là các đỉnh (PDF, base64, ảnh lạ) không có trần.

### 4.6 Retry/timeout có kẽ hở correctness và độ trễ — **Nghiêm trọng: Trung bình**

- `request_with_retry` retry cả POST không idempotent: `queue_prompt` (`comfy_client.py:1307-1325`) nếu server đã nhận job nhưng response mất/timeout/502 ở tunnel, retry sẽ **xếp job thứ hai**; `client_id` giữ nguyên qua các lần retry nhưng không có bằng chứng nó là khóa idempotency phía ComfyUI. Tương tự upload `overwrite=true` retry thì vô hại hơn nhưng vẫn ghi đè input đang dùng.
- Deadline của `poll_history` không phải trần cứng: mỗi vòng poll gọi `request_with_retry(timeout=min(30, max(5, timeout_s)))` với tối đa 4 lần thử (`comfy_client.py:1342`, `1019-1036`), và `remaining` chỉ được kiểm tra sau khi request trả về (`:1352-1359`). **Suy luận tĩnh:** một lần poll treo có thể vượt deadline hàng chục giây tới ~2 phút trước khi báo timeout. Queue/upload cũng vậy: 30s × 4 + backoff cho một panel.
- Không có jitter trong backoff (nhiều client cùng retry sẽ đồng bộ), không phân biệt lỗi "server bận/queue đầy" để chờ lâu hơn, không đọc trạng thái queue để ước lượng ETA hay phát hiện job bị mất phía server (history trống mãi tới timeout).

### 4.7 Ghi không atomic ở các đường phụ và thiếu fsync — **Nghiêm trọng: Thấp-Trung bình**

Kỹ thuật atomic tốt ở core nhưng không nhất quán: `storyboard.json` qua `run_chapter` ghi thẳng `write_text` (`run_chapter.py:62-63`) — đúng file mà reviewer đọc/ghi atomic; `qa_report.json` (`:252`), JSON-out của QA (`auto_qa.py:797`), registry (`generate_char_ref.py:147`, `bootstrap_registry.py:356`), trang compose `canvas.save` thẳng vào đích (`manga_compositor.py:658`), PDF/CBZ ghi thẳng đích (`:673,686`). Crash/mất điện giữa chừng để lại file cụt mà lần chạy sau có thể đọc phải (một số chỗ có try/except, không phải tất cả). Ngoài ra các atomic write không `fsync` file/thư mục: chống được crash tiến trình, không đảm bảo bền qua mất điện — chấp nhận được cho công cụ cá nhân nhưng nên biết rõ.

### 4.8 Khả năng mở rộng nhiều chương / nhiều người dùng — **Nghiêm trọng: Cao nếu đó là mục tiêu, không phải lỗi nếu không**

Kiến trúc hiện tại là "một thư mục chương + một tiến trình + một server ComfyUI + một người duyệt". Không có: hàng đợi job bền, worker pool, phân phối nhiều GPU, tách tenant/user, khóa liên tiến trình, cache upload/hash, giới hạn tài nguyên, hay API bất đồng bộ (submit → job id → poll/webhook). Reviewer bind loopback và khóa toàn cục nên về bản chất là một người dùng. Muốn mở rộng phải thêm tầng job/queue thật; chỉ "thêm thread vào vòng panel" sẽ va ngay các race ở 4.3 và namespace ở phía ComfyUI.

## 5. Bottleneck xếp hạng (suy luận tĩnh)

1. **GPU ComfyUI** — đúng bản chất bài toán; mọi thứ khác là overhead quanh nó.
2. **Latency tuần tự client↔tunnel** (upload lặp + submit-chờ-tải từng panel) — phần GPU rảnh có thể giấu được bằng submit-trước.
3. **QA full** (VLM 45s/panel + InsightFace) chạy tuần tự sau render, và reroll nhân đôi chi phí panel fail.
4. **Reviewer lock + hash toàn bộ revision + compose lại mọi trang** khi lưu — bottleneck tương tác, tăng theo lịch sử reroll.
5. **Export PDF** — bottleneck bộ nhớ theo số trang.
6. CPU Pillow compose/hash/`choose_render_dimensions` (quét ~400 cặp kích thước/panel, `pipeline_core.py:254-271`) — không đáng kể so với GPU; không nên tối ưu trước.

## 6. Điểm và lý do

**4,5/10.** Cộng điểm: mô hình tuần tự khớp 1 GPU, validate-trước-khi-submit, atomic write ở đường nóng, backoff/poll tử tế, kích thước render bị chặn, reroll có trần, khóa reviewer nhất quán trong tiến trình. Trừ điểm: không job model/resume/hủy nên crash/timeout tốn GPU render lại và để job mồ côi; không giấu latency hay dùng nhiều GPU; race liên tiến trình và va chạm namespace khi chạy song song thật; reviewer đa luồng nhưng khóa toàn cục qua cả render + hash/compose toàn phần mỗi request; PDF nạp mọi trang vào RAM; retry POST có thể nhân đôi job. Nếu chỉ chấm cho đúng mục đích hiện tại (1 người, 1 GPU, chương ngắn) điểm sẽ quanh 6/10; chấm theo tiêu chí góc này — hàng đợi, song song, mở rộng nhiều chương/người dùng — thì 4,5 là công bằng. **Độ tin cậy: trung-cao** (cấu trúc luồng/khóa đọc trực tiếp; chưa đo thực tế nên không khẳng định con số thời gian/bộ nhớ tuyệt đối).

## 7. Giữ / bỏ / học gì (cho bản làm lại)

**Giữ:**
- Validate toàn bộ selection trước khi submit; atomic write temp+replace (nâng thành helper dùng chung thay vì 3 bản sao, thêm tùy chọn fsync).
- Render ~1 MP theo tier draft/final, poll backoff, trần reroll, lọc trang/panel, hash streaming, gate bằng SHA-256.
- Tư duy "filesystem là trạng thái, revision không ghi đè" — nền tốt cho resume nếu bổ sung checkpoint.

**Bỏ / thay:**
- Vòng submit-chờ-tải từng panel → **hàng đợi job bền per-panel**: ghi trạng thái (queued/running/done/failed, prompt_id, hash đầu vào) trước khi submit; submit trước N job để GPU không rảnh; resume bỏ qua panel done khớp hash; timeout thì hủy/đánh dấu job thay vì bỏ mặc; retry POST phải có khóa idempotency hoặc kiểm tra queue trước khi xếp lại.
- Lock toàn cục reviewer giữ qua render → tách job bất đồng bộ (POST trả job id, GET poll trạng thái), khóa mịn theo trang/panel chỉ quanh đoạn đọc-ghi file; cache hash revision theo (path, mtime, size); compose chỉ trang thay đổi.
- Upload lặp → cache upload theo hash nội dung + tên input duy nhất theo run/chapter; `filename_prefix` chứa run id.
- `export_pdf` nạp mọi trang → ghi tăng dần/streaming; base64 VLM thu nhỏ ảnh trước; đặt trần dimension/`MAX_IMAGE_PIXELS` cho ảnh vào.
- Ghi thẳng ở đường phụ → dùng chung atomic helper; `run_id` dùng uuid như phía comfy_client.

**Học (bài học rút ra):**
- Song song hóa client không tăng throughput 1 GPU — giá trị nằm ở giấu latency, resume và nhiều GPU; đừng thêm thread trước khi có job model và khóa file.
- Atomic replace ≠ an toàn đồng thời: vẫn cần khóa liên tiến trình hoặc cấp phát tên không va chạm (revision bằng uuid/timestamp thay vì scan-max+1).
- Mọi timeout/retry quanh POST tạo job đều là quyết định correctness (nhân đôi job, job mồ côi), không chỉ là chuyện độ trễ.
