# Audit TT_AutoManga — Góc 2: Logic nghiệp vụ automation manga

- **Đối tượng:** `TT_AutoManga` tại `master@5f4bfb753e4239ac1d0711327002d7b6dbe59f95` (theo thông tin giao việc).
- **Phương pháp:** audit tĩnh, chỉ đọc text. Không chạy code/test/install/server, không git, không sửa repo. Không đọc MangaForce.
- **Điểm tổng góc domain logic: 6,0/10.** Độ tin cậy: **trung bình–cao** (đọc kỹ core backend + test liên quan; frontend chỉ rà soát điểm nối QC, không đánh giá UX/editor; không kiểm chứng hành vi runtime/model thật).

## 1. Phạm vi / file đã soi

Đọc kỹ:

- Storyboard/panel/prompt injection/plan/QC: `backend/api/agent.py`, `backend/core/openai_client.py`, `backend/core/config.py` (prompt mặc định), `backend/api/storyboard.py`, `backend/api/prompt.py`, `backend/prompting.py`, `backend/compositions.py`, `backend/appearance.py`, `backend/api/characters.py`.
- Assembly/layout/render: `backend/assembly.py`, `backend/composer_builtins.py`, `backend/api/layouts.py`, `backend/render/bubbles.py`, `backend/render/vtext.py`, `backend/render/renderer.py`, `backend/render/pagelayout.py`, `backend/render/export_service.py`.
- Test làm bằng chứng ý đồ/contract (không chạy): `backend/tests/test_assembly_reading_order.py`, `test_agent_p1_narrative.py`, `test_bible_injection.py`, cùng rà soát tên test trong `test_compositions.py`, `test_vtext.py`, `test_renderer.py`, `test_pagelayout.py`, `test_tagger.py`, `test_review_rework_20261115.py`.
- Rà soát toàn backend bằng grep cho `dialogue/speaker/bubbleType/tailPosition/reading/person_count/qc/bible/location`; kiểm tra điểm nối `qc_auto_run` ở frontend bằng grep.

Ngoài phạm vi: chất lượng ảnh của model/SwarmUI thật, UX editor, bảo mật/hạ tầng (góc khác), tính đúng của bản port frontend ngoài các điểm nối nêu dưới đây.

## 2. Lõi hoạt động thế nào

1. **Storyboard:** LLM nhận text + `detail_level` (1–5, tương ứng số scene gợi ý) + story bible dạng free-text trong system prompt; trả JSON array panel gồm `id/scene/characters/dialogue/shot/composition` (`backend/core/openai_client.py:102-124`). Có biến thể hai bước outline → expand (`:147-209`). Agent API validate tối thiểu, bỏ composition lạ, lưu panel vào project (`backend/api/agent.py:236-310`).
2. **Nhất quán khi sinh ảnh:** khi generate một panel, hệ thống tự chèn theo thứ tự **style → location → shot → composition → character blocks** vào prompt người dùng/agent viết (`backend/api/agent.py:443-482`). Character block tra theo tên (không phân biệt hoa/thường), project ghi đè thư viện global (`backend/prompting.py:35-54`); location tra theo `panel.location` (`backend/prompting.py:78-96`); composition là preset quan hệ/camera có bản tags/prose (`backend/compositions.py:20-154`). Bible chỉ vào tầng LLM (storyboard/enhance), cố ý không chèn vào tag stream (`backend/prompting.py:61-75`).
3. **Appearance/QC:** ảnh tham chiếu → draft appearance bằng WD14 tags hoặc vision LLM, mặc định chỉ trả draft chờ duyệt, không ghi đè lặng lẽ (`backend/api/characters.py:84-197`); WD14 còn cache `reference_tags` để QC so Jaccard với tag của ảnh panel đã sinh, liệt kê tag thiếu, ưu tiên hair/eye (`backend/api/agent.py:1575-1638`).
4. **Pagination/assembly:** `plan-pages` cắt panel theo số lượng/trang, splash đứng riêng, chọn template theo số slot (`backend/api/agent.py:1140-1211`). `build_page` deterministic (không LLM): điền slot theo reading order rtl/ltr, tách dialogue thành tối đa 3 bubble/panel, nhận diện speaker qua tiền tố `Tên：`, đặt bubble theo heuristic (`backend/assembly.py:52-139`).
5. **Render/export:** renderer Pillow vẽ ảnh cover-crop + clip tứ giác + bubble; bubble có speech/thought/whisper/shout/narration, text dọc CJK cột cân bằng, tự thu font để vừa hình bubble (`backend/render/bubbles.py:61-141,205-261`; `backend/render/vtext.py:69-105`). Export PDF/ZIP/PNG theo thứ tự list trang (`backend/render/export_service.py:44-126`).

