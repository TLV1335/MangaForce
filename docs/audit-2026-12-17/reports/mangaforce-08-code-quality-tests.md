# Audit MangaForce — Góc 8: Chất lượng code, maintainability, test, CI

- **Đối tượng:** MangaForce tại `~/workspace/mangaforce-audit/repos/MangaForce`, `main@d148b2197b887efd7ce7c264005140bc4218dbcb` (theo nhiệm vụ giao).
- **Phương pháp:** audit tĩnh, chỉ đọc text/`wc`/`grep`/đếm cấu trúc bằng AST. Không chạy code/test/lint, không install, không git, không sửa repo, không đọc TT_AutoManga.
- **Lưu ý secret:** chỉ ghi loại + đường dẫn nếu gặp; không trích giá trị. Có biến môi trường dạng token trong `.env.example` (chỉ nêu loại/đường dẫn, không kiểm chứng giá trị).

## 1. Phạm vi / file đã soi

### 1.1 Kích thước module chính (đếm bằng `wc -l`)

| File | Dòng | Vai trò suy ra từ cấu trúc |
|---|---:|---|
| `scripts/comfy_client.py` | 2.112 | prompt/validation + workflow binding + HTTP ComfyUI + render storyboard + CLI |
| `scripts/reviewer_server.py` | 1.578 | validation + revision/approval + HTTP handler + CLI |
| `web/reviewer.html` | 1.551 | UI reviewer một file |
| `scripts/pipeline_core.py` | 1.488 | hash/geometry/gate/ledger/story-state/nēmu renderer |
| `scripts/generate_pose_bank.py` | 1.039 | catalog 30 pose (phần lớn là dữ liệu) + vẽ skeleton |
| `scripts/run_chapter.py` | 1.010 | orchestrator end-to-end + QA reroll + reviewer launch + CLI |
| `scripts/auto_qa.py` | 810 | QA ảnh cơ bản + VLM + CLI |
| `scripts/manga_compositor.py` | 776 | ghép trang, bong bóng thoại, export PDF/CBZ, CLI |
| `scripts/bootstrap_registry.py` | 428 | parse character markdown → registry |
| `scripts/install_plugin.py` | 253 | validate/cài plugin |
| `scripts/generate_char_ref.py` | 214 | sinh character reference |
| `scripts/sync_kaggle_dataset.py` | 206 | đóng gói/push Kaggle dataset |
| `scripts/hooks/guard_shell.py` | 51 | hook chặn lệnh nguy hiểm |
| `scripts/hooks/post_edit_check.py` | 51 | hook kiểm syntax sau sửa |
| **Tổng Python sản phẩm (`scripts/`)** | **10.016** | gồm hooks |
| **Tổng test (`tests/*.py`)** | **7.237** | 14 file, 123 hàm `test_*` đếm tĩnh |

Test lớn nhất: `tests/test_comfy_client.py` 1.737 dòng/20 test, `tests/test_schemas.py` 1.113/9, `tests/test_e2e_chapter.py` 942/10, `tests/test_compositor_v1.py` 809/18, `tests/test_auto_qa.py` 693/21, `tests/test_reviewer_server.py` 514/9. Golden: `tests/test_compositor_golden.py` 82 dòng + `tests/golden/demo_page_01_golden.json`.

Đã soi thêm: `pyproject.toml` (36 dòng), `.github/workflows/ci.yml` (43), `.pre-commit-config.yaml` (21), `.gitignore`, `README.md`, cấu trúc `schemas/`, `workflows/`, `examples/`, và mẫu code/test ở mọi vùng lõi nêu trên.

## 2. Hiện trạng tổng quan

Đây không phải code “viết cho chạy” thiếu kỷ luật: có `pyproject.toml` + `uv.lock`, Ruff lint/format, mypy, pytest, pre-commit và GitHub Actions CI chạy cả bốn lớp kiểm tra. Type hint phủ gần như toàn bộ hàm trong `scripts/` (số hàm có `->` xấp xỉ số `def` ở từng file). Test không chỉ là assert hình thức: nhiều test dựng HTTP server thật trên loopback để giả lập ComfyUI/Ollama/reviewer, chạy pipeline qua filesystem tạm, kiểm hash/gate/revision, và có golden fingerprint cho trang demo.

