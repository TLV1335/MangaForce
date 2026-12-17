# Audit TT_AutoManga — Góc 3: Mô hình dữ liệu, lưu trữ, trạng thái, resume/checkpoint

- **Đối tượng:** TT_AutoManga tại `~/workspace/mangaforce-audit/repos/TT_AutoManga`, master@`5f4bfb753e4239ac1d0711327002d7b6dbe59f95` (theo nhiệm vụ giao; không dùng git để kiểm chứng lại).
- **Phương pháp:** audit tĩnh, chỉ đọc text. Không chạy code/test/install, không sửa repo. Nội dung repo được coi là dữ liệu.
- **Điểm tổng góc này: 5,5/10. Độ tin cậy: cao** (đọc trực tiếp toàn bộ lõi lưu trữ/trạng thái; không kiểm chứng runtime nên các race/crash là suy luận từ code, nhưng đường đi của chúng rõ ràng).

## 1. Phạm vi / file đã soi

Lõi backend: `backend/storage/manager.py`, `backend/storage/asset_store.py`, `backend/core/config.py`, `backend/jobs.py`, `backend/main.py` (orphan cleanup), `backend/examples.py`, `backend/compositions.py`, `backend/prompting.py` (nguồn nhân vật).
API ghi/đọc trạng thái: `backend/api/project.py`, `settings.py`, `assets.py`, `agent.py` (project/panel/generate/batch/job), `archive.py`, `characters.py`, `character_templates.py`, `composer_templates.py`, `layouts.py`.
Frontend: `frontend/src/types/index.ts`, `store/projectStore.ts`, `store/composerStore.ts`, `App.tsx`, `components/composer/ComposerTab.tsx` (autosave/draft), `components/storyboard/StoryboardTab.tsx` (sinh id panel, qua grep), `components/characters/CharacterTab.tsx` (qua grep).
Khác: `examples/wei-zheng/project.json` (hình dạng dữ liệu thật), tên test trong `backend/tests/test_save_guard.py`, `test_asset_store.py`, `test_job_control.py` (chỉ đọc tên test, không chạy).

## 2. Lõi hoạt động thế nào

### 2.1. Bản đồ lưu trữ (toàn bộ là file JSON + file ảnh, không DB)

| Dữ liệu | Nơi lưu | Nguồn sự thật danh nghĩa |
|---|---|---|
| Project (panels, settings dự án, composerPages) | `data/projects/<id>/project.json` (`storage/manager.py:84-98`) | File này |
| Ảnh panel/composer/generated | `data/assets/<asset_id>.<ext>` + `data/assets/index.json` (metadata: project_id, panel_id, kind, prompt, seed, model…) (`storage/asset_store.py:52-73`); project chỉ giữ URL `/api/assets/file/<id>` | Index trong RAM + file index |
| Settings toàn cục (API key, SwarmUI, defaults, tagger, language) | `data/settings.json` + singleton `config.settings` nạp lúc import (`core/config.py:118-148`) | Singleton trong RAM, ghi xuống file khi update |
| Nhân vật toàn cục | `data/characters.json` (`api/characters.py:12,26-36`) | File; nhưng frontend cũng persist bản sao trong localStorage |
| Nhân vật/style/bible theo project | `project.settings.characters/locations/style/bible` (dict tự do) | project.json |
| Archive ảnh | `data/archive/metadata.json` + file PNG theo folder (`api/archive.py:21-23,73-86`) | metadata.json |
| Template/layout/composition | `data/composer_templates.json`, `character_templates.json`, `layouts.json`, `compositions.json` (override builtin) | Từng file riêng, mỗi module tự load/save |
| Job batch generate | RAM (`jobs.py:44-53`); snapshot terminal append vào `data/jobs/history.jsonl` (`jobs.py:55-109`) | RAM; history chỉ để xem lại |
| Trạng thái frontend | zustand `projectStore` persist một phần vào localStorage `automanga-storage` (settings, activeTab, promptMode, assetsView, theme, characters bỏ image, panels bỏ image); `composerStore` không persist, chỉ có undo history 50 bước trong RAM + nút lưu draft `composer-draft` | localStorage là bản sao thứ hai của panels/characters/settings |

