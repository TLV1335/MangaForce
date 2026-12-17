# Audit MangaForce — Góc 6: Độ tin cậy (reliability)

- **Đối tượng:** MangaForce tại `~/workspace/mangaforce-audit/repos/MangaForce`, `main@d148b2197b887efd7ce7c264005140bc4218dbcb` (theo brief; không kiểm chứng bằng git theo ràng buộc audit).
- **Phương pháp:** audit tĩnh, chỉ đọc text. Không chạy code/test, không install, không sửa repo. Không đọc TT_AutoManga.
- **Câu hỏi trung tâm:** lỗi mạng/GPU/panel/QA/reviewer có được retry, cách ly, ghi log đủ để debug và tự hồi phục không, hay một lỗi nhỏ sập cả chương?

## 1. Phạm vi / file đã soi

Đọc kỹ core liên quan trực tiếp tới độ tin cậy:

| File | Vai trò trong góc nhìn này |
|---|---|
| `scripts/comfy_client.py` (2.112 dòng) | HTTP tới ComfyUI: retry/backoff, health check, queue, poll history, download, vòng lặp render panel |
| `scripts/run_chapter.py` (1.010 dòng) | Orchestrator chương: stage nemu/draft/refine/direct, QA + reroll, compose, export, exit code |
| `scripts/pipeline_core.py` (1.488 dòng) | Atomic write, Gate A/B theo SHA-256, run ledger, story-state guard |
| `scripts/auto_qa.py` (810 dòng) | QA pixel/VLM/InsightFace, trạng thái `unavailable` fail-closed |
| `scripts/reviewer_server.py` (1.578 dòng) | Web reviewer: lock, reroll staging, approve/select-revision/refine, logging |
| `scripts/manga_compositor.py` (776 dòng) | Compose page, export PDF/CBZ, lỗi thiếu panel |
| `scripts/generate_char_ref.py`, `scripts/sync_kaggle_dataset.py`, `scripts/install_plugin.py`, `scripts/hooks/*.py` | Entrypoint phụ: timeout/subprocess/exit code/nuốt exception |
| `tests/test_comfy_client.py`, `tests/test_auto_qa.py`, `tests/test_e2e_chapter.py`, `tests/test_reviewer_server.py` (chỉ tra cứu tĩnh) | Kiểm chứng mức độ bao phủ retry/timeout/unavailable/atomic |

Không soi sâu: chất lượng prompt/workflow JSON, pose bank, nội dung truyện, bảo mật (ngoài điểm chạm độ tin cậy).

## 2. Lõi hoạt động thế nào

Luồng chính (`run_chapter.py:run_chapter`, từ dòng 331):

1. Bootstrap registry nếu thiếu → ghi `storyboard.json` vào thư mục out → chọn page/panel đích.
2. Stage `nemu`: render wireframe local, không gọi GPU. Stage `draft`: kiểm Gate A cho **mọi** page trước, render draft qua ComfyUI, chạy QA + reroll từng panel lỗi, compose draft page, tùy chọn approve Gate B. Stage `refine`/`direct`: kiểm Gate B + SHA-256 draft, render panel, QA + reroll, compose page (bỏ qua page thiếu panel), export PDF/CBZ nếu QA không chặn, ghi run record, tùy chọn cập nhật story state, tùy chọn mở reviewer.
3. Render từng panel (`comfy_client.py:render_storyboard`, từ dòng 1573): validate **toàn bộ** selection trước khi gọi mạng (dòng 1641–1672), health-check server (dòng 1725), rồi lặp tuần tự page → panel: upload pose/OC/draft → `queue_prompt` → `poll_history` → tải ảnh về revision `rNN.png` bằng atomic write → copy atomic sang file active `<panel>.png` (dòng 1754–1914).
4. Mọi HTTP ComfyUI đi qua một cửa duy nhất `request_with_retry` (`comfy_client.py:1019–1037`): timeout mặc định 30s, tối đa 3 lần retry, backoff mũ `0.5 × 2^attempt` giây, chỉ retry HTTP 502/503/504 (`TRANSIENT_HTTP_CODES`, dòng 59) và `URLError`/`TimeoutError`.
5. QA (`auto_qa.py:evaluate_panel`, dòng 513): pixel check luôn chạy; mode `full` thêm VLM Ollama (timeout 45s, dòng 344/383) và InsightFace. Dịch vụ QA chết → `qa_unavailable=True`, `passed=False` (fail-closed), export bị chặn (`run_chapter.py:698–701, 740–745`), reroll tự động tối đa 2 lần/panel với seed mới (`run_chapter.py:195–233`).
6. Trạng thái bền: approval Gate A/B và run ledger ghi atomic (tmp + `os.replace`) trong `pipeline_core.py:68–82, 651–657, 954–963`; reviewer dùng một `threading.Lock` cho mọi thao tác đọc/ghi (`reviewer_server.py:255, 735, 813, 1036, 1182, 1294`) và reroll live vào thư mục staging, verify PNG rồi mới ghi revision/active (`reviewer_server.py:888–934`).

