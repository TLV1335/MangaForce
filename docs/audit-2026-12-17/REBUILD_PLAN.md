# MangaForce — Kế hoạch rebuild (đã chốt 2026-12-17)

Nguồn: audit 20 reviewer trong `SYNTHESIS.md` + các quyết định người dùng chốt ngày 2026-12-17.

## Quyết định đã chốt

1. **Copy chọn lọc module** của TT_AutoManga (MIT, giữ copyright + permission notice của TTDiang2 cho phần code lấy về). Không fork nguyên cây, không clean-room.
2. **Provider interface** cho sinh ảnh ngay từ đầu; **SwarmUI là provider chính trên máy local** (bản UI tối ưu sẵn, lái ComfyUI ở dưới), ComfyUI trực tiếp/Kaggle là đường dự phòng cho workflow tùy biến sâu và API ngoài gắn sau qua cùng interface. Máy của người dùng có AI local để vẽ: Muse (không có VRAM) điều phối qua tunnel tới ComfyUI trên máy người dùng là một provider khả thi — người dùng đã chốt dùng Tailscale cho an toàn, không dùng tunnel công khai không auth. Máy vẽ local: RTX 4050 6GB VRAM, model PerfectPonyXL_v6, NoobAI V-pred, NoobAI-XL-v1.1 (Eps). Hệ quả thiết kế: hàng đợi concurrency 1, batch 1, sinh panel ở độ phân giải vừa VRAM rồi upscale khi assembly (trang đích 1600×2260 không phải độ phân giải sinh trực tiếp), giữ một model cho cả chương để tránh nạp lại, adapter ControlNet/IP-Adapter phải đo VRAM thật và có đường hạ cấp khi OOM thay vì bypass lặng lẽ, preflight kiểm tra VRAM trống trước batch. Người dùng đã thử cả ComfyUI và SwarmUI, thấy SwarmUI đầy đủ hơn và muốn mang những điểm hay của UI đó sang phía mình. SwarmUI là dự án mã nguồn mở riêng (mcmonkeyprojects/SwarmUI, MIT), không phải của tác giả TT_AutoManga; TT_AutoManga chỉ tích hợp/gọi SwarmUI làm backend sinh ảnh. Hướng hợp lý: dùng SwarmUI như một provider adapter (nó tự lái ComfyUI ở dưới) để hưởng preset/quản lý model/history, giữ ComfyUI trực tiếp cho workflow tùy biến sâu (ControlNet/IP-Adapter), và chỉ copy chọn lọc UI manga của TT_AutoManga (composer/bubble/gate) thay vì bê code C# của SwarmUI vào.
3. **Công cụ cá nhân trước**, để đường mở thành sản phẩm: auth token tối thiểu, cấu hình tách bạch, docs rõ, nhưng chưa đầu tư onboarding cho người lạ.
4. **Đầu ra giai đoạn đầu chỉ manga đen trắng 1600×2260.** Schema chừa trường định dạng/chế độ màu; template/render/QA chỉ làm một chuẩn.
5. **Chỉ tiêu cuối: tự động tối đa.** Trong phát triển đi từ bán tự động có gate duyệt, tăng dần mức tự động khi có số đo chứng minh gate đó không còn cần.
6. **Ngân sách:** chưa chốt số token/GPU. Hệ thống có trần cứng cấu hình được (variant/panel, reroll/panel, lượt gọi LLM, thời gian GPU/chương) và đo chi phí thật ở chương thử đầu, sau đó mới đặt trần chính thức.

## Lấy gì của họ / giữ gì của mình / không bê theo

- **Lấy của họ:** assembly/template/bubble deterministic, job batch (cô lập lỗi theo item, cancel, retry subset, variants), mẫu API agent-first + dry-run chung code path, provenance asset + recipe trong PNG, doctor/probe suy giảm, ý tưởng một `project.json` làm nguồn sự thật.
- **Giữ của mình:** Gate A/B + hash invalidate (bật mặc định), structured intent (beat/continuity/must_show/anchor), pose bank/OC registry, atomic write, kỷ luật CI lint/format/mypy/pytest + mock + golden test, hướng webnovel tiếng Việt → manga đen trắng.
- **Không bê theo:** ghi `project.json` không atomic/không lock, API không auth phơi mạng, rò key qua endpoint override, export đọc file local tùy ý, render ba lần DOM/Canvas/Pillow, khóa cứng SwarmUI, domain `dict[str, Any]` không schema/version, god module.

## Thang tự động hóa

- **Mức 1 — Bán tự động (điểm bắt đầu):** người duyệt outline/storyboard trước render và duyệt trang cuối trước export. Hệ tự render, QA, reroll panel lỗi trong trần.
- **Mức 2:** bỏ duyệt storyboard khi validator ngữ nghĩa + QA bắt được lỗi đã biết trên bộ trang kiểm chứng; người chỉ xử lý hàng đợi ngoại lệ.
- **Mức 3:** bỏ duyệt trang cuối theo chương khi tỷ lệ trang đọc được và tỷ lệ ngoại lệ đạt ngưỡng đã đặt sau chương baseline; người duyệt theo lô.
- **Mức 4 — Tự động tối đa:** đầu vào chương truyện → xuất bản, người chỉ nhận báo cáo và ngoại lệ. Trần ngân sách cứng vẫn luôn bật; vượt trần thì dừng và báo, không tự tiêu tiếp.

Tiêu chí lên mức phải đo được: tỷ lệ trang đọc được (người chấm trên mẫu), tỷ lệ QA bắt đúng lỗi đã biết, reroll trung bình/panel, token + thời gian GPU mỗi chương, tỷ lệ ngoại lệ cần người. Ngưỡng cụ thể đặt sau chương baseline, không tuyên bố phần trăm tự động khi chưa đo.

## Lộ trình giai đoạn

1. **Lõi dữ liệu + assembly không GPU:** project typed + `schema_version` + atomic write + revision/CAS; template/bubble/render đen trắng 1600×2260 từ ảnh có sẵn; xuất 1 trang đọc được. Kiểm chứng: golden test render; sửa tay `project.json` vẫn mở được; ghi đồng thời không mất dữ liệu.
2. **Job engine + provider ComfyUI:** batch/cancel/retry/resume từng panel, dry-run, provenance, trần ngân sách. Kiểm chứng: giết giữa batch rồi chạy lại không render lại panel đã xong; một panel lỗi không sập chương.
3. **Storyboard engine:** chương `.md` → outline → panels có structured intent; validate ngữ nghĩa bắt buộc trước render; Gate A bật mặc định. Kiểm chứng: 1 chương thật, đo token/thời gian; storyboard sai bị chặn trước khi tốn GPU.
4. **Gate B + QA "trang đọc được" + reviewer:** QA mạch đọc/bubble che mặt/nhất quán, reroll từng panel, hàng đợi ngoại lệ. Kiểm chứng: bộ trang lỗi đã biết kiểu đợt thử 0/8 phải bị QA bắt.
5. **Đóng gói/DX:** một lệnh tới trang đầu tiên, docs khớp code, auth + cảnh báo mạng. Kiểm chứng: agent/người mới chạy được chỉ từ README.

Mỗi giai đoạn là bản thử nhỏ, kiểm chứng đầu-cuối rồi mới sang giai đoạn sau. Không push lên GitHub khi chưa được người dùng duyệt.