## 3. Điểm mạnh

- **Tách tầng đúng hướng:** LLM chỉ viết storyboard/prompt; assembly deterministic, có `warnings` khi thiếu slot/panel/ảnh và cảnh báo “slot order trap” ở layout chéo thay vì tự đảo thứ tự (`backend/assembly.py:1-3,88-109,142-162`). Đây là xương sống đáng học nhất.
- **Reading order được coi trọng:** mặc định rtl, ltr tùy chọn, test contract rõ panel_1 vào slot phải (`backend/assembly.py:77-91`; `backend/tests/test_assembly_reading_order.py:32-68`). Template chéo dùng đường cắt trong tọa độ trang để gutter song song (`backend/render/pagelayout.py:1-6,82-110`), và một số template khai `fill_by_array` khi sort hình học sẽ phá ý đồ (`backend/composer_builtins.py:132-145,198-204`).
- **Injection minh bạch, kiểm chứng được:** thứ tự chèn cố định, dry-run trả đúng prompt cuối + danh sách phần đã chèn mà không gọi model (`backend/api/agent.py:443-482,490-512`). Bible không làm bẩn danbooru tags (`backend/prompting.py:61-64`) — quyết định domain đúng.
- **Character/location/style có thư viện tái dùng:** project override global, location block riêng, composition preset hai định dạng tags/prose cho hai họ model (`backend/prompting.py:35-96`; `backend/compositions.py:17-20,174-184`). Appearance draft-confirm + lọc rating/NSFW tag trước khi vào prompt block (`backend/appearance.py:13-28,61-77`; `backend/api/characters.py:178-197`) là guardrail tốt.
- **Lettering CJK làm nghiêm túc:** cột dọc phải→trái, cân bằng độ dài cột, map dấu câu sang dạng dọc, metric assembler/renderer dùng chung hằng số, fit-check dùng đúng layout sẽ vẽ và kiểm tra hình ellipse/star thật (`backend/render/vtext.py:1-20,69-105`; `backend/render/bubbles.py:171-234`). Close-up được thu bubble để đỡ che mặt (`backend/assembly.py:194-213,228-231`).
- **QC thuần đọc, phân biệt “skip” với “sạch”:** không sửa project/asset, panel không resolve được ảnh được báo riêng (`backend/api/agent.py:1577-1583,1607-1622`).

## 4. Điểm yếu / sai lầm

Mức: **Cao** = sai thứ tự truyện/mất nhất quán hàng loạt hoặc tính năng chính không chạy như hứa; **Trung bình** = giảm chất lượng rõ, cần sửa tay thường xuyên; **Thấp** = hardcode/thiếu tinh chỉnh.

### 4.1. Cao — Append storyboard đảo thứ tự truyện

`replace=false` được mô tả/test là “new panel appended”, nhưng code append **panel cũ vào sau panel mới** rồi lưu nguyên thứ tự đó: chương mới đứng trước chương cũ (`backend/api/agent.py:295-308`). Test hiện có chỉ assert cả hai scene tồn tại, không assert thứ tự (`backend/tests/test_bible_injection.py:92-103`) nên lỗi lọt. Đây là lỗi domain trực tiếp nhất: mọi workflow viết tiếp chương bằng append đều sai mạch đọc, plan-pages/export phía sau kế thừa sai thứ tự.

### 4.2. Cao — Schema storyboard quá nghèo, nhiều tính năng nhất quán không có đường vào

Panel LLM chỉ có `scene/characters/dialogue/shot/composition` (`backend/core/openai_client.py:114-122,191-198`; prompt mặc định `backend/core/config.py:31`). Hệ quả dây chuyền:

- **Không có `location`** trong schema/prompt, trong khi location injection chỉ chạy khi panel có `location` khớp thư viện (`backend/prompting.py:90-96`). Storyboard tự động gần như không bao giờ kích hoạt location consistency; chỉ agent/người sửa tay mới có.
- **Không có speaker/bubble type có cấu trúc:** dialogue là một chuỗi; speaker chỉ nhận qua quy ước `Tên：台词` ở assembly (`backend/assembly.py:11-24`), nhưng prompt storyboard không hề yêu cầu định dạng đó. Narration/thought/whisper/SFX cũng không có trường nào để LLM khai.
- **Không có trạng thái liên tục:** không emotion/action tách khỏi scene, không thời gian, trang phục thay đổi, đạo cụ, hướng nhìn/trục 180°, vị trí nhân vật trái/phải, page-break/beat. Bible free-text (`backend/api/agent.py:976-988`) là nơi duy nhất chứa các thứ này, và storyboard LLM cũng không được cấp danh sách tên nhân vật/location/style chuẩn của project — nó tự bịa biến thể tên, trong khi tra block là khớp tên gần như tuyệt đối (chỉ trim + lower) và **im lặng bỏ qua** tên không khớp (`backend/prompting.py:46-54,90-96`). Không alias/ID nhân vật, không warning “nhân vật X không có block”.
- Outline còn nghèo hơn (`scene+characters`, `backend/core/openai_client.py:160-164`) và expand không nhận lại text gốc: thoại/chi tiết gốc bị thay bằng nội dung LLM tự chế từ một câu tóm tắt (`:188-199`). Số panel expand cũng không được kiểm tra bằng số outline dù prompt nói “exactly one”.

### 4.3. Cao — Validate panel/LLM output lỏng, lỗi im lặng hoặc đổ cả mẻ

`_validate_panels` chỉ kiểm tra trùng id, `scene` không rỗng, `shot` thuộc enum, `composition` tồn tại (`backend/api/agent.py:77-98`). Không kiểm tra kiểu `characters/dialogue/location`, độ dài thoại, số panel so với `detail_level`, nhân vật có trong thư viện hay không. JSON LLM được bóc bằng regex tham lam `\[[\s\S]*\]` rồi `json.loads`, không schema-validate từng phần tử (`backend/core/openai_client.py:137-145,206-209`): phần tử không phải dict sẽ làm vòng lặp composition ở `backend/api/agent.py:290-293` vỡ kiểu 500 thay vì 502/400 có kiểm soát; `scene` không phải string cũng vỡ ở `.strip()` (`:86`). Ngược lại, `shot` LLM bịa một giá trị là **đổ toàn bộ storyboard** ở validate, trong khi `composition` bịa chỉ bị bỏ field (`:288-293` vs `:89-92`) — chính sách sanitize không nhất quán. `detail_level` ngoài 1–5 lặng lẽ rơi về mức 3 (`backend/core/openai_client.py:112,158`).

### 4.4. Cao — Bubble hai người nói: tail trái/phải không được vẽ

Assembly gán `tailPosition=left/right` cho hai speaker để phân biệt (`backend/assembly.py:127-135`), nhưng renderer server chỉ vẽ tail `top/bottom`; `left/right` “draw nothing” (`backend/render/bubbles.py:8-10,130-139`). Kết quả export/preview server: bubble của cả hai người **mất tail**, đúng lúc cần chỉ người nói nhất. Test chỉ assert hai giá trị khác nhau, không assert hình vẽ (`backend/tests/test_agent_p1_narrative.py:88-94`). Thêm nữa, “người nói đầu = left” là hardcode không theo vị trí nhân vật trong ảnh hay reading direction.

### 4.5. Trung bình–Cao — Pagination và chọn template chỉ đếm panel, splash không hề “splash”

