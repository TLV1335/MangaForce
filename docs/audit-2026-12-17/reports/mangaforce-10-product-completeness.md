# Audit MangaForce — Góc 10: Độ hoàn thiện tính năng, hướng sản phẩm, mở rộng/plugin, chi phí vận hành

- **Đối tượng:** MangaForce `main@d148b2197b887efd7ce7c264005140bc4218dbcb` tại `~/workspace/mangaforce-audit/repos/MangaForce`.
- **Phương pháp:** audit tĩnh, chỉ đọc text; không chạy code/test, không install, không git, không sửa repo, không đọc TT_AutoManga. Mọi nhận định “chạy thật” dưới đây nghĩa là *có code + test/bằng chứng thực nghiệm trong repo*, không phải reviewer đã tự chạy lại.
- **Điểm góc này: 4,5/10.** Độ tin cậy: **cao** về hiện trạng code/docs; **trung bình** về chất lượng ảnh thực tế vì bằng chứng thực nghiệm trong repo chủ yếu quanh 1 trang và output gốc (`.mangaforge/`) không nằm trong repo.

## 1. Phạm vi/file đã soi

Toàn bộ cấu trúc repo (134 file, ~2,3 MB): `README.md`, `SPEC.md`, `WORKPLAN.md`, `AGENTS.md`, `HARNESS_SETUP.md`, `plugin.json`, `pyproject.toml`, `.env.example` (chỉ tên biến), `.gitignore`, `.github/workflows/ci.yml`, `.agents/{rules,skills}`, `.codex/hooks.json`; `docs/*.md` (5 file); `skills/*/SKILL.md` (2 skill đóng gói + `harness-verify` ở `.agents`); `schemas/*.json`; `examples/*`; `workflows/*.json` (3 workflow); `kaggle/comfy_tunnel.ipynb`; `pose_bank/` (30 PNG + `pose_index.json`); `scripts/*.py` (11 script chính + 2 hook, ~9.900 dòng); `web/reviewer.html` (1.551 dòng); `tests/*.py` (14 file, 123 hàm test). `Chapter/` chỉ kiểm kê vai trò (dữ liệu truyện mẫu/nội dung dự án lẫn trong repo sản phẩm), không dùng làm bằng chứng tính năng.

## 2. Hiện trạng tính năng: thật vs kế hoạch/docs

