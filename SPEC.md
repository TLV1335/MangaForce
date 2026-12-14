# SPEC ARCHITECTURE — MangaForge (`v1.0`)

> **Mục tiêu:** Tự động hóa ~80% quy trình chuyển thể chương truyện chữ (`.md`) thành trang **Manga đen trắng kiểu Nhật** (nét mực + *screentone*, chia 3–6 ô/trang, thoại tiếng Việt), phần 20% cuối tinh chỉnh trực tiếp qua **Web Reviewer tương tác** (Level 2).
> **Trạng thái SPEC:** Đã chốt toàn bộ kiến trúc `v1.0` qua `/grill-me` (11/11 quyết định).

---

## 1. Thông Số Kiến Trúc Đã Chốt (`v1.0`)

| # | Hạng mục | Quyết định chốt | Ghi chú kỹ thuật |
| :--- | :--- | :--- | :--- |
| 1 | **Phạm vi nội dung** | **Đa thể loại (SFW + NSFW 18+)** | Tách rõ `content_rating` (`sfw` / `nsfw`) theo từng chương/ô; dùng checkpoint không lọc (`Illustrious-XL` / `NoobAI-XL`) trên Kaggle. |
| 2 | **Đóng gói & Phạm vi** | **Antigravity Plugin toàn cục** | Mã nguồn phát triển tại `MangaForge/`, đóng gói chuẩn plugin cài vào `~/.gemini` để gọi từ bất kỳ workspace truyện nào. |
| 3 | **Tổ chức dữ liệu** | **Tách riêng dữ liệu truyện & tài nguyên dùng chung** | Dữ liệu từng truyện nằm trong workspace truyện đang mở (`.mangaforge/characters/`, `.mangaforge/out/chX/`); tài nguyên dùng chung (`pose_bank/`, `workflows/`, `scripts/`, `kaggle/`, `fonts/`) nằm trong plugin toàn cục. |
| 4 | **Kaggle GPU & Tunnel** | **Kaggle Dataset symlink + HF fallback** | Ưu tiên symlink model từ `/kaggle/input/...` (~30s khởi động), tự fallback tải từ HuggingFace công khai (`~12 GB`, dưới ngưỡng `20 GB`); hỗ trợ cả **Cloudflare Quick Tunnel** (mặc định) và **ngrok** (`NGROK_AUTHTOKEN`). |
| 5 | **Auto-QA Local** | **Đẩy sang `v1.1` (`--qa`)** | Máy local có **RTX 4050 6GB** nên sẵn sàng chạy InsightFace + DWPose ở `v1.1`; `v1.0` ưu tiên thông luồng end-to-end thật trước. |
| 6 | **Bộ ghép trang (`manga_compositor.py`)** | **Chuẩn B5 dọc `1600×2260`, mặc định `rtl`** | Hỗ trợ cả `ltr`, khung cắt chéo (*diagonal cuts*), 4 kiểu bong bóng thoại (nói có đuôi chỉ hướng, suy nghĩ, hét gai, khung dẫn chuyện), font truyện tranh Việt hóa, xuất PNG + tùy chọn gộp **PDF / CBZ**. |
| 7 | **Đồng bộ tông mực B&W** | **Prompt Kaggle + Bộ lọc chuẩn hóa nhẹ** | Prompt ép `monochrome, greyscale, manga, ink, screentone` + compositor tự khử ám màu & cân tương phản mực (có cờ `--raw-panels` để tắt khi cần). |
| 8 | **Web Reviewer (20% cuối)** | **Level 2 — Mini Local Server + Canvas tương tác** | Duyệt trang, bấm **Re-roll ô** gọi Kaggle, đổi `pose_id`/sửa prompt, sửa thoại và **kéo-thả trực tiếp vị trí bong bóng + đầu đuôi** trên canvas, lưu lại `storyboard.json` và ghép lại trong ~1 giây. |
| 9 | **Kho `pose_bank/` (30 mẫu)** | **Sinh tự động COCO-18 + mở rộng thủ công** | Script sinh 30 ảnh xương OpenPose chuẩn màu COCO-18 (10 đời thường/đối thoại, 10 hành động/chiến đấu, 10 tương tác gần/thân mật 2 người) + `pose_index.json`; hỗ trợ thả thêm ảnh DWPose/OpenPose ngoài. |
| 10 | **Nhân vật & OC Ref** | **Auto-bootstrap + Script tạo OC ref** | Lần đầu chạy ở truyện mới, Agent đọc `character.md`/chương truyện để tự tạo `.mangaforge/characters/registry.json` (`anime_tag` vs `oc`); kèm lệnh sinh ảnh chân dung OC trên Kaggle (tự fallback sang tag ngoại hình nếu chưa có ref). |
| 11 | **Khung nhiều nhân vật (2+)** | **Tối đa 1 OC IP-Adapter chính / ô (`v1.0`)** | Tránh custom node Regional/Mask dễ vỡ trên Kaggle; nhân vật thứ 2 dùng tag Anime gốc hoặc tag ngoại hình rõ. Tách vùng 2 OC đẩy sang `v1.1`. |