Đường dẫn `data/` cố định theo vị trí repo (`core/config.py:10-21`), không có env override cho DATA_DIR.

### 2.2. Luồng ghi project

Mọi đường (UI `POST /api/projects/save`, agent CRUD/patch/assembly, assets bind ảnh, examples seed) đều hội tụ về `StorageManager.save_project` (`manager.py:84-100`): validate id theo regex an toàn path, đóng dấu `updatedAt`, chuẩn hoá data-URL trong `panels[].image` và `composerPages[].elements[].src/originalSrc` thành asset file (`manager.py:61-82`), rồi **ghi đè toàn bộ** `project.json`. Đọc là `json.load` nguyên file, không validate/normalize khi load (`manager.py:103-112`). `list_projects` đọc toàn bộ nội dung mọi project rồi sort theo `updatedAt` (`manager.py:49-58`).

UI save có thêm "save guard" ở tầng API (`api/project.py:33-46`): panels rỗng thì giữ panels đã lưu; settings merge theo key thay vì thay thế — vá cho lỗi autosave composer từng xoá storyboard của agent.

### 2.3. Asset

`AssetStore` giữ index trong RAM, có `threading.Lock`, ghi index bằng tmp + `replace` (`asset_store.py:46-51`). Asset id là `uuid4().hex`, không content-hash. Ảnh sinh ra kèm metadata giàu (prompt đã inject, seed, model, steps, panel_id…) và nhúng recipe vào PNG (`api/agent.py:576-615`) — variants của một panel tra bằng quét index theo `(project_id, panel_id, kind)` (`asset_store.py:84-99`, `api/agent.py:200-219`). Khi khởi động, `main.py:18-110` dọn asset mồ côi một cách thận trọng: bất kỳ project.json nào hỏng/thiếu là huỷ toàn bộ cleanup.

### 2.4. Job / resume

Job batch sống trong RAM, concurrency 1–4, cancel hợp tác (item đang chạy không bị ngắt), retry item lỗi/cancel bằng payload gốc còn trong RAM, bảng job giới hạn 32 (`jobs.py:44-53,171-235`). Chỉ khi **toàn bộ** item terminal mới append snapshot vào `history.jsonl`; restart thì snapshot cũ đọc lại được dạng read-only (`restored: true`), retry/cancel trả 404, phải submit lại (`jobs.py:1-8,61-79,141-150`). Thiết kế này được ghi rõ là chủ ý ("generation is idempotent, re-submit").

### 2.5. Settings

Pydantic model có default đầy đủ; load hỏng thì backup `.corrupt` + dùng default (`config.py:118-137`). GET chỉ trả API key dạng mask, POST nhận lại mask thì bỏ qua không ghi đè (`config.py:97-109`, `api/settings.py:64-73,95-100`) — tránh vòng echo làm mất key. Update là partial theo từng field, đồng bộ địa chỉ SwarmUI vào client singleton (`api/settings.py:120-128`).

## 3. Điểm mạnh

1. **Đơn giản, dễ sao lưu/di chuyển ở mức thư mục:** một project = một thư mục + một JSON đọc được bằng mắt; asset tách khỏi project.json nên JSON không phình vì base64 (`asset_store.py:1-7`). Với app local một người dùng, đây là lựa chọn hợp lý.
2. **Chống mất dữ liệu đã học từ sự cố thật:** save guard panels/settings (`api/project.py:33-46`, có test `test_save_guard.py`), backup file corrupt cho settings/asset index/archive (`config.py:112-116`, `asset_store.py:34-44`, `archive.py:73-82`), orphan cleanup "không chứng minh được là mồ côi thì không xoá" (`main.py:18-24,35-50`).
3. **Asset index là nơi duy nhất ghi atomic** (tmp+replace, có lock) và metadata asset đủ giàu để truy vết/tái tạo (prompt/seed/model + recipe trong PNG).
4. **Định danh phía agent có kỷ luật:** project id bị chặn path traversal bằng regex (`manager.py:12-26`); panel id chống trùng trong batch và với id đã có khi append, PATCH không cho đổi id (`api/agent.py:61-98,170-176`).
5. **Job state trung thực:** không giả vờ resume được; snapshot terminal bền qua restart để kiểm tra, trạng thái `queued` không bị poll đầu tiên "nâng" thành `running` (`jobs.py:141-168`), bảng job có giới hạn chống phình RAM vì payload chứa base64.
6. **Chuẩn hoá legacy tại điểm ghi:** data-URL cũ tự thành asset khi save, endpoint `migrate-assets` riêng (`api/project.py:87-96`), migration flat `project.json` → thư mục theo id (`manager.py:31-47`), đổi tên `prompt_suffix`→`promptSuffix` khi load settings (`config.py:124-128`).

