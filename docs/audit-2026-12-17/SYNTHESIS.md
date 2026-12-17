# Audit so sánh MangaForce × TT_AutoManga — Tổng hợp

Ngày audit: 2026-12-17 · Phương pháp: 20 reviewer độc lập (10 mỗi repo, 10 cặp góc nhìn đối xứng, mỗi reviewer chỉ đọc repo được giao), audit tĩnh — không chạy code/test/server của hai repo, không gọi GPU/LLM. Điều phối viên đã spot-check lại các bằng chứng quan trọng nhất trong code gốc.

## Phạm vi đã audit

| | MangaForce (của mình) | TT_AutoManga (tham khảo) |
|---|---|---|
| Repo | https://github.com/TLV1335/MangaForce.git | https://github.com/TTDiang2/TT_AutoManga.git |
| Branch @ commit | `main` @ `d148b2197b887efd7ce7c264005140bc4218dbcb` | `master` @ `5f4bfb753e4239ac1d0711327002d7b6dbe59f95` |
| Commit / file tracked | 27 commit · 106 file · ~2,3 MB | 66 commit · 232 file · ~61 MB (nhiều ảnh demo/video) |
| Code | Python ~17,3k dòng (gồm ~7,2k dòng test), 1 file HTML reviewer 1.551 dòng | Python ~14,3k dòng + TypeScript/TSX ~10,6k dòng |
| Test / CI | 14 file test, 123 test; CI ruff + format + mypy + pytest | 32 file test, ~265 test backend + 6 test frontend; CI có nhưng không lint/typecheck backend |
| Hình dạng | CLI/scripts + skill cho agent + web reviewer local; ComfyUI qua Kaggle tunnel | FastAPI backend + React frontend + CLI + MCP (36 tool) + skill; SwarmUI local |
| License | MIT | MIT |

Báo cáo chi tiết từng góc: thư mục `reports/` (20 file, `mangaforce-01…10`, `tt-automanga-01…10`).

## Kết luận thẳng

**TT_AutoManga hơn ở chỗ quyết định nhất: nó là một sản phẩm khép kín chạy được từ ý tưởng tới PDF/ZIP, còn MangaForce hiện là một xưởng (workshop) nhiều bộ phận tốt nhưng chưa có dây chuyền.** MangaForce không thua vì code dở — kỷ luật test/CI của MangaForce thậm chí tốt hơn — mà thua vì ba quyết định lõi: (1) khâu khó nhất (chương truyện → storyboard) nằm ngoài code, giao cho agent làm tay theo skill; (2) các cơ chế bảo vệ tự xây (Gate A/B, schema, validator ngữ nghĩa, pose/OC adapter) đều bị tắt hoặc vòng qua ở đường mặc định; (3) không có job model nên một panel lỗi là sập cả chương và chạy lại tốn GPU từ đầu. Bằng chứng tự thân rõ nhất: thực nghiệm nội bộ của MangaForce ghi **0/8 trang đọc được** và QA cơ bản cho **20/20 ảnh lỗi nội dung `passed`** (`docs/TEST_XUONG_VE.md`, mục E/V và T08 — đã spot-check).

**Nhưng bê nguyên lõi của họ về cũng bê theo bệnh của họ:** TT_AutoManga ghi `project.json` không atomic, không lock/revision (lost-update khi UI + agent cùng sửa), API không auth mà Docker phơi ra LAN, export còn đường đọc file local tùy ý, render trang cài ba lần (DOM/Canvas/Pillow) dễ lệch nhau, và khóa cứng vào SwarmUI. Hướng đúng: **lấy kiến trúc sản phẩm của họ (một nguồn sự thật project + API agent-first + assembly/render deterministic + job batch), giữ kỷ luật và các ý tưởng gate/QA/hash của mình, và vá ngay những chỗ họ yếu mà mình đã làm tốt hơn (atomic write, test/CI, mock).**

