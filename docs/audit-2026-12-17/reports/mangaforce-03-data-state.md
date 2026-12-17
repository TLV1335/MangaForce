# Audit MangaForce 3/20 — Mô hình dữ liệu, lưu trữ, trạng thái, resume/checkpoint

- **Đối tượng:** MangaForce `main@d148b2197b887efd7ce7c264005140bc4218dbcb` tại `~/workspace/mangaforce-audit/repos/MangaForce`.
- **Phương pháp:** audit tĩnh, chỉ đọc text/grep/find/wc. Không chạy code/test, không cài đặt, không dùng git, không sửa repo. Không đọc TT_AutoManga.
- **Phân biệt bằng chứng:** mục “code thật” dựa trên `scripts/` + `schemas/`; `SPEC.md`/skill chỉ dùng để đối chiếu ý định, không coi là tính năng đã có.

## 1. Phạm vi / file đã soi

Đọc kỹ hoặc soi theo trục dữ liệu:

- Schema/mẫu: `schemas/storyboard.schema.json` (237 dòng), `schemas/character_registry.schema.json` (35), `examples/demo_page.json`, `examples/sample_ch01_storyboard.json`, `pose_bank/pose_index.json`.
- Lõi trạng thái: `scripts/pipeline_core.py` (1.488 dòng; trọng tâm hash/approval/ledger/story-state), `scripts/run_chapter.py` (1.010), `scripts/comfy_client.py` (2.112; trọng tâm validate/render/revision), `scripts/reviewer_server.py` (1.578; trọng tâm validate/lock/revision/approve).
- Registry/asset: `scripts/bootstrap_registry.py`, `scripts/generate_char_ref.py`, `scripts/generate_pose_bank.py` (phần index/ghi file), `scripts/manga_compositor.py` (phần đọc panel/ghi trang/export), `scripts/auto_qa.py` (phần load storyboard/registry/report qua grep).
- Đối chiếu docs/test tĩnh: `SPEC.md`, `README.md`, `skills/manga-storyboard/SKILL.md`, `tests/test_schemas.py` (cách validate), danh sách test còn lại. Không chạy test nên không khẳng định test xanh.

## 2. Lõi hoạt động thế nào (code thật)

### 2.1. Bố cục lưu trữ

Mô hình là **file-based, không DB**:

```text
<workspace>/.mangaforge/
  characters/registry.json
  characters/refs/<char_id>.png
  out/<chapter_id>/
    storyboard.json              # bản sao làm việc
    approvals/page_<NN>.json     # Gate A/B theo trang
    runs/<run_id>/page_<NN>.json # ledger (khi được ghi)
    nemu/ drafts/ panels/ draft_pages/ pages/
    qa_report.json
    <chapter_id>.pdf/.cbz
```

Bằng chứng: đường dẫn registry/out được dựng ở `scripts/run_chapter.py:375-386`; approval ở `scripts/pipeline_core.py:635-657`; ledger ở `scripts/pipeline_core.py:920-982`. `.mangaforge/` và `out/` bị gitignore, tức trạng thái sản xuất là dữ liệu local của workspace truyện, không phải dữ liệu trong repo plugin — đúng ý tách plugin/workspace ở `SPEC.md:12,61-75` (docs), và code thật cũng làm vậy.

### 2.2. Mô hình dữ liệu chính

