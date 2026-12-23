---
slug: so-list-bang-rpc
scope: oqa run, recipe
updated: 2026-12-23
---

# Điều kiện nằm ngoài list thì so bằng RPC, không chấm ảnh

Doan chốt ngày 2026-12-23.

`expect.rpc` đọc Odoo bằng `search_read` (chỉ đọc), so tập giá trị với một cột của list đang mở. Ảnh của bước gồm màn hình list, request, câu trả lời RPC và hai tập để so. Chỉ dùng RPC để phán khi có ảnh này.

**Why:** TC-76, 77, 79 của D0064 kiểm tra list `ケース` theo Has breached, Stage, Group của `sn.task.sla`. List không có cột đó và `sh.helpdesk.ticket` không có field nối sang, nên `look` chấm ảnh không được, domain trên list cũng không viết được.

**How to apply:** Đây là ngoại lệ của quy tắc "kết quả đến từ màn hình". Màn hình hiện được giá trị thì vẫn đọc màn hình. Không dùng `look` cho điều kiện trên field mà ảnh không hiện.
