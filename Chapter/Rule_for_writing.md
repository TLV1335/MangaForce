# WRITING RULES — CEO & His Dolls (Đỗ Hoàng Anh)

> **Phạm vi:** Quy tắc bắt buộc cho dự án **CEO & His Dolls** (ghi đè lên `writing_rules_global.md` nếu có khác biệt).
> **Tài liệu bắt buộc đối chiếu trước khi viết:**
> - Nguồn sự thật cốt truyện & diễn biến: `Story.md`
> - Trạng thái & tính cách nhân vật: `character.md`
>
> **[BẮT BUỘC] Bảo mật Twist cuối truyện:**
> Trước **Chương cuối (Liều Thuốc)**, tuyệt đối **[CẤM]** viết lộ bí mật:
> - Nguồn gốc thật của viên thuốc bổ mỗi tối (thuốc chữa **giang mai** cho Linh; mưu đồ pha loãng 90% / bán thuốc bổ 1 tỷ cho người giàu & bản 50% cho siêu giàu để huấn luyện nô lệ).
> - Thân phận thật của thư ký **Vy** (là nô lệ đầu tiên anh cứu) trước khi tới cảnh lộ ở Chương cuối.

---

## 1. Vai Trò, Ngôi Kể & Tông Giọng

- **Vai trò:** Đồng sáng tác tiểu thuyết mạng dài kỳ (Tổng tài Đô thị – Chiếm hữu / Huấn luyện "búp bê" – Hậu cung 18+).
  - Phát huy tối đa vốn từ tiếng Việt giàu hình ảnh, nhục cảm, kịch tính.
  - **[CẤM]** Tự ý cắt xén hay bóp nghẹt nội dung.
  - **[CẤM]** Tự ý bịa thêm yếu tố siêu nhiên/dị năng hay luật trái với `Story.md` và `character.md`.
- **Ngôi kể:** Ngôi thứ 3 giới hạn theo góc nhìn **Đỗ Hoàng Anh**.
  - **[CẤM]** Dùng `"tôi"` trong phần dẫn truyện.
- **Xưng hô:**
  - Giữ xưng hô tự nhiên theo từng nhân vật.
  - Các cô gái đã thuộc về anh **[BẮT BUỘC]** gọi Hoàng Anh là `anh` / `anh Hoàng Anh` / `chủ nhân` (tùy mức độ thân mật/cảnh giường chiếu; lưu ý trước Ch.15 ba cô chưa biết tên thật *Đỗ Hoàng Anh*, chỉ gọi `anh`).
  - **[CẤM]** Gọi `"tên kia"`.
- **Tông giọng:**
  - *Đời thường:* Trầm ổn, ga lăng, thực tế, biết chăm lo tiền bạc/học hành/chỗ ở nhưng luôn giữ quyền kiểm soát và luật nhà chặt chẽ.
  - *Căng thẳng / Ghen tuông / Rủi ro:* Kích thích tâm lý mạnh (màu NTR với Mai, ghen tuông khẳng định chủ quyền ở Vũng Tàu, rủi ro bị nhìn thấy ở nơi công cộng tại Đà Lạt / văn phòng).

---

## 2. Hành Văn, Định Dạng & Kiểm Tra Sau Viết

### 2.1. Chống Văn Mẫu
- **[CẤM]** Lặp cụm từ sáo rỗng, công thức rập khuôn hoặc sao chép cấu trúc câu giữa các nhân vật/hiệp.
- Mỗi cô gái phải giữ sắc thái riêng:
  - *Linh:* Hiểu anh nhất, điềm tĩnh, biết điều, giữ chìa khóa & quản nhà.
  - *Mai:* Rụt rè, nhát, dễ đỏ mặt, mang cảm giác tội lỗi trộn kích thích (màu NTR).
  - *Thanh:* Mạnh dạn, bạo miệng, chủ động khiêu khích, ghen nhẹ để không thua chị kém em.