- **Storyboard:** `chapter_id + reading_order + pages[]`; mỗi page có `page_number/layout/panels[]`; mỗi panel bắt buộc `panel_id/box/prompt_tags/characters`, cộng nhiều trường tùy chọn: `pose_id`, `seed`, `state`, `acting`, `composition`, `environment`, `must_show`, `continuity_from`, `crop_anchor`, `anchor_boxes`, `speech_bubbles[]`, `regions[]` (`schemas/storyboard.schema.json:4-237`). Đây là mô hình giàu ngữ nghĩa truyện/hình, không chỉ prompt rời.
- **Registry:** map `char_id -> {name, kind: anime_tag|oc, prompt_tags, danbooru_tag?, appearance_tags?, default_outfit?, ref_image?, notes?}`, khóa theo regex `^[a-z0-9_]+$`, cấm thuộc tính lạ (`schemas/character_registry.schema.json:4-35`).
- **Pose bank:** `pose_index.json` có `version:"1.0"`, `count`, `poses[]` với `pose_id/file/category/subjects/aspect/width/height/description` (`pose_bank/pose_index.json:1-15`; sinh bởi `scripts/generate_pose_bank.py:946-967`).
- **Approval:** mỗi trang một JSON chứa bản ghi Gate A (nēmu) và Gate B (draft/page), hash nēmu/layout, thứ tự panel, `approved_sources[panel_id]={source_png,source_sha256}` (`scripts/pipeline_core.py:661-808`).
- **Asset panel:** file đang chọn là `<stage>/<panel_id>.png`; revision là `rNN.png` (+ `rNN.json` ở reviewer). Trang ghép là `page_<NN>.png`.

### 2.3. Luồng trạng thái

1. `run_chapter` bootstrap registry nếu chưa có, sao chép storyboard nguồn vào `out/<chapter_id>/storyboard.json`, so trang cũ/mới để invalidate approval (`scripts/run_chapter.py:388-406`).
2. Stage `nemu` render wireframe + có thể approve Gate A; `draft` bắt buộc Gate A, render vào `drafts/`, QA, ghép `draft_pages/`, có thể approve Gate B; `refine` kiểm Gate B + SHA draft đang active rồi render final; `direct` bỏ qua gate (`scripts/run_chapter.py:414-675`).
3. Hash canonical: `_nemu_payload`/`_layout_payload` chọn tập trường, JSON sort-key rồi SHA-256 (`scripts/pipeline_core.py:54-57,461-545`). `classify_storyboard_change` phân loại `none/dialogue_only/layout_changed/visual_changed` (`scripts/pipeline_core.py:595-628`); invalidate tương ứng (`scripts/pipeline_core.py:790-809`).
4. Gate B kiểm lại hash nēmu/layout, thứ tự panel và SHA-256 từng PNG nguồn (`scripts/pipeline_core.py:841-905`). Đây là phần “checkpoint duyệt” mạnh nhất của hệ.
5. Reviewer đọc storyboard, enrich trạng thái gate/revision khi GET, khi POST thì validate tay, invalidate trang đổi, ghi atomic và ghép lại trang (`scripts/reviewer_server.py:426-535,638-649,721-763`).
6. Story-state chỉ cập nhật khi chapter accepted + QA pass + mọi trang Gate B đạt; ghi JSON hoặc Markdown kèm JSON ẩn trong comment; cập nhật theo `chapter_id` nên không nhân bản entry (`scripts/pipeline_core.py:1043-1142`).

## 3. Điểm mạnh

