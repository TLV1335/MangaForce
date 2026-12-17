# Audit MangaForce — Góc 2: Logic nghiệp vụ automation manga

- Repo: `~/workspace/mangaforce-audit/repos/MangaForce`, branch/commit theo đề bài: `main` / `d148b2197b887efd7ce7c264005140bc4218dbcb` (không chạy git để kiểm chứng, theo quy tắc audit).
- Cách audit: tĩnh, chỉ đọc text/grep. Không chạy code/script/test/install của repo, không sửa repo, không đọc repo còn lại.
- Phân biệt xuyên suốt: **code thật** (hàm/CLI chạy được) vs **docs/skill tuyên bố** (SPEC.md, SKILL.md — là chỉ dẫn cho agent/người, không tự thực thi).

## 1. Phạm vi / file đã soi

Đọc kỹ (toàn văn hoặc phần lõi):

- `scripts/run_chapter.py` (1010 dòng) — orchestrator stage/gate/QA/export.
- `scripts/pipeline_core.py` (1488) — geometry, crop, hash nēmu/layout, Gate A/B, story state, render nēmu.
- `scripts/comfy_client.py` (2112) — validate prompt/semantics, compile prompt, registry expansion, pose/OC adapter, regional, render draft/refine/final.
- `scripts/manga_compositor.py` (776) — ghép trang, bubble/SFX/speedlines, PDF/CBZ.
- `scripts/auto_qa.py` (810) — pixel QA, VLM QA, InsightFace identity, reroll inputs.
- `scripts/bootstrap_registry.py` (428), `scripts/generate_char_ref.py` (phần prompt/ref), `scripts/reviewer_server.py` (phần validate storyboard + approve).
- `schemas/storyboard.schema.json`, `schemas/character_registry.schema.json`, `pose_bank/pose_index.json` (30 pose).
- `skills/manga-storyboard/SKILL.md`, `SPEC.md`, `README.md`, `AGENTS.md`.
- `examples/sample_chapter_01.md`, `examples/sample_character.md`, `examples/sample_ch01_storyboard.json`, `examples/demo_page.json`; lướt `Chapter/character.md` để kiểm tra dữ liệu chương cụ thể lẫn trong repo.

Không soi sâu: workflow JSON ComfyUI, Kaggle notebook, reviewer HTML/JS, pose PNG, test suite (chỉ grep để xác nhận hàm nào được gọi ở production hay chỉ ở test).

## 2. Lõi hoạt động thế nào (code thật)

Luồng code thật **không bắt đầu từ chương truyện**. Điểm vào duy nhất của pipeline là một `storyboard.json` đã có sẵn:

```text
(chương .md) --[agent/người theo SKILL.md, ngoài code]--> storyboard.json
storyboard.json
  -> run_chapter stage=nemu    : wireframe PNG+HTML, Gate A (hash nēmu)
  -> stage=draft               : bắt buộc Gate A -> ComfyUI draft -> Auto-QA/reroll -> ghép draft page -> Gate B
  -> stage=refine              : bắt buộc Gate A+B + SHA draft -> img2img refine -> QA -> ghép trang -> PDF/CBZ
  -> stage=direct (MẶC ĐỊNH)   : bỏ qua cả hai gate -> render final -> QA -> ghép trang -> PDF/CBZ
  -> --accept-chapter          : cập nhật Story_State nếu QA pass + mọi trang qua Gate B
```

Các khối domain chính:

1. **Storyboard model** (`schemas/storyboard.schema.json`): chapter → pages → panels; panel có `box`/`polygon` chuẩn hoá, `characters`, `prompt_tags`, `camera`, `pose_id`, structured intent (`beat_id`, `source_ref`, `scene_id`, `action{actor,verb,object}`, `state{outfit,pose,position}`, `acting{...}`, `composition`, `environment{place,fixed_landmarks,light}`, `must_show`, `face_expected`, `continuity_from`, `crop_anchor`, `anchor_boxes`, `regions`), `speech_bubbles{speaker,text,pos,type,x,y,tail_x,tail_y}`, `sfx`, `speedlines`, `seed`, `content_rating` sfw/nsfw theo chương/panel. Đây là mô hình domain giàu và đúng hướng manga.
2. **Prompt compiler** (`comfy_client.build_panel_prompt`): gộp character tags từ registry + camera + structured cues + prompt_tags + style monochrome/screentone; draft bị giới hạn 55 từ; negative prompt chặn text/watermark/split-screen; regional prompt cho panel 2 nhân vật.
3. **Nhất quán nhân vật**: registry `anime_tag` (danbooru tag) vs `oc` (appearance tags + `ref_image` IP-Adapter, tối đa 1 OC chính/panel, regional ref nếu có `regions`), pose ControlNet từ `pose_bank`, seed xác định theo `panel_id`, refine img2img từ draft đã duyệt (denoise cố định 0.5).
4. **Geometry/crop** (`pipeline_core`): trang cố định 1600×2260, margin 60; cover-crop giữ `crop_anchor`/`anchor_boxes`, cảnh báo khi anchor bị polygon/crop cắt; chọn kích thước render theo tỉ lệ khung để giảm crop loss.
5. **Gate/hash**: hash nēmu (ý đồ truyện/hình) tách khỏi hash layout (hình học + thoại); Gate A duyệt nēmu, Gate B duyệt draft page + SHA từng panel PNG; sửa storyboard thì phân loại thay đổi để huỷ duyệt; Story_State chỉ cập nhật khi QA pass + Gate B đủ trang.
6. **Lettering/compositor**: 4 loại bubble (speech có đuôi, thought, shout gai, narration), tự co font/wrap, tránh chồng bubble/SFX, polygon safe-box cho khung chéo, chuẩn hoá B&W, xuất PDF/CBZ.
7. **QA**: basic = pixel (kích thước, luma, exposure, color drift, anchor flat); full = thêm VLM Ollama (3–4 boolean) + InsightFace so mặt OC; panel fail được reroll tối đa 2 lần đổi seed; QA fail/unavailable/thiếu panel thì chặn export (trừ mock).

Phần **docs tuyên bố nhưng không phải code**: chuyển chương .md → plot beats → storyboard (SKILL.md giao cho agent làm bằng tay theo luật 3–6 panel/trang, 8–12 trang/chương 3000–4000 từ, anti-split, shot/reverse-shot, solo-first…); "tự động hoá ~80%" (SPEC.md:3, AGENTS.md); Page QA kiểm tra đuôi bubble/không che mặt/thứ tự đọc sau lettering (SKILL.md bước 6) — không có hàm nào làm việc này.

## 3. Điểm mạnh

1. **Mô hình storyboard có structured intent thật**, không chỉ prompt tự do: beat/source/scene/continuity/action/state/acting/environment/must_show/face_expected (`schemas/storyboard.schema.json:68-137`). Đây là nền đúng để giữ logic truyện và kiểm chứng, hơn hẳn kiểu "mỗi panel một prompt".
2. **Gate A/B + hash + SHA nguồn** là thiết kế domain chín chắn: duyệt ý đồ trước khi tốn GPU, duyệt draft trước refine, sửa nội dung thì duyệt cũ bị huỷ theo loại thay đổi, refine chỉ từ đúng file draft đã duyệt (`pipeline_core.py:461-640, 790-810`; `run_chapter.py:264-298`). Story_State không cập nhật từ draft/reroll dở.
3. **Crop có ý thức nội dung**: `anchor_boxes`/`crop_anchor` được giữ khi cover-crop, có cảnh báo khi không thể giữ hoặc bị polygon cắt (`pipeline_core.py:340-420`); kích thước render chọn theo khung thật thay vì bucket cố định (hàm bucket cũ còn nhưng ghi rõ không dùng cho dispatch, `comfy_client.py:995-1012`).
4. **Chống bleed nhân vật có chủ đích**: multi-char không regions thì không gắn IP-Adapter bừa (`select_primary_oc_ref`, `comfy_client.py:942-992`), regional prompt tách trái/phải, appearance tags của anime_tag bị bỏ ở panel nhiều người để tránh trộn đặc điểm (`comfy_client.py:796-827`), biểu cảm tạm thời bị lọc khỏi identity tags.
5. **Lettering khá kỹ về hình học**: đuôi bubble rút ngắn không đè mặt theo toạ độ tail, thought có chấm dẫn, shout/narration phân biệt, bubble tránh bubble trước và SFX, khung polygon có safe-box nội tiếp (`manga_compositor.py:111-558`). Nēmu preview có badge thứ tự đọc RTL/LTR + bảng beat/dialogue để duyệt Gate A (`pipeline_core.py:1240-1488`).
6. **QA fail-closed ở đường chính**: VLM/identity unavailable thì không coi là pass, export bị chặn khi QA fail/thiếu panel, reroll có trần (`run_chapter.py:107-261, 703-710`; `auto_qa.py:545-605`). Anchor `purpose=dialogue/whitespace` được miễn kiểm tra flat — hiểu đúng là vùng chừa thoại phải trống.
7. **Không hardcode chương cụ thể trong code**: grep không thấy tên chương/nhân vật của truyện nào trong `scripts/`, `skills/`, `schemas/` (chỉ ví dụ `chuong_1/Đ2` trong SKILL). Lõi dùng lại được cho truyện khác, ít nhất ở tầng storyboard trở đi.