Tóm lại kiến trúc tin cậy hiện tại là: **phòng ngừa tốt ở đầu vào (validate/gate/hash), retry ngắn ở tầng HTTP, fail-closed ở QA/export, atomic ở một số file trạng thái — nhưng không có cách ly lỗi theo panel, không resume, và observability gần như chỉ là `print`.**

## 3. Điểm mạnh

1. **Validate trước khi tốn GPU.** Toàn bộ panel được kiểm prompt/crop/duplicate trước request đầu tiên, kèm comment nêu rõ lý do tránh submit dở dang (`comfy_client.py:1641–1672`). Health-check `/system_stats` trước vòng render (`comfy_client.py:1040–1048, 1725`) giúp fail nhanh khi tunnel chết thay vì chết ở panel đầu sau khi đã upload.
2. **Retry có phân loại, không retry mù.** Chỉ 502/503/504 + lỗi mạng/timeout mới retry; 404/4xx khác ném ngay (`comfy_client.py:1030–1036`). Đây là lựa chọn đúng cho tunnel Kaggle hay trả 502 lúc khởi động. Có test tĩnh bao phủ: `tests/test_comfy_client.py:494` (retry 502, không retry 404) và `:519` (E2E có 502 giữa chừng).
3. **Poll có deadline và backoff, phân biệt lỗi thực thi.** `poll_history` dùng `time.monotonic`, giãn delay 1s→tối đa 4s, ném `TimeoutError` kèm `prompt_id` + số giây, và ném `RuntimeError` kèm status khi ComfyUI báo `status_str == "error"` (`comfy_client.py:1331–1359`) — không treo vô hạn chờ job đã chết.
4. **QA và export fail-closed, không "pass vì không kiểm được".** Ollama/InsightFace không khả dụng → `unavailable`, `passed=False`, không reroll vô ích, export bị chặn và CLI trả exit 1 (`auto_qa.py:385–396, 415–426, 554–575`; `run_chapter.py:195–202, 698–701, 740–745, 1004–1006`). Ảnh hỏng/thiếu cũng thành kết quả QA có cấu trúc thay vì exception (`auto_qa.py:104–187`). Có test tương ứng (`tests/test_auto_qa.py:462, 492`; `tests/test_e2e_chapter.py:609`).
5. **Atomic write + revision không ghi đè lịch sử.** Panel tải về `revisions/<panel>/rNN.png` rồi mới thay file active, cả hai qua tmp + `os.replace`, dọn tmp khi lỗi kể cả `KeyboardInterrupt` (`comfy_client.py:1396–1406, 1899–1914`). Approval/ledger/story-state cũng atomic (`pipeline_core.py:68–82`). Hỏng giữa chừng không để lại file active cụt.
6. **Gate theo hash chống dùng nhầm bản cũ.** Gate B kiểm SHA-256 từng draft đã duyệt; draft bị sửa sau duyệt → chặn refine với thông báo nêu panel + đường dẫn (`pipeline_core.py:841–919`; `run_chapter.py:266–297`). Đây là "tự hồi phục bằng cách từ chối" đúng chỗ: thà dừng còn hơn refine trên nguồn sai.
7. **Reviewer reroll có staging + verify.** Render vào thư mục tạm, kiểm file tồn tại và `Image.verify()` trước khi chạm revision/active/storyboard; lỗi ComfyUI trả HTTP 502 JSON thay vì sập server (`reviewer_server.py:888–934`). Body JSON bị giới hạn 10 MB (`reviewer_server.py:62, 600–618`), lock toàn cục tránh hai thao tác ghi đè nhau.
8. **Thông báo lỗi nghiệp vụ phần lớn nêu được "cái gì, ở đâu".** Nhiều `ValueError`/`FileNotFoundError` gắn `panel_id`, page, đường dẫn, hash kỳ vọng/thực tế (`comfy_client.py:1551–1562, 1648–1653`; `pipeline_core.py:707–724, 754–764`). Người vận hành thường biết sửa file nào mà không cần đọc code.