Điểm trung bình 10 góc: **MangaForce 5,4/10 — TT_AutoManga 6,5/10.** Khoảng cách thật lớn hơn điểm số gợi ý ở độ hoàn thiện sản phẩm (4,5 vs 7,5) và nhỏ hơn ở chất lượng kỹ thuật nền, nơi hai bên ngang nhau.

## Bảng điểm 10 góc nhìn

| # | Góc nhìn | MangaForce | TT_AutoManga | Ai hơn, vì sao ngắn |
|---|---|---:|---:|---|
| 1 | Kiến trúc & lõi pipeline | 6,0 | 7,2 | Họ: lõi project JSON + API + assembly/render khép kín. Mình: thiếu khâu đầu trong code |
| 2 | Logic nghiệp vụ manga | 5,0 | 6,0 | Họ: assembly/lettering/template thật. Mình: intent giàu hơn nhưng lettering/QA suy giảm lặng lẽ |
| 3 | Dữ liệu, trạng thái, resume | 5,5 | 5,5 | Hòa: mình atomic+hash tốt nhưng nhiều nguồn sự thật; họ một nguồn nhưng ghi không atomic, lost-update |
| 4 | Tích hợp ngoài | 6,5 | 6,8 | Họ nhỉnh: probe/doctor/fallback/pin checksum model. Mình: mock 3 tầng tốt nhưng tunnel không auth, stack Kaggle thả nổi |
| 5 | Concurrency/hiệu năng/mở rộng | 4,5 | 5,0 | Cả hai yếu; họ có batch job, mình tuần tự không resume. Họ không trần concurrency toàn cục, việc nặng chặn event loop |
| 6 | Độ tin cậy | 5,5 | 6,5 | Họ: lỗi panel cô lập theo item, cancel/retry. Mình: một panel lỗi sập chương, ledger không nối luồng chính |
| 7 | Bảo mật & license | 5,0 | 6,0 | Cả hai MIT, cả hai thiếu auth ở bề mặt mạng. Họ thêm lỗi rò key qua endpoint override + đọc file qua export |
| 8 | Chất lượng code, test, CI | 6,8 | 6,5 | **Mình hơn**: CI lint/format/mypy/pytest, mock HTTP thật, golden test. Họ: frontend 10,6k dòng chỉ 6 test |
| 9 | UX/DX, docs, đóng gói | 4,5 | 7,5 | Họ hơn xa: UI + docs song ngữ + MCP/CLI/skill khớp nhau. Mình: README lỗi thời, docs lệch code diện rộng |
| 10 | Hoàn thiện tính năng & sản phẩm | 4,5 | 7,5 | Họ: pipeline thật tới export, truyện mẫu. Mình: chưa có đầu ra đọc được, lõi hứa hẹn bị tắt mặc định |

## MangaForce đang sai/yếu ở đâu (xếp theo mức độ)