## 4. Điểm yếu / sai lầm (kèm mức nghiêm trọng + bằng chứng)

### Cao

**C1. Khâu khó nhất của nghiệp vụ — chương truyện → storyboard — không có code; "80% tự động" là tuyên bố docs.**
`run_chapter.py` nhận `storyboard` JSON làm đầu vào bắt buộc (`run_chapter.py:859-866, 331-360`); không module nào parse chương .md thành beat/panel/dialogue. Toàn bộ việc chia trang, chọn beat, show-vs-tell, viết thoại ≤18 từ, gán pose/box/bubble nằm trong SKILL.md cho agent tự làm (`skills/manga-storyboard/SKILL.md:8-19`). Hệ quả: chất lượng chuyển thể (pacing, bỏ sót beat, thoại sai người) phụ thuộc hoàn toàn vào agent từng lần chạy, không tái lập, không kiểm chứng được bằng code; repo thực chất là "storyboard → trang manga", không phải "chương → manga".

**C2. Validation semantics/schema không được nối vào pipeline; storyboard sai domain vẫn render.**
`validate_storyboard_semantics` chỉ được gọi trong tests, không nơi nào trong `scripts/` gọi nó (grep toàn repo); JSON Schema cũng chỉ được test dùng. `run_chapter` chỉ kiểm tra `chapter_id` không rỗng (`run_chapter.py:355-360`). `render_storyboard` chỉ gọi `validate_prompt_detail` từng panel (`comfy_client.py:1649-1655`). Nghĩa là: `reading_order` sai giá trị, panel chồng nhau, box ngoài trang, trùng `page_number`, layout không khớp số panel, speaker không thuộc panel, pose không tồn tại… đều đi thẳng tới GPU/compositor. SKILL.md:56-63 tuyên bố pre-flight "MUST verify" các điều này — code không thực thi.

**C3. Đường mặc định bỏ qua cả hai gate.**
`--stage` mặc định `direct` (`run_chapter.py:939`), và stage direct không kiểm tra Gate A/B nào (chỉ draft bắt Gate A, refine bắt Gate B: `run_chapter.py:495-505, 630-652`). `comfy_client.render_storyboard(require_approval=False)` cũng là mặc định và `run_chapter` không bao giờ truyền `True` (`comfy_client.py:1591`). Thêm nữa `--approve-nemu/--approve-draft` cho phép tự duyệt ngay trong cùng lệnh chạy, kể cả approve Gate B cho draft vừa render chưa ai xem (`run_chapter.py:633-652`). Gate là tính năng tốt nhưng opt-in; người dùng chạy lệnh mặc định sẽ không được bảo vệ, và "duyệt" có thể thành thao tác hình thức một dòng lệnh.

**C4. QA mặc định quá nông để làm cổng xuất bản/accept chương.**
`--qa-mode` mặc định `basic` (`run_chapter.py:915`): chỉ kiểm tra kích thước ≥256, độ lệch luma, exposure cực đoan, color drift, anchor không phẳng (`auto_qa.py:99-197`). Không kiểm tra số nhân vật, hành động, mặt, tay, chữ lạ trong ảnh, đúng người nói, hay bất kỳ thứ gì sau lettering. Nhưng chính kết quả basic này quyết định `export_blocked` và `qa_passed` để accept Story_State (`run_chapter.py:703-710, 782-798`). Một panel vẽ sai nhân vật/sai hành động nhưng "không phẳng, không ám màu" sẽ pass toàn bộ và được ghi vào canon state.

