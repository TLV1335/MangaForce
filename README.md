# Manga Plugin Lab (AI Harness + ComfyUI MVP)

Thư mục thử nghiệm tách biệt hoàn toàn khỏi `Fuck_in_multiverse/` để dựng pipeline tự động chuyển thể truyện chữ thành trang Manga (mục tiêu tự động hóa ~80%, 20% cuối tinh chỉnh tay).

## Cấu trúc thư mục
```text
Manga_Plugin_Lab/
├── plugin.json                      # Manifest đóng gói plugin
├── skills/manga-storyboard/SKILL.md # Luật chuyển thể chương truyện -> storyboard.json
├── schemas/storyboard.schema.json   # Schema JSON chuẩn cho Page -> Panel -> Speech Bubble
├── examples/demo_page.json          # Kịch bản demo 1 trang Manga (4 khung)
├── scripts/
│   ├── comfy_client.py              # Client gọi ComfyUI API local (127.0.0.1:8188)
│   └── manga_compositor.py          # Bộ ghép trang Manga + vẽ khung + chèn bóng thoại TV
├── characters/                      # (Đặt ảnh ref / LoRA config nhân vật tại đây)
├── pose_bank/                       # (Đặt khung xương OpenPose / Depth tại đây)
└── out/                             # Ảnh các ô rời và trang Manga hoàn chỉnh xuất ra
```

## Chạy test nhanh (không cần bật ComfyUI)
```bash
python3 scripts/manga_compositor.py examples/demo_page.json --mock
```
Lệnh này tự sinh 4 ô demo với tên nhân vật, góc máy, hiệu ứng tốc độ và ghép thành trang Manga hoàn chỉnh tại `out/page_01.png`.