Vấn đề chính nằm ở **hình dạng kiến trúc để bảo trì lâu dài**: vài module “god module” 1.000–2.100 dòng ôm nhiều trách nhiệm, hàm điều phối dài 250–486 dòng, dữ liệu domain truyền khắp nơi dưới dạng `dict[str, Any]`, một số helper bị sao chép thay vì dùng chung, và test cũng phình theo cùng kiểu (test 100–180 dòng, validator viết lại trong test). CI tốt ở bề mặt nhưng chưa có coverage gate, chưa kiểm tra `tests/` bằng mypy, chỉ chạy một OS/Python, và có một bước `npx -y` không pin phiên bản.

## 3. Điểm mạnh

### 3.1 Kỷ luật tooling rõ ràng, nhất quán

- `pyproject.toml:1-36`: Python ≥3.12, dependency runtime duy nhất Pillow; dev có mypy/pytest/ruff. Ruff line-length 100, target py312, select `E,F,I,UP,B`; mypy có `check_untyped_defs = true`.
- `.github/workflows/ci.yml:1-43`: CI chạy khi push/PR vào `main`: `uv sync --dev` → `ruff check .` → `ruff format --check .` → `mypy scripts/` → `pytest` → harness-score. Đây là chuỗi kiểm tra thật, không phải CI trang trí.
- `.pre-commit-config.yaml:1-21`: check-json, ruff `--fix`, ruff-format và pytest local. Cùng chuẩn với CI nên giảm “máy tôi pass, CI fail” về format/lint.
- Không thấy `TODO/FIXME/HACK` trong `scripts/`+`tests/` khi grep tĩnh; chỉ có 2 `pass` đơn lẻ (`scripts/reviewer_server.py:1235`, `scripts/run_chapter.py:398`) cần xem ngữ cảnh khi refactor, không phải bãi TODO bỏ quên.

### 3.2 Type hint và phong cách hàm nhìn chung tốt

- Hầu hết hàm có annotation tham số + return; dùng cú pháp hiện đại `Path | None`, `list[...]`, `dict[...]`, `Literal` (vd `scripts/pipeline_core.py:28` `ChangeKind`, `scripts/generate_pose_bank.py:100-113` `PoseSpec`).
- Nhiều hàm thuần nhỏ, đặt tên rõ: geometry/hash trong `scripts/pipeline_core.py:39-433`, prompt/tag trong `scripts/comfy_client.py:439-995`, parser markdown tách helper trong `scripts/bootstrap_registry.py:74-315`.
- Xử lý ghi file nguyên tử (temp + `os.replace`, dọn temp khi lỗi) xuất hiện ở các điểm ghi quan trọng, vd `scripts/pipeline_core.py:68-82`, `scripts/comfy_client.py:1395-1406`. Đây là dấu hiệu code đã nghĩ tới hỏng giữa chừng, không chỉ happy path.
- `except Exception` rất ít (grep tĩnh: vài điểm ở `scripts/comfy_client.py:1735`, `scripts/reviewer_server.py:907,925,1395`); phần lớn bắt lỗi cụ thể. Không thấy bare `except:`.

### 3.3 Test phần lớn là test thật, mock đúng biên

- Tỉ lệ test/code ~7.237/10.016 dòng, 123 test, ~936 dòng chứa `assert` (đếm grep, chỉ là chỉ báo thô). Quan trọng hơn số lượng: mock chủ yếu nằm ở **biên ngoài** — HTTP server giả lập ComfyUI (`tests/test_comfy_client.py:246-361`), Ollama (`tests/test_auto_qa.py:225-279`), Comfy live-mode cho e2e (`tests/test_e2e_chapter.py:52-84`) — còn logic hash/gate/revision/compositor chạy thật trên `tmp_path`.
- Reviewer được test qua HTTP thật: fixture dựng server port 0 rồi gọi GET/POST (`tests/test_reviewer_server.py:37-86`), không chỉ gọi handler nội bộ.
- E2E chapter (`tests/test_e2e_chapter.py`, 942 dòng/10 test) nối run_chapter + pipeline_core + reviewer + export; đây là lớp bắt lỗi tích hợp mà unit test rời không thấy.
- Test workflow/schema/notebook kiểm tra artifact thật: DAG workflow không chu trình, binding node (`tests/test_workflows.py:55-95`), notebook compile được và không chứa secret-like token (`tests/test_kaggle_notebook.py:48-147` — chỉ nêu loại kiểm tra, không trích giá trị).
- Ít skip/xfail: grep tĩnh chỉ thấy 1 `pytest.skip` có điều kiện font hệ thống (`tests/test_compositor_v1.py:237`) và vài `parametrize`. Không có dấu hiệu “test đỏ thì skip cho xanh”.