1. **Tách dữ liệu truyện khỏi plugin rõ ràng.** Registry/storyboard/output nằm trong workspace truyện (`.mangaforge/`), pose/workflow/script dùng chung ở plugin. Giảm nguy cơ trộn dữ liệu nhiều truyện.
2. **Storyboard giàu và có cấu trúc.** `state/acting` bị schema khóa `additionalProperties:false` + chuỗi không rỗng (`schemas/storyboard.schema.json:79-103`); tọa độ chuẩn hóa 0–1; bubble/region/anchor có kiểu. Registry schema còn chặt hơn: khóa ID, enum `kind`, pattern `ref_image`, cấm field lạ.
3. **Approval gắn với nội dung, không chỉ cờ boolean.** Gate A/B lưu SHA-256 canonical; sửa storyboard làm approval stale; Gate B còn khóa SHA từng PNG và thứ tự panel (`scripts/pipeline_core.py:812-905`). Đây là nền resume/duyệt đúng hướng.
4. **Phân loại thay đổi để invalidate có chọn lọc** (`dialogue_only/layout_changed/visual_changed`) thay vì xóa mọi duyệt khi sửa nhỏ (`scripts/pipeline_core.py:595-628,790-809`) — dù còn lỗ hổng ở §4.5.
5. **Atomic write ở lõi quan trọng.** Approval, ledger, story-state, storyboard qua reviewer, PNG tải từ ComfyUI và revision reviewer dùng tmp cùng thư mục + `os.replace` (`scripts/pipeline_core.py:68-82`; `scripts/comfy_client.py:1395-1405`; `scripts/reviewer_server.py:284-299`). Đứt giữa lúc ghi một file thường không để lại JSON/PNG cụt ở đích.
6. **Revision không ghi đè lịch sử render** (ít nhất trong từng luồng): render mới tạo `rNN.png` tăng dần rồi mới cập nhật file active (`scripts/comfy_client.py:1408-1420,1897-1914`; `scripts/reviewer_server.py:352-424`). Chọn lại revision cũ được hỗ trợ ở reviewer (`scripts/reviewer_server.py:1148-1274`).
7. **Bootstrap registry bảo toàn dữ liệu cũ.** Nếu registry đã có, giữ title/entry cũ (kể cả `ref_image` đã sinh) và chỉ thêm nhân vật mới (`scripts/bootstrap_registry.py:330-360`). Seed mặc định deterministic theo `panel_id`/char (`scripts/comfy_client.py:1763-1765`; `scripts/generate_char_ref.py:108-110`) giúp chạy lại có cơ hội tái lập.
8. **Ledger có ý thức loại secret** (bỏ khóa token/tunnel/server URL đệ quy) và ghi atomic (`scripts/pipeline_core.py:908-963`). Story-state có guard chặt và idempotent theo chương.

## 4. Điểm yếu / sai lầm

Mức: **Cao** = mất/trùng việc GPU, duyệt sai, hoặc trạng thái không khôi phục tin cậy; **TB** = lệch dữ liệu/khó bảo trì; **Thấp** = bất tiện/cạnh biên.

### 4.1. [Cao] Không có resume/checkpoint render thật — chạy lại là render lại, tốn GPU và sinh revision trùng

- `render_storyboard` duyệt mọi panel được chọn và luôn queue ComfyUI; không có kiểm tra “panel đã có + đúng hash đầu vào thì bỏ qua”, không cờ `--resume/--skip-existing` trong parser (`scripts/comfy_client.py:1753-1914,1955-2112`). Grep `resume|checkpoint|skip.*exist` trong `scripts/` không có cơ chế resume (chỉ có chữ checkpoint model ở sync/docs).
- Hệ quả: đứt ở panel 18/20 rồi chạy lại cùng lệnh sẽ render lại 1–17, mỗi panel thêm revision mới và ghi đè active. Chỉ tránh được thủ công bằng `--page/--panel-id` nếu người dùng tự nhớ đã xong đâu.
- “Resume” ngầm khi không có `--server` cũng mong manh: chỉ cần **một** PNG tồn tại là qua cửa (`any(...)` ở `scripts/run_chapter.py:518-524` và `scripts/run_chapter.py:667-675`), sau đó QA báo missing, trang thiếu bị bỏ ghép/export bị chặn. Tức là có tái dùng file cũ nhưng không có trạng thái hoàn thành từng panel để biết thiếu gì trước khi chạy.
- Ledger không cứu được: record chỉ ghi **sau khi xong cả trang** và chỉ khi `chapter_out_dir` được truyền (`scripts/comfy_client.py:1937-1952`), trong khi các caller chính `run_chapter` (draft/final/QA-reroll) và CLI `comfy_client.main` **không truyền** `chapter_out_dir` (`scripts/run_chapter.py:212-222,508-517,659-667`; `scripts/comfy_client.py:2092-2110`). `run_chapter` tự ghi record stage ở cuối (`scripts/run_chapter.py:300-328`) nhưng chỉ có `panel_id + seed_requested`, không status từng panel, không lỗi, không đường dẫn/SHA output. Đứt giữa chừng thì không có checkpoint nào để tiếp tục; `read/list_run_records` tồn tại nhưng không nơi nào dùng để resume.