## 4. Điểm yếu / sai lầm

Mức nghiêm trọng: **Cao** = mất/hỏng dữ liệu hoặc trạng thái sai lặng lẽ trong dùng bình thường; **Trung bình** = mất dữ liệu khi crash/restart/đồng thời, hoặc nợ schema sẽ đắt dần; **Thấp** = khó chịu/hiệu năng/vệ sinh.

### 4.1. [Cao] Ghi project/settings và hầu hết file JSON không atomic, không fsync, không bản sao dự phòng

`save_project` mở `"w"` (truncate ngay) rồi `json.dump` thẳng vào `project.json` (`manager.py:97-98`); cùng mẫu ở `settings.json` (`config.py:141-144`), `characters.json` (`characters.py:33-36`), `archive/metadata.json` (`archive.py:84-86`), `composer_templates.json` (`composer_templates.py:69-71`), `character_templates.py:65-66`, `layouts.py:76-78`. Crash/mất điện/đĩa đầy giữa lúc ghi = file cụt. Chỉ asset index, thumbnail và model download dùng tmp+replace. Tệ hơn, phía đọc không chịu được file hỏng: `load_project`/`list_projects` không bắt `JSONDecodeError` (`manager.py:49-58,103-112`) nên **một project hỏng làm hỏng cả danh sách project** (500), và không có `.bak`/phiên bản trước để khôi phục — trong khi settings/asset/archive đã có mẫu backup-corrupt nhưng project, dữ liệu quý nhất, thì không. Autosave composer ghi mỗi ~2 giây sau khi sửa (`ComposerTab.tsx:371-379`) làm cửa sổ rủi ro này mở thường xuyên.

### 4.2. [Cao] Không khoá, không version/CAS: read-modify-write toàn bộ project → lost update lặng lẽ

Mọi thao tác đều là load cả project → sửa trong RAM → ghi đè cả file, không lock theo project, không `updatedAt`/revision để phát hiện ghi đè, không ETag. Các writer chạy đồng thời thật: batch generate concurrency tới 4, mỗi item xong gọi `_save_panel_image` load-rồi-save cả project (`api/assets.py:39-60`, `api/agent.py:618-630`); agent patch panel/page trong lúc UI autosave composer post bản `storePanels`+`pages` chụp từ state cũ (`ComposerTab.tsx:355-369`, và autosave nuốt lỗi, không kiểm tra response). Save guard chỉ cứu trường hợp panels rỗng và merge settings; panels không-rỗng nhưng cũ, `composerPages` cũ, `name` cũ vẫn ghi đè mất thay đổi mới hơn. Đây là nguồn mất dữ liệu khả thi nhất khi dùng đúng tính năng quảng bá (agent + UI cùng sửa một project).

### 4.3. [Cao] Frontend là nguồn sự thật thứ hai, và việc "hợp nhất" khi load có thể làm nhiễm chéo project

`projectStore` persist `panels` (bỏ image) và `characters` vào localStorage nhưng **không persist `currentProject`/project id** (`projectStore.ts:213-232`). Khi load project, panel nào thiếu image sẽ được "vá" image từ panels còn sót trong store theo **panel id** (`projectStore.ts:108-118,119-145`) — mà panel id phía agent là `panel_1, panel_2…` dùng lại ở mọi project (`api/agent.py:61-74`). Hệ quả: mở project B có thể gắn ảnh của project A vào panel cùng id, rồi `loadProjectWithImages` **tự POST save bản đã vá lên server** (`projectStore.ts:136-144`), biến lỗi hiển thị thành dữ liệu bền. Tương tự settings persist trong localStorage (kèm api_key dạng mask) là bản sao có thể cũ so với backend cho tới khi `App.tsx:33-44` fetch xong. Draft composer ghi `localStorage['composer-draft']` (`ComposerTab.tsx:403-407`) nhưng **không có bất kỳ chỗ nào đọc lại** (grep toàn frontend chỉ có một lần `setItem`), lại là key toàn cục không gắn project id/version — checkpoint chết, tạo cảm giác an toàn giả.