## 4. Điểm yếu / sai lầm

Mức nghiêm trọng: **Cao** = một lỗi thường gặp làm mất cả lượt chạy chương hoặc mất khả năng debug; **Trung bình** = gây treo/chậm/lệch trạng thái trong tình huống thật nhưng có đường vòng thủ công; **Thấp** = khó chịu, rủi ro hẹp.

### 4.1. [Cao] Một panel lỗi là sập cả chương — không cách ly, không resume

Vòng render không có `try/except` theo panel (`comfy_client.py:1754–1914`): upload/queue/poll/download của panel bất kỳ ném exception (hết retry, timeout 120s, ComfyUI execution error, thiếu draft refine ở dòng 1828) là toàn bộ `render_storyboard` dừng, các panel/page sau không render, và `run_chapter` không tới được QA/compose/export/run-record (`run_chapter.py:508, 659` gọi thẳng, không bọc). Tương tự, reroll trong QA ném lỗi là sập cả `_run_qa_with_rerolls` trước khi `qa_report.json` được chốt (`run_chapter.py:212–233, 252`).

Hệ quả thực tế: chương 20 panel, panel 19 timeout → mất lượt chạy; panel đã xong vẫn nằm trên đĩa (điểm cộng của revision), nhưng **chạy lại là render lại từ đầu toàn bộ selection** — không có skip-if-exists/resume theo hash/seed, chỉ có lọc tay `--page`/`--panel-id` ở CLI comfy (`comfy_client.py:1998–2011`) và `--page` ở `run_chapter` (dòng 942–947). Mỗi lần chạy lại tốn GPU + tạo revision mới + ghi đè active, kể cả panel đã đạt. Với tunnel Kaggle chập chờn — đúng môi trường hệ thống nhắm tới — đây là điểm yếu reliability lớn nhất.

Compose cũng theo mẫu "một page sập cả loạt": vòng compose không bắt lỗi theo page (`run_chapter.py:711–730`; `manga_compositor.py:751–758`). Riêng stage draft còn tệ hơn final: QA đã báo `missing_panels` nhưng draft vẫn compose mọi page (`run_chapter.py:543–556`), nên thiếu một draft PNG là `FileNotFoundError` từ `manga_compositor.py:572–574` sập stage thay vì bỏ qua page như nhánh final (dòng 718–724). Export PDF xong mà CBZ lỗi cũng ném thẳng, không ghi run record (`run_chapter.py:746–763`).

### 4.2. [Cao] Observability: `print` là chính, ledger không được nối vào luồng chính, không có bản ghi thất bại

- Toàn bộ `scripts/` chỉ có **một** logger (`reviewer_server.py:64`) và chỉ dùng ở mức `debug` cho access log (dòng 580–581); không nơi nào gọi `logging.basicConfig`, nên mặc định mức `WARNING` sẽ nuốt luôn dòng debug đó — access log reviewer thực tế không hiện. Mọi module còn lại dùng `print` trần: không timestamp, không level, không run_id, không thời lượng; một số in stdout, một số stderr không nhất quán (vd cảnh báo adapter ra stderr `comfy_client.py:1792–1796`, cảnh báo prompt ra stdout dòng 1654).
- Run ledger được thiết kế tốt (prompt_id, seed hiệu dụng, hash, pose/oc state, prompt hiệu dụng — `comfy_client.py:1916–1935`) nhưng chỉ ghi khi caller truyền `chapter_out_dir` (dòng 1748–1751, 1916, 1940). **Luồng chính không truyền**: cả ba lời gọi render trong `run_chapter.py:212, 508, 659` và hai lời gọi trong reviewer (`reviewer_server.py:898, 1383`) đều thiếu `chapter_out_dir`, nên ledger chi tiết theo panel không bao giờ được ghi trong vận hành thật. Thứ còn lại là `_write_stage_run_records` ở **cuối** stage thành công (`run_chapter.py:300–332, 459, 578, 756`), chỉ chứa seed yêu cầu — không prompt_id, không kết quả từng panel.
- Khi chạy thất bại, **không có bản ghi nào**: không file trạng thái `failed`, không panel nào đã xong/dở, không lỗi cuối. Debug một lượt chạy chết qua đêm chỉ còn scrollback terminal. `prompt_id` của job đang chạy chỉ nằm trong bộ nhớ (`comfy_client.py:1890`); client chết là mất dấu job phía server, chạy lại sẽ queue job trùng.