1. **[Cao] Khâu chương → storyboard không tồn tại trong code.** Pipeline chỉ nhận `storyboard.json` có sẵn (`scripts/run_chapter.py:331-362` chỉ kiểm `chapter_id`); chia beat/trang/thoại nằm trong `skills/manga-storyboard/SKILL.md` cho agent làm tay. Tuyên bố "tự động ~80%" là docs, không phải code — không tái lập, không test, không đo chi phí token được.
2. **[Cao] Cơ chế bảo vệ tự xây bị tắt ở đường mặc định.** `--stage` mặc định `direct` bỏ qua Gate A/B (`scripts/run_chapter.py:345,939` — spot-check), `--approve-*` cho tự duyệt cùng lệnh; JSON Schema trong `schemas/` không script nào nạp, `validate_storyboard_semantics` (`scripts/comfy_client.py:627`) chỉ được gọi trong test (spot-check grep: chỉ 1 nơi gọi, ở `tests/test_comfy_client.py:1339`). Storyboard chồng khung/sai RTL vẫn đi thẳng tới render tốn GPU.
3. **[Cao] Lõi nhất quán nhân vật bị bypass mặc định.** Workflow dùng checkpoint V-pred và client tự gỡ ControlNet pose + IP-Adapter (`scripts/comfy_client.py:1116-1124,1618-1621`, hàm `_bypass_eps_adapters` — spot-check): pose bank 30 ảnh và OC ref không tham gia render mặc định, adapter thiếu chỉ cảnh báo rồi render tiếp.
4. **[Cao] Không job model, không resume, một panel lỗi sập cả chương.** Render submit-chờ-tải tuần tự từng panel (`comfy_client.py:1754-1908`) không try/except theo panel; timeout poll 120s bỏ job mồ côi trên GPU, không cancel; chạy lại là render lại toàn bộ. Đúng kịch bản tunnel Kaggle chập chờn mà hệ thống nhắm tới.
5. **[Cao] QA không bắt được lỗi nội dung nhưng lại quyết định export.** QA `basic` chỉ kiểm pixel; thực nghiệm tự ghi 20/20 ảnh lỗi vẫn `passed`, 0/8 trang đọc được (`docs/TEST_XUONG_VE.md` — spot-check). Identity QA mode full đòi đúng 1 mặt nên panel 2 nhân vật có OC luôn fail.
6. **[Cao] Bề mặt mạng không auth.** Cloudflare Quick Tunnel/ngrok phơi ComfyUI công khai, client không gửi credential nào — URL tunnel là mật khẩu duy nhất. Reviewer loopback không kiểm Host/Origin/token (CSRF/DNS-rebinding từ trang web bất kỳ), `panel_id`/`pose_id`/`ref_image` không sanitize thành path traversal.
7. **[Trung] Nhiều nguồn sự thật lệch nhau.** Storyboard nguồn vs bản sao trong `out/`, cờ duyệt boolean nhân đôi với `approvals/*.json`, hai bố cục revision không tương thích giữa pipeline (`revisions/<panel_id>/`) và reviewer (`<panel_id>/rNN.json`) — revision pipeline sinh không hiện ở reviewer. Không `schema_version`/migration ở đâu cả.
8. **[Trung] Stack remote thả nổi, local thì pin kỹ.** Notebook Kaggle clone HEAD ComfyUI + 3 custom node, pip không version, `cloudflared` bản latest, 5 model HF `resolve/main` không revision/checksum — trong khi dependency local chỉ Pillow + stdlib và pin rất chặt. `.env.example` có nhưng không code nào nạp `.env` (và spot-check xác nhận cả 3 biến trong `.env.example` đều rỗng — không có secret thật bị commit trong cây hiện tại).
9. **[Trung] God module + type rỗng.** `comfy_client.py` 2.112 dòng trộn prompt/HTTP/bind node-id cứng/ledger; `reviewer_server.py` 1.578; `pipeline_core.py` 1.488; ~197 chỗ `Any`, domain toàn `dict[str, Any]` nên validator nhân bản 3–4 nơi.
10. **[Trung] Docs lệch code diện rộng, onboarding gần như không có.** README 24 dòng thời tên cũ, thiếu 9/11 script; hành trình ≥12 bước tới kết quả thật không viết ở đâu; skill dạy cờ CLI không tồn tại; ba tên gọi MangaForce/MangaForge/Plugin Lab.

## TT_AutoManga hơn ở đâu