### 4.2. [Cao] Nhiều nguồn sự thật song song, đã có chỗ lệch cấu trúc

- **Storyboard nguồn vs bản sao:** `run_chapter` chép storyboard vào `out/<chapter_id>/storyboard.json` rồi mọi stage/reviewer sửa bản sao (`scripts/run_chapter.py:390-406`). Sửa file nguồn sau đó không tự vào bản sao cho tới lần chạy sau (lúc đó ghi đè bản sao, có invalidate theo trang nhưng **mất các sửa reviewer chưa đồng bộ ngược** vì không merge/3-way). Hai file cùng tên, không trường nào ghi quan hệ/phiên bản cha.
- **Cờ duyệt nhân đôi:** sự thật thật là `approvals/page_NN.json`, nhưng storyboard cũng mang `nemu_approval/draft_approval/page_approval` boolean (`schemas/storyboard.schema.json:35-37`), được nhiều nơi tự đồng bộ tay (`scripts/run_chapter.py:428,505-506,584-604`; `scripts/reviewer_server.py:441-449`). Trong approval file lại nhân đôi `draft_approval` = `page_approval` (cùng record) và `approved_nemu_hash/approved_layout_hash/approved_sources` lặp lại nội dung trong record (`scripts/pipeline_core.py:784-788`). Code đọc phải fallback qua nhiều khóa (`page_approval or draft_approval`, hash trong record `or` hash ngoài) — dấu hiệu schema trạng thái chưa chốt một dạng chuẩn.
- **Revision hai bố cục không tương thích:** `comfy_client` ghi `stage/revisions/<panel_id>/rNN.png` và **không** ghi meta JSON (`scripts/comfy_client.py:1743-1746,1897-1908`); reviewer ghi/đọc `stage/<panel_id>/rNN.png + rNN.json` (`scripts/reviewer_server.py:309-424`). Vậy revision do pipeline chính sinh ra **không hiện** trong danh sách revision của reviewer, và ngược lại số thứ tự hai nơi đếm độc lập. File active `<panel_id>.png` là điểm nối duy nhất, “đang chọn revision nào” suy ra bằng so SHA (`scripts/reviewer_server.py:313-349`) chứ không lưu con trỏ chọn.
- **Registry vs `character.md`:** bootstrap chỉ thêm, không cập nhật/xóa (`if char_id in characters: continue`, `scripts/bootstrap_registry.py:343-349`). Sửa hồ sơ markdown sau lần đầu sẽ lặng lẽ không có tác dụng; không có hash nguồn để cảnh báo lệch.
- **Pose index vs file:** render resolve thẳng `pose_bank/<pose_id>.png`, không đọc `pose_index.json` (`scripts/comfy_client.py:421-430`); index chỉ để reviewer liệt kê. Thêm/xóa/đổi file pose mà không sửa index (hoặc ngược lại) là lệch âm thầm. `generate_pose_bank` cũng chỉ ghi lại index khi `overwrite` hoặc index chưa có (`scripts/generate_pose_bank.py:995-1007`).
- **Story-state Markdown nhân đôi:** cùng trạng thái nằm ở dòng text, mục theo chương và JSON ẩn trong comment; khi đọc ưu tiên JSON ẩn (`scripts/pipeline_core.py:989-1011,1119-1140`). Người sửa tay phần text dễ tưởng đã đổi nhưng code đọc bản ẩn cũ.

### 4.3. [Cao] Schema không được thực thi lúc chạy; ba validator tay lệch nhau; không versioning/migration