### 4.3. [Cao] Body lỗi HTTP bị vứt — mất thông tin debug quan trọng nhất của ComfyUI

`request_with_retry` ném lại `HTTPError` nguyên trạng mà không đọc body (`comfy_client.py:1030–1032`). ComfyUI trả chi tiết validate workflow (`node_errors`, node nào thiếu input/model) trong body JSON của `/prompt`; `str(HTTPError)` chỉ cho "HTTP Error 400: Bad Request". Tệ hơn, response 200 nhưng thiếu `prompt_id` (kèm `error`/`node_errors`) sẽ thành `KeyError: 'prompt_id'` trần tại `comfy_client.py:1890` (và `generate_char_ref.py:130`), không kèm panel_id, không kèm payload lỗi. JSON hỏng từ server (`json.loads` ở `comfy_client.py:1045, 1097, 1322, 1343`) cũng ném `JSONDecodeError` không ngữ cảnh endpoint/panel. Đây là loại lỗi người dùng gặp nhiều nhất khi workflow/model trên Kaggle lệch phiên bản, và hiện tại gần như không debug được từ thông báo.

### 4.4. [Trung bình] Retry hẹp và ngắn; retry POST không idempotent; timeout không được tôn trọng chặt

- Chỉ 502/503/504 + `URLError`/`TimeoutError` được retry (`comfy_client.py:59, 1030–1035`). 429 (rate-limit tunnel), 408, 500 thoáng qua, `ConnectionResetError`/`http.client.IncompleteRead`/`RemoteDisconnected` (là `OSError`/`HTTPException`, không phải `URLError` trong mọi đường) đều chết ngay. Không có jitter, không tôn trọng `Retry-After`; tổng thời gian chờ tối đa chỉ 0.5+1+2 = 3.5s — tunnel Kaggle restart thường lâu hơn thế nhiều, nên retry hiện tại chỉ đỡ được blip rất ngắn.
- `queue_prompt` là POST tạo job nhưng được retry như GET (`comfy_client.py:1309–1325` qua `request_with_retry`): nếu server đã nhận job mà response mất (502 từ tunnel), retry sẽ queue **job thứ hai**; `client_id` cố định trong payload không phải khóa idempotency phía ComfyUI. Upload thì an toàn nhờ `overwrite=true` (dòng 1063), nhưng queue thì không. Tương tự `poll_history` hết retry là bỏ job vẫn đang chạy phía server, không có cơ chế reconnect theo `prompt_id` đã lưu (vì không lưu, xem 4.2).
- Deadline poll bị vượt: mỗi vòng poll gọi `request_with_retry(timeout=min(30, max(5, timeout_s)))` với 3 retry (`comfy_client.py:1342`), nên một vòng có thể tốn tới ~4×30s + backoff trước khi kiểm tra deadline ở dòng 1352–1357. `timeout_s=120` mặc định có thể thành ~240s/panel trong ca xấu; health-check "10s" thực tế tới ~43.5s. Không có timeout tổng cho cả chương, và `run_chapter` không có cờ CLI để chỉnh timeout/poll (parser dòng 859–973 không có `--timeout`), nên chương dài × panel chậm là treo theo cấp số cộng mà không có trần.
- Ngoài ComfyUI: VLM Ollama không retry và không circuit-breaker (`auto_qa.py:382–396`) — Ollama treo (nhận kết nối nhưng không trả) sẽ tốn 45s × số panel; InsightFace khởi tạo thất bại thì `_face_analyzer` vẫn `None` nên **mỗi panel** lại thử import/khởi tạo lại (`auto_qa.py:50–61, 89–98`). `sync_kaggle_dataset.py:87–97` chạy subprocess `kaggle` không timeout (upload dataset có thể treo vô hạn), và mọi lỗi `status` (chưa đăng nhập, mất mạng, dataset chưa tồn tại) đều bị gộp thành "chưa tồn tại → create", stderr bị capture rồi vứt (dòng 87–96).

### 4.5. [Trung bình] Reviewer: không có lưới bắt lỗi 500, lock giữ suốt render dài, ghi dở dang không rollback