---

## 2. Cấu Trúc Thư Mục (Plugin Toàn Cục vs. Workspace Truyện)

### 2.1. Plugin Toàn Cục (`MangaForge/` -> cài vào `~/.gemini`)
```text
MangaForge/
├── SPEC.md                          # Tài liệu kiến trúc chuẩn v1.0
├── README.md                        # Hướng dẫn cài đặt & sử dụng nhanh
├── plugin.json                      # Manifest chuẩn Antigravity Plugin
├── skills/
│   └── manga-storyboard/SKILL.md    # Skill chuyển thể chương .md -> storyboard.json + auto-bootstrap registry
├── schemas/
│   ├── storyboard.schema.json       # Schema Page -> Panel (polygon/box, bubble type/tail/xy, pose_id)
│   └── character_registry.schema.json # Schema nhân vật (anime_tag vs oc + ref_image)
├── kaggle/
│   └── comfy_tunnel.ipynb           # 1-click Kaggle Notebook (Dataset symlink / HF download + ComfyUI + Cloudflare/ngrok)
├── workflows/
│   ├── manga_panel_api.json         # ComfyUI API workflow: Base + OpenPose + optional IP-Adapter + FaceDetailer
│   └── oc_ref_api.json              # ComfyUI API workflow tạo ảnh chân dung ref OC chuẩn
├── pose_bank/
│   ├── pose_index.json              # Danh mục 30 pose (id, category, subjects, description)
│   └── *.png                        # 30 ảnh xương OpenPose COCO-18
├── fonts/                           # Font truyện tranh Việt hóa (hoặc fallback system font)
├── scripts/
│   ├── generate_pose_bank.py        # Sinh 30 ảnh OpenPose COCO-18 + pose_index.json
│   ├── comfy_client.py              # Biên dịch prompt, upload pose/OC ref, gọi Kaggle ComfyUI API, tải ảnh về
│   ├── generate_char_ref.py         # Tạo ảnh ref chân dung OC trên Kaggle ComfyUI
│   ├── manga_compositor.py          # Ghép trang B5, khung cắt chéo, 4 kiểu bong bóng + đuôi, chuẩn hóa B&W, PDF/CBZ
│   └── reviewer_server.py           # Mini local HTTP server phục vụ Web Reviewer Level 2
└── web/
    └── reviewer.html                # Giao diện duyệt trang, kéo-thả bong bóng/đuôi, re-roll ô trực tiếp
```

### 2.2. Workspace Của Từng Bộ Truyện (Tự Tạo Khi Chạy)
```text
<ThuMucTruyen>/
├── Chapter/chuong_X.md              # Chương truyện chữ đầu vào
├── character.md                     # (Tùy chọn) Hồ sơ nhân vật sẵn có
└── .mangaforge/
    ├── characters/
    │   ├── registry.json            # Tự động bootstrap từ character.md / chương truyện
    │   └── refs/<char_id>.png       # Ảnh chân dung ref của OC (nếu có)
    └── out/
        └── chX/
            ├── storyboard.json      # Kịch bản phân trang & tọa độ bong bóng
            ├── panels/p01_01.png    # Ảnh từng ô tải về từ Kaggle
            ├── pages/page_01.png    # Trang Manga hoàn chỉnh
            └── chX.cbz / chX.pdf    # (Tùy chọn) Gói đọc liên tục
```

---

## 3. Stack Model Kaggle (`~12 GB` — An Toàn Dưới `20 GB`)

