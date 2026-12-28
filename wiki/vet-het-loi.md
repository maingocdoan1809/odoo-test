---
slug: vet-het-loi
scope: oqa analyze, run, report
updated: 2026-12-28
---

# Case soi giao diện thì check sai vẫn chạy tiếp (`keep_going`)

Doan chốt ngày 2026-12-28.

- Bật theo từng case bằng `"keep_going": true` trong recipe, do analyze quyết: nhãn, tooltip, cột. Case nghiệp vụ không bật.
- Chỉ `expect.*` được đi tiếp. Thao tác lỗi (không bấm được, Odoo báo lỗi, `save` lẽ ra bị từ chối) vẫn dừng.
- Không đi cùng `handoff`.
- Kết quả cuối không bao giờ là PASS khi đã có check sai, kể cả sau khi AI chấm ảnh hoặc ghi tay (`engine.verdict`). Dữ liệu test bị đổi giữa chừng thì bỏ các lỗi đã ghi, case BLOCKED.

**Why:** Case soi nhãn dừng ở lỗi đầu thì mỗi lần sửa lại lộ thêm một lỗi. Case nghiệp vụ thì bước sau dựa vào bước trước nên chạy tiếp không có nghĩa.

**How to apply:** Khi sửa cách tính kết quả trong `run/`, mọi chỗ đặt status cuối phải qua `verdict`.