### 4.4. [Trung bình–Cao] Không có schema version, model project là dict tự do; trường lạ bị nuốt mất khi qua UI

Không tồn tại `schema_version`/version field trong project, settings, asset index, archive, template (grep `schema_version` không có kết quả; `version` duy nhất là version của FastAPI app). `Project` ở API chỉ khai `panels: List[Dict]`, `settings: Dict`, `composerPages: List[Dict]` (`api/project.py:10-17`) nên backend chấp nhận gần như mọi hình dạng, trong khi frontend khai type chặt (`types/index.ts:1-43,163-245`) — hai phía không có hợp đồng chung được kiểm chứng. Hệ quả hai chiều: (a) dữ liệu hỏng/thiếu field chỉ lộ khi render/export; (b) Pydantic mặc định bỏ field lạ, nên bất kỳ top-level field nào agent/thế hệ sau ghi vào project.json sẽ **biến mất** sau lần UI save đầu tiên; cùng cơ chế, `CharacterInput` không có `reference_tags` (`characters.py:15-22`) nên frontend POST lại toàn bộ danh sách nhân vật (`characters.py:43-46`) sẽ xoá cache tag mà extract-appearance vừa ghi. Migration hiện là các vá ad-hoc rải rác (flat file, data-URL, đổi tên field settings, layouts deprecated) chứ không có chuỗi migration theo version; load không normalize nên dữ liệu cũ chỉ được sửa khi tình cờ save lại. Type frontend cũng đã trôi so với backend: `AppSettings` thiếu `tags_system_prompt`, `tagger`, `last_vision_probe` (`types/index.ts:54-83` so với `config.py:28-95`).

### 4.5. [Trung bình] Job không có checkpoint theo item; restart giữa batch là mất dấu vết điều phối

Snapshot chỉ ghi khi mọi item terminal (`jobs.py:224-235`); không có bản ghi "job đã nhận/đang chạy" lúc tạo. Restart/crash giữa batch: job biến mất hoàn toàn (kể cả history), trong khi các item đã xong đã kịp bind ảnh vào project — agent chỉ có thể suy ra tiến độ từ `panels_missing_image` (`api/agent.py:101-117`) chứ không biết item nào đã thử/lỗi/prompt nào. Tuyên bố "idempotent nên submit lại" chỉ đúng một phần: submit lại sinh ảnh mới (seed ngẫu nhiên nếu không cố định), tốn GPU/thời gian, và panel đã có ảnh có thể bị ghi đè bởi lượt chạy lại. Thêm: append history không lock/fsync, rotate bằng `write_text` truncate tại chỗ (`jobs.py:82-109`) nên crash lúc rotate mất history; `_RESTORED` trong RAM không bị giới hạn khi chạy dài (giới hạn 200 chỉ áp lúc load, `jobs.py:55-79,94-105`).

### 4.6. [Trung bình] Asset: đường dẫn tuyệt đối trong index, không dedup, GC không bao giờ thu hồi variants