- Không code production nào nạp `schemas/*.json` hay dùng thư viện JSON Schema: grep cho thấy schema chỉ được test tự viết validator đọc (`tests/test_schemas.py:9-10,295-402`). Runtime dùng validator viết tay riêng: reviewer (`scripts/reviewer_server.py:112-237`), semantic validator của comfy (`scripts/comfy_client.py:627-747`) — nhưng validator semantic này **không được gọi** trong `render_storyboard`/CLI (chỉ test gọi); render chỉ kiểm prompt detail từng panel (`scripts/comfy_client.py:1646-1654`). `run_chapter` gần như chỉ kiểm `chapter_id` không rỗng trước khi chép file và chạy (`scripts/run_chapter.py:363-386`).
- Các validator lệch nhau: reviewer cho phép `pages=[]`, `panels=[]`, trùng `panel_id`, trùng `page_number`, field lạ, và không kiểm `state/acting/regions/anchor_boxes/continuity_from`; semantic validator bắt trùng panel/box/reading-order nhưng không bắt trùng page. Schema thì cho phép thêm thuộc tính lạ ở hầu hết cấp (chỉ `state/acting` và registry cấm), `pages/panels` không `minItems`, `page_number` không minimum, `chapter_id/panel_id/pose_id` không pattern.
- Code dùng nhiều trường **ngoài schema**: `bbox`, `crop`, bubble `intent/meaning`, `primary_oc/oc_ref_id`, page `reading_order`, panel `adaptation_choices` (`scripts/pipeline_core.py:433-457,473-518`; `scripts/comfy_client.py:618,962-964`). Ngược lại schema có trường code ít/không dùng. Đây là schema drift: file “hợp lệ” theo schema vẫn có thể thiếu dữ liệu code cần, và file code chạy tốt có thể bị validator tương lai loại.
- **Không `schema_version`** ở storyboard, registry, approval, ledger, story-state (chỉ pose index có `version:"1.0"` nhưng reader không kiểm). Không migration, không reader tương thích ngược có chủ đích — chỉ có fallback khóa cũ rải rác (`draft_approval/page_approval`, `bbox/box`, `intent/meaning`). Đổi schema sau này sẽ phải đoán file cũ thuộc đời nào.

### 4.4. [TB–Cao] Định danh yếu: ID là tên file/thư mục, không có ràng buộc an toàn hay ổn định

- `panel_id` dùng thẳng làm tên file/thư mục ở mọi nơi (`<panel_id>.png`, thư mục revision) nhưng schema/validator chỉ đòi chuỗi không rỗng (`schemas/storyboard.schema.json:46`; `scripts/reviewer_server.py:121-124`). ID chứa `/`, `..`, khoảng trắng hay ký tự hệ điều hành sẽ vỡ đường dẫn hoặc ghi ra ngoài thư mục đích; tương tự `chapter_id` dùng làm tên thư mục out và tên PDF/CBZ (`scripts/run_chapter.py:375-386,743-752`), `pose_id`/`char_id` ghép thẳng vào path (`scripts/comfy_client.py:421-430`; `scripts/generate_char_ref.py:111-112`). Trong mô hình local một người dùng thì rủi ro bảo mật thấp, nhưng rủi ro hỏng dữ liệu do ID xấu là thật.
- Tính duy nhất: `panel_id` phải duy nhất toàn chương (vì file phẳng theo stage) nhưng chỉ semantic validator/render-prepare bắt trùng (`scripts/comfy_client.py:656-662,1646-1648`); reviewer/compositor/run_chapter không bắt, map theo ID/page sẽ lặng lẽ ghi đè nhau. Trùng `page_number` không bị bắt ở đâu: approval, `page_NN.png`, map trang cũ đều va nhau (`scripts/pipeline_core.py:635-638`; `scripts/run_chapter.py:71-85`).
- ID mang tính vị trí (`p01_03`, `page_number`): chèn/xóa/đổi thứ tự trang hoặc đổi tên panel làm approval/revision/file cũ thành mồ côi hoặc gắn nhầm trang mới; không có ID ổn định độc lập với vị trí, không cơ chế rename/move có cập nhật tham chiếu (`continuity_from`, approved_sources).
- Slug nhân vật: hai tên khác nhau bỏ dấu có thể cùng slug; bootstrap lặng lẽ bỏ qua người thứ hai (`scripts/bootstrap_registry.py:86-91,343-349`). Tên không slug được thì cùng rơi về `"character"`.