### 3.4 Golden test làm đúng kiểu tolerant

`tests/test_compositor_golden.py:18-55` không so pixel tuyệt đối (dễ vỡ theo font/Pillow) mà dùng fingerprint 16×16 grayscale + ink ratio, ngưỡng MAD ≤ 6.0 và ink diff ≤ 0.03. Kèm test bong bóng thoại tiếng Việt dài trong panel hẹp kiểm tra không tràn và có mực chữ thật (`tests/test_compositor_golden.py:58-82`). Đây là golden test có chủ đích, không phải snapshot mù.

### 3.5 Một số module nhỏ rất sạch

`scripts/sync_kaggle_dataset.py` (206 dòng, 6/6 hàm có docstring), `scripts/install_plugin.py` (253), `scripts/generate_char_ref.py` (214), hooks 51 dòng/file — kích thước và trách nhiệm hợp lý, dễ đọc, có test tương ứng (sync: `tests/test_sync_kaggle_dataset.py` 76 dòng/4 test; install qua `tests/test_global_plugin.py`).

## 4. Điểm yếu / sai lầm

Mức nghiêm trọng: **Cao** = cản trở bảo trì/mở rộng rõ rệt hoặc rủi ro hồi quy; **Trung bình** = nợ kỹ thuật nên trả khi chạm vào; **Thấp** = khó chịu nhỏ/tính nhất quán.

### 4.1 [Cao] God module: trách nhiệm dồn vào 4 file lõi

- `scripts/comfy_client.py` (2.112 dòng, 59 hàm): vừa là prompt compiler + semantic validator (`:544-745`), workflow binder/regional conditioning (`:1103-1306`), HTTP client retry/upload/poll/download (`:1019-1522`), render orchestrator (`render_storyboard` tại `:1573`, dài ~382 dòng) và CLI (`:1957-2112`). Tên file nói “client” nhưng thực tế là nửa pipeline.
- `scripts/pipeline_core.py` (1.488 dòng, 57 hàm): tự khai trong docstring là “geometry, hashing, approval gates, run ledger, and nēmu renderer” (`:2`); các section tại `:34,86,428,630,900,984,1145` cho thấy ít nhất 6 miền khác nhau, gồm cả renderer PNG/HTML (`render_nemu_page` tại `:1246`, dài ~243 dòng) nằm trong “core”.
- `scripts/reviewer_server.py` (1.578 dòng): validation (`:77-241`) + revision store (`:280-574`) + HTTP handler (`:575-1416`, riêng `_handle_reroll` tại `:765` dài ~247 dòng, `_handle_refine` `:1276` ~139, `_handle_approve` `:1013` ~134) + CLI. Handler vừa parse HTTP vừa chứa nghiệp vụ reroll/approve/select.
- `scripts/run_chapter.py` (1.010 dòng): `run_chapter` tại `:331` dài ~486 dòng, ôm bootstrap registry, invalidate, 4 stage, QA reroll, export, reviewer. Đây là hàm khó test đơn vị, khó sửa một stage mà không sợ chạm stage khác.

Hệ quả: mọi thay đổi prompt/gate/revision đều phải đọc file khổng lồ; xung đột merge và hồi quy chéo miền cao; người mới khó biết “sửa ở đâu”. Đây là nợ maintainability lớn nhất của repo.

### 4.2 [Cao] Domain model là `dict[str, Any]` — type hint đẹp nhưng rỗng ở lõi

Grep tĩnh: ~197 lần xuất hiện `Any` trong `scripts/`; riêng `dict[str, Any]` có 44 lần ở `pipeline_core.py`, 43 ở `comfy_client.py`, 22 ở `auto_qa.py`, 20 ở `reviewer_server.py`. Storyboard/panel/bubble/registry/workflow đều là dict tự do, nên mypy chỉ kiểm tra “đây là dict”, không kiểm tra khóa/kiểu giá trị. Lỗi gõ sai tên field chỉ lộ lúc chạy hoặc bị `.get()` nuốt thành mặc định.