`plan-pages` cắt máy móc theo `panels_per_page`, chỉ ngoại lệ splash; không xét đổi cảnh/location, lượng thoại, tầm quan trọng beat, page-turn/cliffhanger, tỉ lệ khung hình ảnh đã sinh (`backend/api/agent.py:1163-1194`). Template chọn thuần theo số slot (`:1140-1150`): 1 panel (kể cả splash solo) → `hero-splash`, nhưng template đó có **5 slot** và slot đầu theo rtl là ô nhỏ 30×30 ở trên-phải, không phải ô hero 64×64 (`backend/composer_builtins.py:76-80`; sort ở `backend/assembly.py:88-91`). Tức panel splash được hứa “solo page” nhưng thực tế nằm trong ô nhỏ, 4 slot trống. 7 panel bị đẩy lên `manga-8` lưới 4+4. `only_with_image=true` (mặc định) lặng lẽ bỏ panel chưa có ảnh khỏi kế hoạch — mất beat truyện mà plan không cảnh báo (`backend/api/agent.py:1172-1173`). `apply=true` luôn append trang mới, chạy lại là nhân đôi cả chương, không idempotent/replace (`:1196-1210`).

### 4.6. Trung bình–Cao — Đặt bubble không theo reading order, không tránh va chạm/mặt, có lỗi đơn vị %/px

- Vị trí bubble: `x` lệch theo `seq%2`, `y` xếp chồng, clamp vào trang; không phụ thuộc rtl/ltr (bubble đầu tiên lẽ ra ở trên-phải với rtl), không biết vị trí mặt/người nói, không kiểm tra bubble chồng bubble/panel kề (`backend/assembly.py:232-235`). Clamp có thể kéo bubble sang panel khác hoặc chồng lên bubble trước mà `warnings` không báo gì.
- Lỗi đơn vị: `fw/fh` là phần trăm trang nhưng công thức nhân thẳng với `page["width"]/height` (px) mà không chia 100 (`backend/assembly.py:209-210,216`). Trần “close-up tối đa nửa chiều cao slot” vì thế gần như không bao giờ chạm; chiều cao bubble chỉ bị chặn bởi trần cứng 40% trang (`:231`), có thể cao gấp đôi slot thấp. Ngang thì luôn chạm trần 30% chiều rộng trang trước khi xét slot.
- Tách thoại tối đa 3 bubble, phần thừa dồn hết vào bubble cuối (`backend/assembly.py:27-41`); chỉ tách theo `。！？!?…` và xuống dòng — thoại tiếng Anh dài không có dấu `!/?` thành một bubble khổng lồ, rồi renderer thu font tới sàn 55% và **clip lặng lẽ** nếu vẫn không vừa, không warning ngược về assembly (`backend/render/bubbles.py:205-234,249-261`).
- Mặc định `vertical=true` bất kể ngôn ngữ/reading (`backend/assembly.py:192`): thoại Latin/Việt bị xếp dọc từng ký tự nếu caller không nhớ tắt. Không có phát hiện ngôn ngữ.
- `classify_bubble` luôn trả `speech` (`backend/assembly.py:44-49`): narration/thought/whisper/shout mà renderer hỗ trợ không bao giờ được auto-assembly dùng; narration thành ellipse có tail như lời thoại. Đây là lựa chọn có chủ đích để tránh lạm dụng, nhưng cái giá là mất hẳn ngữ pháp truyện tranh ở đường tự động.
- Speaker chỉ gắn cho câu chứa tiền tố; các câu tiếp theo cùng lượt thoại mất attribution (`backend/assembly.py:118-135`).

### 4.7. Trung bình — Nhất quán nhân vật/style chỉ là nối chuỗi prompt, dễ tự mâu thuẫn

- Không kiểm tra `composition.person_count` với số nhân vật của panel: preset solo chèn `solo` cho panel 3 người, duo chèn `2others` cho panel 1 hoặc 4 người (`backend/compositions.py:20-154`; injection `backend/api/agent.py:471-479` không hề so khớp). `crowd-focus` khai `person_count=1` nhưng tags là `solo, crowd` tự mâu thuẫn (`backend/compositions.py:147-150`).
- Style/character/location mỗi thứ một chuỗi duy nhất, không có bản tags/prose riêng (chỉ composition và shot có hai bản). Block WD14 dạng tags bị chèn vào prompt prose và ngược lại; `prompt_format` không khai thì mặc định coi là danbooru bất kể model (`backend/api/agent.py:453-482,645-648`). Không dedup, không giải quyết xung đột (scene nói trang phục mới vs character block khóa trang phục cũ; scene nói solo vs composition duo), không negative prompt tự động chống thêm người/chữ/bubble vẽ trong ảnh.
- Không có khóa danh tính bằng ảnh: không reference-image/IP-Adapter/LoRA theo nhân vật/seed theo nhân vật trong đường generate chính; nhất quán dựa hoàn toàn vào text block + QC hậu kiểm. Appearance vision còn khóa cả clothing vào block (`backend/appearance.py:30-38`), nên đổi trang phục theo chương dễ bị block kéo ngược.