| Hạng mục | Trạng thái | Bằng chứng |
|---|---|---|
| Ghép trang B5, khung chéo, 4 kiểu bong bóng, SFX, chuẩn hoá B&W, mock, xuất PNG/PDF/CBZ | **Thật, hoàn thiện nhất** | `scripts/manga_compositor.py:590` `compose_page`, `:662` PDF, `:680` CBZ; test compositor/golden riêng |
| Điều phối chương theo stage `nemu/draft/refine/direct`, Gate A/B, approval hash, revisions, run records, Story_State acceptance | **Thật (code + test e2e)** | `scripts/run_chapter.py:41,331`; `scripts/pipeline_core.py` (gate/hash/nemu); `tests/test_e2e_chapter.py` |
| Web Reviewer: xem trang, kéo bong bóng/đuôi, sửa thoại, re-roll, chọn revision, approve gate, refine | **Thật** | `scripts/reviewer_server.py:620-715` (GET/POST routes), `web/reviewer.html:535-627,1277-1385` |
| ComfyUI client: compile prompt, validate semantics, upload pose/ref, queue/poll/retry, tải ảnh, regional conditioning theo vùng | **Thật** | `scripts/comfy_client.py:544,627,1019,1083,1157,1307,1328,1573` |
| Kaggle worker 1-click: clone ComfyUI + 3 custom node, symlink dataset hoặc tải HF ~12 GB, Cloudflare/ngrok tunnel | **Thật trên giấy + đã dùng draft**; phụ thuộc phiên Kaggle/tunnel tạm | `kaggle/comfy_tunnel.ipynb:10-20,147-174,227-254,283-374`; `WORKPLAN.md:17` draft Kaggle 5/5 basic QA |
| Pose bank 30 mẫu COCO-18 + script sinh lại | **Thật** (asset có sẵn) | `pose_bank/` 30 PNG; `scripts/generate_pose_bank.py:206,967` |
| Bootstrap registry nhân vật từ markdown; sinh OC ref qua ComfyUI | **Thật** | `scripts/bootstrap_registry.py:315`; `scripts/generate_char_ref.py:74`; `workflows/oc_ref_api.json` |
| Auto-QA basic (thiếu file, phơi sáng, color drift, anchor contrast) + reroll có trần | **Thật nhưng yếu về ngữ nghĩa** | `scripts/auto_qa.py:99`; `scripts/run_chapter.py:107,913-924` (mặc định `basic`, tối đa 2 reroll/ô) |
| Auto-QA full: VLM Ollama local + InsightFace identity | **Code có, vận hành tuỳ chọn/không đóng gói dependency** | `scripts/auto_qa.py:31-93` (InsightFace optional, thiếu thì `unavailable`), `:338-425` (Ollama); `pyproject.toml:7-16` chỉ có Pillow + dev tools, không có insightface/onnx/opencv/ollama |
| Chuyển chương `.md` → storyboard (trí tuệ cốt lõi) | **Không phải code — là skill cho agent ngoài** | `skills/manga-storyboard/SKILL.md:8-20` ra lệnh cho agent; không có LLM client nào trong `scripts/`; `run_chapter.py` nhận storyboard JSON có sẵn (`:866`) |
| Pose ControlNet + IP-Adapter giữ nhân vật trên checkpoint mặc định | **Bị bypass mặc định** (xem §4.1) | `workflows/manga_panel_api.json:5` checkpoint V-pred; `scripts/comfy_client.py:1116-1124,1618-1621` |
| DWPose kiểm tra chi/tư thế; multi-OC regional mask (2 OC/ô) | **Kế hoạch v1.1, chưa có code** | `SPEC.md:128-130`; grep không thấy DWPose/AttentionCouple trong `scripts/` |
| Font truyện tranh Việt hoá đóng gói | **Chưa có** — fallback font hệ thống Linux | Không có thư mục `fonts/` dù `SPEC.md:14,47` liệt kê; `scripts/manga_compositor.py:37-58` fallback DejaVu/Noto/Liberation theo đường dẫn `/usr/share/fonts/...` |
| Một chương hoàn chỉnh đọc được (8–12 trang theo skill) | **Chưa đạt; mới 1 trang, chưa qua Gate B** | `skills/manga-storyboard/SKILL.md:12` kỳ vọng 8–12 trang/chương; `WORKPLAN.md:16-18` Gate A xong, Gate B + refine còn mở |
| Plugin toàn cục Antigravity | **Thật nhưng hẹp** (xem §4.4) | `plugin.json:1-15`; `scripts/install_plugin.py:18,147-193` symlink/copy vào `~/.gemini/config/plugins/mangaforge` |

Tóm tắt một câu: **phần “xưởng” (ghép trang, gate, reviewer, client, đóng gói) đã là sản phẩm thật; phần “hoạ sĩ” (sinh ảnh đúng nội dung/nhân vật, QA ngữ nghĩa, storyboard tự động) vẫn là thí nghiệm chưa qua được một trang.**

## 3. Điểm mạnh

1. **Kiến trúc sản phẩm có chủ đích và nhất quán:** mục tiêu 80% tự động + 20% reviewer (`SPEC.md:3`), tách dữ liệu truyện (`.mangaforge/`) khỏi tài nguyên dùng chung (`SPEC.md:14`), gate 2 bước trước khi tốn GPU (`skills/manga-storyboard/SKILL.md:22-35`). Đây là hướng đúng cho bài toán tốn GPU/token: duyệt rẻ trước, render đắt sau.
2. **Lớp tất định (deterministic) rẻ và chắc:** compositor chỉ cần Pillow (`pyproject.toml:7-9`), mock mode không cần GPU (`README.md:20-24`), validate prompt/semantics trước mọi dispatch mạng (`scripts/comfy_client.py:544,627`), QA basic + reroll có trần mặc định 2 (`scripts/run_chapter.py:919-924`) — kiểm soát chi phí tốt ở tầng code.
3. **Kỷ luật bằng chứng hiếm thấy ở dự án cá nhân:** 123 hàm test, CI lint/type/test/harness-score (`.github/workflows/ci.yml:30-43`), phiếu thử ghi thẳng kết quả trượt và quyết định dừng (`docs/TEST_XUONG_VE.md:3-5,84-92`), lessons rút từ lỗi thật (`docs/lessons.md:5-24`). Sản phẩm chưa đạt nhưng vòng học thì thật.
4. **Chi phí tiền mặt gần 0 theo thiết kế:** Kaggle GPU + Cloudflare Quick Tunnel zero-token mặc định (`kaggle/comfy_tunnel.ipynb:10,37`), model stack ~12 GB dưới ngưỡng 20 GB có script kiểm ngân sách (`scripts/sync_kaggle_dataset.py:13,49-52,147-157`), VLM QA chạy Ollama local thay vì API trả phí (`scripts/auto_qa.py:338-374`).
5. **Mở rộng ở tầng dữ liệu khá sạch:** schema JSON Schema 2020-12 cho storyboard/registry (`schemas/storyboard.schema.json:2`, `schemas/character_registry.schema.json:2`), pose bank thêm file PNG + index, workflow ComfyUI là JSON thay được, `regions` đã có trong schema (`schemas/storyboard.schema.json:206-227`) và client đã dựng ConditioningSetArea (`scripts/comfy_client.py:1157-1238`).