Điều này giải thích vì sao repo cần nhiều validator thủ công rải rác: `validate_storyboard_semantics` (`scripts/comfy_client.py:627`), `validate_storyboard_payload` (`scripts/reviewer_server.py:184`), schema JSON trong `schemas/`, và validator viết lại trong test (xem 4.5). Không có một nguồn sự thật kiểu dữ liệu (dataclass/TypedDict/Pydantic) cho panel/page/bubble. Mypy config cũng chưa strict: `pyproject.toml:32-36` có `ignore_missing_imports = true`, không có `strict`/`disallow_untyped_defs`/`warn_return_any` — hợp lý cho giai đoạn này nhưng đừng tự đánh giá là “type-safe”.

### 4.3 [Trung bình] Trùng lặp helper và hằng số thay vì dùng chung

Bằng chứng sao chép gần nguyên văn:

- `_atomic_write_bytes`: `scripts/comfy_client.py:1395` và `scripts/reviewer_server.py:284` giống hệt nhau; `_atomic_write_json` cũng lặp ở `scripts/pipeline_core.py:81` và `scripts/reviewer_server.py:297` (bản reviewer tự viết lại thay vì gọi pipeline_core).
- `load_font`: `scripts/manga_compositor.py:37-58` và `scripts/pipeline_core.py:1150-1171` gần như cùng một hàm, cùng danh sách font fallback.
- `_resolve_user_path`/`_resolve_input_path`: lặp ở `scripts/comfy_client.py:2059,2063`, `scripts/manga_compositor.py:691,696`, `scripts/reviewer_server.py:1518,1522`.
- Hằng số trang: `PAGE_W/PAGE_H = 1600/2260` khai riêng ở `scripts/pipeline_core.py:24-25` và `scripts/comfy_client.py:40-41`, trong khi `scripts/manga_compositor.py:29` đã làm đúng cách lấy từ `pipeline_core`. Đổi khổ trang phải sửa nhiều nơi, dễ lệch.
- Import fallback `try: from scripts import X except ImportError: import X` lặp ở 6 file (`scripts/auto_qa.py:25`, `comfy_client.py:35`, `generate_char_ref.py:20`, `manga_compositor.py:24`, `reviewer_server.py:36`, `run_chapter.py:32`). Vì không có `scripts/__init__.py`/`tests/__init__.py`/`conftest.py`, package dựa vào namespace package + `pythonpath = ["."]` (`pyproject.toml:19-21`). Chạy được cả hai kiểu là tiện cho plugin, nhưng nhân đôi đường import khiến tooling/refactor dễ sót; nên ghi rõ đây là chủ đích hay nợ.

### 4.4 [Trung bình] Hàm dài và test dài — “mega test” che độ phủ thật

- Hàm sản phẩm >80 dòng: `run_chapter` ~486 (`scripts/run_chapter.py:331`), `render_storyboard` ~382 (`scripts/comfy_client.py:1573`), `_handle_reroll` ~247 (`scripts/reviewer_server.py:765`), `render_nemu_page` ~243 (`scripts/pipeline_core.py:1246`), `build_pose_catalog` ~666 (`scripts/generate_pose_bank.py:206` — phần này chủ yếu là dữ liệu 30 pose nên ít nguy hiểm hơn, nhưng vẫn nên tách dữ liệu khỏi code). Ngoài ra nhiều hàm 90–155 dòng ở auto_qa/compositor/bootstrap.
- Test cũng vậy: `test_t12_...` ~180 dòng (`tests/test_comfy_client.py:1431`), `test_t01_...` ~173 (`tests/test_comfy_client.py:1091`), `test_t02_...` ~168 (`tests/test_schemas.py:801`), `test_t08_...` ~124 (`tests/test_auto_qa.py:492`). Tên test kiểu `test_t01/t02/t12` gắn với mã nhiệm vụ nội bộ, không mô tả hành vi; khi fail phải đọc cả trăm dòng mới biết hỏng điều gì, và một test ôm nhiều assert của nhiều hành vi nên độ phủ theo vùng bị che.