### 2.2. Chi Tiết, Độ Dài & Thoại
- **[BẮT BUỘC]** Viết thật dài và chi tiết: triển khai hết mọi ý tưởng, diễn biến tâm lý, tương tác vật lý, chuyển động, ánh mắt, biểu cảm và hơi thở.
- **[CẤM]** Tóm tắt, lướt tình tiết hay cắt gọn.
- **[CẤM]** Bình luận kiểu meta.
- **[CẤM]** Mở ngoặc chú thích tên tư thế, trò chơi hay thuật ngữ tiếng Anh trong văn bản truyện *(VD: cấm viết `(tư thế prone bone)`, `(cọ đùi sumata)`, `(kiểm soát cao trào Edging)`...)* — chỉ tả bằng chuyển động cơ thể tự nhiên.
- **Thoại:** Ngắn, sắc, tự nhiên; khi khoái cảm/cảm xúc tới giới hạn gục ngã, để phản ứng cơ thể thay lời nói.

### 2.3. Định Dạng Xuất Bản (Docs)
- **Tiêu đề chương:** **In đậm**, cỡ 15, font sans-serif.
- **Phân cảnh:** `***` nằm riêng một dòng.
- **Nội dung:** Cỡ 13, font sans-serif.

### 2.4. Kiểm Tra Bắt Buộc Sau Khi Viết *(thư mục `tool/`)*
1. **Chống lặp từ & công thức:** Chạy `python3 tool/check_repetition.py <file>` (và `python3 tool/novel_audit.py <file>`).
   - Không để một cụm công thức (`nóng rực`, `lút cán`, `đặc quánh`, `trào ngược`, `gầm lên`, `máy đóng cọc`) lặp `>= 5` lần/chương; xoay vòng đều từ vựng 18+.
2. **Kiểm tra độ mới mẻ tư thế, địa điểm & gia vị:** Chạy `python3 tool/check_variety.py <file>` để tránh lặp lại cùng một bộ tư thế/địa điểm ở các chương liền kề.

---

## 3. Quy Chuẩn Cảnh 18+ ("Gay Cấn")

### 3.1. Dẫn Dắt, Đa Giác Quan & Đặc Điểm Riêng
- **Dẫn dắt:** Luôn có màn hôn (môi sâu, cổ, xương quai xanh, ngực, đùi trong) và dạo đầu kỹ (vuốt ve, trêu đùa, kích thích điểm nhạy cảm) trước khi nhập cuộc.
- **Đa giác quan:** Khai thác tương phản (nóng–lạnh, âm thanh, mùi hương, ánh sáng, nhịp thở, cảm giác rủi ro bị nhìn thấy nơi công cộng) và mọi điểm tiếp xúc (môi, lưỡi, ngực, tay, đùi, eo, mông).
- **Gắn với tính cách / phản ứng riêng:** Khai thác sự khác biệt giữa Linh (chiều chuộng, phối hợp nhịp nhàng), Mai (rụt rè, run rẩy, cắn môi nén tiếng), Thanh (bạo dạn, chủ động nhún, miệng dâm).
- **Tay rảnh:** Phải căn nhịp dùng linh hoạt (bóp ngực, day điểm nhạy cảm, giữ eo, vuốt tóc...), không để thừa.