## 4. Điểm yếu / sai lầm

### 4.1. [Nghiêm trọng: Cao] Tính năng giữ dáng/nhân vật bị tắt mặc định trên chính checkpoint mặc định
Workflow panel dùng checkpoint V-pred (`workflows/manga_panel_api.json:5`), và client tự bypass toàn bộ ControlNet OpenPose + IP-Adapter khi gặp workflow V-pred mà không có cờ ép bật (`scripts/comfy_client.py:1116-1124` xoá node 5–11; `:1618-1621` điều kiện bypass mặc định). Hệ quả: pose bank 30 mẫu, OC ref, IP-Adapter — ba trụ cột “nhất quán nhân vật” trong SPEC (`SPEC.md:20-22,79-82`) — **không tham gia render mặc định**; chỉ còn prompt text. Đây là khoảng cách lớn nhất giữa sản phẩm hứa và sản phẩm chạy, và giải thích phần nào kết quả thực nghiệm §4.2. Cảnh báo có in ra (`scripts/comfy_client.py:1789-1796`) nhưng người dùng hằng ngày sẽ không đọc log để biết tính năng chính đang tắt.

### 4.2. [Nghiêm trọng: Cao] Chưa có bằng chứng đầu ra dùng được; QA mặc định không bắt được lỗi nội dung
Phiếu thử nội bộ ghi 0/8 trang đạt điều kiện đọc được, điểm cao nhất 22/90, và `analyze_panel` cho 20/20 ảnh lỗi nội dung `passed=true` (`docs/TEST_XUONG_VE.md:67-74,84,92`). `docs/lessons.md:23` tự thừa nhận QA basic không kiểm được framing/anatomy/scene logic. Tức vòng tự động hiện tại tối ưu cho “ảnh không đen/không ám màu”, chưa tối ưu cho “đúng truyện”. Sản phẩm dùng hằng ngày cần ít nhất một chương/trang mẫu qua Gate B + refine làm mốc; hiện mốc đó chưa tồn tại (`WORKPLAN.md:17-18`).

### 4.3. [Nghiêm trọng: Cao] “Tự động hoá 80%” phụ thuộc agent/token ngoài repo, không đo được chi phí
Bước đắt và khó nhất — đọc chương, chia beat, viết storyboard/prompt — nằm trong skill 74 dòng giao cho agent Antigravity/LLM (`skills/manga-storyboard/SKILL.md:8-20`), kèm chiến lược đa model Neon/Pro vs Hydrogen/Flash (`docs/IMPROVEMENTS.md:19-32`, `AGENTS.md:30`). Repo không có: LLM client, ngân sách token/chương, log chi phí, hay tiêu chí “storyboard đạt” ngoài validator hình thức. Đổi agent/model là đổi chất lượng sản phẩm mà không có regression test nào cho tầng này. Chi phí vận hành thật vì vậy gồm token agent (không đo) + thời gian chờ Kaggle/tunnel + công duyệt tay 2 gate — chưa có con số nào cho “một chương tốn bao nhiêu”.

