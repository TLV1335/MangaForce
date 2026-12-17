# MangaForge · Điều tra bản thô Chương 1, trang 1

Cập nhật ngày 15/12/2026 · [Workplan Epic 2](../WORKPLAN.md) · [Bài học từ lần chạy](lessons.md) · [Đặc tả](../SPEC.md)

**Đề nghị giữ trang 1 ở bước duyệt bản thô.** Hai ô đầu đã thiếu hành động chính ngay trong PNG do Kaggle trả về. Ba ô sau còn vấn đề về nhận dạng nhân vật và chuyển cảnh. QA cơ bản cho qua cả năm. Đi nét lúc này có nguy cơ giữ lại một bố cục sai.

**Thử ở local, kiểm chứng và hoàn thiện trên Kaggle theo đợt ngắn.** AI soạn đầu vào, MangaForge gửi workflow cho ComfyUI tạo ảnh. Dùng ComfyUI trên máy để chỉnh prompt và đánh giá đầu ra nhiều vòng mà không tiêu giờ Kaggle. Để tiết kiệm token và kiểm tra đúng đường đi của dữ liệu, không dùng công cụ tạo ảnh trong chat hoặc hình minh họa tự vẽ thay cho kết quả của model.

Báo cáo dựa trên ảnh và thông số lưu từ lần chạy trước. Quy trình mới chưa được đo trên GPU local 6 GB hoặc kiểm chứng lại trên Kaggle. Chưa có lượt đọc độc lập để định lượng mức hiểu. Điểm 40/100 về truyền đạt và 80/100 về nét là nhận xét của tác giả ở lần xem trước.

## 1. Trang truyện bị đứt mạch ở đâu?

Đã xem riêng năm PNG đang được chọn, sau đó đối chiếu với `must_show`, vùng cần giữ và thứ tự RTL. Đường dẫn dưới đây tính từ `.mangaforge/out/chuong_1/`. Mỗi mã phiên bản được xác nhận bằng cách so từng byte của ảnh đang dùng với tệp trong `drafts/revisions/<panel_id>/`.

| Ô và phiên bản | Quan sát từ ảnh nguồn | Thông tin người đọc dễ bỏ lỡ | Điều kiện để giữ ô |
|---|---|---|---|
| `p01_01` · r04 | Ba cụm màn hình gần giống nhau, mỗi màn hình có một khuôn mặt. Không thấy rõ người ngồi ngoài màn hình. | Ai đang nhìn gì, vị trí người so với bàn và màn hình. | Một cảnh thống nhất. Phân biệt được người ngồi bên phải với nội dung bên trong màn hình bên trái. |
| `p01_02` · r04 | Một hình chữ nhật trắng chiếm gần hết ảnh. Không nhận ra bàn tay hoặc chuột. | Hành động nào kích hoạt sự kiện ở ô sau. Chữ tượng thanh có thể khiến người biết trước truyện tự đoán ra. | Khi ẩn chữ, nhìn ra ngón tay đang nhấn nút chuột trên mặt bàn. |
| `p01_03` · r03 | Thấy nhân vật mặc giáp trong một khung chữ nhật. Mép bàn và ánh sáng màn hình chưa đủ rõ để định vị. | Đây là cùng một người vừa thay đổi hay nhân vật khác xuất hiện trên màn hình? | Nhận ra cùng người qua ít nhất một đặc điểm và cùng phòng qua một mốc nhìn thấy được. Nêu được thay đổi vừa xảy ra. |
| `p01_04` · r04 | Dáng người rất nhỏ, gần trắng ở mép trái. Các mảng đen chéo chiếm phần lớn khung. | Đâu là ranh giới hai nơi, nhân vật đang đi theo hướng nào. | Người xem chỉ được bên xuất phát, bên đến và dấu hiệu nhân vật đang vượt qua ranh giới. |
| `p01_05` · r05 | Có hình người với cánh mở, tỷ lệ cơ thể thay đổi rõ so với ô 3. Thiếu các mốc mặt đất và đường chân trời. | Nhân vật đã tới đâu, cao đến mức nào và có còn là người ở ô trước không. | Giữ dấu hiệu nhận dạng, thấy được quan hệ trên–dưới giữa nhân vật và cảnh phía xa. |