**C5. Identity QA sai logic với panel nhiều nhân vật.**
`evaluate_oc_identity` đòi **đúng 1 mặt** trong panel (`auto_qa.py:70-78`), trong khi `resolve_oc_ref_path` lấy OC đầu tiên trong `characters` bất kể panel có mấy người (`auto_qa.py:481-510`). Panel 2 nhân vật có 1 OC + face_expected=true sẽ luôn fail identity ở mode full (2 mặt ≠ 1), reroll vô ích 2 lần rồi chặn export. Ngược lại `face_expected=false` thì bỏ qua identity hoàn toàn kể cả khi mặt vẫn hiện và sai người (`auto_qa.py:42-50`). Đồng thời nhân vật thứ hai không bao giờ được kiểm tra identity (chỉ 1 ref), và OC ref được chọn theo thứ tự `characters` chứ không theo `action.actor`/`primary_oc` như phía render — QA và render có thể nhìn hai nhân vật khác nhau.

**C6. Lettering không tránh mặt/anchor và không giữ thứ tự đọc của thoại.**
Compositor chỉ tránh bubble-trước và SFX (`manga_compositor.py:630-656`); `anchor_boxes` với `purpose=dialogue/whitespace` — sinh ra để chừa chỗ thoại — không được compositor dùng, và không có khái niệm vùng mặt/tay cần tránh. Bubble mặc định `top_right` bất kể RTL/LTR (`compose_page` thậm chí không nhận `reading_order`, `manga_compositor.py:590-600`), nhiều bubble cùng góc được thuật toán dời chỗ theo tiêu chí "ít chồng + gần vị trí gốc" (`manga_compositor.py:490-513`) — có thể đặt câu thứ hai lên trên câu thứ nhất, đảo thứ tự đọc mà không cảnh báo. Đuôi bubble bị **xoá lặng lẽ** nếu đường đuôi cắt qua bubble trước (`manga_compositor.py:522-533`), shout/narration không có đuôi chỉ người nói. Đây là lỗi domain trực tiếp: trang đẹp nhưng đọc sai thứ tự / không biết ai nói / bubble che mặt.

**C7. Nhất quán nhân vật mong manh và suy giảm lặng lẽ.**
- Pose/OC adapter `missing` hoặc `bypassed` (pose_id gõ sai, thiếu ref, workflow v-pred tự bypass ControlNet+IP-Adapter) chỉ in cảnh báo rồi render tiếp (`comfy_client.py:1785-1798`). Panel mất khóa dáng/mất ref vẫn ra trang và qua QA basic.
- Chỉ 1 OC được IP-Adapter; nhân vật thứ hai dựa vào tags, và `state`/`acting` chỉ mô tả được **một** người (actor hoặc nhân vật duy nhất) (`comfy_client.py:499-527`; schema `state`/`acting` không có khoá theo nhân vật). Panel đối thoại 2 người: người thứ hai không có outfit/pose/gaze/expression có cấu trúc.
- `face_expected=false` xoá **toàn bộ** character tags khỏi prompt (`comfy_client.py:840-841`), kể cả khi cần giữ outfit/dáng người quay lưng.
- Registry không tự cập nhật: `run_chapter` chỉ bootstrap khi registry chưa tồn tại (`run_chapter.py:381`), nhân vật mới ở chương sau không được thêm; bootstrap merge cũng bỏ qua nhân vật đã có nên sửa `character.md` không có tác dụng (`bootstrap_registry.py:347-349`). SKILL tuyên bố bootstrap khi có nhân vật mới — code không làm ở đường chính.
- Bootstrap registry biến mô tả tiếng Việt nguyên văn thành `prompt_tags`/`appearance_tags` (gồm cả vai trò/tính cách/trạng thái) và tự bịa `danbooru_tag` bằng slug tên nếu thấy chữ "anime/danbooru" (`bootstrap_registry.py:269-312`). `default_outfit` có trong schema nhưng bootstrap không ghi và prompt compiler không đọc (chỉ `generate_char_ref` đọc) — trang phục mặc định không tham gia giữ nhất quán. Nhân vật lạ (chưa có trong registry) được đưa nguyên slug vào prompt, không cảnh báo (`comfy_client.py:824-827`).

### Trung