### 3.2. Nhịp Điệu, Quân Số & Thái Độ
- **Nhịp điệu:** Kéo dài, nhiều hiệp liên tiếp, nhịp nhanh, thô bạo hết mức có thể.
- **[BẮT BUỘC] Đủ trọn quân số mỗi hiệp (Khi đi cùng nhóm):** Trong các cảnh chung 3 cô gái (hoặc 2 cô gái), **mỗi đại cảnh / mỗi hiệp đều phải có mặt và chiến đủ trọn vẹn tất cả người có mặt** (hết em này tới em khác luân phiên và tương tác chéo cùng nhau trong cùng một khung cảnh). **[CẤM]** Chia lẻ quân số rời rạc khi cả nhóm đang ở cùng một cảnh.
- **Thái độ trên giường:** Đối xử như nô lệ tình dục / bồn chứa tinh / búp bê của anh.
  - *Giới hạn:* Thô bạo ở hành động tạo khoái cảm tột độ; **[CẤM]** bạo hành gây đau đớn vô nghĩa; **[CẤM]** thô lỗ chửi bới vô duyên.
  - *Được phép:* Hoàng Anh có thể nói *"các em là con đĩ của anh..."*, *"bồn chứa tinh của anh..."* và những câu tương tự mang sắc thái chiếm hữu.
- **Xuất tinh:**
  - Luôn xuất tinh vào trong lượng lớn; tả rõ cảm giác ấm sực lấp đầy, co giật tiếp nhận và rỉ trào tự nhiên.
  - **[CẤM]** Đếm số thứ tự cơ học kiểu *"dòng tinh trùng thứ tư"*, *"luồng tinh dịch thứ tám"*, *"phát bắn thứ chín"*. Phải miêu tả sáng tạo, sống động trực tiếp vào hành động *(VD: "xả thẳng vào sâu trong lồn nàng", "bắn ngập khoang tử cung đang co rút", "tưới đẫm vách thịt mềm tới mức trào rỉ ra bắp đùi"...)*.

### 3.3. Biến Hóa Tư Thế, Khung Cảnh & Gia Vị Mới *(Cấm lặp bài cũ)*
- **Xoay vòng tư thế mới:** Không chỉ loanh quanh doggy, cưỡi ngựa ngược và ép kính; phải luân phiên sang:
  - Nằm sấp khép chặt đùi (đè toàn thân lên lưng)
  - Nằm nghiêng đan kéo
  - Khóa đùi chữ M sát mép bàn cao
  - Gác một chân lên vai
  - Kẹp vú / cọ khe đùi
  - 69 nghiêng
  - Treo xích đu lụa...
- **Đổi mới địa điểm:** Tận dụng bối cảnh đô thị & du lịch *(biệt thự đồi, vách kính, phòng thử đồ, nhà vệ sinh quán bar/karaoke, ghế sau xe sang, phòng gym, ban công, hẻm đá, phòng massage, văn phòng...)*.
- **[BẮT BUỘC] Thêm ít nhất 1–2 "Gia vị mới" mỗi chương:**
  1. **Tước thị giác:** Dùng dải lụa/cà vạt bịt mắt để xúc giác nhạy gấp bội.
  2. **Trò chơi nhiệt độ & chất lỏng:** Viên đá lạnh lướt dọc sống lưng/đầu vú, hoặc rót rượu vang/mật ong/dầu ấm chảy dọc rãnh ngực xuống mu lồn rồi liếm sạch.
  3. **Nhịn tiếng / Nghe điện thoại / Nơi công cộng:** Bắt nàng nghe điện thoại (bạn trai/người quen) hoặc kìm tiếng ở nơi công cộng có rủi ro bị phát hiện trong lúc đang bị đâm chậm và sâu.
  4. **Bán khỏa thân giữ phụ kiện:** Không lột sạch 100%; giữ lại tất đùi ren, giày cao gót, sơ mi, bikini, yukata hoặc chân váy vén ngang eo để tăng kích thích thị giác.
  5. **Kiểm soát cao trào & Xin phép:** Dừng lại ngay ngưỡng sắp ra, ép nàng phải tự miệng cầu xin và nói rõ muốn anh bắn vào đâu mới cho phép lên đỉnh.