### 4.5. [TB] Hash duyệt chưa bao phủ hết đầu vào render; vài thay đổi lọt, vài thay đổi bị phạt quá tay

- Hash nēmu/layout lấy từ **page object**: `reading_order`/`content_rating` ở cấp chương không nằm trong payload (chỉ `page.reading_order` nếu có) (`scripts/pipeline_core.py:461-535`), trong khi render/compose dùng reading order/rating cấp chương (`scripts/run_chapter.py:411`; `scripts/comfy_client.py:1603-1604`). Đổi `rtl→ltr` hoặc `sfw→nsfw` ở root có thể không làm Gate A stale.
- `seed` không nằm trong hash/classify: đổi seed được coi `none` (`scripts/pipeline_core.py:548-628`); reviewer reroll phải vá bằng invalidate cưỡng bức `dialogue_only` (`scripts/reviewer_server.py:966-973`). Registry (tag/ref nhân vật), nội dung file pose, workflow/model/steps cũng không vào hash hay ledger stage của `run_chapter`, nên “đã duyệt” không đồng nghĩa “tái lập được đúng ảnh”.
- Ngược lại, sửa typo thoại khi bubble không có `intent/meaning` sẽ đổi hash nēmu vì text được dùng làm meaning (`scripts/pipeline_core.py:433-443`), làm Gate A stale dù `classify` gọi là `dialogue_only` và skill docs nói sửa typo chỉ cần ghép lại không render GPU (`skills/manga-storyboard/SKILL.md:35`, docs). Code và docs lệch nhau ở điểm này.
- Trường cấp page `beat_id/source_ref/scene_id/adaptation_choices` không vào hash (chỉ bản cấp panel), nên đổi ý đồ cấp trang có thể không invalidate.

### 4.6. [TB] Atomicity mới ở từng file, chưa ở giao dịch nhiều file; không khóa liên tiến trình; không fsync

- Các helper atomic không `fsync` file/thư mục (grep `fsync` trong `scripts/` = 0): chống được đứt tiến trình, chưa bảo đảm bền qua mất điện/OS crash.
- Nhiều ghi đích vẫn trực tiếp, không atomic: storyboard + QA report trong `run_chapter` (`scripts/run_chapter.py:62-63,252`), registry ở bootstrap/generate-char-ref (`scripts/bootstrap_registry.py:355-359`; `scripts/generate_char_ref.py:146-150`), trang ghép/PDF/CBZ (`scripts/manga_compositor.py:657-658,662-689`), nēmu PNG (`scripts/pipeline_core.py:1409`), pose PNG/index (`scripts/generate_pose_bank.py:988-1007`). Đứt giữa compose để lại `page_NN.png` cụt mà các kiểm tra “file tồn tại” vẫn coi là xong (vd reviewer `only_missing`, `scripts/reviewer_server.py:513-535,1458-1459`).
- Chuỗi nhiều file không có giao dịch/journal: revision PNG → meta → active → storyboard → approval → trang ghép (reviewer reroll/select, `scripts/reviewer_server.py:941-985,1219-1255`); approve ghi approval rồi mới ghi cờ vào storyboard (`scripts/reviewer_server.py:1080-1146`); generate-char-ref ghi ảnh ref rồi mới cập nhật registry (`scripts/generate_char_ref.py:137-150`). Đứt giữa chuỗi để lại trạng thái nửa vời mà chỉ một phần được hash-gate phát hiện.
- Khóa duy nhất là `threading.Lock` trong reviewer (`scripts/reviewer_server.py:255`); CLI `run_chapter`/comfy chạy song song với reviewer (kịch bản rất plausible: reviewer mở sẵn, terminal chạy stage) sẽ read-modify-write cùng storyboard/approval không khóa file, không CAS/ETag/version check. POST storyboard của reviewer là last-write-wins toàn file (`scripts/reviewer_server.py:721-763`): hai tab/sửa ngoài cùng lúc là mất bản sửa trước mà không cảnh báo.
- Stage `nemu` không approve có thể **ghi đè toàn bộ approval file** bằng bản null khi hash lệch (`scripts/run_chapter.py:439-469`), xóa cả thông tin Gate B/nguồn đã duyệt thay vì invalidate có chọn lọc như `invalidate_approvals`. Đây là mất trạng thái duyệt ngoài ý muốn nếu chỉ chạy lại nemu để xem wireframe sau khi sửa layout nhẹ.