1. **Sản phẩm khép kín, agent-first thật:** idea → panels → prompts → ảnh (batch/variants/img2img/inpaint) → 36 template + 35 composition preset → lettering dọc CJK/bong bóng tự động/SFX → preview PNG → QC nhất quán WD14 → export PDF/ZIP tới 8×. Cùng một project JSON cho UI người, 42 endpoint agent, 36 MCP tool, CLI và skill — dry-run dùng chung code path với generate thật, asset có provenance, PNG nhúng recipe.
2. **Job batch đúng nền:** lỗi một panel không sập batch (cô lập theo item), cancel cooperative, retry theo subset, history JSONL, fallback tách nền rembg→threshold có báo method, doctor/test-llm chẩn đoán suy giảm thay vì 500.
3. **Nghiệp vụ nửa sau mạnh:** assembly template/reading-order, bubble 6 loại + tail + speaker, composition preset bơm vào prompt, style/character/location block tự inject, story bible cho liên tục chương, QC Jaccard tag.
4. **DX/docs khớp code:** AGENTS.md là hợp đồng vận hành đầy đủ, docs song ngữ, có cả test chống trôi tài liệu; số liệu quảng bá (263 test, 36 template) kiểm chứng tĩnh đều đúng.

## TT_AutoManga yếu ở đâu (đừng bê theo)

1. **[Cao] Ghi dữ liệu quý nhất không atomic + lost-update:** `project.json`/`settings.json` ghi truncate tại chỗ (`backend/storage/manager.py:84-100`), mọi writer load–sửa–ghi đè toàn bộ không lock/revision/CAS; UI autosave 2s ghi đè sửa đổi của agent. Một project hỏng làm `list_projects` sập toàn bộ. Frontend persist panels không gắn project id → nhiễm chéo project.
2. **[Cao] Bảo mật mạng:** API không auth ở mọi mặt, Docker bind `0.0.0.0` + publish 5180 ra LAN (`Dockerfile:29`, `docker-compose.yml:5-6` — spot-check) không cảnh báo; override endpoint LLM vẫn gửi key đã lưu tới host mới (SSRF + rò credential, `backend/api/settings.py:242-247`); export đọc path local tùy ý từ body vào zip (`backend/api/export.py:21-33` — spot-check), đọc được cả settings chứa key plaintext.
3. **[Trung] Lỗi ngữ nghĩa ở điểm hứa hẹn:** storyboard append `replace=false` đặt panel mới **trước** panel cũ (`backend/api/agent.py:295-308` — spot-check), test chỉ assert tồn tại; tail trái/phải hai người nói không được renderer vẽ; splash "solo page" rơi vào ô nhỏ của template 5 slot; schema panel quá nghèo (thiếu location/speaker/state) làm tính năng nhất quán chết lặng khi khớp tên thất bại.
4. **[Trung] Render ba lần, test lệch:** editor DOM/CSS + Canvas 2D frontend + Pillow backend cùng cài một logic, hằng số nhân bản, không golden diff FE↔BE; frontend 10,6k dòng chỉ 6 test, store hình học lõi 1.134 dòng không test; `backend/api/agent.py` 1.664 dòng god module, domain `Dict[str, Any]` 159 chỗ, không schema chung FE/BE, không `schema_version`.
5. **[Trung] Khóa cứng SwarmUI + GPU tự quản:** đường sinh ảnh duy nhất, không provider interface (chỗ dành sẵn cố ý chưa làm), không đo/ngân sách chi phí LLM/GPU; chưa có lớp chapter; job không resume sau restart; QC mới là Jaccard tag, chưa bắt lỗi "trang đọc được"; export chưa CBZ/EPUB/bleed/CMYK; hệ legacy song song (`layouts`, archive) và SPEC lỗi thời. Docker là đường cụt lặng lẽ (SwarmUI/LLM `127.0.0.1` trong container trỏ vào chính container).

## MangaForce đã hơn / đáng giữ