Entry lưu `"path": str(path)` tuyệt đối (`asset_store.py:63-69`) và `path_for` tin vào path đó (`asset_store.py:110-115`): chuyển thư mục `data/`, đổi máy, mount volume khác đường dẫn là mọi asset 404 dù file vẫn nằm ngay trong `data/assets/`. Archive cũng lưu path tuyệt đối (`archive.py:47-53,196-203`). Không content-hash nên cùng một data-URL được chuẩn hoá lại ở mỗi lần client gửi lại sẽ tạo asset mới trùng lặp. Xoá project chỉ xoá thư mục project (`manager.py:114-120`); asset của nó chờ cleanup lúc restart, nhưng cleanup **giữ vĩnh viễn** mọi asset có `panel_id` hoặc thuộc project còn tồn tại (`main.py:84-95`) — tức variants của project đã xoá (vốn luôn có panel_id) không bao giờ được thu hồi, và asset không còn được tham chiếu trong project đang sống cũng tích lũy vô hạn, không quota/TTL/GC thủ công. Mỗi lần save một asset lại ghi lại toàn bộ `index.json` (`asset_store.py:46-51,70-72`) và `find` quét tuyến tính — O(n) mỗi thao tác, index càng lớn càng chậm. File ảnh ghi bằng `write_bytes` trực tiếp trước khi cập nhật index (`asset_store.py:58-72`): crash giữa chừng để lại file mồ côi không có entry (cleanup chỉ duyệt entry trong index và thư mục legacy, không quét file phẳng mồ côi — `main.py:78-110`).

### 4.7. [Trung bình] Nhiều nguồn sự thật cho nhân vật và settings; reset settings làm lệch singleton

Nhân vật tồn tại ở ba nơi: `data/characters.json` (toàn cục), `project.settings.characters` (prompt_block theo project), và bản persist localStorage của frontend; `prompting.py:19-53` merge global+project theo tên lower-case — đổi tên là mất liên kết, hai nhân vật trùng tên khác hoa/thường đè nhau lặng lẽ. Settings: `POST /api/settings/reset` gán lại `config.settings = AppSettings()` (`api/settings.py:172-180`), nhưng `api/agent.py:25`, `api/assets.py:6`, `tagger.py` đã `from ..core.config import settings` giữ tham chiếu object cũ — sau reset, các module này tiếp tục đọc/ghi object cũ trong khi endpoint settings đọc object mới, trạng thái phân kỳ tới khi restart. Cùng họ: nhiều process/worker (uvicorn workers, CLI, MCP) cùng chạm `data/` sẽ có asset index/settings trong RAM riêng và ghi đè nhau; lock hiện tại chỉ trong một process. `test-llm` còn tạm sửa singleton LLM dùng chung rồi khôi phục (`api/settings.py:210-220,292-294`) — request đồng thời có thể dùng nhầm endpoint/key của lượt probe.

### 4.8. [Trung bình] Định danh không nhất quán và có thể tái sử dụng gây "hồi sinh" liên kết cũ

Project id: uuid4 có gạch (UI/manager), uuid hex (agent cover/example), hoặc id client tự chọn bất kỳ theo regex — save với id đã tồn tại là upsert ghi đè không hỏi (`manager.py:84-88`, `api/project.py:28-47`). Panel id `panel_n` được cấp lại sau khi xoá/thay storyboard; asset variants gắn theo `(project_id, panel_id)` nên panel mới trùng id **thừa hưởng variants của panel cũ** (`api/agent.py:200-219`). Element/page id frontend là `el_<Date.now()>_<counter>`/`page_…` (`composerStore.ts:335-337`), phía agent là uuid hex; character id `char_<Date.now()>_<random>` (`projectStore.ts:199-207`); template id do client sinh. Không có quy ước id toàn cục, không kiểm tra trùng cho characters khi add (`characters.py:49-53`). `createdAt` của project không được backend đóng dấu (chỉ `updatedAt`, `manager.py:92-93`; project mẫu cũng không có `createdAt`), timestamp trộn camelCase/snake_case và độ mịn giây (asset `created_at`, sort variants phải tie-break bằng asset_id ngẫu nhiên — `asset_store.py:96-99`).

### 4.9. [Thấp] Vệ sinh và hiệu năng