- `do_GET`/`do_POST` không có `try/except` bao ngoài (`reviewer_server.py:620–719`). Storyboard JSON hỏng, thiếu `page_number`/`panel_id`, file bị xóa giữa chừng, `BrokenPipeError` khi client ngắt — tất cả thành exception trong handler: kết nối bị đóng không có JSON lỗi, traceback đi vào stderr của `socketserver` (và access log thì bị nuốt như mục 4.2). Chỉ ba chỗ được bắt lỗi có chủ đích: reroll live (dòng 907, 925), approve Gate B (dòng 1130), refine (dòng 1395). Các đường còn lại — GET storyboard (dòng 647), save storyboard, approve Gate A, select-revision — đều trần. `create_server` còn compose page ngay lúc khởi tạo (dòng 1456–1459): một panel PNG hỏng là server không lên được, thay vì lên và báo lỗi.
- Một lock duy nhất giữ trong suốt reroll/refine live (`reviewer_server.py:813, 1294` bao quanh `render_storyboard`): một panel render 120s+ sẽ chặn mọi GET storyboard/save/approve khác của UI — server đa luồng (`ThreadingHTTPServer`, dòng 266) nhưng hiệu quả là đơn luồng, và không có timeout phía handler cho việc đọc body (`rfile.read(length)`, dòng 612) nên client chậm cũng giữ thread vô hạn.
- Nhiều thao tác ghi nhiều file không có tính nguyên tử xuyên file: save storyboard ghi JSON xong mới compose (`reviewer_server.py:760–761`) — compose lỗi thì storyboard đã đổi, client nhận kết nối chết, không biết đã lưu hay chưa; select-revision thay active PNG **trước** khi đọc metadata (dòng 1228–1240), metadata hỏng bị `pass` im lặng (dòng 1234–1235) nên seed/pose/prompt_tags trong storyboard lệch với ảnh đang active mà không ai biết; reroll ghi revision → active → storyboard → compose theo chuỗi (dòng 945–984), lỗi giữa chuỗi để lại trạng thái nửa vời. Gate hash cứu được phần duyệt, nhưng trải nghiệm "lỗi mà không biết đã áp dụng chưa" là thật.

### 4.6. [Trung bình] Nuốt exception im lặng ở vài điểm quyết định

Không nhiều, nhưng đúng chỗ nhạy cảm:

- `comfy_client.py:1735–1736`: probe `UltralyticsDetectorProvider` lỗi **bất kỳ** (`except Exception`, không log) → `use_facedetailer = True` (fail-open). Nếu probe lỗi vì tunnel/auth, hệ thống vẫn giữ node FaceDetailer và sẽ chết muộn hơn ở queue với lỗi khó hiểu hơn; ngược lại nhánh "không tìm thấy provider" lại có in cảnh báo rõ ràng (dòng 1737–1741). Hai nhánh cùng một quyết định mà mức minh bạch trái ngược.
- `run_chapter.py:397–398`: storyboard cũ trong thư mục out hỏng/không đọc được → `pass`, bỏ qua invalidate approval rồi ghi đè. Gate hash vẫn chặn dùng approval stale ở các stage sau, nên không nguy hiểm chết người, nhưng mất dấu vết vì sao approval bị coi là stale.
- `reviewer_server.py:746–747` (storyboard cũ hỏng → coi như rỗng, bỏ invalidate), `:330–331` (metadata revision hỏng → `meta={}`, UI hiện seed/pose trống không lý do), `:1234–1235` (xem 4.5).
- Font fallback nuốt `OSError` rồi thử font kế (`manga_compositor.py:47–48`; `pipeline_core.py:1160–1161`) — chấp nhận được, nhưng không log nên chữ Việt vỡ font sẽ khó truy nguyên nhân.

Ngược lại, cần ghi nhận: không thấy `except: pass` tràn lan; phần lớn `except` đều hẹp, có kiểu cụ thể và chuyển thành trạng thái/thông báo (đặc biệt `auto_qa.py` và `check_gate_a` tại `pipeline_core.py:820–821`).

### 4.7. [Trung bình] Exit code và thông báo CLI không nhất quán; nhiều lỗi thành traceback trần

