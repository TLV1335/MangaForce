# Audit MangaForce — Góc 9: UX/DX, cấu hình, tài liệu, onboarding, đóng gói

- **Đối tượng:** MangaForce `main@d148b2197b887efd7ce7c264005140bc4218dbcb` tại `~/workspace/mangaforce-audit/repos/MangaForce`. Không đọc TT_AutoManga.
- **Phương pháp:** audit tĩnh, chỉ đọc text. Không chạy code/install/server, không git, không sửa repo. Mọi nhận định "chạy được/không" đều suy từ code/docs, chưa kiểm chứng thực thi.
- **Điểm UX/DX: 4,5/10** · Độ tin cậy: **cao** cho lệch docs–code/cấu hình (đối chiếu trực tiếp file:dòng); **trung bình** cho cảm nhận reviewer (đọc HTML/JS tĩnh, không mở trình duyệt).

## 1. Phạm vi / file đã soi

`README.md` (24 dòng), `SPEC.md` (130), `WORKPLAN.md`, `HARNESS_SETUP.md`, `AGENTS.md`, `pyproject.toml`, `plugin.json`, `.env.example`, `.gitignore`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`, `LICENSE`; `docs/*.md` (5 file, đọc đầu mục + đối chiếu điểm liên quan); `skills/*/SKILL.md` + `.agents/skills/` (kiểm trùng lặp); `examples/` (4 file); CLI surface của `scripts/*.py` (11 script, ~9.914 dòng: parser, thông điệp lỗi, entry point — soi sâu `run_chapter.py`, `install_plugin.py`, `manga_compositor.py`, `comfy_client.py`, `reviewer_server.py`, `auto_qa.py`); `web/reviewer.html` (1.551 dòng: cấu trúc, a11y, toast, dirty-state, luồng save/reroll/approve); `kaggle/comfy_tunnel.ipynb` (chỉ đếm cell/tiêu đề, biến môi trường). Không soi logic render/QA/schema (góc khác).

## 2. Hành trình người dùng hiện tại

**Kết quả đầu tiên (mock):** về lý thuyết 1 lệnh — `python3 scripts/manga_compositor.py examples/demo_page.json --mock` → `out/page_01.png` (`README.md:20-24`). Nhưng README không nói cần Python ≥3.12 (`pyproject.toml:6`) và Pillow (`pyproject.toml:7-9`), cũng không nhắc `uv sync` dù `AGENTS.md:26` cấm pip toàn cục và bắt dùng `uv`. Người mới máy sạch chạy đúng README dễ ăn `ModuleNotFoundError: PIL` dạng traceback (compositor không bọc lỗi, xem §4.5). Không có ảnh chụp/kết quả mẫu để biết "đúng" trông thế nào.

**Kết quả thật (chương truyện → trang manga):** không có đường đi nào được viết thành hướng dẫn người dùng. Ghép từ SPEC/skill/code, hành trình thực tế gồm ≥12 bước/quyết định, phần lớn không có trong README:

1. Cài `uv`, `uv sync --dev`; (tuỳ chọn) cài plugin Antigravity bằng `scripts/install_plugin.py` — lệnh này không xuất hiện trong bất kỳ tài liệu người dùng nào.
2. Chuẩn bị workspace truyện (`Chapter/`, `character.md`) theo `SPEC.md:59-71`.
3. Nhờ agent (skill `manga-storyboard`) viết `storyboard.json` + bootstrap registry — không có CLI nào tự chuyển `.md` → storyboard; người không dùng agent thì tự viết JSON theo schema.
4. Mở Kaggle, chạy `kaggle/comfy_tunnel.ipynb`, chờ tải model ~12 GB (`SPEC.md:75-80`), lấy URL tunnel.
5. Truyền URL qua `--server` hoặc export `KAGGLE_COMFY_URL` (file `.env` không tự nạp, xem §4.2).
6. Chạy `run_chapter.py --stage nemu` → duyệt Gate A (`--approve-nemu` hoặc reviewer) → `--stage draft` → duyệt Gate B (`--approve-draft`) → `--stage refine` → ghép trang/PDF/CBZ → mở reviewer (`--review`, cổng 8765).
7. Khi lỗi: tự đọc traceback/thông điệp tiếng Anh, không có mục troubleshooting/FAQ.

Thuật ngữ nội bộ (Nēmu, Gate A/B, draft/refine/direct, registry, pose_id, seed) xuất hiện ngay từ bề mặt CLI/reviewer mà không có bảng giải thích cho người mới.

## 3. Điểm mạnh

- **Mock không cần GPU** là ý tưởng onboarding đúng: 1 lệnh, dữ liệu mẫu sẵn (`examples/demo_page.json`), tách "thử ngay" khỏi Kaggle (`README.md:20-24`, `scripts/manga_compositor.py:726-730`).
- **DX cho agent/contributor khá bài bản:** `uv.lock` commit sẵn, `pyproject.toml` gom ruff/mypy/pytest, CI chạy lint+format+mypy+pytest+harness-score (`.github/workflows/ci.yml`), pre-commit, `AGENTS.md` ngắn đóng vai bản đồ, scoped rules + skills progressive disclosure (`HARNESS_SETUP.md:8-12`). Đây là phần "tài liệu cho máy" tốt hơn hẳn "tài liệu cho người".
- **CLI help nhìn chung rõ:** mọi script dùng `argparse` với `description` + `help` + default ghi trong help (mẫu: `scripts/run_chapter.py:859-972`, `scripts/reviewer_server.py:1464-1514`); có `--dry-run` in prompt không gọi GPU (`scripts/comfy_client.py:2003-2007`) và `install_plugin.py --dry-run` + validate manifest/skills trước khi ghi đĩa (`scripts/install_plugin.py:91-122,217-220`).
- **Thông điệp lỗi nội bộ cụ thể, có ngữ cảnh:** kèm `panel_id`, đường dẫn, lý do gate chặn (vd `scripts/comfy_client.py:1653,1684-1691`; `scripts/run_chapter.py:502,519`); `auto_qa` phân biệt thư mục sai/rỗng (`scripts/auto_qa.py:758,782`).
- **Reviewer web có nền a11y/feedback tốt:** `aria-label`/`aria-pressed`/`aria-live`, pin kéo-thả dùng được bằng phím mũi tên (`web/reviewer.html:897,917,967-1011`), badge Saved/Unsaved + Gate A/B (`:524-527`), nút disable + `aria-busy` khi save/reroll (`:1286-1307,1314-1358`), toast thành công/lỗi (`:642,702-710`), responsive ≤960px (`:499-515`), legend giải thích màu pin (`:547-550`).
- **Ví dụ đầu vào đầy đủ vòng đời:** chương mẫu + hồ sơ nhân vật + storyboard mẫu (`examples/sample_chapter_01.md`, `sample_character.md`, `sample_ch01_storyboard.json`) — chỉ thiếu hướng dẫn nối chúng thành một lượt chạy.

## 4. Điểm yếu / sai lầm

### 4.1. README lỗi thời và không phải hướng dẫn cài đặt — **Nghiêm trọng: Cao**
README 24 dòng vẫn ở thời "Manga Plugin Lab" (`README.md:1,3,7`), cây thư mục chỉ liệt kê 2/11 script, ghi `characters/` và `out/` như thư mục có sẵn (`README.md:15-17`; thực tế không tồn tại), gọi comfy_client là "API local 127.0.0.1:8188" (`README.md:13`) trong khi luồng chính là Kaggle tunnel. Không có: yêu cầu hệ thống, cài đặt, cấu hình biến môi trường, chạy chương thật, reviewer, Kaggle, troubleshooting. Trong khi `SPEC.md:32` tuyên bố README là "Hướng dẫn cài đặt & sử dụng nhanh" — tuyên bố sai. Người mới đáp xuống repo không có đường tới kết quả thật.

### 4.2. Cấu hình `.env` là bẫy: không tự nạp + biến thiếu + giá trị không rỗng trong file mẫu — **Nghiêm trọng: Cao**
- Không script nào nạp `.env` (không `load_dotenv`/tương đương); code chỉ đọc `os.environ` (`scripts/comfy_client.py:1964`, `scripts/generate_char_ref.py:174`, `scripts/reviewer_server.py:1500`, `scripts/sync_kaggle_dataset.py:113`). Sao chép `.env.example` → `.env` rồi điền — thói quen phổ biến — sẽ **không có tác dụng**, và không tài liệu nào cảnh báo phải `export`.
- `.env.example` thiếu `KAGGLE_USERNAME` mà `sync_kaggle_dataset.py:113` đọc; ngược lại `NGROK_AUTHTOKEN`/`HF_TOKEN` chỉ dùng phía notebook Kaggle (`kaggle/comfy_tunnel.ipynb`) chứ không phải máy local — người dùng không biết biến nào điền ở đâu.
- Dòng 3 của `.env.example` (biến loại token HuggingFace) chứa **giá trị không rỗng** sau dấu `=`, khác hai dòng trống phía trên và trái quy ước "chỉ chứa tên biến placeholder, không chứa giá trị thật" (`HARNESS_SETUP.md:58`) cùng cam kết "0 secrets" (`HARNESS_SETUP.md:60`). Audit này không trích giá trị và không xác định được thật/giả; nếu là token thật thì cần thu hồi/xoay vòng ngay, kể cả khi repo riêng tư.

### 4.3. Docs lệch code trên diện rộng — **Nghiêm trọng: Cao**
- `SPEC.md:118-126`: cả 5 Phase v1.0 vẫn để checkbox trống dù pose_bank 30 ảnh, workflows, notebook, reviewer đều đã có trong repo; cây thư mục SPEC (`:28-56`) thiếu `run_chapter.py`, `pipeline_core.py`, `auto_qa.py`, `bootstrap_registry.py`, `install_plugin.py`, `sync_kaggle_dataset.py`, `workflows/manga_refine_api.json`, `Chapter/`, `docs/`; lại ghi `fonts/` không tồn tại (`SPEC.md:43`).
- `AGENTS.md:7,12` (bản đồ cho agent): liệt kê thiếu phần lớn script, nhắc `characters/` không tồn tại, không nhắc `run_chapter.py`/`pipeline_core.py`/`reviewer_server.py` — chính các điểm vào chính.
- Skill dạy sai cờ CLI: `skills/manga-storyboard/SKILL.md:20,29,31` viết `--mode draft` / `--mode refine`, nhưng `comfy_client.py` không có `--mode` (dùng `--draft`/`--refine`, `scripts/comfy_client.py:2015-2024`); `--mode` là của `auto_qa` với giá trị `basic|full` (`scripts/auto_qa.py:612-617`). Agent/người làm theo skill sẽ nhận lỗi `unrecognized arguments`. Bản sao ở `.agents/skills/` giống hệt (byte-identical theo `WORKPLAN.md:14`) nên lỗi nhân đôi và mọi sửa chữa phải làm 2 nơi.
- Ba tên gọi song song: repo **MangaForce**, sản phẩm **MangaForge** (khắp docs/UI/`pyproject.toml:2`), README **Manga Plugin Lab**; version cũng lệch: `plugin.json:4`/`pyproject.toml:3` = 0.1.0, SPEC v1.0, skill v1.2 (`skills/manga-storyboard/SKILL.md:6`), WORKPLAN "Pipeline v1.2". Người dùng không biết mình đang dùng bản nào.
- `docs/` toàn báo cáo nội bộ theo sự vụ (điều tra trang 1, phiếu test xưởng vẽ, audit skills) — giá trị lịch sử cao nhưng không có tài liệu người dùng; `Chapter/` chứa truyện thật lẫn trong repo công cụ, dễ nhầm là dữ liệu mẫu bắt buộc.

### 4.4. Đóng gói/triển khai: chỉ có đường Antigravity, không có đường phổ thông — **Nghiêm trọng: Trung bình**
`pyproject.toml` không có `[build-system]`/`[project.scripts]`: không cài được thành package, không có lệnh `mangaforge ...`; người dùng phải nhớ đường dẫn 11 script trong `scripts/` và tự chọn script nào là điểm vào (run_chapter? comfy_client? compositor?). Đường đóng gói duy nhất là plugin Antigravity vào `~/.gemini/config/plugins/mangaforge` (`scripts/install_plugin.py:18,198-220`, `SPEC.md:14`) — hợp lý cho tác giả nhưng là ngõ cụt với người ngoài hệ đó; `plugin.json` chỉ có 3 `suggestedPrompts` (`plugin.json:11-15`), không mô tả yêu cầu Kaggle/GPU. Không `CONTRIBUTING`, `CHANGELOG`, Makefile/task runner; lệnh kiểm chứng chỉ nằm trong `AGENTS.md:16-22`/`HARNESS_SETUP.md:65-72` (hướng tới agent).

### 4.5. Thông điệp lỗi: cụ thể nhưng không hướng khắc phục, và hay lộ traceback — **Nghiêm trọng: Trung bình**
- `manga_compositor.py:750-776` và `comfy_client.py:2079-2112` (`main`) không bọc ngoại lệ: thiếu file storyboard/PNG, JSON hỏng, mất mạng tunnel → traceback Python thô. `run_chapter.py:1001-1003` chỉ bắt `FileNotFoundError|ValueError`; lỗi mạng/GPU (`RuntimeError` từ comfy_client, vd `:1047,1349`) vẫn traceback. `reviewer_server.py:1535-1578` tương tự (sai host/cổng bận không có gợi ý).
- Hầu hết lỗi chỉ nói "cái gì sai", không nói "làm gì tiếp": vd gate chặn (`scripts/run_chapter.py:502`) không in lệnh duyệt tương ứng; thiếu registry (`scripts/comfy_client.py:1526`) không chỉ lệnh bootstrap. Ngoại lệ tốt hiếm hoi: skill ops dặn xin URL tunnel mới khi hết phiên (`skills/comfyui-kaggle-ops/SKILL.md:14`) — nhưng đó là tài liệu cho agent, không phải output CLI.
- Toàn bộ lỗi/help/UI bằng tiếng Anh trong khi docs + người dùng đích tiếng Việt; không có lớp dịch/thuật ngữ.
- Mặc định nguy hiểm cho UX: `run_chapter --stage` mặc định `direct` (`scripts/run_chapter.py:936-941`) — đường bỏ qua Gate A/B, chính `docs/CHUONG_1_TRANG_1_BAO_CAO_CAI_THIEN.md:114` đã tự cảnh báo "rủi ro khi chạy sai lệnh". Mặc định an toàn hơn là `nemu` hoặc bắt buộc chọn stage.

### 4.6. Reviewer web: dùng được cho người đã biết quy trình, mù mờ cho người mới — **Nghiêm trọng: Trung bình**
- Không onboarding/help/tooltip: mở lên là Gate A/B, hash badge (`web/reviewer.html:570`), Pose ID, seed, revisions — không một dòng giải thích duyệt cái gì, thứ tự thao tác, hay hậu quả của Approve/Refine (không confirm trước hành động tốn GPU/khóa gate, `:573-575,1364-1395`).
- Mất dữ liệu lặng lẽ: có badge Unsaved (`:525,720-723`) nhưng không `beforeunload`/confirm khi đóng tab hay chuyển trang với thay đổi chưa lưu; `reloadStoryboardState` sau reroll/approve ghi đè state local (`:1276-1283`) — sửa thoại chưa save rồi bấm Re-roll là mất sửa đổi mà không cảnh báo.
- Tác vụ dài không có tiến trình: Re-roll/Refine gọi GPU có thể chờ hàng chục giây–phút nhưng chỉ disable nút (`:1314-1315,1413`); không spinner, không thời gian trôi, không hủy, không timeout phía client. Lỗi chỉ hiện toast 3,8 giây (`:706-709`) rồi biến mất — thông điệp lỗi dài (vd danh sách validation nối `; `, `:1297`) không kịp đọc/không copy được.
- Thiếu tiện ích duyệt trang cơ bản: không zoom/pan (trang 1600×2260 thu vừa khung), không undo/redo cho kéo bong bóng/sửa thoại, không phím tắt chuyển trang/panel, không so sánh trước–sau revision (chỉ dropdown Activate, `:622-627`). Khởi tạo lỗi chỉ toast rồi để lại UI chết với badge "Loading…" (`:523,1538-1545`).
- UI tiếng Anh toàn bộ (`<html lang="en">`, `:2`) trong khi nội dung duyệt là thoại tiếng Việt và docs tiếng Việt.

### 4.7. Ma sát nhỏ khác — **Nghiêm trọng: Thấp**
- Cờ không nhất quán giữa các script: `--export` mặc định `pdf,cbz` ở run_chapter (`:895-900`) nhưng rỗng ở compositor (`scripts/manga_compositor.py:736-740`); `--out-dir` mặc định khác nhau (`out` vs `out/panels` vs `.mangaforge/out/<chapter>`); khái niệm "mode/stage" ba hệ từ vựng (direct/nemu/draft/refine ↔ draft/refine/final ↔ basic/full).
- Skill trùng lặp 2 cây (`skills/` + `.agents/skills/`, thêm `harness-verify` chỉ có ở cây sau) — chi phí đồng bộ thủ công, đã thấy hậu quả ở §4.3.
- Không ảnh minh họa/screenshot ở bất kỳ tài liệu nào; sản phẩm thị giác mà không cho xem kết quả mẫu.

## 5. Chấm điểm

**4,5/10.** Cộng điểm: mock 1 lệnh, ví dụ mẫu, CLI help/dry-run, lỗi nội bộ có ngữ cảnh, reviewer có a11y + dirty/gate state, hạ tầng DX cho agent (uv/CI/pre-commit/skills) trên trung bình. Trừ nặng: cửa ngõ người mới (README) sai/lỗi thời, cấu hình `.env` không hoạt động như kỳ vọng kèm nghi vấn secret trong file mẫu, docs–code lệch ở cả SPEC/AGENTS/skill (kể cả cờ CLI sai), hành trình tới kết quả thật ≥12 bước không được viết ra và phụ thuộc agent + Kaggle, đóng gói chỉ phục vụ một hệ plugin, reviewer thiếu hướng dẫn/bảo vệ dữ liệu/tiến trình. Nói gọn: **DX cho agent của tác giả ~7, UX cho người mới ~2–3**; điểm chung 4,5 phản ánh đúng khoảng cách đó. Độ tin cậy cao (bằng chứng file:dòng trực tiếp), trừ mục secret trong `.env.example` (chưa xác minh thật/giả) và cảm nhận reviewer (chưa chạy thử).

## 6. Giữ / Bỏ / Học gì (nếu làm lại từ lõi khác)

**Giữ:**
- Chế độ `--mock` + `examples/` làm "kết quả đầu tiên trong 1 lệnh"; nâng cấp thành quickstart có cài đặt (`uv sync`) + ảnh kết quả mẫu.
- Cổng duyệt 2 bước Gate A/B và badge trạng thái trong reviewer; a11y phím mũi tên cho pin; toast + `aria-busy`.
- `--dry-run` (prompt + install), validate-before-write của `install_plugin.py`, lỗi kèm `panel_id`/đường dẫn.
- Hạ tầng agent: `AGENTS.md` bản đồ, scoped rules, CI/pre-commit/`uv.lock`.

**Bỏ / sửa ngay:**
- README thời Plugin Lab; viết lại: yêu cầu → cài → mock → chương thật (Kaggle + tunnel + gates + reviewer) → cấu hình → troubleshooting.
- Giá trị không rỗng trong `.env.example` (kiểm chứng + xoay vòng nếu thật); hoặc nạp `.env` thật, hoặc ghi rõ phải `export` và biến nào dùng ở đâu (local vs Kaggle), bổ sung `KAGGLE_USERNAME`.
- Checkbox Phase/SPEC và bản đồ AGENTS lệch thực tế; một nguồn sự thật cho skill (sinh bản sao bằng script thay vì sửa tay 2 nơi); sửa `--mode draft/refine` trong skill.
- Mặc định `--stage direct` bỏ qua gate; đổi mặc định an toàn hoặc cảnh báo in ra khi chạy direct.
- Ba tên gọi/ba hệ version; chốt một tên + một version hiển thị ở `--version`/UI.

**Học (áp dụng khi xây lại):**
- Một điểm vào duy nhất (`[project.scripts]` hoặc wrapper) với subcommand theo hành trình người dùng (`init/demo/run/review`), thay 11 script ngang hàng.
- Lỗi = "sai gì + ở đâu + lệnh sửa tiếp theo", bọc traceback thành thông điệp thân thiện (giữ `--verbose` cho stack), ngôn ngữ khớp người dùng đích.
- Reviewer: màn hình hướng dẫn ngắn lần đầu, confirm cho Approve/Refine, cảnh báo unsaved khi rời trang/reroll, tiến trình + hủy cho tác vụ GPU, zoom/pan, undo, lỗi giữ lại được (panel lỗi thay toast 3,8s).
- Tài liệu người dùng tách khỏi báo cáo nội bộ (`docs/` hiện tại chuyển thành nhật ký/quyết định), kèm screenshot trang mẫu và bảng thuật ngữ Nēmu/Gate/seed/pose.
