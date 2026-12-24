---
slug: khong-nap-san-dap-an
scope: oqa analyze, oqa run
updated: 2026-12-24
---

# `data` không được chứa đáp án của logic đang kiểm tra

Doan nêu ngày 2026-12-24: test logic mà tạo dữ liệu cho vừa đúng kỳ vọng thì kết quả hỏng.

- `data` chỉ chứa đầu vào của logic. Case kiểm tra việc tính, chuyển trạng thái thì để thao tác trên màn hình tạo ra kết quả.
- Field Odoo tự tính (`readonly` và có `depends`) bị từ chối lúc nạp. Field tính nhưng user sửa được thì vẫn cho.
- Mỗi field trong `data` phải có nguồn (`from`): ô Excel, `BD ...`, hoặc `assumed: <lý do>`. `oqa analyze submit` kiểm tra ô có thật, so model và field với Odoo, và từ chối nếu thiếu. Field `assumed` hiện cho người dùng trước khi Run và trong báo cáo.
- Sửa `data` sau khi case FAIL thì báo cáo ghi đỏ. Không chặn, vì có lúc sửa là đúng.
- Nạp xong thì so mọi field với giá trị Odoo lưu, chạy xong so lại (kèm bản ghi mượn và phạm vi `none`). Khác thì BLOCKED, không ghi PASS hay FAIL. Field chính case làm đổi thì khai báo `may_differ`.
- Giá trị testcase không ghi thì lấy theo BD, không chọn ngược từ kỳ vọng.

**Why:** Gán sẵn kết quả thì code tính sai vẫn PASS. Không dùng cách so field trong `data` với kỳ vọng: rà D0064 và D0067 thì `sn_elapsed_seconds`, `sn_has_breached` là đầu vào đồng bộ từ ServiceNow, testcase ghi rõ giá trị, nên cách đó báo nhầm.

Cũng không đoán giá trị tự điền bằng cách tìm chữ trong testcase: đo trên D0067 thì báo nhầm 102/107 case, vì dữ liệu nằm ở sheet riêng.

**How to apply:** Quy tắc nào code chặn được thì đưa vào `submit`, không chỉ viết trong skill. Khi soạn hoặc review `data`. Code không nhận ra field do method Python ghi (`write` trong nút bấm, cron), nên người soạn và người duyệt vẫn phải tự xét.