- **Kỷ luật kỹ thuật:** CI ruff/format/mypy/pytest, 123 test với mock HTTP server thật ở biên ComfyUI/Ollama/reviewer, golden fingerprint tolerant, mock 3 tầng (dry-run/`--mock`/mock server), dependency local tối thiểu (Pillow + stdlib), pin chặt.
- **Gate A/B + hash:** duyệt theo hash canonical, invalidate theo loại thay đổi, khóa SHA draft — ý tưởng kiểm soát chất lượng mà TT_AutoManga không có; chỉ sai ở chỗ mặc định bị vòng qua.
- **Structured intent của storyboard:** beat/source/continuity/state/acting/must_show/anchor giàu hơn schema panel nghèo của họ; crop giữ anchor, regional prompt cho panel 2 người.
- **Atomic write + SHA nguồn PNG** ở lõi, preflight trước khi tốn GPU, QA/export fail-closed (về nguyên tắc), tách `.mangaforge/` khỏi tài nguyên plugin, hợp đồng file `storyboard.json`/`panels/*.png`→`pages/`.
- **Hướng riêng đáng giá:** truyện xuyên thư/webnovel tiếng Việt → manga đen trắng 1600×2260, pose bank, OC registry, reviewer cho 20% polish cuối — đây là khác biệt sản phẩm, không phải thứ nên bỏ khi học lõi của họ.

## Ma trận Giữ / Học / Bỏ / Làm mới

| Quyết định | Hạng mục | Lý do + bằng chứng tiêu biểu |
|---|---|---|
| **Giữ của mình** | Gate A/B + hash invalidate + khóa SHA draft | Kiểm soát chất lượng duy nhất hai bên; chỉ cần đổi mặc định bật (`run_chapter.py:345`) |
| **Giữ của mình** | Structured intent (beat/continuity/must_show/anchor), pose bank, OC registry, regional prompt 2 người | Giàu hơn schema panel của họ (`backend/core/openai_client.py:114-122` phía họ) |
| **Giữ của mình** | CI lint/format/mypy/pytest, mock 3 tầng, golden test, atomic write | Góc 8 mình hơn họ 6,8 vs 6,5; atomic là chỗ họ yếu nhất (`storage/manager.py:84-100`) |
| **Giữ của mình** | Hướng webnovel VN → manga B/W 1600×2260 + reviewer polish 20% | Khác biệt sản phẩm; họ hướng truyện tranh màu/general |
| **Học lõi của họ** | Một nguồn sự thật `project.json` + assets tách file + settings, UI/agent/CLI/MCP cùng đọc-ghi | Xóa bệnh nhiều nguồn sự thật lệch nhau phía mình (góc 3) |
| **Học lõi của họ** | API agent-first + dry-run chung code path + preview PNG để QC bằng mắt | Agent vận hành được đầu-cuối, kiểm chứng được trước khi tốn GPU |
| **Học lõi của họ** | Job batch: cô lập lỗi theo item, cancel cooperative, retry subset, variants 1–4, history | Vá đúng bệnh một panel sập chương (`comfy_client.py:1754-1908`) |
| **Học lõi của họ** | Assembly deterministic: template + slot filling RTL + bubble tự động + composition preset + style/character/location inject + bible | Nửa sau pipeline mình đang thiếu/suy giảm lặng lẽ |
| **Học lõi của họ** | Provenance asset + PNG nhúng recipe, doctor/probe suy giảm, fallback có báo method | Vận hành/debug được; mình đang vứt body lỗi HTTP (`comfy_client.py:1030-1032`) |
| **Bỏ cả hai** | Domain `dict[str, Any]` không schema/version | Cả hai cùng bệnh; bản mới phải typed + `schema_version` + migration |
| **Bỏ cả hai** | API/server không auth phơi mạng; tunnel/Docker không cảnh báo | Mình: tunnel ComfyUI; họ: Docker LAN + rò key qua endpoint override |
| **Bỏ cả hai** | God module (`comfy_client` 2.112 / `api/agent.py` 1.664 dòng), render/validator nhân bản nhiều nơi | Tách theo trách nhiệm ngay từ đầu rẻ hơn refactor sau |
| **Bỏ cả hai** | Docs tuyên bố vượt code (80% tự động / full workflow MCP) | Mọi tuyên bố phải có test hoặc số đo đi kèm |
| **Làm mới** | Khâu chương → storyboard trong code (LLM client + outline→expand + validate ngữ nghĩa bắt buộc) | Cả hai đều yếu ở khâu đầu; đây là lõi giá trị của hướng mình |
| **Làm mới** | Provider interface cho sinh ảnh (ComfyUI/SwarmUI/API) + ngân sách chi phí GPU/token + resume checkpoint từng panel | Cả hai khóa cứng một backend, không đo chi phí, không resume thật |
| **Làm mới** | QA "trang đọc được": kiểm mạch đọc/bubble che mặt/nhất quán bằng VLM + người duyệt ở gate | QA pixel (mình) và Jaccard tag (họ) đều không bắt lỗi thật |
| **Làm mới** | Ghi atomic + revision/CAS + lock cho project; auth token tối thiểu cho mọi bề mặt mạng | Vá điểm yếu chung nguy hiểm nhất của cả hai |