**Ưu tiên sửa 1 → 2 → 3.** Nếu người đọc thấy ba màn hình, một hình trắng rồi một nhân vật mới, họ có thể hiểu cả ba ô là nội dung đang hiển thị trên máy tính. Đây là cách hiểu sai cần thử với người đọc. Ở đoạn 4 → 5, cần kiểm tra riêng việc đổi không gian. Chỉ sửa hai ô đầu vẫn chưa đủ để chốt cả trang.

## 2. Bằng chứng phân biệt lỗi tạo ảnh, lỗi dàn trang và lỗi QA

### 2.1. Workflow thực sự đã chạy

Đọc trường `prompt` trong metadata của từng PNG đang dùng. Cả năm ghi nhận cùng checkpoint `noobaiXLNAIXL_vPred10Version.safetensors`, đường nối từ `CheckpointLoaderSimple` qua `ModelSamplingDiscrete` với `v_prediction` và `zsnr=true`, qua `RescaleCFG` hệ số 0,7 đến `KSampler`. Cả năm dùng 12 bước, Euler, lịch normal, CFG 5, đầu vào `EmptyLatentImage` và không có FaceDetailer.

- **Đã xác nhận cấu hình V-prediction có mặt trên đường lấy mẫu.** Metadata cho biết tên checkpoint và cấu hình. Chưa có mã băm trọng số để kiểm chứng file trên máy Kaggle hoặc thí nghiệm để kết luận cấu hình này tối ưu.
- **Không ô nào có node ControlNet hay IP-Adapter trong workflow đã lưu.** Ô 1 và 4 có `pose_id` trong storyboard. [Client](../scripts/comfy_client.py) mặc định bỏ qua các adapter này khi nhận diện workflow V-pred và chưa có lựa chọn ghi đè. Lần chạy này không chứng minh đã khóa tư thế hoặc ngoại hình bằng ảnh tham chiếu.
- **Câu lệnh ô 2 đã nói rõ ngón tay và chuột.** Vì vậy lỗi ô này vẫn tồn tại ngay cả khi yêu cầu chính đã tới bộ mã hóa văn bản. Cần thử riêng tương phản, cách diễn đạt và độ phân giải. Không đủ căn cứ quy toàn bộ lỗi cho prompt bị thiếu hoặc cho số bước.