### 4.8. Trung bình — QC đo sai thứ cần đo, và bỏ sót đúng nhóm cần QC

- `reference_tags` là top-30 general tag của ảnh tham chiếu, không lọc theo thuộc tính danh tính: pose/bối cảnh/trang phục/đồ vật đều vào chuẩn so sánh (`backend/appearance.py:49-68`). Jaccard với **toàn bộ** tag của panel (`backend/api/agent.py:1624-1636`) khiến panel đúng nhân vật nhưng khác cảnh/pose vẫn điểm thấp; không có ngưỡng pass/fail, không báo tag sai/thừa (tóc sai màu chỉ hiện gián tiếp qua “missing”), không đếm số người/mặt/tay/chữ trong ảnh/thoại/bubble/layout.
- Panel nhiều nhân vật: cùng một bộ tag toàn ảnh được so với từng nhân vật, tag của người này “đỡ” cho người kia, không gán được thuộc tính cho từng mặt (`backend/api/agent.py:1625-1636`).
- QC chỉ đọc `reference_tags` của thư viện **global** (`backend/api/agent.py:1590-1595`), bỏ qua character cấp project — đúng nhóm ghi đè prompt khi generate (`backend/prompting.py:35-43`). Nhân vật chỉ có ở project, hoặc không có `reference_tags`, bị bỏ qua lặng lẽ (không vào `skipped`); `panels_checked` đếm panel nhưng reports theo nhân vật nên tỉ lệ bao phủ khó đọc. Model tagger hardcode trong response (`:1637-1638`).

### 4.9. Trung bình — Reading order hình học còn mong manh ở layout hero/legacy

Sort theo `round(y/5)` rồi x (`backend/assembly.py:8-9,88-91`) đúng cho lưới thường nhưng sai ý đồ ở template hero: ví dụ `hero-br-4` ô hero dưới-phải được điền thứ 3/4 theo rtl, ô nhỏ dưới-trái thành panel cuối — cao trào không nằm cuối trang (`backend/composer_builtins.py:66-69`). Nhãn slot `1..n` trong template không phải thứ tự đọc và không được dùng, trừ nhóm `fill_by_array`; nhóm đó lại **bỏ qua hoàn toàn** tham số `reading` (rtl/ltr cho kết quả như nhau, không warning) (`backend/assembly.py:82-91`). Panel trùng id trong `panel_ids`, panel chưa có ảnh vẫn được gắn bubble lơ lửng trên slot trống — đều không warning (`:100-138`). Ảnh vào slot bị cover-crop giữa khung, không focal-point/mặt (`backend/render/renderer.py:95-118`), và khâu generate không biết tỉ lệ slot đích nên crop mất đầu/mặt là rủi ro hệ thống, không phải lỗi lẻ.

### 4.10. Thấp — Hardcode và giới hạn còn lại

- Shot chỉ 5 loại, mô tả shot/composition prose hardcode tiếng Trung, SFX preset zh/ja/en (`backend/api/agent.py:635-643,1284-1302`); trang mặc định 600×900, bubble font 14/pad 10/trần 40% (`backend/assembly.py:189-231`). Hợp với manga CJK dọc, nhưng là giả định ngôn ngữ/thị trường baked-in.
- Bible append không dedup, không giới hạn độ dài/token, chèn nguyên văn mỗi lần storyboard/enhance (`backend/api/agent.py:983-1007`; `backend/prompting.py:67-75`): bible dài dần theo chương sẽ đội chi phí và loãng chỉ dẫn, không có tóm tắt/xoay vòng.
- Export tin thứ tự list `composerPages`, không sort theo field `order` (`backend/render/export_service.py:44-56`); nếu dữ liệu lệch list/order (sửa tay, rebuild, cover) thì thứ tự xuất lặng lẽ theo list.