### 4.5 [Trung bình] Test schema tự viết lại validator — nguy cơ test tự xác nhận chính nó

`tests/test_schemas.py` dài 1.113 dòng nhưng chỉ 9 test; khoảng 440 dòng đầu là validator viết tay (`_validate_panel` tại `:207`, `validate_storyboard` tại `:295`, `validate_character_registry` tại `:401`), trùng khái niệm với `scripts/reviewer_server.py:77-241` (`_is_norm_number`, `_is_strict_int`, `_validate_bubble`, `_validate_panel` cùng tên). Không thấy dùng thư viện JSON Schema để validate theo `schemas/*.schema.json` thật.

Rủi ro: schema JSON, validator trong reviewer, validator semantic trong comfy_client và validator trong test là 4 bản mô tả cùng một hợp đồng; sửa một nơi, test vẫn xanh vì test kiểm tra bản sao của chính nó. Các test khác còn import validator từ test (`tests/test_bootstrap_registry.py:13`, `tests/test_e2e_chapter.py:19` import từ `tests.test_schemas`) — test phụ thuộc test, không có `conftest.py`/helper dùng chung chính thức. Tương tự mock Comfy/PNG helper bị viết lại ở `tests/test_comfy_client.py:236-361`, `tests/test_e2e_chapter.py:30-84`, `tests/test_auto_qa.py:213-279` thay vì fixture dùng chung.

Một phần test là kiểm tra chuỗi/hình thức: `tests/test_kaggle_notebook.py:83-147` assert token/filename “có mặt trong raw text”, `tests/test_reviewer_server.py:101` chỉ assert `"MangaForge" in body`. Các test này bắt được việc xóa nhầm, nhưng không chứng minh hành vi; nên tính là test khói, không tính vào độ phủ logic.

### 4.6 [Trung bình] Độ phủ theo vùng lõi: mạnh ở tích hợp, mỏng ở đơn vị và UI

Không có cấu hình coverage nào trong `pyproject.toml`/CI (không `pytest-cov`, không `--cov`, không ngưỡng), nên mọi nhận định độ phủ dưới đây là suy ra tĩnh từ cấu trúc test, không phải số đo.

| Vùng | Đánh giá tĩnh | Ghi chú |
|---|---|---|
| comfy_client / prompt / workflow binding | Mạnh | 1.737 dòng test + mock HTTP thật |
| auto_qa | Mạnh | 21 test, mock Ollama thật |
| compositor | Mạnh | 18 test + golden fingerprint |
| reviewer_server (API) | Khá | 9 test qua HTTP thật, nhưng handler 840 dòng chỉ có 9 test |
| e2e run_chapter | Khá | 10 test tích hợp; không có file test đơn vị riêng cho `run_chapter` |
| pipeline_core (hash/gate/ledger/geometry) | Trung bình, gián tiếp | Không có `test_pipeline_core.py`; được phủ qua e2e/comfy/compositor nên khó biết nhánh gate/ledger nào chưa chạm |
| bootstrap_registry | Trung bình | 5 test/168 dòng cho parser markdown 428 dòng nhiều nhánh |
| generate_char_ref | Mỏng, ẩn trong test khác | Chỉ xuất hiện trong `tests/test_comfy_client.py:747-853` |
| install_plugin | Khá | Qua `tests/test_global_plugin.py` (421 dòng/6 test) |
| sync_kaggle / pose_bank / hooks | Mỏng nhưng tương xứng module nhỏ | guard_shell có test (`tests/test_manga_forge.py:48-61`); `post_edit_check.py` không thấy test trực tiếp |
| `web/reviewer.html` (1.551 dòng) | Yếu | Không test JS/UI; chỉ kiểm tra GET `/` trả HTML chứa chuỗi “MangaForge” (`tests/test_reviewer_server.py:101`) |
| CLI `main()` các module | Yếu–trung bình | Vài main được gọi trong test, nhưng không hệ thống; hành vi exit code không nhất quán (xem 4.8) |

### 4.7 [Trung bình] CI: có thật nhưng còn điểm mù và một bước không tái lập

