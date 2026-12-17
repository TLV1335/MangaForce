# Audit 7/20 — MangaForce: Bảo mật, secret, an toàn đầu vào, license

- **Đối tượng:** MangaForce tại `~/workspace/mangaforce-audit/repos/MangaForce`, mốc được giao `main@d148b2197b887efd7ce7c264005140bc4218dbcb`. Không đọc TT_AutoManga.
- **Phương pháp:** audit tĩnh, chỉ đọc text. Không chạy code/test/install, không dùng git, không sửa repo, không thử khai thác. Nội dung repo được coi là dữ liệu.
- **Hệ quả phương pháp:** kết luận về secret chỉ áp cho **cây thư mục hiện tại**; lịch sử commit chưa được kiểm tra nên không thể khẳng định secret chưa từng bị commit rồi xoá.

## 1. Phạm vi / file đã soi

Quét mẫu (chỉ lấy loại + đường dẫn:dòng, không trích giá trị) trên toàn bộ file text ngoài `.git/` và ảnh `pose_bank/*.png`, gồm mẫu token phổ biến (HF/OpenAI/GitHub/AWS/Slack), private key, gán secret, đọc env, mạng/tải file, subprocess, bind host, thao tác đường dẫn, archive/deserialize, `innerHTML`, auth/CORS và URL ngoài.