### 4.4. [Nghiêm trọng: Trung bình] Plugin/skill system hẹp và tự chế, chưa phải nền mở rộng cho người khác
- Chỉ đóng gói cho Antigravity/Gemini (`scripts/install_plugin.py:18`), manifest tối thiểu 15 dòng, version `0.1.0` (`plugin.json:4`) trong khi SPEC nói v1.0 và skill nói v1.2 (`SPEC.md:1`, `skills/manga-storyboard/SKILL.md:6`) — versioning không đáng tin để nâng cấp.
- Skill phải duy trì **hai bản sao** `skills/` và `.agents/skills/`, có cả cơ chế sync/chặn drift (`scripts/install_plugin.py:60-84,115-124`) — dấu hiệu nền tảng chưa ổn định; thêm skill mới là thêm gánh đồng bộ.
- Cài dạng copy sao chép gần như toàn repo: danh sách loại trừ (`scripts/install_plugin.py:36-48`) không loại `Chapter/`, `tests/`, `docs/` — plugin cài vào máy khác sẽ mang theo dữ liệu truyện và tài liệu nội bộ của dự án. Với sản phẩm cá nhân thì vô hại, với “plugin toàn cục dùng cho mọi workspace truyện” (`SPEC.md:13`) thì đây là rò rỉ phạm vi.
- Không có entry point đóng gói (`pyproject.toml` không có `[project.scripts]`/build-system), không có config/preset người dùng (checkpoint, sampler, style cố định trong workflow JSON + hằng số code), registry schema đóng `additionalProperties: false` ở mọi cấp (`schemas/character_registry.schema.json:28,31,34`) nên thêm trường nhân vật (LoRA, outfit theo arc) phải sửa schema + code đồng bộ.

### 4.5. [Nghiêm trọng: Trung bình] Phụ thuộc vận hành mong manh: Kaggle phiên tạm + tunnel + model tải ngoài
Mỗi phiên dùng phải: mở Kaggle, bật Internet/GPU, Run All notebook, chờ clone ComfyUI/custom nodes và symlink/tải ~12 GB model, lấy URL tunnel mới, dán vào `--server` (`kaggle/comfy_tunnel.ipynb:10-20,147-174`; `skills/comfyui-kaggle-ops/SKILL.md:14` hết phiên thì chạy lại và cấp URL mới). Không có: tự phát hiện/nhớ server, hàng đợi nhiều chương, resume khi tunnel đứt giữa chương (chỉ retry từng request `scripts/comfy_client.py:1019-1037`, poll trần 120 giây/ô `:1331-1356`), hay phương án GPU local chính thức dù máy có RTX 4050 6 GB (`SPEC.md:16`) và thực nghiệm local đã chạy (`docs/TEST_XUONG_VE.md:5,92`). Token phụ trợ (loại: HF token, ngrok authtoken — đường dẫn: `.env.example`, `kaggle/comfy_tunnel.ipynb:17`) là tuỳ chọn, điểm cộng; nhưng quota GPU Kaggle và tuổi thọ tunnel là trần cứng không kiểm soát được.

### 4.6. [Nghiêm trọng: Trung bình] Docs trạng thái lệch code, người mới không biết đâu là thật
`README.md:1-24` vẫn mô tả “thư mục thử nghiệm” cấu trúc cũ (thiếu `run_chapter`, reviewer, auto_qa, pipeline_core; còn nhắc `characters/`, `out/`), không có hướng dẫn cài plugin/chạy chương thật. Ngược lại `SPEC.md:121-126` để toàn bộ Phase 1–5 chưa tick dù code đã có, và `docs/IMPROVEMENTS.md:40-45` liệt kê việc “sẽ làm” mà một phần đã xong (dataset sync, InsightFace). Ba nguồn sự thật (README/SPEC/WORKPLAN) cho ba bức tranh khác nhau — chi phí onboarding và nguy cơ agent/người sửa nhầm hướng đều cao.

### 4.7. [Nghiêm trọng: Thấp–Trung bình] Phạm vi sản phẩm rộng hơn năng lực chứng minh (scope creep có kiểm soát nhưng vẫn loãng)
Cùng lúc ôm: đa thể loại SFW/NSFW (`SPEC.md:12`), RTL/LTR, khung chéo, PDF/CBZ, pose thân mật 2 người, regional prompting, VLM QA, InsightFace, harness-score L4, audit skills toàn hệ sinh thái (`docs/SKILLS_AUDIT.md` 64 dòng phân loại hàng chục skill ngoài). Trong khi đó lõi “một trang B&W đọc được, nhân vật không trôi” chưa qua. Hướng đi **có tập trung ở kiến trúc** (gate rẻ trước GPU) nhưng **loãng ở bề mặt tính năng**: nhiều tính năng phụ hoàn thiện hơn tính năng chính. Dữ liệu truyện (`Chapter/` 7 file) nằm trong repo sản phẩm cũng làm mờ ranh giới công cụ/nội dung.