- `list_projects`/covers đọc và trả toàn bộ nội dung mọi project (kể cả composerPages) chỉ để liệt kê (`manager.py:49-58`, `api/project.py:20-25,69-84`); không index/cache.
- Chuẩn hoá data-URL chỉ phủ panel image + composer src/originalSrc (`manager.py:61-82`); ảnh nhân vật (`characters.json`), archive và các field ảnh khác vẫn có thể chứa base64 phình file.
- `save_project` mutate dict đầu vào và đóng dấu `updatedAt` cả khi migrate/no-op, làm nhiễu thứ tự "mới sửa" (`manager.py:84-100`, `api/project.py:87-96`).
- `_migrate_flat_project_file` chạy trong mọi lần `list_projects` và ghi không atomic trước khi xoá file gốc (`manager.py:31-52`); hai process cùng list có thể đua.
- File corrupt backup chỉ giữ một thế hệ `.corrupt` ghi đè lẫn nhau (`config.py:112-116`).
- Undo/redo composer chỉ trong RAM, mất khi reload (`composerStore.ts:365-375` và các hàm undo/redo); `autoSaveInterval` trong settings không điều khiển autosave thật (composer cố định debounce 2s) — cấu hình chết gây hiểu nhầm.

## 5. Chấm điểm

**5,5/10 — độ tin cậy cao.**

Lý do: nền tảng đúng hướng cho app local một người dùng (file JSON + asset tách rời + index atomic + save guard + job history trung thực) và rõ ràng đã được vá qua nhiều vòng review/sự cố. Nhưng ba trục cốt lõi của góc này đều dưới chuẩn bền vững: (1) **atomicity** chỉ có ở asset index, project/settings ghi truncate tại chỗ và không có bản sao khôi phục; (2) **nhất quán** bị phá bởi read-modify-write toàn file không version cộng thêm bản sao localStorage không gắn project id, đủ để mất dữ liệu lặng lẽ khi agent+UI cùng làm việc — đúng kịch bản sản phẩm hướng tới; (3) **schema/versioning** gần như vắng mặt, hợp đồng FE/BE/agent là dict tự do nên tiến hoá dữ liệu sẽ tiếp tục bằng vá ad-hoc và nuốt field lạ. Resume/checkpoint ở mức "submit lại được, xem lại được snapshot cuối" chứ chưa phải checkpoint thật. Điểm không thấp hơn vì các guard hiện có (save guard, backup corrupt, orphan cleanup thận trọng, mask key) cho thấy kỷ luật chống mất dữ liệu ở những chỗ đã từng cháy.

## 6. Đáng học / không nên học

**Đáng học:**
- Tách ảnh khỏi JSON tài liệu, project chỉ giữ URL asset; metadata asset giàu (prompt/seed/model/panel) + nhúng recipe vào PNG để truy vết và tái tạo.
- Save guard theo ngữ nghĩa (panels rỗng = "client này không quản storyboard" thì giữ nguyên; settings merge theo key) thay vì tin client gửi đủ.
- Orphan cleanup theo nguyên tắc "không chứng minh được là rác thì không xoá", huỷ toàn bộ khi có file không đọc được.
- Job history JSONL append-only cho snapshot terminal + cờ `restored` nói rõ "xem được, không resume được"; giới hạn bảng job trong RAM.
- Mask API key ở GET + nhận diện mask echo ở POST để vòng round-trip settings không tự phá key.
- Chuẩn hoá dữ liệu legacy tại điểm ghi (data-URL → asset) kèm endpoint migrate tường minh.

**Không nên học:**
- Ghi đè file JSON bằng `open("w")` cho dữ liệu chính; tối thiểu phải tmp+fsync+replace và giữ một bản `.bak`, đặc biệt khi có autosave tần suất cao.
- Read-modify-write toàn bộ tài liệu không revision/CAS trong hệ có nhiều writer (UI, agent, batch song song).
- Persist panels/characters ở frontend mà không gắn project id + revision, rồi tự hợp nhất và tự save ngược lên server.
- Checkpoint viết mà không đọc (draft localStorage), cấu hình không nối dây (`autoSaveInterval`), và tuyên bố idempotent cho job sinh ảnh có seed ngẫu nhiên.
- Lưu đường dẫn tuyệt đối trong index/metadata; lưu tên file tương đối theo asset id mới di chuyển được.
- Dict tự do làm hợp đồng liên phía + không schema_version; field lạ bị model nuốt mất là mất dữ liệu im lặng.
- Cấp lại id theo vị trí (`panel_1…`) cho thực thể có lịch sử gắn kèm (variants); id phải ổn định và không tái sử dụng, hoặc liên kết phải mang theo thế hệ/phiên bản.