## License — hệ quả cho ý định "làm lại từ lõi của họ"

Cả hai repo đều **MIT chuẩn** (MangaForce © TLV1335, TT_AutoManga © TTDiang2 — đã đọc trực tiếp hai file LICENSE). Hệ quả thực tế:

- **Fork hoặc copy lõi của họ đều hợp pháp**, kể cả dùng thương mại và đóng nguồn phần của mình; không có copyleft. Điều kiện duy nhất: **giữ nguyên copyright notice + permission notice của TTDiang2 trong mọi bản sao hoặc phần đáng kể** của code lấy từ họ. Cách làm sạch nhất: giữ file LICENSE gốc của họ (hoặc mục THIRD_PARTY_LICENSES ghi rõ phần nào lấy từ TT_AutoManga, commit nào) bên cạnh license của mình.
- **Viết lại theo ý tưởng (clean-room)** thì không cần notice cho code tự viết, miễn không bê biểu đạt cụ thể: prompt template, composition preset text, template geometry, asset demo/truyện mẫu, font. Ý tưởng kiến trúc (project JSON, assembly, job batch) không được bảo hộ bản quyền.
- **MIT không bao phủ**: asset demo/truyện mẫu 19 panel của họ, font hệ thống, weights model (WD14 không ghi license trong repo họ; Real-ESRGAN ghi chú BSD-3 upstream nhưng weights lấy từ HuggingFace bên thứ ba), và dependency. Phía mình cũng vậy: MIT của MangaForce không bao phủ ComfyUI/custom node/model weights tải lúc chạy, và `scripts/sync_kaggle_dataset.py:72` đang gán nhãn CC0-1.0 cho weights bên thứ ba — cần sửa/bỏ nhãn đó. Pose bank tự sinh thì cần rõ nguồn model sinh ra.
- Khuyến nghị: fork/copy có attribution rõ ràng là đường nhanh và hợp lệ; nhưng vì lõi của họ có bệnh dữ liệu/bảo mật nêu trên, copy chọn lọc từng module (assembly, render bubble, job) + viết lại tầng dữ liệu/API theo chuẩn của mình sẽ sạch hơn fork nguyên cây rồi vá.

*Đây là phân tích kỹ thuật về license, không phải tư vấn pháp lý.*

## Kiến trúc đích đề xuất cho bản làm lại

```
Chương .md ──► [1] Storyboard engine (LLM, outline→expand, validate bắt buộc)
                    │  structured intent của mình + bible/registry
                    ▼
              project.json (typed, schema_version, atomic + revision/CAS)
                    │  một nguồn sự thật cho UI / CLI / agent / MCP
        ┌───────────┼────────────┐
        ▼           ▼            ▼
  [2] Job engine  [3] Assembly  [4] Reviewer/Gate
  batch, cancel,  template+RTL  Gate A/B bật mặc định,
  retry, resume   bubble, SFX   preview PNG, QA đọc được
  từng panel           │
        │              ▼
  Provider ảnh:    Export PDF/ZIP/CBZ
  ComfyUI│SwarmUI│API  (auth token mọi bề mặt mạng)
```