### 4.7. [TB] Ledger/QA report chưa đủ làm bằng chứng chạy

- `run_id` của `run_chapter` theo giây (`stage-YYYYMMDDTHHMMSSZ`, `scripts/run_chapter.py:306`): hai lần chạy cùng stage trong một giây ghi đè record nhau. Record không có trạng thái `started/finished/failed`, thời gian kết thúc, lỗi, workflow/model, hash registry/pose, hay SHA output (ở luồng run_chapter). `qa_report.json` là một file duy nhất bị ghi đè mỗi lần, không run_id/lịch sử (`scripts/run_chapter.py:386,252`).
- Đường dẫn trong approval/ledger có thể là tuyệt đối (khi nguồn ngoài chapter dir) nên di chuyển/đổi tên workspace làm Gate B gãy dù file đi cùng (`scripts/pipeline_core.py:700-728,892-903`); record comfy lưu `revision_png/active_png` tuyệt đối (`scripts/comfy_client.py:1919-1934`).

### 4.8. [Thấp] Docs SPEC đã tụt hậu so với code trạng thái

`SPEC.md` (docs) mô tả bố cục `.mangaforge/out/chX/{storyboard,panels,pages}` và luồng v1.0, không nhắc approvals/runs/drafts/revisions/nēmu/story-state mà code thật đã có (`SPEC.md:61-75,96-130`). Người mới đọc SPEC sẽ hiểu sai nguồn sự thật và chỗ trạng thái nằm. Đây là lệch docs–code, không phải lỗi runtime.

## 5. Chạy lại giữa chừng: mất / trùng việc đến đâu?

| Tình huống | Kết quả theo code thật |
|---|---|
| Đứt khi ghi 1 JSON/PNG qua helper atomic | File đích giữ bản cũ nguyên vẹn; tmp rác có thể còn nhưng không ai dọn/kiểm. |
| Đứt giữa render nhiều panel, chạy lại cùng lệnh có `--server` | Panel đã xong bị render lại (trùng GPU), thêm revision mới, active bị thay; không mất file cũ nhưng tốn việc và có thể đổi ảnh đã ưng. |
| Đứt giữa render, chạy lại không `--server` | Tái dùng PNG có sẵn; thiếu panel thì QA/compose/export báo chặn, không tự render bù. |
| Đứt sau approve Gate B, sửa storyboard | Hash gate phát hiện stale và chặn refine — tốt. |
| Sửa registry/pose/workflow/seed/root reading-order sau duyệt | Gate có thể vẫn xanh — duyệt không còn phản ánh đầu vào thật. |
| Chạy reviewer + CLI song song | Có thể mất bản sửa storyboard/approval do ghi đè không khóa. |
| Chạy lại `nemu` sau khi đã duyệt draft mà hash lệch | Approval file bị reset toàn bộ, mất Gate B. |
| Bootstrap registry lại | Không mất entry/ref cũ, nhưng cũng không cập nhật thay đổi từ markdown. |
| Cập nhật story-state lại cùng chương | Idempotent, không nhân bản; giữ `accepted_at` cũ nếu nội dung y hệt. |