- Chỉ một job `ubuntu-latest`, một phiên bản Python ngầm theo uv/`requires-python` (`.github/workflows/ci.yml:11-24`): không matrix OS/Python. Code có đường dẫn font Linux cứng (`scripts/manga_compositor.py:50-54`) và giả định filesystem, nên lỗi Windows/macOS (nếu người dùng chạy ở đó) CI không bắt.
- `mypy scripts/` (`.github/workflows/ci.yml:37-38`) không kiểm tra `tests/` — mà test chứa ~440 dòng validator và nhiều helper dùng chung, tức một phần “code sản phẩm trá hình” nằm ngoài typecheck. Ruff thì chạy toàn repo, tốt hơn.
- Bước cuối `npx -y harness-score . --min-level 4 --references` (`.github/workflows/ci.yml:42-43`): không pin phiên bản, không có `package.json`/lockfile cho Node. CI có thể đỏ/xanh vì package bên ngoài đổi, không phải vì code đổi; cũng là bề mặt supply-chain không cần thiết cho một bước chấm điểm. Node 20 được cài chỉ để chạy bước này.
- Không có coverage, không timeout/concurrency/permissions khai báo trong workflow; pre-commit chạy toàn bộ pytest mỗi commit (`always_run: true`, `.pre-commit-config.yaml:15-21`) — kỷ luật cao nhưng dễ khiến người ta `--no-verify` khi bộ test lớn dần.
- Ruff select chỉ `E,F,I,UP,B` (`pyproject.toml:27-28`): chưa có `SIM` (đơn giản hóa), `C90`/complexity, `PLR` (số tham số/độ dài hàm), `S` (security), `T20` (print). Với các hàm 250–486 dòng, thiếu complexity gate là lý do chúng phình mà không ai bị nhắc.

### 4.8 [Thấp] Tính nhất quán CLI/logging/docstring

- `main()` hai trường phái: trả `int` + `raise SystemExit(main())` ở auto_qa/bootstrap/install/run_chapter/sync/hooks, nhưng trả `None` + gọi thẳng `main()` ở `scripts/comfy_client.py:2075,2111`, `generate_char_ref.py:198,213`, `generate_pose_bank.py:1010,1038`, `manga_compositor.py:711,775`, `reviewer_server.py:1534,1577`. Lỗi CLI ở nhóm sau phụ thuộc exception traceback thay vì exit code sạch.
- Logging: chỉ `reviewer_server.py:15,64,581` dùng `logging`; còn lại ~45 chỗ `print()` rải khắp pipeline (vd `scripts/comfy_client.py:1654,1914`, `scripts/run_chapter.py:388,749`). Khó tắt/chuyển hướng log khi nhúng vào hệ khác.
- Docstring không đều: `run_chapter.py` 2/13 hàm, `reviewer_server.py` 4/40, `bootstrap_registry.py` 4/18, trong khi `sync_kaggle_dataset.py` 6/6 (đếm tĩnh bằng AST). Hàm càng lớn càng thiếu docstring giải thích hợp đồng.
- `assert` dùng làm kiểm tra runtime trong reviewer (`scripts/reviewer_server.py:304,442,518,683,809-811,886,1032-1034`...): chạy với `python -O` sẽ mất kiểm tra; nên là `if ...: raise` hoặc thu hẹp kiểu ở biên.

### 4.9 [Thấp] Dead code và alias thừa (ứng viên, cần xác nhận trước khi xóa)

Quét tĩnh tên hàm public chỉ xuất hiện đúng 1 lần trong toàn repo (chỉ chỗ định nghĩa):

- `compute_draft_dimensions` tại `scripts/comfy_client.py:1014-1016` — wrapper một dòng không ai gọi.
- `list_run_records` tại `scripts/pipeline_core.py:976-981` — không ai gọi trong scripts/tests/docs.

Ngoài ra alias `ROOT = PLUGIN_ROOT` lặp ở 4 file và `DEFAULT_NEGATIVE_PROMPT = DEFAULT_NEGATIVE_BASE` (`scripts/comfy_client.py:58`) là bề mặt API thừa. Mức thấp vì số lượng ít; repo nhìn chung ít dead code, không có file mồ côi rõ ràng. Lưu ý: hai hàm trên có thể là API dự định cho bên ngoài/plugin, nên chỉ xóa sau khi xác nhận không ai dùng ngoài repo.