**T1. `validate_storyboard_semantics` ngay cả khi được gọi cũng thiếu nhiều luật domain đã tuyên bố.** Không kiểm tra: chồng panel (SKILL đòi zero overlap), ít nhất 1 panel wide/trang, speaker thuộc panel hoặc off-panel, số từ thoại, `continuity_from` tồn tại/đúng thứ tự, `source_ref`/`beat_id` đơn điệu, `pose_id` tồn tại và `subjects` khớp số nhân vật, nhân vật có trong registry, số panel/trang 3–6, trùng `page_number`. Reading-order check dùng bbox của polygon và ngưỡng overlap 50% nên khung chéo/staggered dễ lọt hoặc báo sai (`comfy_client.py:627-744`). `reading_order` không phải rtl/ltr thì bị bỏ qua lặng lẽ (`comfy_client.py:733`). `validate_prompt_detail` cũng nhẹ hơn tuyên bố: ≥3 content tag thay vì ≥4, và "có hành động/môi trường" chỉ là khớp từ khoá tiếng Anh/đuôi -ing (`comfy_client.py:456-465, 544-586`) — prompt tiếng Việt hoặc hành động ngoài danh sách sẽ bị báo sai, còn tag chứa từ khoá ngẫu nhiên thì qua.

**T2. Hash/gate phân loại thay đổi chưa khớp luật nghiệp vụ đã chốt.** Nēmu hash gồm cả `box`/`polygon`/`layout`/`reading_order` (`pipeline_core.py:461-500`) và `layout_changed` huỷ cả Gate A (`pipeline_core.py:800-802`) — chỉnh hình học thuần tuý cũng phải duyệt lại ý đồ, trái SKILL ("sửa offset bubble/crop chỉ huỷ Gate B, sửa typo không render lại GPU"). Ngược lại `content_rating` (sfw↔nsfw) và `seed` không nằm trong hash nào: đổi rating chương/panel không huỷ duyệt nào. Thoại sửa typo khi không có `intent`/`meaning` sẽ đổi nēmu hash (vì hash lấy `text`) và làm Gate A stale (`pipeline_core.py:440-449`).

**T3. Bubble/SFX tràn chữ không bị phát hiện.** `_fit_bubble_text` thu font tới 14 và wrap 12 ký tự; nếu vẫn không vừa, bubble bị kẹp kích thước còn chữ vẽ tràn ra ngoài, không lỗi/cảnh báo (`manga_compositor.py:111-144, 455-466, 545-558`). Không giới hạn số từ ở code (luật ≤18 từ chỉ trong SKILL), bubble rỗng vẫn vẽ khung. SFX cố định góc dưới-trái, font 44, không wrap/xoay/co theo panel (`manga_compositor.py:632-649`); `speedlines=true` chỉ vẽ ở panel mock, panel thật bị bỏ qua (`manga_compositor.py:90-91` là nơi duy nhất gọi `draw_speedlines`) — trang final không có speedlines dù storyboard yêu cầu và SPEC tuyên bố compositor lắp speedlines.

**T4. Layout là nhãn chết; hình học hoàn toàn thủ công.** Enum `layout` (2x2, diagonal_action…) không được compositor/render dùng để sinh box (chỉ hiện trên nēmu preview); không có bộ sinh layout, không gutter/bleed tự động, margin cố định 60px, panel kề nhau dùng chung viền, panel sau vẽ đè panel trước (kể cả bubble của panel trước nếu chồng) theo thứ tự `panels[]` (`manga_compositor.py:603-656`). `compute_panel_box` với box thiếu/sai thì tự thay `[0,0,0.5,0.5]` thay vì báo lỗi (`pipeline_core.py:129-155`) — lỗi dữ liệu thành panel nửa trang lặng lẽ. Toạ độ bubble/tail trên khung polygon được hiểu theo safe-box nội tiếp chứ không theo panel như schema mô tả, nên tail dễ chỉ lệch (`manga_compositor.py:620-628` + `draw_speech_bubble` nhận safe box làm biên panel).

**T5. VLM QA thiếu ngữ cảnh domain và không có QA cấp trang/chương.** Prompt VLM chỉ gồm characters/prompt_tags/camera/must_show/face_expected/regions, bỏ `action/state/acting/environment/continuity/pose/outfit` (`auto_qa.py:276-335`); 3 boolean từ model 3B mặc định, không độ tin cậy, không so sánh liên panel (cùng nhân vật hai panel có giống nhau không, hướng nhìn shot/reverse-shot, landmark bối cảnh có giữ không). QA chạy trên panel thô trước lettering nên không bắt được bubble che mặt, sai thứ tự thoại, tràn chữ — "Page QA" trong SKILL không tồn tại trong code. Anchor content chỉ cần "không phẳng" là pass, anchor dialogue/whitespace được miễn chứ không kiểm tra là thật sự trống.