- **Lấy theo họ:** project một nguồn sự thật, API agent-first + dry-run, job batch cô lập lỗi, assembly/render deterministic, composition/style/character/location inject, provenance + recipe trong PNG, doctor/probe.
- **Tối ưu theo hướng riêng:** storyboard engine cho webnovel tiếng Việt (structured intent, continuity/state), manga B/W 1600×2260 RTL, pose bank/OC registry nhưng adapter phải thật sự bật và đo được, Gate A/B + QA "đọc được" làm mặc định, Kaggle/ComfyUI như một provider có auth + pin version/checksum thay vì tunnel trần.
- **Vá bệnh chung ngay từ đầu:** typed schema + versioning, atomic write + CAS, auth tối thiểu, không god module, render một cài đặt duy nhất (backend) làm chuẩn.

### Lộ trình theo giai đoạn (bản thử nhỏ, kiểm chứng đầu-cuối từng giai đoạn)

0. **Chốt quyết định** (mục dưới) + giữ attribution MIT nếu copy module.
1. **Lõi dữ liệu + assembly không GPU:** project typed + atomic/CAS + template/bubble/render từ ảnh có sẵn → xuất 1 trang đọc được. Kiểm chứng: golden test render, sửa tay project.json vẫn mở được.
2. **Job engine + 1 provider ảnh:** batch/cancel/retry/resume từng panel, dry-run, provenance. Kiểm chứng: giết giữa batch, chạy lại không render lại panel đã xong; một panel lỗi không sập chương.
3. **Storyboard engine:** chương .md → outline duyệt → panels có structured intent, validate ngữ nghĩa bắt buộc trước render. Kiểm chứng: 1 chương thật, đo token/thời gian, storyboard sai bị chặn.
4. **Gate + QA đọc được + reviewer:** Gate A/B mặc định, QA mạch đọc/bubble che mặt, reroll từng panel. Kiểm chứng: bộ trang lỗi đã biết (kiểu 0/8 của đợt thử cũ) phải bị QA bắt.
5. **Đóng gói/DX:** onboarding 1 lệnh tới trang đầu tiên, docs khớp code có test chống trôi, auth + cảnh báo mạng. Kiểm chứng: người mới (hoặc agent mới) chạy được chỉ từ README.

## Rủi ro, giới hạn audit, quyết định cần chốt

**Giới hạn:** audit tĩnh 100% — không chạy code/test/server/GPU của hai repo nên điểm số phản ánh cấu trúc và bằng chứng trong repo, không phải chất lượng ảnh/runtime thật; lịch sử git chỉ xem metadata commit (không rà secret trong lịch sử — cây hiện tại của MangaForce không thấy secret thật, `.env.example` rỗng đã spot-check); chi phí vận hành là suy luận, chưa đo. Một reviewer phía mình từng báo `.env.example` chứa token không rỗng — spot-check của điều phối viên bác bỏ (cả 3 biến rỗng), báo cáo gốc vẫn giữ nguyên trong `reports/` để đối chiếu.

**Quyết định cần người dùng chốt trước khi rebuild:**
1. Fork nguyên cây TT_AutoManga rồi vá, hay copy chọn lọc module (assembly/render/job) vào nền MangaForce, hay viết lại clean-room theo kiến trúc của họ? (Khuyến nghị audit: copy chọn lọc + attribution.)
2. Backend sinh ảnh chính: ComfyUI/Kaggle (hướng hiện tại), SwarmUI local (hướng của họ), hay provider interface ngay từ đầu?
3. Sản phẩm đích: công cụ cá nhân cho truyện của mình, hay sản phẩm cho người khác dùng (quyết định mức đầu tư UX/auth/đóng gói)?
4. Giữ manga đen trắng 1600×2260 làm chuẩn duy nhất, hay hỗ trợ cả màu/webtoon như họ?
5. Mức tự động thật muốn đạt và ngân sách token/GPU mỗi chương — để thiết kế storyboard engine + gate cho đúng, thay vì tuyên bố 80% không đo được.