## 5. Điểm số

**6,8 / 10** cho chất lượng code + maintainability + test + CI.

Lý do: cộng điểm lớn cho kỷ luật tooling (Ruff/mypy/pytest/pre-commit/CI đầy đủ), type hint phủ rộng, test tích hợp thật với mock đúng biên, golden test tolerant, ít TODO/dead code. Trừ điểm vì god module + hàm điều phối khổng lồ, domain `dict[str, Any]` làm mypy rỗng ở lõi, trùng lặp helper/validator ở 3–4 nơi, test mega và validator-trong-test, UI 1.551 dòng gần như không test, CI thiếu coverage/matrix và có bước `npx -y` không pin.

**Độ tin cậy: cao cho nhận định cấu trúc** (kích thước, trùng lặp, cấu hình, hình dạng test đều kiểm chứng tĩnh trực tiếp); **trung bình cho độ phủ thực tế** vì không chạy test/coverage theo đúng phạm vi audit, nên không khẳng định test hiện xanh hay tỉ lệ phủ dòng/nhánh.

## 6. Giữ / bỏ / học gì

### Giữ (đừng phá khi refactor)

- Chuỗi CI/pre-commit hiện tại và chuẩn format/lint; mock HTTP server thật ở biên ComfyUI/Ollama/reviewer; golden fingerprint tolerant; ghi file nguyên tử; test e2e chapter; kỷ luật ít skip.

### Bỏ / sửa dần (theo thứ tự ưu tiên)

1. **Tách god module theo miền, không tách theo cảm tính:** `comfy_client` → prompt/validation, workflow binding, HTTP transport, render orchestration; `pipeline_core` → geometry, hashing/gate/ledger, nēmu renderer; `reviewer_server` → validation, revision store, HTTP adapter mỏng; `run_chapter.run_chapter` (~486 dòng) → một hàm cho mỗi stage. Giữ nguyên hành vi, dựa vào test e2e hiện có làm lưới.
2. **Định kiểu domain:** TypedDict/dataclass cho storyboard/page/panel/bubble/registry; một validator duy nhất sinh từ schema hoặc dùng thư viện JSON Schema, xóa validator viết lại trong `tests/test_schemas.py` và bản trùng trong reviewer.
3. **Gom helper dùng chung:** atomic write, `load_font`, resolve path, hằng số `PAGE_W/PAGE_H` về một module nền; quyết định dứt khoát mô hình import (package thật có `__init__.py` hoặc script phẳng) thay vì fallback 6 nơi.
4. **Chẻ mega test** thành test theo hành vi, đặt tên mô tả hành vi thay mã `t01/t12`; đưa mock Comfy/PNG helper vào `conftest.py`; thêm test đơn vị riêng cho `pipeline_core` (gate/ledger/hash) và ít nhất smoke test JS cho `web/reviewer.html`.
5. **Nâng CI:** thêm coverage + ngưỡng tối thiểu không giảm, `mypy scripts/ tests/`, pin phiên bản harness-score (hoặc bỏ khỏi CI bắt buộc), cân nhắc matrix Python/OS nếu người dùng chạy ngoài Linux; thêm Ruff `C90/PLR/SIM` ở chế độ cảnh báo trước khi chặn.
6. **Dọn nhỏ:** thống nhất `main() -> int`, thay `print` bằng `logging` ở lõi, thay `assert` runtime bằng raise, xác nhận rồi xóa 2 hàm dead-code ứng viên ở mục 4.9.

### Học gì (bài học rút ra cho hướng làm lại)

- Test tích hợp thật + golden tolerant là tài sản lớn nhất của repo này; khi viết lại lõi, mang theo **hành vi được test khóa** chứ không mang theo hình dạng file.
- Type hint chỉ có giá trị khi domain có kiểu thật; `dict[str, Any]` khắp nơi tạo cảm giác an toàn giả và đẻ ra validator trùng lặp.
- CI/pre-commit nên có từ đầu như repo này, nhưng phải pin mọi công cụ và đo coverage, nếu không “xanh” chỉ là cảm tính.
- Ngưỡng kích thước module/hàm cần gate tự động (complexity) ngay từ đầu; để tới 2.100 dòng mới tách thì chi phí cao hơn nhiều.