**T6. Reroll/export có các lỗ logic vận hành.** Panel thiếu file không được reroll (chỉ panel có file nhưng fail mới reroll), danh sách missing tính trước reroll và không tính lại (`run_chapter.py:124-135, 178-225`); panel thừa (stale) bị QA và có thể chặn export dù không thuộc storyboard, nhưng `complete` lại không tính panel thừa. `--page N` vẫn xuất PDF/CBZ chỉ gồm 1 trang dưới tên cả chương, ghi đè bản đầy đủ (`run_chapter.py:714-745`). Mock mode bỏ QA và vẫn xuất PDF/CBZ panel giả, không đánh dấu mock trong file xuất (`run_chapter.py:703-710`). Thứ tự trang khi xuất theo thứ tự trong JSON, không sort theo `page_number`; trùng số trang thì ghi đè file.

**T7. Ví dụ mẫu tự vi phạm luật của chính repo.** `examples/demo_page.json` dùng `pose_id` không có trong pose_bank (`stand_mist_waterfall`… dòng 14) và speaker "Kakashi" không thuộc `characters` của panel (dòng 21); `examples/sample_ch01_storyboard.json` có speaker không ở trong panel, panel 2 nhân vật dùng pose 1 subject (`action_sword_slash`, dòng 278, pose_index ghi subjects=1), layout `4_panel_climax` nhưng trang 3 chỉ 3 panel, và cả hai ví dụ không có structured intent nào (beat/source/must_show/anchor đều vắng). Người/agent học theo ví dụ sẽ sinh storyboard mà chính SKILL cấm, và pipeline vẫn chạy qua vì C2.

**T8. Dữ liệu chương cụ thể lẫn trong repo và không khớp giả định pipeline.** `Chapter/` chứa truyện thật (kể cả `character.md` là trạng thái sau chương 17 kèm twist/bảo mật, không phải hồ sơ ngoại hình). Nếu bootstrap từ file kiểu này, parser bảng/bullet sẽ nuốt cả mục trạng thái thành "nhân vật" với mô tả tính cách/trạng thái làm appearance tags. Đồng thời `run_chapter` tìm `character.md` ở gốc workspace, không phải `Chapter/character.md` (`run_chapter.py:52-59`) — cấu trúc dữ liệu thật của repo không khớp đường mặc định của code.

### Thấp

- **Th1.** Style draft chứa `ink lineart` (`comfy_client.py:51`) trong khi SKILL cấm tuyệt đối tag `ink` vì gây lem mực; SPEC lại ghi prompt ép `ink`. Ba nguồn không thống nhất, draft/final lệch phong cách.
- **Th2.** Chuẩn hoá B&W autocontrast từng panel độc lập (`manga_compositor.py:61-67`) làm tông screentone lệch giữa các panel/trang; `preserve_tone` không được `run_chapter` truyền. Repo không có thư mục `fonts/` như SPEC mô tả, nên lettering rơi về DejaVu Bold hệ thống, cỡ chữ tối đa 26 trên trang 1600px — nhỏ và không phải font truyện tranh.
- **Th3.** Seed xác định chỉ theo `panel_id` (`comfy_client.py:432-437`): cùng `p01_01` ở mọi chương cùng seed; reroll cộng cố định 1009. Không dùng seed để giữ nhất quán nhân vật/bối cảnh liên panel.
- **Th4.** Pose bank 30 mẫu thiên về dialogue/action/intimate 2 người, không có pose nhóm 3+, trẻ em, chibi, đời thường đa dạng; hướng pose (đi sang phải…) không được lật theo RTL/trục hành động. `subjects`/aspect trong pose_index không được code kiểm tra khi gán.
- **Th5.** `primary_oc`/`oc_ref_id` được code hỗ trợ nhưng không có trong schema và không kiểm tra thuộc `characters` — có thể gắn ref của nhân vật không xuất hiện trong panel (`comfy_client.py:954-962`).
- **Th6.** Nēmu metadata có thể tràn/cắt ở panel nhỏ (chỉ dừng khi chạm đáy, không co chữ), badge thứ tự đọc tin tuyệt đối vào thứ tự `panels[]` do người viết (`pipeline_core.py:1285-1375`).