[ControlNet](https://arxiv.org/abs/2302.05543) mô tả cách điều khiển cấu trúc không gian. [IP-Adapter](https://arxiv.org/abs/2308.06721) bổ sung điều kiện từ ảnh vào mô hình. Hai nghiên cứu giúp chọn đúng biến thử. Khả năng tương thích với bộ trọng số đang có trên Kaggle vẫn cần kiểm chứng. Khi so sánh hai môi trường, dùng lại cùng tệp tham chiếu và bản đồ điều khiển.

### 2.2. Vì sao ô trống vẫn được tính đạt?

Tính lại `analyze_panel` trên năm tệp hiện hành cho kết quả trùng [mã QA](../scripts/auto_qa.py) và `qa_report.json` ở chế độ `basic`. Ô 2 có độ lệch chuẩn độ sáng 21,85 và tỷ lệ điểm sáng toàn ảnh 53,73%. Chỉ số toàn ảnh vẫn chịu ảnh hưởng của viền và nền.

Vùng `hand_on_mouse` là `[0.25, 0.35, 0.50, 0.50]` theo dạng trái, trên, rộng, cao. Trên ảnh 704 × 448, lấy phần nguyên các biên, đo độ sáng 8 bit tại `x ∈ [176,528)`, `y ∈ [156,380)`. Có **77.149 pixel mức 255 và 1.699 pixel mức 254**. Không có nét nào đủ tương phản để đọc động tác trong vùng này. Quan sát cả ảnh cũng không thấy động tác ở chỗ khác.

Đề xuất kiểm tra vùng theo mục đích. Vùng cần thấy vật thể mà gần như đồng màu phải bị gắn cờ. Vùng dành cho thoại hoặc khoảng trống có thể trắng hoàn toàn. Nếu vật thể nằm lệch vùng nhưng vẫn đọc rõ, sửa tọa độ và kiểm tra lại phép cắt trước khi yêu cầu vẽ lại. Một vùng có nhiều nét cũng chưa chứng minh được có đúng vật thể.

### 2.3. Reroll đã cải thiện điều gì?

| So sánh hai phiên bản | Độ lệch màu đo lại | Kết quả sau đổi seed |
|---|---|---|
| Ô 1 · r03 → r04 | 61,67 → 0,98 | Hết ám xanh mạnh nhưng cảnh bị lặp ba lần. |
| Ô 5 · r04 → r05 | 46,62 → 3,66 | Hết ám xanh mạnh nhưng vẫn thiếu mốc độ cao và địa điểm. |

Trong từng cặp, workflow lưu trong PNG giống nhau sau khi loại trường seed của sampler. Seed tăng 1.009. [Bộ điều phối](../scripts/run_chapter.py) thay phiên bản đang dùng khi thử lại và đánh giá bằng cùng chế độ QA. Cả hai lần đổi seed thành công về màu. Chưa có bằng chứng chúng cải thiện mạch kể.

Đề xuất lưu ứng viên riêng, so với phiên bản đang chọn theo thứ tự **đúng sự kiện → đúng quan hệ với ô trước → đủ chất lượng kỹ thuật**. Chỉ đổi seed khi giả thuyết là lỗi ngẫu nhiên. Nếu cùng một dấu hiệu quan trọng vẫn thiếu, chuyển sang sửa chỉ dẫn hoặc bố cục. Giữ giới hạn hai lần tự thử lại cho mỗi ô và dừng khi bộ đánh giá không sẵn sàng.

### 2.4. Ảnh đủ nét vẫn có thể bị cắt mất nội dung

Đo theo nhánh khung chữ nhật của [compositor](../scripts/manga_compositor.py), dùng kích thước trang 1600 × 2260 và lề 60 px. Tỷ lệ mất bằng 1 trừ diện tích khung chia cho diện tích ảnh sau phóng đồng tỷ lệ, trước viền và chữ. Đây là diện tích bị cắt, không phải phần trăm nội dung bị mất.

| Ô | Ảnh từ Kaggle | Sau phóng | Khung trên trang | Diện tích bị cắt |
|---|---|---|---|---|
| 1 | 896 × 384 | 1480 × 634 | 1480 × 470 | 25,9% |
| 2 | 704 × 448 | 655 × 417 | 621 × 417 | 5,2% |
| 3 | 832 × 448 | 828 × 446 | 828 × 417 | 6,5% |
| 4 | 896 × 384 | 1480 × 634 | 1480 × 460 | 27,4% |
| 5 | 832 × 384 | 1506 × 695 | 1480 × 695 | 1,7% |

Ô 1 và 4 yêu cầu giữ vùng cao 78% ảnh nguồn, tương đương khoảng 495 px sau phóng. Khung chỉ cao 470 và 460 px. **Không thể giữ trọn vùng dù dời điểm cắt.** Phải đổi tỷ lệ khung hoặc yêu cầu model bố trí chủ thể trong phần nhìn thấy được. Riêng ô 2, hành động đã vắng mặt trước khi cắt.

Hai sai khác có thể tái hiện bằng tính toán, không cần render.

- [Schema](../schemas/storyboard.schema.json) mô tả cả hai dạng `anchor_boxes` theo `x, y, w, h`. Với cùng số liệu ô 2, dạng đối tượng được đổi thành hai góc `(0.25, 0.35, 0.75, 0.85)`, còn dạng mảng được truyền thẳng thành `(0.25, 0.35, 0.50, 0.50)`. Trang hiện dùng dạng đối tượng. Cần thống nhất trước khi áp dụng cho trang khác.
- [Hàm tính khung](../scripts/pipeline_core.py) làm tròn, compositor lấy phần nguyên ở nhánh chữ nhật. Ví dụ ô 1 được tính cao 471 px lúc lập kế hoạch và 470 px lúc ghép. Chênh lệch này giải thích sai số nhỏ giữa hai phép đo. Phần cắt lớn đến từ tỷ lệ khác nhau.

## 3. Những chỗ quy trình hiện tại có thể báo thành công quá sớm

### 3.1. Ý đồ có trong JSON nhưng chưa chắc tới model ảnh

[Hàm `validate_prompt_detail`](../scripts/comfy_client.py) chấp nhận hành động và môi trường có cấu trúc. Hàm `build_panel_prompt` hiện ghép nhân vật, camera và `prompt_tags`, cộng các từ khóa phong cách. Nó không tự chuyển `action`, `environment`, `must_show` thành nội dung vẽ.

Đã thử trong bộ nhớ với một ví dụ trung tính. Đây là đầu vào của hai hàm kiểm tra, không phải một storyboard hoàn chỉnh.

```json
{
  "camera": "close-up",
  "characters": [],
  "prompt_tags": "",
  "action": {"actor": "student", "verb": "opens", "object": "book"},
  "environment": {"place": "library", "fixed_landmarks": ["shelves"]}
}
```

Kết quả kiểm tra trả danh sách lỗi rỗng. Prompt thu được chỉ có cỡ cảnh và phong cách, mất hành động mở sách, thư viện và kệ sách. Khi thay từng trường `action`, `environment`, `must_show` trên bản sao ô 1, mã Nēmu thay đổi nhưng prompt chính không đổi. Đây là lỗi có thể tái hiện của đường biên dịch. Ở trang đang xét, nhiều chi tiết đã được viết thủ công trong tag nên không thể quy mọi ô hỏng cho lỗi này.

**Yêu cầu sửa** · Dùng cùng một bộ dữ liệu để biên dịch và kiểm tra workflow cuối. Với từng dấu hiệu bắt buộc, ghi nó được thể hiện ở prompt chính, vùng điều kiện, ảnh tham chiếu hay chỉ dùng cho QA. Từ chối gửi khi thiếu dấu hiệu kể chuyện mà không có kênh nào mang nó. Phát hiện mâu thuẫn, chẳng hạn ô 4 yêu cầu phía phòng tối trong `must_show` nhưng prompt ghi cửa phòng sáng. Tránh nối nguyên các mã kỹ thuật vào câu lệnh rồi đếm số từ.

### 3.2. Nēmu đang đại diện cho kế hoạch nào?

| Nguồn tại thời điểm kiểm tra | Kết quả |
|---|---|
| `nemu/Nemu_1.html` và bốn bản ghi `runs/nemu-*/page_01.json` | Cùng tiền tố `d9ed32fc8698` |
| `approvals/page_01.json` | `nemu_hash` còn tiền tố cũ. `nemu_approval.nemu_sha256` và `approved_nemu_hash` là `c671929260c4` |
| `runs/draft-20261215T103251Z/page_01.json` | `c671929260c4` |
| Gọi `check_gate_a` và `check_gate_b` trên storyboard hiện hành | A hợp lệ theo code hiện tại. B chưa duyệt. |

Sai khác này cho thấy tệp xem trước và trạng thái duyệt có thể lệch nhau. Không thể suy ra người dùng đã xem nhầm. [Hàm duyệt A](../scripts/pipeline_core.py) ghi mã đã duyệt nhưng không đồng bộ khóa `nemu_hash` cũ. Nhánh draft có thể ghi nhận A mà không xuất lại bản xem trước. Hướng đọc ở gốc storyboard cũng chưa đi vào hai mã băm khi trang không có trường riêng. Đổi riêng RTL thành LTR trên bản sao đã cho cả hai mã giữ nguyên.

[Web Reviewer](../web/reviewer.html) gửi loại cổng và số trang khi duyệt. [Server](../scripts/reviewer_server.py) lấy bản hiện có trên đĩa. Nếu một cửa sổ khác vừa đổi phiên bản, hai bên chưa đối chiếu được nội dung đã xem. Gate B hiện kiểm lại từng PNG nguồn, một điểm cần giữ. Mã trang ghép có thể được lưu nhưng chưa được `check_gate_b` đối chiếu lại.

**Yêu cầu sửa** · Một mã cho kế hoạch đã chốt gồm hướng đọc hiệu lực, thứ tự, nội dung, hình học và lời. Một mã cho bản xem gồm mã kế hoạch, danh sách mã SHA-256 của các PNG theo thứ tự và mã của trang đã ghép. Trình duyệt gửi lại mã đang xem. Nếu bản hiện tại khác, yêu cầu tải lại, không ghi duyệt. Ghi rõ nguồn ảnh (local hoặc Kaggle) và cảnh báo khi bản xem trước đã cũ.

### 3.3. Các đường chạy chưa cùng tuân thủ một quy tắc

- [Bộ điều phối](../scripts/run_chapter.py) có kiểm tra nguồn ở nhánh `refine`. Tuy nhiên mặc định CLI là `direct`. Nhánh này có thể tạo ảnh cuối từ văn bản mà không dùng bản thô. [Client](../scripts/comfy_client.py) đặt `require_approval=False` mặc định và CLI độc lập không truyền cờ bật. Đây là rủi ro khi chạy sai lệnh, chưa có bằng chứng trang này đã được lên nét.
- Có thể vừa tạo lại draft vừa ghi duyệt B trong cùng một lần chạy. Khi có server, lần chạy đó có thể thay PNG người dùng vừa xem. Tách hành động **duyệt bản đang xem** khỏi hành động **tạo ảnh**. Duyệt phải tạo đúng 0 yêu cầu vẽ.
- Nên kiểm tra cùng một điều kiện trước khi đưa việc vào hàng đợi qua CLI, Reviewer và luồng tự thử lại. Bản hoàn thiện luôn cần B hợp lệ và phải dùng đúng PNG đã duyệt. Chỉ cho đổi phiên bản sau khi đối chiếu được ảnh và trạng thái.
- Nhật ký của lần draft gần nhất chỉ có `panel_id` và `seed_requested` cho mỗi ô. Ô 1 và 5 đã đổi seed. Khi ghi lại sau reroll, hai mục QA này còn thiếu `panel_id`. Lưu riêng từng lượt với phiên bản, seed thực, mã workflow đã gắn tham số, mã yêu cầu ComfyUI, mã ảnh đầu vào nếu có, mã ảnh trả về và lý do giữ hoặc loại. Tránh lưu token hay địa chỉ tunnel.

[Tài liệu API ComfyUI](https://docs.comfy.org/development/comfyui-server/comms_routes) mô tả cách truy vấn node, gửi việc, xem lịch sử theo mã yêu cầu và lấy ảnh. Ghi môi trường chạy cùng mã yêu cầu để truy đúng lượt xử lý trên local hoặc Kaggle. Metadata PNG hiện tại hữu ích để đối chiếu cấu hình nhưng riêng nó chưa xác nhận được máy nào đã thực thi.

### 3.4. QA chưa đo được mạch trang

[Chế độ full](../scripts/auto_qa.py) đối chiếu từng ảnh với thông tin kỳ vọng và có thể kèm ảnh OC. Lần chạy lưu trên đĩa dùng `basic`. Chưa có bằng chứng về kết quả VLM, InsightFace hoặc thời gian chạy trên RTX 4050 của dự án.

1. **Đọc không gợi ý.** Cho VLM local xem toàn trang với chữ ẩn, chỉ hướng dẫn thứ tự đọc. Yêu cầu mô tả điều thực sự thấy theo từng ô, điều gì đổi ở mỗi lần chuyển và chỗ chưa chắc. Không cung cấp tóm tắt, tên vật cần tìm hoặc đáp án ở lượt này. [Nghiên cứu POPE](https://arxiv.org/abs/2305.10355) ghi nhận từ gợi ý có thể ảnh hưởng đến việc mô hình báo thấy vật thể. Cần đo riêng với mô hình và tranh của dự án.
2. **Đối chiếu.** So lời kể với ý đồ đã chốt. Mỗi dấu hiệu nhận một trong bốn kết quả “thấy rõ”, “thấy khác”, “không đủ bằng chứng”, “chỉ biết nhờ chữ”. Ghi vị trí hoặc mô tả bằng chứng. Đối với từng cặp ô, kiểm tra ai còn ở đó, đồ vật nào còn ở đó, hành động nào gây ra kết quả tiếp theo và vị trí có thay đổi hợp lý không. Cách theo dõi này dựa trên [nghiên cứu về thay đổi tình huống qua các ô truyện](https://www.tandfonline.com/doi/full/10.1080/0163853X.2022.2106402).
3. **Kiểm tra nhận dạng đúng đối tượng.** Khi một mặt OC phải xuất hiện, ghi riêng tỷ lệ phát hiện được mặt và điểm giống nhau. Mốc 0,45 đang có trong code cần được kiểm chứng trên các cặp cùng người và khác người do Kaggle tạo, cả góc nghiêng và nét phác. Trường hợp thiếu mặt, mặt bị che và nhiều mặt cần phân biệt. Với `face_expected=false`, bỏ cả câu hỏi so mặt của VLM nếu có ref. Hiện logic bỏ InsightFace và logic thêm ref cho VLM nằm ở hai chỗ khác nhau.
4. **Kiểm tra sau ghép.** So cả PNG gốc, vùng nhìn thấy trong khung và bản có chữ. [Compositor](../scripts/manga_compositor.py) đã né SFX và bóng khác nhưng chưa đưa các vùng mặt, tay, vật thể vào danh sách cần né. Vị trí SFX còn được tính cố định gần góc dưới trái. Cần đọc `composition.sfx_zone`, tính lại vùng bảo vệ sau crop và báo xung đột khi không còn chỗ. Kiểm tra cả phần đuôi bóng. QA mất kết nối phải được ghi là chưa đánh giá, không dùng kết quả đó để tự vẽ lại.

## 4. Visual Nēmu · Thử ở local và duyệt bản thô Kaggle

Visual Nēmu dùng chính ảnh thô để xem biểu cảm, chuyển động, bố cục và chỗ đặt thoại theo [VIZ, Manga Creation 101](https://www.viz.com/blog/posts/manga-creation-101). Ở bước A, sơ đồ hiện có của `--stage nemu` giúp duyệt kế hoạch. Ở bước B, người dùng duyệt trang ghép từ đúng các PNG thô đã kiểm chứng trên Kaggle.

| Bước | Việc cần làm | Phiên GPU Kaggle |
|---|---|---|
| Duyệt A | Chốt mạch kể, thứ tự RTL, bố cục và lời. Nếu đổi ý đồ, trình lại phần thay đổi. | Tắt |
| Thử bản thô tại local | Gửi từng ô cho ComfyUI local, xem cả PNG gốc và trang ghép, sửa riêng ô lỗi. Lưu prompt thực tế, workflow, model, seed, kích thước, ảnh và kết quả QA của phương án đã chọn. | Tắt |
| Kiểm chứng bản thô | Chuẩn bị sẵn danh sách ô cần chạy. Gửi phương án đã chọn sang Kaggle, tải đủ ảnh và thông số về, kiểm tra tệp rồi dừng phiên GPU. | Bật theo đợt ngắn |
| Duyệt B | So bản Kaggle với bản local, ghép trang và chờ người dùng duyệt. Nếu chưa đạt, quay lại local rồi kiểm chứng lại các ô thay đổi. | Tắt trong lúc xem, sửa và chờ duyệt |
| Hoàn thiện | Sau khi người dùng duyệt B, kiểm tra SHA-256 từng nguồn. Chạy Img2Img từ chính PNG đã duyệt, tải kết quả về và dừng phiên. Rà trang tại local. | Bật theo đợt ngắn |

**Tiết kiệm quota** · Chỉ bật GPU khi đã chuẩn bị xong đầu vào. Kết thúc phiên GPU trên Kaggle sau khi kiểm tra đã tải đủ tệp. Đóng tunnel riêng lẻ không xác nhận phiên GPU đã dừng. Ghi thời gian từ lúc bật đến lúc dừng để tính cả khởi động và thời gian chờ.

### Đọc thử và xác nhận B

1. Xem toàn trang ở kích thước đọc thật, ẩn lời, SFX và nhãn mô tả. Chỉ cho biết hướng đọc. Hỏi người chưa đọc kịch bản “Bạn thấy chuyện gì vừa xảy ra?”. Ghi nguyên câu tự kể trước khi giải thích. [SILENT MANGA AUDITION](https://www.manga-audition.com/rules-guidelines/) là một tham khảo về kể chuyện qua hình. Việc ẩn cả chữ tượng thanh là lựa chọn riêng để thử trang này.
2. Hỏi tiếp “Bạn nhìn vào chi tiết nào để biết?” và “Đoạn nào phải đọc lại?”. Phân biệt điều họ không nhắc tới với điều họ hiểu sai. Ghi thứ tự họ tự thuật riêng với mức hiểu. [Cohn, Navigating Comics](https://www.frontiersin.org/journals/psychology/articles/10.3389/fpsyg.2013.00186/full) cho thấy bố cục có thể ảnh hưởng đến thứ tự đọc. Chọn đúng thứ tự chưa đo được hiểu nội dung.
3. Bật lại lời và SFX. Kiểm tra chữ bổ sung thông tin gì, có che điểm tiếp xúc hoặc thay đổi thứ tự nhìn không. Chấp nhận các chi tiết tác giả chủ ý kể bằng lời. Với động tác đã giao cho hình, nếu phải đọc chú thích mới hiểu thì ghi lại đúng ô cần sửa.
4. Nếu có thể, thử với 3–5 người chưa được gợi ý. Đây là vòng tìm lỗi. Nếu nhiều người cùng vấp một đoạn, ưu tiên sửa đoạn đó. Mọi kết quả máy hoặc người đọc đều là bằng chứng để người dùng quyết định B.

| Phiên bản trang | Người đọc / thiết bị | Thứ tự tự kể | Câu kể nguyên văn khi ẩn chữ | Chuyển cảnh đầu tiên bị hiểu khác | Khi bật chữ | Xử lý |
|---|---|---|---|---|---|---|
| … | … | … | … | … | … | … |

## 5. Thử trên máy 6 GB trước khi dùng giờ Kaggle

Kiểm tra máy có nhận GPU và ComfyUI local có chạy được một ô hay không. Lần kiểm tra trước, `nvidia-smi` chưa kết nối được driver. Ưu tiên cùng checkpoint NoobAI-XL và workflow trên hai máy nếu chạy ổn. Nếu phải dùng model nhẹ hơn, chỉ dùng kết quả local để chọn phương án đáng thử. Ghi rõ khác biệt cấu hình và đánh giá lại hành động, bố cục, tính liên tục trên model đích. Nếu local chưa chạy được, báo lỗi và giữ danh sách chờ, không tự chuyển sang Kaggle.

**AI 1 chạy và ghi kết quả theo [phiếu kiểm thử xưởng vẽ](TEST_XUONG_VE.md).** ComfyUI local đã chạy được trong đợt T05. Phần K1–K5 dưới đây lưu giả thuyết ban đầu. Không chạy lại các lượt này theo lịch cũ.

**Lý do đã chọn ô 2 làm thử nghiệm đầu tiên.** Mục tiêu cụ thể, không có yêu cầu so mặt, ảnh nguồn ban đầu thất bại rõ ràng và phép cắt nhỏ. Có thể phân biệt tác động của prompt với thay đổi kích thước mà không phải vẽ lại cả trang.

| Thử nghiệm | Chỉ thay một yếu tố trong mỗi phép so | Giữ cố định và ghi lại | Điều kiện chọn |
|---|---|---|---|
| K1 · Ô 2, độ tương phản | So chỉ dẫn hiện tại với bản bỏ mô tả ánh sáng trắng trên vật thể và nhấn ranh giới ngón tay, nút bấm, mặt bàn. | Cùng checkpoint, workflow, 704 × 448, 12 bước, cùng cặp seed cho cả hai nhánh. Lưu 4 ứng viên. | Khi ẩn chữ, nhận ra tay, chuột và động tác nhấn. Không chọn theo màu đơn thuần. |
| K2 · Ô 2, mức chi tiết | Nếu K1 chưa ổn định, so số bước trước, ví dụ 12 và 20. Sau đó mới so độ phân giải ở cùng tỷ lệ, ví dụ 704 × 448 và 1408 × 896 nếu đủ VRAM. | Dùng chỉ dẫn tốt hơn ở K1, cùng cặp seed và ghi thời gian, lỗi bộ nhớ, số ô đạt. | Chọn cấu hình nhẹ nhất vẫn đọc được tiếp xúc qua nhiều seed. Giữ kết quả chưa rõ nếu hai seed trái ngược. |
| K3 · Ô 1 và 4, hình học | Tính lại khung sao cho vùng cần giữ nằm trọn. Với mỗi ô, thử riêng thay tỷ lệ tạo ảnh hoặc thay tỷ lệ ô trên trang. | Đo trước phần bị cắt trên cả draft và refine. Khi chỉ đổi khung trang, dùng lại đúng ảnh nguồn. | Không mất phần bắt buộc sau ghép. Nếu ảnh nguồn vẫn lặp cảnh, thử riêng cách mô tả một góc máy đơn nhất. |
| K4 · Ô 1, 3, 4, 5, tính liên tục | Thử điều kiện tư thế và tham chiếu nhân vật ở hai phép so riêng. Chỉ thử IP-Adapter trên ô một người phù hợp. | Kiểm tra node thực sự nối vào sampler, cùng tệp tham chiếu, cùng cảnh và cùng cấu hình. | Có thể nhận ra cùng người và vị trí qua hai ô liền nhau. Nếu adapter không chạy được, ghi rõ chưa kiểm chứng. |
| K5 · Toàn trang | So bản ẩn và hiện chữ trên cùng ảnh. Xem riêng cặp 2 → 3 và 4 → 5. | Giữ nguyên phiên bản từng PNG, vị trí cắt và thứ tự RTL. | Đọc được nguyên nhân và kết quả, không mất mốc chuyển cảnh. Gửi người dùng duyệt B và dừng. |

[SDXL](https://arxiv.org/abs/2307.01952) được huấn luyện trên nhiều tỷ lệ ảnh. Điều này chưa xác lập kích thước tốt nhất cho checkpoint hiện tại. Các con số trên là biến thử. Hai seed giúp phát hiện kết quả tình cờ, chưa đủ để công bố tỷ lệ thành công. Khi đổi kích thước, cùng seed cũng không bảo đảm cùng bố cục. Cần so bằng tiêu chí nội dung và thời gian thực tế thay vì so từng pixel.

**Sau khi người dùng duyệt B**, kiểm tra một ô trước khi mở rộng. [Workflow refine](../workflows/manga_refine_api.json) dùng `ImageScale` cắt giữa trước `VAEEncode`. Khung rộng có thể bị cắt thêm khi ghép, khác vùng đã thấy ở B. Tính trước vùng còn lại qua cả hai lần biến đổi. Nếu mất điểm bắt buộc, sửa cách lấy khung trước khi chạy. Không cho FaceDetailer hoạt động trên ô đã xác định không cần mặt. Đối với ô cần mặt, kiểm tra cả node và model thực có trên worker.

Client hiện truyền cố định `denoise=0.5`. [Tài liệu Img2Img của ComfyUI](https://docs.comfy.org/tutorials/basic/image-to-image) giải thích tăng denoise thường khiến ảnh rời xa nguồn hơn. Nếu cần so 0,45 / 0,50 / 0,55, bổ sung tham số có ghi nhật ký trước. Chọn mức giữ được sự kiện và khoảng trống cho thoại, sau đó mới xét chất lượng nét. Nếu hình đã lệch ở bước phóng và cắt, thay denoise sẽ không khôi phục được phần đã mất.

## 6. Thứ tự sửa cho AI 1 và tiêu chí nghiệm thu

| Ưu tiên | Hạng mục | Cách chứng minh đã sửa |
|---|---|---|
| P0 | Chốt nguồn ảnh và cổng duyệt ở mọi lối chạy | Ảnh thử local được lưu riêng. Chỉ bản thô Kaggle đã trình người dùng mới được duyệt B. Đổi ảnh cùng tên, chọn nhầm phiên bản, thay hướng đọc hoặc duyệt từ tab cũ phải bị phát hiện. Không có B hợp lệ thì số lệnh hoàn thiện bằng 0. Duyệt không tự sinh lại ảnh. |
| P0 | Kiểm tra chỉ dẫn sau biên dịch | Ví dụ mở sách ở mục 3.1 phải truyền đủ hành động, vật thể và nơi chốn hoặc dừng trước khi gửi. Khi adapter không có trên đường chạy, hiển thị trạng thái đó. |
| P0 | Giữ chi tiết bắt buộc và tránh lọt ô trống | Hai dạng tọa độ cho cùng kết quả. Báo trước vùng không thể giữ ở ô 1 và 4. Ô 2 hiện tại phải được đưa ra xem lại, vùng trắng dành cho chữ vẫn được phép. |
| P1 | Đánh giá diễn biến và thứ tự đọc | Ghi bằng chứng từng ô và từng cặp chuyển cảnh. Chỉ số kỹ thuật, kết quả VLM, lượt đọc độc lập và quyết định của người dùng được lưu riêng. Thiếu dịch vụ QA không trở thành đạt. |
| P1 | Lưu và chọn phiên bản | Truy được từ trang đang xem tới đúng PNG, seed thực, môi trường, mã lượt ComfyUI và kết quả QA. Có thể giữ bản cũ khi ứng viên mới chỉ cải thiện màu. |
| P1 | Bảo toàn khi đi nét | Xác nhận nội dung tải lên trùng SHA-256 của nguồn B, không cắt mất chi tiết, so lại trang đã ghép. Nếu sửa bản thô, cần duyệt lại B. |

**Quyết định hiện tại** · Khoanh vùng lỗi theo phiếu kiểm thử trước khi chọn hạng mục P0 cần sửa. Chỉ chốt cả trang sau khi kiểm tra lại hai chuyển cảnh và nhận duyệt trực tiếp của người dùng.