### 4.8. [Nghiêm trọng: Thấp] Thiếu các tiện ích “dùng hằng ngày”
Không có: lịch sử/phiên bản chương ở mức thư viện truyện, tìm kiếm/trang quản lý nhiều chương (reviewer là 1 storyboard/lần chạy), cài đặt font đóng gói (§2), thông báo khi render xong, ước tính thời gian/chi phí trước khi chạy, hay chế độ chạy nền. Reviewer và CLI đủ cho tác giả-kỹ sư, chưa đủ cho thói quen mở lên dùng mỗi ngày.

## 5. Khoảng cách tới sản phẩm dùng hằng ngày

Theo thang thực dụng: **mock/compositor/reviewer dùng được ngay hôm nay**; **render draft qua Kaggle dùng được khi chấp nhận dựng phiên thủ công**; **chương hoàn chỉnh tự động thì chưa**. Ba mốc còn thiếu, theo thứ tự: (1) một cấu hình render mà pose/identity thật sự bật và qua được 1 trang Gate B + refine; (2) QA ngữ nghĩa mặc định khả thi (VLM local đóng gói dependency + ngưỡng đã hiệu chuẩn, hoặc chấp nhận duyệt mắt là cổng chính và bỏ tuyên bố auto-QA); (3) một lệnh/một nút từ chương `.md` tới trang duyệt được mà không cần dán tunnel URL và không phụ thuộc trí nhớ của agent phiên đó. Chưa qua mốc (1) thì mọi mở rộng khác (multi-OC, DWPose, thêm pose, thêm export) đều là đầu tư trước bằng chứng.

## 6. Giữ / Bỏ / Học gì

**Giữ:**
- Gate A/B + duyệt rẻ trước GPU, approval hash/revisions — đây là ý tưởng sản phẩm tốt nhất của repo.
- Compositor Pillow + reviewer kéo-thả + mock mode: rẻ, tất định, test được.
- Kỷ luật phiếu thử có quyết định dừng và lessons từ lỗi thật; trần reroll và validate trước dispatch để chặn chi phí.
- Pose bank/workflow dạng dữ liệu thay thế được; schema storyboard giàu trường ý đồ (`must_show`, `face_expected`, `anchor_boxes`).

**Bỏ / hoãn:**
- Hoãn multi-OC mask, DWPose, thêm thể loại/export/skill audit cho tới khi 1 trang qua Gate B; đóng băng bề mặt tính năng.
- Bỏ tuyên bố “tự động hoá ~80%” khỏi docs cho tới khi đo được tỉ lệ ô qua duyệt không sửa tay trên ít nhất 1 chương.
- Bỏ bản sao skill thứ hai khi nền tảng cho phép một nguồn; loại `Chapter/tests/docs` khỏi gói plugin copy.
- Bỏ README/SPEC trạng thái cũ: một trang trạng thái duy nhất ghi rõ thật/kế hoạch như bảng §2.

**Học (nếu làm lại từ lõi khác):**
- Học cách tách tầng tất định rẻ (layout, lettering, gate, QA hình thức) khỏi tầng sinh ảnh đắt/mơ hồ, và đặt cổng người duyệt đúng chỗ đắt nhất.
- Học bài học ngược: đừng xây xưởng hoàn chỉnh quanh một “hoạ sĩ” chưa chứng minh được — chứng minh 1 trang đọc được với identity/pose bật thật trước, rồi mới xây gate/reviewer/plugin quanh nó.
- Học cách ghi bằng chứng trượt (0/8, QA lọt 20/20) thành quyết định dừng thay vì săn seed — văn hoá này đáng giữ hơn bất kỳ module nào.

## 7. Chấm điểm

**4,5/10** cho góc độ hoàn thiện sản phẩm: hạ tầng xưởng ~7/10, đóng gói/plugin ~5/10, chi phí vận hành ~5/10 (tiền mặt rẻ nhưng công dựng phiên + token không đo), lõi sinh ảnh/QA ngữ nghĩa ~2–3/10 và là yếu tố kéo điểm vì đó là lời hứa chính của sản phẩm. Độ tin cậy **cao** về code/docs đã soi; **trung bình** về chất lượng đầu ra ngoài 1 trang thực nghiệm được ghi trong repo.