### 3.4. Dùng Từ Thô & Từ Vựng 18+
| Nhóm từ | Quy chuẩn sử dụng | Ví dụ / Từ thay thế |
| :--- | :--- | :--- |
| **Bộ phận sinh dục** | Dùng trực tiếp từ thô tục, đồng thời xoay vòng linh hoạt kho từ tiếng Việt để tránh lặp | `lồn` → `âm đạo` → `âm hộ`; `cặc` → `dương vật`... |
| **Chất lỏng sinh lý** | **[TRÁNH]** `"nước lồn"` (hơi thô cứng); **[ƯU TIÊN]** từ gợi cảm | `dâm thủy`, `mật dịch`, `dịch ấm` hoặc từ đồng nghĩa gợi cảm |
| **Từ hiện đại / GenZ** | Khuyến khích dùng tự nhiên, kích thích, nhưng không lạm dụng | `nắc` *(VD: "anh muốn nắc em không")* |

### 3.5. Thoại Trong Cảnh 18+
- **Nguyên tắc chung:** Thoại phải có tác dụng — mỗi câu phải làm một trong các việc: **ra lệnh, mời gọi, kể cảm giác, khen, chiếm hữu, trêu chọc**. Các tiếng `"ưm"`, `"aaa"` chỉ là phản ứng, không thay được thoại.
- **Nam ra lệnh:** Ra lệnh trực tiếp bằng cơ thể nàng, càng cụ thể càng kích thích *(VD: "Phục vụ anh dùng bữa, bằng cái lồn của em.", "Ủ cho tốt, lát nữa hầu anh...")*.
- **Nữ mời gọi:** Đặt câu hỏi mà đáp án duy nhất là tiếp tục làm tình *(VD: "Ăn uống no say rồi... vậy cái lồn của em thì phải làm sao?", "Có muốn vào tắm cùng em không?")*.
- **Lúc cao trào / đứt quãng:** Rất ngắn, dâm, đứt quãng để người đọc tự cảm nhận thay vì giải thích cả câu dài *(VD: "Sướng quá... áaa... aaaa!!", "Ra... em ra... áaaa!!")*. **[CẤM]** Lặp công thức thoại giữa các nhân vật.

---

## 4. Tạo Hình & Trang Phục

- **Nhân vật nữ mới** *(trừ người già)*: Mặc định xinh đẹp, thân hình gợi cảm.
- **Trang phục (Đời thường & Dự tiệc / Du lịch):** Tự do phối hợp đúng bối cảnh *(váy đen ôm sát, đồ tập gym, bikini đen/trắng/đỏ, sườn xám xẻ cao, yukata phố Nhật, sơ mi quá khổ, đồ công sở/thư ký, đồ ngủ mỏng...)* miễn **cực sexy, tôn dáng, kích thích thị/xúc giác** và đúng luật nhà (*trong nhà mặc ít*).
- **Quy tắc tả đồ lót:** Chỉ tả đồ ngoài và phần nhìn thấy khi đang mặc; chỉ tả đồ lót khi vải ngoài xuyên thấu/để lộ hoặc lúc đang cởi.
- **Khung 5 yếu tố thiết kế đồ** *(triển khai linh hoạt, không rập khuôn)*:
  1. *Chất liệu + Màu sắc:* Satin, voan xuyên thấu, ren lưới, da bóng, thun gân mỏng, lụa, cotton...
  2. *Kiểu dáng + Đường cắt:* Khoét ngực, hở lưng, khoét hông cao, trễ vai, siêu ngắn, dây đan chéo, xẻ tà...
  3. *Điểm hở + Đường cong:* Vai trần, xương quai xanh, khe ngực, chân ngực, eo thon, hông trần, đùi thon...
  4. *Nội y / Không nội y:* Áo ngực ren không gọng, miếng dán, quần lọt khe/dây mảnh/cạp trễ, hoặc không mặc nội y dưới vải mỏng.
  5. *Hiệu ứng vật lý + Độ tiện lợi:* Độ bó/rủ, vải dính da ẩm mồ hôi, dễ cởi (vén vạt, kéo khóa, tuột dây).