- `run_chapter.main` chỉ bắt `FileNotFoundError`/`ValueError` (`run_chapter.py:1001–1003`). Lỗi mạng (`URLError`, `TimeoutError`), `RuntimeError` từ ComfyUI, `KeyError` do storyboard thiếu `panel_id`/`page_number` (vd `comfy_client.py:1629, 1646`; `run_chapter.py:100`), `OSError` ghi đĩa — đều thành traceback Python đầy đủ. Traceback tốt cho dev nhưng không có dòng tóm tắt "panel nào, bước nào, làm gì tiếp", và script bao ngoài chỉ phân biệt được 0/1/khác-1 một cách tình cờ.
- `comfy_client.main`, `manga_compositor.main`, `generate_char_ref.main`, `reviewer_server.main` không bắt lỗi nào (`comfy_client.py:2075–2112`; `manga_compositor.py:711–776`; `generate_char_ref.py:198–214`). `auto_qa.main` bắt được thư mục sai nhưng storyboard/registry JSON hỏng thì `load_storyboard_panels`/`load_registry_data` ném thẳng (`auto_qa.py:457–471, 761–762`). `sync_kaggle_dataset.main` để `CalledProcessError`/`FileNotFoundError` (thiếu CLI `kaggle`) thành traceback (`sync_kaggle_dataset.py:97, 188–202`). Chỉ `install_plugin.py:239–241` và `run_chapter`/`auto_qa` (một phần) có mẫu "in lỗi gọn + exit 1" — chưa thành quy ước chung.
- Cảnh báo QA reroll in `attempt {n}/{max_rerolls}` nhưng vòng lặp bị chặn cứng ở `min(max_rerolls, 2)` (`run_chapter.py:195–210`): đặt `--max-rerolls 5` sẽ thấy "1/5, 2/5" rồi dừng, gây hiểu nhầm là lỗi.

### 4.8. [Thấp] Ghi file không atomic ở rìa hệ thống; atomic nhưng không fsync

Các file trạng thái quan trọng đã atomic, nhưng storyboard đích và QA report trong `run_chapter` ghi thẳng `write_text` (`run_chapter.py:62–63, 252`), registry sau khi tạo char ref ghi thẳng (`generate_char_ref.py:147–150` — chết giữa chừng là hỏng registry, trong khi ảnh ref đã tải xong), page PNG/PDF/CBZ ghi thẳng (`manga_compositor.py:658, 673, 686–687`), metadata Kaggle ghi thẳng (`sync_kaggle_dataset.py:81`). Mất điện/kill đúng lúc ghi sẽ để file cụt; QA report cụt còn làm `_run_qa_with_rerolls` chết ở `json.loads` dòng 163. Ngoài ra các atomic write hiện tại không `fsync` file/thư mục (`pipeline_core.py:68–78` và hai bản sao ở `comfy_client.py:1396–1406`, `reviewer_server.py:284–294` — ba bản sao của cùng một helper), nên chống được crash tiến trình nhưng không bảo đảm bền qua mất điện; với công cụ local một người dùng thì mức này chấp nhận được, chỉ cần biết rõ.

### 4.9. [Thấp] Tự hồi phục gần như không có ngoài retry ngắn

Không có: reconnect/resume theo `prompt_id`, skip panel đã đạt, checkpoint trạng thái chương, health-check định kỳ trong lúc chạy dài, cảnh báo khi tunnel chết giữa chương (chỉ biết khi panel kế tiếp hết retry), hay cơ chế dọn revision/tmp cũ. `KeyboardInterrupt` chỉ được xử lý ở reviewer (`reviewer_server.py:1570–1574`; `run_chapter.py:852–856` cho nhánh review) — ngắt giữa render thì job phía ComfyUI vẫn chạy, không có thông điệp cho biết panel nào đang dở hay cách chạy tiếp. Bù lại, tính xác định (seed mặc định theo panel, `comfy_client.py:1773–1774`) và revision không ghi đè giúp chạy lại thủ công an toàn, chỉ tốn thời gian/GPU.

## 5. Điểm số

**5,5 / 10** cho độ tin cậy.