## 5. Điểm và lý do

| Hạng mục | Điểm | Lý do ngắn |
|---|---:|---|
| Storyboard/panel schema | 4,5/10 | Hai bước outline là ý hay, nhưng schema nghèo, thiếu location/speaker/state, validate lỏng, append đảo thứ tự. |
| Nhất quán nhân vật/style/location/bible | 5,5/10 | Injection + thư viện + draft-confirm tốt; nhưng khớp tên mong manh, không khóa ảnh, tự mâu thuẫn person_count/format. |
| Dialogue/bubble/lettering | 6,5/10 | Text dọc + fit hình bubble xuất sắc; nhưng tail hai người mất khi render, đặt bubble mù vị trí, luôn speech, lỗi %/px. |
| Layout/reading order/assembly | 7,0/10 | Deterministic, rtl, template chéo/gutter tốt; pagination đếm panel và splash-solo sai thực tế kéo xuống. |
| QC | 4,5/10 | Thuần đọc và minh bạch skip, nhưng Jaccard tag toàn ảnh đo lệch, bỏ project character, không ngưỡng/kết luận. |
| **Tổng** | **6,0/10** | Nửa sau pipeline (assembly/render) chín hơn hẳn nửa đầu (storyboard/consistency/QC). Dùng được với agent/người sửa tay ở giữa; chưa đáng tin như automation khép kín. |

Độ tin cậy **trung bình–cao**: các lỗi Cao đều truy được bằng đọc code/test tĩnh (append, tail, schema thiếu location, hero-splash 5 slot). Chưa kiểm chứng: hành vi frontend editor có bù các lỗi trên không, chất lượng prompt trên model thật, và mức độ người dùng thực tế đi đường agent hay sửa tay.

## 6. Đáng học / không nên học

**Đáng học:**

1. Assembly deterministic tách khỏi LLM, có warnings + dry-run prompt/plan trước khi tốn chi phí sinh ảnh.
2. Thứ tự injection cố định style → location → shot → composition → character; bible chỉ vào tầng LLM, không vào tag stream.
3. Draft-confirm cho appearance trích từ ảnh; lọc rating/NSFW khỏi prompt block; project override thư viện global.
4. Lettering: metric dùng chung assembler/renderer, cột dọc cân bằng, fit-check theo hình bubble thật, close-up thu bubble.
5. Template chéo bằng đường cắt tọa độ trang (gutter song song), `fill_by_array` khai báo tường minh khi hình học không suy ra được thứ tự, cảnh báo slot-order trap thay vì tự sửa.
6. QC thuần đọc, phân biệt skip/lỗi/sạch trong report.

**Không nên học / phải làm khác:**

1. Panel schema tối thiểu + dialogue một chuỗi: cần speaker/bubble-type/location/state có cấu trúc ngay từ storyboard, kèm danh sách nhân vật/location chuẩn cấp cho LLM và alias/ID thay khớp tên.
2. Validate “chỉ scene không rỗng” và sanitize tùy tiện theo field; cần schema-validate output LLM, warning cho nhân vật/location không khớp, kiểm tra person_count và độ dài thoại.
3. Pagination đếm panel + template theo số slot; cần xét beat/đổi cảnh/lượng thoại/tỉ lệ khung, và splash phải thật sự chiếm trang.
4. Đặt bubble theo seq%2 + clamp mù; cần reading-direction, tránh mặt/bubble khác, warning khi tràn/clip, và test render thật cho tail (không chỉ assert giá trị enum).
5. QC Jaccard trên tag toàn ảnh làm thước nhất quán; cần thuộc tính danh tính tách khỏi pose/cảnh, gán theo từng nhân vật/mặt, ngưỡng kết luận, và bao phủ cả character cấp project.
6. Test chỉ assert “có mặt/khác nhau” cho hành vi thứ tự/hình vẽ — chính các test đó để lọt lỗi append đảo chương và tail không vẽ.