1. **Base Checkpoint (`~6.5 GB`):** `NoobAI-XL` hoặc `Illustrious-XL` (hỗ trợ đa thể loại SFW/NSFW, nhận diện tag Anime cực chuẩn + nét manga *monochrome, screentone*).
2. **ControlNet (`~2.5 GB`):** `SDXL OpenPose` (khóa dáng từ `pose_bank/`).
3. **IP-Adapter (`~2.5 GB`):** `IP-Adapter Plus Face (SDXL)` + `CLIP-ViT-H` (nạp tối đa 1 OC chính/ô khi nhân vật có `ref_image`).
4. **Post-Detail (`~0.1 GB`):** `FaceDetailer` (`bbox/face_yolov8m.pt`) sửa nét mắt/mặt ở ô nhỏ.

---

## 4. Luồng Chạy End-to-End (`v1.0`)

```text
[1] Trong bất kỳ workspace truyện nào, bạn gõ: "Tạo truyện chương X"
       │
       ▼
[2] Skill manga-storyboard
    ├── Kiểm tra .mangaforge/characters/registry.json (chưa có -> tự bootstrap từ character.md / chương truyện)
    ├── Đọc pose_bank/pose_index.json để gán pose_id phù hợp
    └── Xuất: .mangaforge/out/chX/storyboard.json
       │
       ▼
[3] Kaggle ComfyUI Worker (scripts/comfy_client.py --server <TUNNEL_URL>)
    ├── Đọc registry.json + upload pose PNG & tối đa 1 OC ref PNG lên ComfyUI
    ├── Render từng ô bằng workflows/manga_panel_api.json
    └── Tải ảnh ngay về máy local: .mangaforge/out/chX/panels/<panel_id>.png
       │
       ▼
[4] Manga Page Compositor (scripts/manga_compositor.py)
    ├── Chuẩn hóa tông mực B&W (auto-levels, khử ám màu; bỏ qua nếu --raw-panels)
    ├── Lắp khung (chữ nhật + cắt chéo), viền mực, speedlines, SFX
    ├── Vẽ 4 kiểu bong bóng thoại tiếng Việt (kèm đuôi chỉ hướng) bằng font Việt hóa
    └── Xuất: .mangaforge/out/chX/pages/page_XX.png (+ tùy chọn --export pdf|cbz)
       │
       ▼
[5] Web Reviewer Level 2 (scripts/reviewer_server.py -> http://127.0.0.1:8765)
    ├── Xem toàn bộ trang, bấm "Re-roll Panel" (đổi seed / pose_id / prompt gọi thẳng Kaggle)
    ├── Sửa lời thoại, kéo-thả trực tiếp vị trí bong bóng & đầu đuôi trên canvas
    └── Lưu storyboard.json -> tự ghép lại trang trong ~1 giây
```

---

## 5. Lộ Trình Triển Khai

### `v1.0` (Đang triển khai)
- [ ] **Phase 1 — Core Schema, Skill & Plugin Packaging:** Cập nhật `storyboard.schema.json`, thêm `character_registry.schema.json`, nâng cấp `skills/manga-storyboard/SKILL.md` và đóng gói chuẩn Antigravity Plugin.
- [ ] **Phase 2 — `pose_bank/` (30 mẫu COCO-18):** Viết `scripts/generate_pose_bank.py` sinh 30 pose (10 đời thường, 10 hành động, 10 thân mật 2 người) + `pose_index.json`.
- [ ] **Phase 3 — Kaggle Worker & ComfyUI Client:** Tạo `kaggle/comfy_tunnel.ipynb` (Dataset symlink + HF fallback + Cloudflare/ngrok), `workflows/manga_panel_api.json`, `workflows/oc_ref_api.json`, nâng cấp `scripts/comfy_client.py` và thêm `scripts/generate_char_ref.py`.
- [ ] **Phase 4 — Manga Page Compositor v1.0:** Nâng cấp `scripts/manga_compositor.py` (khung cắt chéo, 4 kiểu bong bóng + đuôi, font Việt hóa, chuẩn hóa mực B&W, xuất PDF/CBZ).
- [ ] **Phase 5 — Web Reviewer Level 2:** Dựng `scripts/reviewer_server.py` + `web/reviewer.html` hỗ trợ kéo-thả bong bóng/đuôi và re-roll ô trực tiếp.

### `v1.1` (Mở rộng sau khi thông luồng thật)
- [ ] **Auto-QA Local (`--qa`):** Tận dụng **RTX 4050 6GB** chạy InsightFace (đo độ lệch mặt OC) + DWPose (kiểm tra lỗi thừa/thiếu chi) để tự re-roll trước khi ghép trang.
- [ ] **Multi-OC Regional Masking:** Tách vùng trái/phải (AttentionCouple + IP-Adapter Mask) cho khung có 2 OC trở lên.