## 6. Điểm số

**5.5/10** cho mô hình dữ liệu/lưu trữ/trạng thái/resume.

- Cộng điểm: mô hình storyboard/registry giàu, tách workspace tốt, hash-gate Gate A/B là thiết kế trạng thái nghiêm túc, atomic write ở lõi, revision giữ lịch sử, story-state có guard.
- Trừ điểm nặng: không resume render (trùng GPU khi chạy lại), schema không thực thi + không version/migration, nhiều nguồn sự thật lệch nhau (storyboard sao chép, cờ duyệt nhân đôi, hai bố cục revision), ID không ràng buộc, giao dịch nhiều file/khóa liên tiến trình yếu.
- **Độ tin cậy: cao (khoảng 85%)** cho các khẳng định cấu trúc/luồng vì đọc trực tiếp core; thấp hơn cho tần suất gặp lỗi ngoài thực tế vì không chạy code/test và không có dữ liệu workspace sản xuất thật trong repo (`.mangaforge/` bị gitignore).

## 7. Giữ / bỏ / học gì (cho bản làm lại)

**Giữ:**
- File-based theo workspace truyện + `.mangaforge/`; storyboard cấu trúc giàu (`state/acting/regions/anchor`); registry map theo char_id.
- Hash canonical + Gate A/B + SHA nguồn PNG + phân loại thay đổi; atomic tmp+replace; revision tăng dần; seed deterministic; story-state guard/idempotent.

**Bỏ / thay:**
- Bỏ cờ duyệt boolean trong storyboard và các trường nhân đôi trong approval; một file trạng thái duyệt duy nhất, một dạng khóa duy nhất.
- Bỏ hai bố cục revision; một bố cục `<stage>/<panel_id>/rNN.{png,json}` + con trỏ `selected_revision` lưu tường minh.
- Bỏ validator tay song song với schema; nạp JSON Schema thật lúc chạy (hoặc sinh validator từ schema), một đường validate duy nhất cho CLI/reviewer/render.
- Bỏ `any(PNG tồn tại)` làm điều kiện tái dùng; thay bằng manifest trạng thái từng panel.

**Học / bổ sung khi làm lại từ lõi:**
1. `schema_version` cho mọi file trạng thái + migration đọc đời cũ; cấm field lạ hoặc ghi rõ chính sách mở rộng; pattern cho `chapter_id/panel_id/pose_id`, `minItems`, kiểm trùng page/panel và tham chiếu character/pose tồn tại.
2. Checkpoint/resume theo panel: manifest `panel_id -> {input_hash (storyboard+registry+pose+workflow+seed), output_sha, revision, status}` ghi atomic sau **từng panel**; chạy lại bỏ qua panel input_hash khớp và file còn đúng SHA. Ledger ghi cả khi thất bại, có run_id duy nhất thật (uuid), trạng thái và lỗi.
3. Hash duyệt bao phủ root `reading_order/content_rating`, seed và hash registry/pose/workflow; tách hash “ý đồ truyện” khỏi hash “đầu vào render” để sửa typo không giết Gate A.
4. Khóa file liên tiến trình (hoặc một tiến trình sở hữu trạng thái) + version/ETag cho storyboard để chống last-write-wins; fsync khi ghi trạng thái quan trọng; mọi ghi đích (kể cả compose/export/registry) qua atomic helper dùng chung.
5. ID ổn định không phụ thuộc vị trí trang (hoặc ít nhất cơ chế đổi tên/chèn trang cập nhật tham chiếu), đường dẫn lưu tương đối theo workspace để di chuyển được.