Lý do: nền móng đúng hướng và có vài chỗ làm rất chắc (validate-trước-khi-gọi-mạng, retry phân loại 502/503/504, poll có deadline, QA/export fail-closed, atomic revision + gate hash, reviewer staging). Nhưng ba thiếu hụt cốt lõi kéo điểm xuống: (1) không cách ly lỗi theo panel và không resume — một panel hỏng là mất cả lượt chương và phải render lại từ đầu, đúng kịch bản tunnel Kaggle hay gặp nhất; (2) observability yếu — `print` không cấu trúc, ledger chi tiết không được nối vào luồng chính, không bản ghi thất bại, body lỗi ComfyUI bị vứt nên nhiều lỗi thực tế không debug được; (3) reviewer thiếu lưới bắt lỗi 500 và giữ lock suốt render, biến lỗi cục bộ thành kết nối chết/treo UI. Hệ thống hiện phù hợp với vận hành có người ngồi canh, chạy từng page; chưa đạt mức "ném chương dài qua tunnel rồi quay lại sau" mà bài toán của nó gợi ý.

**Độ tin cậy của đánh giá:** cao đối với các phát hiện cấu trúc (đọc trực tiếp vòng lặp render, lời gọi ledger, handler reviewer, đường retry) vì đều kiểm chứng được bằng file:dòng; trung bình đối với hệ quả vận hành (thời gian tunnel restart, hành vi `node_errors` của ComfyUI, phân loại exception mạng của `urllib`) vì audit tĩnh không chạy thử với server thật theo ràng buộc đề bài. Không có phát hiện nào dựa trên suy đoán về code không đọc.

## 6. Giữ / bỏ / học gì (nếu làm lại từ lõi khác)

**Giữ nguyên ý tưởng:**

- Validate toàn bộ selection + health-check trước khi submit job đầu tiên (`comfy_client.py:1641–1672, 1725`).
- Một cửa HTTP duy nhất có retry phân loại theo mã transient; poll bằng monotonic deadline + backoff + phân biệt execution error (`comfy_client.py:1019–1037, 1331–1359`).
- QA `unavailable` ≠ `passed`, export fail-closed, reroll có trần (`auto_qa.py:554–575`; `run_chapter.py:698–701`).
- Revision không ghi đè + atomic replace cho active/approval/ledger; gate duyệt theo SHA-256 nguồn (`comfy_client.py:1899–1914`; `pipeline_core.py:841–919`).
- Reviewer reroll qua staging + verify ảnh trước khi commit (`reviewer_server.py:888–934`).

**Bỏ / sửa ngay cả khi giữ lõi này:**

- Bỏ mẫu "exception panel = sập chương": bọc từng panel, ghi kết quả `ok/failed/timeout` + lỗi vào báo cáo chương, tiếp tục panel còn lại, cuối cùng trả exit code phản ánh số panel hỏng; thêm resume/skip theo (storyboard hash, seed, revision đã có) để chạy lại chỉ làm phần thiếu.
- Bỏ `print` làm logging: một `logging` cấu hình tập trung (timestamp, level, run_id, panel_id), và **nối ledger vào luồng chính** — truyền `chapter_out_dir` cho mọi lời gọi render, ghi bản ghi `started/failed` chứ không chỉ `succeeded`, lưu `prompt_id` ngay khi queue để reconnect được.
- Bỏ việc vứt body lỗi: đọc và đính kèm body (cắt ngắn) của `HTTPError`, kiểm `error`/`node_errors` trong response `/prompt` trước khi lấy `prompt_id`.
- Sửa các nuốt exception im lặng ở `comfy_client.py:1735`, `run_chapter.py:397`, `reviewer_server.py:746, 1234` thành log cảnh báo có ngữ cảnh; probe FaceDetailer lỗi nên fail-closed hoặc ít nhất in rõ quyết định.
- Reviewer: thêm lưới bắt lỗi 500 JSON cho mọi handler, không giữ lock trong lúc render (hoặc tách lock ghi trạng thái khỏi lock render), compose lỗi không được nuốt mất phản hồi save.
- Thống nhất hợp đồng CLI: mọi `main` bắt lỗi dự kiến → một dòng tóm tắt (bước, panel/page, nguyên nhân, gợi ý) + exit code ổn định; traceback chỉ khi bật `--verbose`.

**Học (bài học rút ra cho bản làm lại):**

- Retry tầng HTTP không thay được cách ly + resume tầng công việc: với GPU qua tunnel, đơn vị hồi phục phải là panel, không phải request.
- Ledger/observability chỉ có giá trị khi được nối vào đường chạy thật và ghi cả thất bại; thiết kế tốt mà không nối dây thì bằng không.
- Fail-closed ở QA/export là quyết định đúng và nên là mặc định cho mọi kiểm tra "không kiểm được" — mở rộng nguyên tắc này sang probe adapter và metadata hỏng.
