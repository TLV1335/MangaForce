# Prompt builder v2 — danbooru tags + block injection

Nâng cấp theo thí nghiệm so sánh TT_AutoManga ngày 2026-12-17
(`workspace/tt-automanga-compare/REPORT.md` phía agent; số liệu tóm tắt
dưới đây). Nhánh experiment, chưa merge `main`.

## Bằng chứng

Cùng cảnh kiếm sĩ sân thượng, seed 42, 832×1216, 28 steps, CFG 5,
SwarmUI trên RTX 4050 6GB:

| Đường prompt | Model | Điểm |
|---|---|---:|
| MangaForce, văn tự nhiên ngắn | NoobAI-XL-v1.1 Eps | 6,2/10 |
| MangaForce, văn tự nhiên chi tiết | NoobAI-XL-v1.1 Eps | 6,8/10 |
| TT_AutoManga, danbooru tags + blocks | NoobAI-XL-v1.1 Eps | **7,9/10** |
| TT_AutoManga, danbooru tags + blocks | PerfectPonyXL_v6 | 7,8/10 |
| TT_AutoManga, danbooru tags + blocks | NoobAI-XL Vpred-1.0 | 6,0/10 |

Kết luận: định dạng prompt + đóng gói block là nguyên nhân chính, không
phải steps/CFG hay model Eps. Người dùng thích ảnh Eps nhất nên Eps là
mặc định (`DEFAULT_MODEL`). Giới hạn: mới 1 seed, 1 cảnh; điểm là chấm
thủ công theo rubric, chưa phải baseline thống kê.

## Cách builder hoạt động (`mangaforce_core/prompts.py`)

- Nhận diện họ model từ tên: NoobAI Eps/Vpred, Pony, Illustrious →
  `danbooru_tags`; còn lại → `natural_language`. Ghi đè bằng
  `PromptOptions.format_override` hoặc `panel.prompt_format`.
- Inject block theo thứ tự **base → style → location → shot →
  composition → character**. Khử trùng tag, nhưng anchor nhân vật
  (1boy/solo/áo khoác...) được lặp đúng một lần ở block character —
  đó là cơ chế giữ nhân vật trong thí nghiệm thắng.
- Style đen trắng mặc định: `monochrome, greyscale, manga,
  ink (medium), screentone, clean lineart, masterpiece, best quality`.
  Ghi đè bằng `Storyboard.style_profile` / `PromptOptions.style_profile`.
- Character block từ registry (`appearance` + `outfit`), location block
  từ `panel.location_block` hoặc `Storyboard.location_blocks[location]`.
- Composition preset: `solo-low-angle`, `solo-eye-level`, `two-shot`,
  `close-up-face`, `wide-establishing`, `action-diagonal`; shot tags
  theo `panel.shot`. Cặp mâu thuẫn (close-up + wide scenic) bị cảnh báo
  và tag rộng bị bỏ.
- Beat văn xuôi **không** lẫn vào tag stream: panel cần `base_tags`
  (tag cảnh danbooru). Thiếu thì builder cảnh báo
  `beat_prose_excluded_from_tags` và chỉ dùng `must_show` dạng tag.
  Base tags chứa câu prose dài cũng bị bỏ kèm cảnh báo.
- Negative mặc định gồm color/comic page/multiple panels/border/frame/
  text/speech bubble/watermark/bad anatomy/floating/extra sword...;
  `multiple people` chỉ thêm khi composition solo / một nhân vật.

## Recipe theo họ model (gợi ý mặc định, ghi đè được)

| Họ | Format | Kích thước/steps/CFG | Ghi chú |
|---|---|---|---|
| NoobAI Eps | tags | 832×1216 / 28 / 5.0 | baseline đã đo 7,9/10, mặc định |
| PerfectPony | tags | 832×1216 / 28 / 5.0 | 7,8/10; score tags tùy chọn (`pony_score_tags`), ép greyscale ở assembly/QA |
| NoobAI Vpred | tags | 832×1216 / 28 / 3.0 thử | **chưa khuyến nghị**: 6,0/10, rò màu; CFG 3.0 là giá trị thử chưa đo, cần sweep CFG/sampler riêng |
| Illustrious | tags | 832×1216 / 28 / 5.0 | cùng họ tag, chưa đo trên GPU này |
| Natural | prose | 832×1216 / 28 / 7.0 | đường văn tự nhiên cũ |

Sampler để trống = mặc định SwarmUI, đúng như các lần chạy đã đo.

## Provenance / dry-run

`build_prompt_detailed()` trả `PromptBuild`: final prompt, negative,
format, họ model, từng block đã inject, recipe, warnings.
`gate.prepare_requests()` gắn toàn bộ vào `GenerationRequest.prompt_meta`
và job engine ghi vào `provenance.prompt_build` trong `jobs.json`.
Prompt sửa tay khác bản build sẽ thắng và bị gắn cờ
`edited_prompt_override`.

```bash
# In prompt demo kiếm sĩ (Eps mặc định), không sinh ảnh
python -m mangaforce_core.storyboard_cli prompt-demo
python -m mangaforce_core.storyboard_cli prompt-demo \
    --model NSFW_Pony/prefectPonyXL_v6.safetensors --pony-score-tags

# Dry-run toàn bộ storyboard trước khi tốn GPU
python -m mangaforce_core.storyboard_cli prompts \
    --board out/phase3_demo/storyboard.json
```

## Test

```bash
python -m unittest tests.test_phase1_core tests.test_phase2_jobs \
    tests.test_phase3_storyboard tests.test_prompt_builder_v2
```

## Giới hạn

- 1 seed/1 cảnh: chưa biết độ ổn định giữa các seed và cảnh hai nhân vật.
- Heuristic storyboard chưa tự sinh `base_tags` tiếng Anh; cần LLM
  storyboard hoặc sửa tay ở Gate A, builder chỉ cảnh báo khi thiếu.
- Vpred chưa có recipe đo thật; Pony score tags chưa đo.
- Chưa có QA tự động kiểm màu còn sót/chân chạm đất/vũ khí (giai đoạn 4).