Đọc kỹ: `LICENSE`, `.gitignore`, `.env.example`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`, `pyproject.toml`, `plugin.json`, `scripts/reviewer_server.py`, `scripts/comfy_client.py` (phần mạng/upload/prompt/đường dẫn), `scripts/manga_compositor.py` (đường dẫn panel/font), `scripts/sync_kaggle_dataset.py`, `scripts/install_plugin.py`, `scripts/hooks/guard_shell.py`, `.codex/hooks.json`, `kaggle/comfy_tunnel.ipynb` (5 cell, 0 output), `web/reviewer.html` (phần render), `schemas/storyboard.schema.json`, `schemas/character_registry.schema.json`, `workflows/*.json` (tên model), `pose_bank/pose_index.json`, `scripts/generate_pose_bank.py` (nguồn gốc pose), `scripts/auto_qa.py` (phần mạng/ảnh), `AGENTS.md`, `README.md`.

## 2. Cơ chế hiện tại

- **Secret:** ba biến trong `.env.example:1-3` (`KAGGLE_COMFY_URL`, `NGROK_AUTHTOKEN`, `HF_TOKEN` — chỉ nêu tên) đều để trống. Notebook lấy secret qua biến môi trường hoặc Kaggle `UserSecretsClient.get_secret` (`kaggle/comfy_tunnel.ipynb:90-103` theo dòng file) và ghi rõ không hardcode. Client đọc `KAGGLE_COMFY_URL` từ env (`scripts/comfy_client.py:1964`, `scripts/reviewer_server.py:1500`).
- **Chống commit nhầm:** `.gitignore:1-6` chặn `.env`, `.env.*` (trừ `.env.example`), `kaggle.json`, `*.pem`, `*.key`; thêm model weights, `out/`, `.mangaforge/` (`.gitignore:21-35`). `AGENTS.md:27` có guardrail không commit `.env`/token. Hook agent chặn `cat .env` (`scripts/hooks/guard_shell.py:16`).
- **Reviewer server:** chỉ bind loopback, kiểm tra cứng allowlist `{127.0.0.1, localhost}` (`scripts/reviewer_server.py:44-46,67-75,1437`), mặc định `127.0.0.1:8765`. Body JSON giới hạn 10 MiB (`:62,608-611`), validate storyboard theo enum/kiểu/khoảng số (`:85-235`), ghi file atomic qua temp + `os.replace` (`:284-298`). Đường dẫn ảnh trang được bảo vệ tốt: unquote, cấm `/`, `\`, `..`, NUL, `resolve()` + `is_relative_to`, chỉ `.png` (`:537-554`).
- **Web UI:** `innerHTML` chỉ dùng để xoá rỗng (`web/reviewer.html:800,826,1040,1058,1086,1110`); dữ liệu storyboard/pose đưa vào DOM bằng `textContent`/`.value` (vd `:804-820,1043-1065`) nên không thấy XSS qua tên panel/prompt/bubble.
- **Subprocess:** gọi dạng list, không `shell=True` (vd `scripts/sync_kaggle_dataset.py:87-97`; notebook cũng dùng list). Không thấy `eval`/`exec`/`pickle`/`yaml.load`/`extractall` trong code chính.
- **Schema registry:** `ref_image` bị ràng pattern `^.mangaforge/characters/refs/.+$` (`schemas/character_registry.schema.json:23`) — nhưng xem mục 4.3: runtime không thực thi ràng buộc này.
- **Tải ngoài:** notebook clone ComfyUI + 3 custom node từ GitHub, `pip install -r requirements.txt` (+ `pyngrok` nếu dùng ngrok), tải model từ HuggingFace (4 repo: checkpoint NoobAI-XL-Vpred, ControlNet OpenPose SDXL, IP-Adapter, ADetailer/YOLO), tải binary `cloudflared` bản `latest`, rồi mở tunnel Cloudflare Quick Tunnel (mặc định, không token) hoặc ngrok tới ComfyUI nghe `127.0.0.1:8188` trong Kaggle.

## 3. Điểm mạnh

1. **Không thấy secret thật trong cây thư mục hiện tại:** không file `.env`/`kaggle.json`/`*.pem`/`*.key` (chỉ có `.env.example` trống), không mẫu token/private-key nào khớp, notebook không có output lưu sẵn (nơi hay rò tunnel URL/token), các gán secret trong notebook đều là lookup từ Kaggle Secrets/env chứ không phải literal.
2. **Loopback cứng cho reviewer** là quyết định đúng và được thực thi ở `create_server`, không chỉ ghi trong tài liệu; `run_chapter.py` cũng hardcode `127.0.0.1`.
3. **Chống traversal ở endpoint phục vụ ảnh** (`_safe_page_path`) làm đúng chuẩn: decode trước, chặn separator/`..`, resolve rồi kiểm tra containment, allowlist đuôi file.
4. **Validate đầu vào HTTP** khá chặt về kiểu/enum/khoảng giá trị, giới hạn kích thước body, ghi atomic, khoá `threading.Lock` quanh thao tác file.
5. **Không XSS rõ ràng** trong reviewer UI nhờ `textContent`; pipeline HTML report cũng có `html.escape` cho `panel_id` (`scripts/pipeline_core.py:1423`).
6. **Pose bank có nguồn gốc tự sinh** bằng script stdlib+Pillow trong repo (`scripts/generate_pose_bank.py:1-5`), nên 30 PNG pose không phải asset chép từ nơi khác (theo khai báo trong code).
7. **Không vendoring code bên thứ ba** vào repo theo quét attribution/copyright: ngoài `LICENSE` không có thông báo bản quyền của bên khác; dependency Python trực tiếp chỉ Pillow (`pyproject.toml:7-9`), còn lại tải lúc chạy.

## 4. Điểm yếu / sai lầm

### 4.1. [Cao] ComfyUI phơi ra internet qua tunnel công khai, không xác thực

Notebook mở Cloudflare Quick Tunnel mặc định "zero-token" hoặc ngrok và in URL công khai (`kaggle/comfy_tunnel.ipynb`, cell 0 và cell 4: `cloudflared tunnel --url <local>`, `ngrok.connect(...)`), trong khi ComfyUI tự thân không có auth. Ai có URL đều gọi được API ComfyUI: queue prompt tuỳ ý (đốt GPU/quota Kaggle), upload ảnh, xem/tải output, và tuỳ custom node đã cài mà bề mặt tấn công còn rộng hơn. URL tunnel đóng vai "mật khẩu" nhưng bị in ra log/banner, dễ lọt qua ảnh chụp màn hình/log chia sẻ, không hết hạn theo phiên làm việc, không thu hồi riêng lẻ. Client phía local cũng không gửi bất kỳ credential nào khi gọi tunnel (`scripts/comfy_client.py:1040-1045,1090-1097,1315-1322`) nên không có lớp auth nào để bật thêm. Đây là rủi ro lớn nhất của hệ thống, dù phiên Kaggle ngắn hạn làm giảm cửa sổ phơi nhiễm.

*Khắc phục:* đặt auth trước tunnel (Cloudflare Access/service token, ngrok basic-auth/traffic policy), hoặc ít nhất coi URL là secret: không in kèm hướng dẫn chia sẻ, tắt tunnel ngay khi xong, cảnh báo rõ trong README/notebook.

### 4.2. [Cao] Reviewer loopback nhưng không auth, không kiểm tra Origin/Host/Content-Type → CSRF + DNS rebinding

`do_GET`/`do_POST` (`scripts/reviewer_server.py:620-719`) không kiểm tra `Host`, `Origin`, `Referer`, không token phiên, và `_read_json_body` (`:600-619`) không kiểm tra `Content-Type`. Hệ quả: bất kỳ trang web nào người dùng mở trong lúc reviewer đang chạy đều có thể gửi POST "simple request" (vd `text/plain`) tới `127.0.0.1:8765/api/storyboard|reroll|approve|select-revision|refine` để ghi đè storyboard, kích hoạt render (tốn GPU tunnel), duyệt gate, thay revision — trình duyệt chặn đọc response nhưng không chặn việc request đã thực thi. DNS rebinding còn cho phép đọc cả `GET /api/storyboard` và ảnh trang vì `Host` không được validate. Loopback chỉ chống máy khác trong LAN, không chống trang web độc trong chính trình duyệt của người dùng.

*Khắc phục:* token ngẫu nhiên mỗi lần khởi động (in kèm URL/đặt cookie `SameSite=Strict`), validate `Host` thuộc loopback, bắt `Content-Type: application/json` cho POST, kiểm tra `Origin`/`Sec-Fetch-Site` nếu có.

### 4.3. [Cao–Trung bình] `panel_id` / `pose_id` / `ref_image` không được sanitize → path traversal ghi/đọc và rò file lên server ComfyUI

- `panel_id` chỉ cần chuỗi không rỗng ở cả schema (`schemas/storyboard.schema.json:44`) lẫn validator server (`scripts/reviewer_server.py:121-124`), nhưng được ghép thẳng thành đường dẫn ghi: `base_dir / panel_id`, `base_dir / f"{panel_id}.png"` (`:310-313,371-372,404,914,955,1211-1223`), `panels_dir / f"{panel_id}.png"` (`scripts/manga_compositor.py:570`), `revisions_root / panel_id` (`scripts/comfy_client.py:1409`), và thành `filename_prefix` gửi ComfyUI (`scripts/comfy_client.py:1276,1303`). Kết hợp 4.2 (POST lưu storyboard không auth) rồi gọi reroll/select-revision, `panel_id` chứa `../` có thể ghi PNG/JSON ra ngoài thư mục output, ghi đè file cùng đuôi ở nơi tiến trình có quyền. `GET /api/revisions?panel_id=` (`:658-671`) còn cho liệt kê thư mục tuỳ ý theo traversal và trả sha256 + metadata của các file `r*.png`/`r*.json` trong đó.
- `pose_id` ghép thẳng `pose_bank / f"{pose_id}.png"` (`scripts/comfy_client.py:421-429`) rồi upload lên ComfyUI (`:1855`): traversal đọc được bất kỳ file `.png` nào trên máy và gửi lên tunnel.
- `ref_image` trong registry: runtime chấp nhận đường dẫn tuyệt đối hoặc `../` bất kỳ, không kiểm tra đuôi file (`scripts/comfy_client.py:907-912`), rồi `upload_image` đọc toàn bộ bytes và POST lên `server_url` (`:1078,1083-1097`). Pattern chặt trong schema registry (mục 2) không được runtime thực thi, nên một registry/storyboard lấy từ nguồn không tin cậy (chia sẻ, LLM sinh, repo truyện khác) có thể chỉ `ref_image` vào file nhạy cảm bất kỳ và làm nó bị tải lên máy chủ ComfyUI/tunnel. Tương tự `source_png` approved-source chấp nhận đường dẫn tuyệt đối (`:1552-1555`, có kiểm tra sha256 nếu khai báo — điểm cộng một phần).
- Tên file trong multipart không escape dấu ngoặc kép/CRLF (`scripts/comfy_client.py:1074`): tên file độc có thể phá cấu trúc multipart (mức Thấp, gộp tại đây).

*Khắc phục:* allowlist regex cho `panel_id`/`pose_id` (vd `^[A-Za-z0-9_-]+$`) ở schema + validator + mọi điểm ghép đường dẫn; resolve + containment check như `_safe_page_path`; `ref_image` bắt buộc nằm dưới `.mangaforge/characters/refs/` và đuôi ảnh, đúng như schema đã tuyên bố.

### 4.4. [Trung bình–Cao] Chuỗi cung ứng lúc chạy: clone/pip/tải binary/model không pin phiên bản, không checksum

Notebook `git clone --depth 1` nhánh mặc định của ComfyUI và 3 custom node, `pip install -r requirements.txt` của bản clone đó, `pip install pyngrok` không pin, tải `cloudflared` từ `releases/latest`, tải model HuggingFace không khai `revision`/sha256 (quét không thấy "revision" hay checksum trong notebook). Custom node ComfyUI là code Python chạy cùng tiến trình với quyền đầy đủ trên máy Kaggle (và nếu người dùng chạy cùng workflow ở máy local thì trên máy local). Một lần upstream bị chiếm/tài khoản đổi chủ là code lạ chạy ngay lần "Run All" tiếp theo, không có dấu hiệu nhận biết. Fallback tải model bằng `curl -L` kèm header Authorization (`kaggle/comfy_tunnel.ipynb`, cell 3) cũng không kiểm tra hash file nhận về. Điểm cộng: tải qua HTTPS và `curl --fail`; HF token chỉ gửi tới huggingface.co theo URL trong spec.

*Khắc phục:* pin commit SHA cho clone, pin version + hash cho pip/cloudflared, pin `revision` + sha256 cho từng model; ghi bảng phiên bản đã kiểm chứng vào notebook.

### 4.5. [Trung bình] Gán nhãn CC0-1.0 cho model của bên thứ ba khi đồng bộ Kaggle Dataset

`scripts/sync_kaggle_dataset.py:60-73` ghi metadata dataset chứa stack model (checkpoint Illustrious/NoobAI-XL, ControlNet, IP-Adapter, CLIP-ViT-H, YOLO — `:14-45`) với `"licenses": [{"name": "CC0-1.0"}]`. Tác giả repo không có quyền tuyên bố CC0 (từ bỏ mọi quyền) cho weights của người khác; nếu dataset được chuyển public hoặc người khác dựa vào nhãn này để tái phân phối/thương mại hoá, cả người đăng lẫn người dùng lại đều có thể vi phạm license gốc của từng model. Lệnh tạo dataset không có cờ public (`:87-97`) nên mặc định nghiêng về private — giảm rủi ro thực tế nhưng nhãn sai vẫn nằm trong metadata và sẽ đi theo dataset khi chia sẻ.

*Khắc phục:* bỏ CC0, ghi license đúng theo từng model hoặc ghi rõ "private staging, rights belong to respective owners, do not redistribute".

### 4.6. [Trung bình–Thấp] CI/pre-commit thiếu lớp bảo mật; chạy package ngoài không pin

- `.github/workflows/ci.yml:43`: `npx -y harness-score` tải và chạy package npm mới nhất không pin version/hash trong CI.
- Actions dùng tag di động (`actions/checkout@v4`, `astral-sh/setup-uv@v5`, `actions/setup-node@v4` — `:15,18,23`), không pin SHA; workflow không khai `permissions:` tối thiểu cho `GITHUB_TOKEN`. Điểm cộng: dùng `pull_request` chứ không `pull_request_target`.
- Không có secret scanner ở pre-commit (chỉ check-json + ruff + pytest — `.pre-commit-config.yaml:1-19`), CI hay Dependabot; ruff không bật nhóm rule `S` (bandit) (`pyproject.toml:27`). Guardrail "không commit token" hiện chỉ dựa vào `.gitignore` + ý thức + hook chặn `cat .env` cho agent — hook đó cũng dễ vòng qua (đọc bằng lệnh khác) và chỉ áp cho một harness.

*Khắc phục:* thêm gitleaks/detect-secrets vào pre-commit + CI, pin action theo SHA, `permissions: contents: read`, pin `harness-score@<version>`, cân nhắc ruff `S`.

### 4.7. [Thấp–Trung bình] Tải/đọc ảnh không giới hạn kích thước; URL server không validate scheme

`request_with_retry` đọc toàn bộ response vào RAM không giới hạn (`scripts/comfy_client.py:1020-1035`), `download_output_image` ghi nguyên bytes nhận từ tunnel thành file `.png` không kiểm tra content-type/kích thước/chữ ký PNG (`:1504-1520`), sau đó Pillow mở các file này ở compositor/QA (`scripts/manga_compositor.py:575`, `scripts/auto_qa.py:64,125`) mà không đặt giới hạn pixel/decompression-bomb. Server tunnel bị chiếm hoặc URL bị trỏ sai có thể làm cạn RAM/đĩa hoặc khai thác parser ảnh. `server_url` lấy từ env/CLI và ghép thẳng (`f"{server_url.rstrip('/')}/prompt"`) không validate scheme/host, nên cấu hình sai/độc có thể trỏ client (kèm ảnh ref upload) tới máy chủ tuỳ ý qua HTTP thuần. Tương tự `ollama_url` trong auto_qa. Đây chủ yếu là rủi ro khi cấu hình bị thao túng, không phải tấn công từ xa trực tiếp.

### 4.8. [Thấp] Các điểm còn lại

- `install_plugin.py`: `--force` xoá đệ quy thư mục đích bất kỳ do CLI chỉ định (`scripts/install_plugin.py:144-149,179-186`), chỉ chặn trùng/nằm trong source; copy mode loại `.env*` nhưng không loại `kaggle.json`, `*.pem`, `*.key` (`:36-48`) nên bản copy plugin có thể mang theo secret nếu chúng nằm trong repo. Symlink mode trỏ thẳng vào repo nên `.env` tạo sau này cũng lộ qua thư mục plugin (chấp nhận được nếu hiểu rõ, nhưng nên cảnh báo).
- Prompt: `prompt_tags`/`negative_tags` là prompt có chủ đích nên "injection" ở đây là tính năng; tuy vậy `content_rating: nsfw` ở cấp panel ghi đè rating `sfw` của chương khi dựng negative prompt (`scripts/comfy_client.py:883-895`), và validator reviewer cho phép panel tự khai `nsfw` (`scripts/reviewer_server.py:145-146`) — storyboard từ LLM/nguồn ngoài có thể tự nâng rating mà không cần duyệt cấp chương.
- Reviewer không gửi header bảo mật trình duyệt (CSP, `X-Content-Type-Options`, `Referrer-Policy`) — `_send_bytes` chỉ có Content-Type/Length/Cache-Control (`:583-594`). Rủi ro thấp vì UI tự viết và dùng `textContent`, nhưng CSP rẻ và giúp chặn rebinding/exfil.
- `validate_loopback_host` không nhận `::1` (chỉ là bất tiện, không phải lỗ hổng).
- `.gitignore` chưa chặn `*.p12/*.pfx`, thư mục credential cloud, hay file dataset metadata chứa thông tin tài khoản; `sync_kaggle_dataset.py` lấy owner từ env/CLI và ghép vào dataset id không validate ký tự (chỉ ảnh hưởng phía Kaggle của chính người dùng).

## 5. Kết luận license (rõ ràng)

- **Loại giấy phép:** `LICENSE` là **MIT License** chuẩn, không sửa đổi, copyright `(c) 2026 TLV1335` (`LICENSE:1-3`). Điều kiện duy nhất: giữ thông báo copyright + văn bản giấy phép trong mọi bản sao/phần đáng kể (`LICENSE:12-13`). Phần mềm cung cấp "AS IS", không bảo hành, tác giả không chịu trách nhiệm (`LICENSE:15-21`). Người nhận được dùng, sao chép, sửa, gộp, xuất bản, phân phối, cấp phép lại và bán, kể cả thương mại.
- **Phạm vi MIT chỉ bao phủ phần tác giả có quyền cấp:** code, tài liệu, schema, workflow JSON, pose bank tự sinh và nội dung truyện trong repo — với giả định chúng đúng là của tác giả. MIT **không** cấp quyền gì đối với thành phần bên thứ ba mà repo chỉ tải/gọi lúc chạy: ComfyUI, custom nodes, model weights (checkpoint/ControlNet/IP-Adapter/CLIP/YOLO), `cloudflared`, font hệ thống, Pillow và dev tools. Mỗi thành phần giữ license riêng của nó; dùng/phân phối chúng phải tuân theo license đó, bất kể repo này là MIT. Trong repo không có file NOTICE/THIRD_PARTY_LICENSES và `plugin.json`/`pyproject.toml` không khai trường license, nên người dùng lại rất dễ hiểu nhầm "toàn bộ stack là MIT" — đây là thiếu sót tài liệu, không phải vi phạm tự thân.
- **Hệ quả nếu tái sử dụng code bên thứ ba:**
  - *Chỉ tải và chạy tách biệt lúc runtime* (như hiện tại: clone ComfyUI/node, tải weights về máy người dùng): không làm code của MangaForce thành phái sinh của các thành phần đó chỉ vì gọi API/tiến trình riêng; nghĩa vụ chính là tuân thủ license của từng thành phần khi dùng và đặc biệt khi **tái phân phối** chúng (vd đóng gói sẵn, đăng dataset — xem 4.5 về nhãn CC0 sai).
  - *Copy code bên thứ ba vào repo này:* phải giữ copyright/license gốc của đoạn code đó; nếu code gốc là copyleft mạnh (kiểu GPL) thì việc phân phối bản kết hợp có thể buộc toàn bộ phần kết hợp phải cấp phép tương thích GPL và cung cấp source — khi đó tuyên bố MIT cho toàn repo sẽ sai đối với phần đó. Nếu code gốc là permissive (MIT/Apache/BSD) thì giữ thông báo (và NOTICE nếu Apache-2.0 yêu cầu) là đủ, phần còn lại giữ MIT được.
  - *Model weights và output:* license model thường kèm điều kiện riêng về thương mại hoá, nội dung, ghi nguồn, hoặc cấm một số用途; MIT của repo không gỡ các điều kiện đó cho weights lẫn ảnh sinh ra. Trước khi bán/phân phối truyện sinh bằng stack này cần đọc license từng model trong `workflows/*.json` và notebook.
  - *Nội dung truyện/nhân vật trong `Chapter/`* cũng nằm dưới MIT theo cách repo đang đóng gói: ai cũng được sao chép/sửa/bán lại nội dung đó chỉ cần giữ thông báo. Nếu tác giả không chủ ý cấp quyền rộng như vậy cho phần truyện (khác với code), nên tách license: code MIT, nội dung/asset giữ bản quyền riêng.
- **Đánh giá:** chọn MIT là hợp lệ và rõ ràng cho code tự viết; điểm trừ nằm ở (a) không có danh sách license bên thứ ba, (b) nhãn CC0 sai cho dataset model, (c) metadata package/plugin không khai license, (d) khả năng cấp luôn nội dung truyện dưới MIT ngoài ý muốn. Đây là nhận định kỹ thuật, không phải tư vấn pháp lý.

## 6. Điểm, lý do, độ tin cậy

**Điểm góc 7: 5/10.**

Lý do: nền tảng vệ sinh secret và reviewer loopback/validate/traversal-cho-ảnh làm tốt hơn mặt bằng dự án cá nhân, không thấy secret rò trong cây thư mục, license MIT rõ. Nhưng hai bề mặt mạng đều thiếu xác thực theo cách khai thác được thật (tunnel ComfyUI công khai; reviewer bị CSRF/DNS-rebinding từ trang web bất kỳ), cộng traversal qua `panel_id`/`ref_image` nối hai bề mặt đó thành ghi file/rò file, chuỗi tải ngoài không pin/checksum, và nhãn CC0 sai cho weights người khác. Với công cụ cá nhân chạy ngắn hạn, rủi ro thực tế thấp hơn điểm số gợi ý; nếu chia sẻ cho người khác dùng hoặc chạy dài hạn, các mục 4.1–4.3 phải sửa trước.

**Độ tin cậy: cao** đối với nhận định từ code tĩnh (đường dẫn:dòng cụ thể, quét toàn cây text); **trung bình** đối với license của thành phần bên thứ ba vì repo không ghi chúng và audit này không tra cứu nguồn ngoài — kết luận license vì vậy dừng ở nguyên tắc và nghĩa vụ kiểm tra, không khẳng định license cụ thể của từng model/node. Chưa kiểm tra: lịch sử git, file nhị phân pose PNG (metadata nhúng), hành vi runtime thật.

## 7. Giữ / bỏ / học gì

- **Giữ:** `.gitignore` chặn secret + `.env.example` trống; secret qua Kaggle Secrets/env; bind loopback cứng; `_safe_page_path`; validate enum/khoảng + giới hạn body + ghi atomic; `textContent` thay `innerHTML`; subprocess dạng list; pose tự sinh có script nguồn; MIT cho code tự viết.
- **Bỏ/sửa ngay:** tunnel không auth (4.1); POST không Origin/Host/token (4.2); ghép `panel_id`/`pose_id`/`ref_image` thẳng vào đường dẫn (4.3); nhãn CC0 cho model người khác (4.5); `npx -y` không pin trong CI (4.6).
- **Học/áp dụng khi làm lại từ lõi khác:** (1) mọi id đi vào đường dẫn đều qua allowlist regex + containment check dùng chung một helper; (2) server local vẫn cần token phiên + Host/Origin check — loopback không phải auth; (3) mọi thứ tải lúc chạy (code, binary, weights) pin version/commit + checksum trong một bảng manifest; (4) tách bạch license ngay từ đầu: `LICENSE` cho code, `THIRD_PARTY_LICENSES.md` cho node/model/font, license riêng cho nội dung truyện nếu không muốn MIT hoá; (5) secret scanner trong pre-commit/CI thay vì chỉ dựa `.gitignore`; (6) giới hạn kích thước/kiểm tra chữ ký cho mọi file tải về trước khi parser mở.