## 5. Điểm /10 + lý do + độ tin cậy

**Điểm logic nghiệp vụ: 5.0/10.**

Lý do: tầng "storyboard → render → ghép trang" có mô hình domain giàu, gate/hash, crop-anchor, regional/pose/OC và lettering hình học — đó là phần làm được thật và có tư duy manga rõ ràng (đáng ~7 cho riêng tầng này). Nhưng toàn trình "chương truyện → trang manga" bị kéo xuống bởi: khâu chuyển thể không có code (C1), validation không nối dây (C2), mặc định bỏ gate (C3), QA mặc định không kiểm tra nội dung (C4) và identity QA sai với panel đông người (C5), lettering có thể đảo thứ tự thoại/che mặt (C6). Nói cách khác hệ thống mạnh ở *kiểm soát quy trình quanh storyboard* nhưng yếu ở *đảm bảo đúng nghiệp vụ truyện/trang* — đúng chỗ người đọc cuối cảm nhận.

Độ tin cậy: **cao** về cấu trúc/logic tĩnh (đọc toàn văn các module lõi, đối chiếu grep nơi gọi hàm). **Không đánh giá** chất lượng ảnh render thật, độ giống nhân vật thực tế của IP-Adapter/ControlNet, hay VLM judge đúng/sai trên ảnh thật vì audit cấm chạy code/GPU; các nhận định về QA/adapter là suy luận từ logic code.

## 6. Giữ / bỏ / học gì (nếu làm lại từ lõi khác)

**Giữ (ý tưởng/domain model, viết lại cũng nên có):**

- Structured intent trong storyboard: beat/source_ref/scene/continuity/action/state/acting/environment/must_show/face_expected/anchor_boxes — đây là tài sản domain giá trị nhất.
- Hai gate duyệt (ý đồ trước GPU, draft trước refine) + hash tách nēmu/layout + SHA file nguồn + Story_State chỉ ghi khi accept.
- Crop giữ anchor, render size theo khung thật, regional prompt/OC cho panel 2 người, pose bank có metadata subjects.
- Bubble 4 loại + tail + polygon safe-box; QA unavailable = không pass; reroll có trần và chặn export khi thiếu/fail.

**Bỏ / đừng bê nguyên:**

- Stage `direct` làm mặc định và cờ tự-duyệt trong cùng lệnh; gate phải là đường mặc định, bypass phải ồn ào.
- Validation viết rồi không gọi; schema chỉ để test. Mọi luật trong SKILL phải hoặc thành code pre-flight, hoặc ghi rõ là hướng dẫn cho người.
- QA basic pixel làm cổng accept chương; identity "đúng 1 mặt" cho mọi panel.
- Bootstrap registry bằng regex nuốt mô tả tiếng Việt thành prompt tags; registry không cập nhật nhân vật mới.
- Ví dụ mẫu vi phạm luật; dữ liệu truyện thật/spoiler nằm trong repo code.

**Học / cần bổ sung khi làm lại:**

1. Code hoá khâu chương → beat → storyboard ít nhất ở mức kiểm chứng: coverage beat/dialogue gốc (mọi câu thoại trong chương xuất hiện đúng người nói, không bịa), source_ref đơn điệu, số trang/panel theo độ dài chương.
2. Pre-flight semantics đầy đủ và bắt buộc trước mọi stage: overlap/gutter, reading order hình học, speaker∈panel hoặc off-panel có cờ, pose subjects, registry tồn tại, layout khớp số panel, thoại ≤ giới hạn và vừa bubble ước lượng.
3. Lettering theo thứ tự đọc: sắp bubble theo RTL/LTR trong panel, tránh vùng mặt/anchor dialogue, không xoá tail lặng lẽ, báo lỗi khi tràn chữ; thêm Page QA sau ghép trang (thứ tự thoại, che mặt, tràn chữ) trước export.
4. Nhất quán nhân vật đa người: state/acting theo từng nhân vật, identity QA theo từng mặt khớp từng ref, adapter missing/bypass là lỗi chặn (hoặc cần xác nhận), registry cập nhật tăng dần khi có nhân vật mới và `default_outfit` tham gia prompt.
5. QA nội dung mặc định (không chỉ pixel) trước khi accept Story_State, và VLM prompt gồm đủ structured intent + so sánh liên panel trong cùng scene.
