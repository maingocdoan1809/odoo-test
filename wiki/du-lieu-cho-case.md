---
slug: du-lieu-cho-case
scope: oqa analyze, oqa run
updated: 2026-12-23
---

# Case tự mang dữ liệu, tool nạp rồi thu hồi

Doan chốt ngày 2026-12-23. Đã làm, trừ nhánh RPC ở điểm 7. Thiết kế ở PLAN.md mục 10.1 và 10.2.

## Đã chốt

1. Dữ liệu là khóa `data` trong recipe, được duyệt và tính vào digest cùng recipe. Không dùng script ngoài.
2. Mỗi bản ghi tạo ra có external_id, module `__oqa__`, ghi cùng transaction với bản ghi. Thu hồi dựa vào external_id trong DB, nên lượt bị ngắt thì lượt sau vẫn dọn được.
3. Dùng ORM, không dùng SQL. SQL chỉ khi ORM không đặt được giá trị (ví dụ `create_date`).
4. Sửa bản ghi có sẵn thì lưu giá trị cũ trước, xong trả lại. External_id không lo được việc này.
5. Ưu tiên mượn bản ghi có sẵn (Case, khách hàng) hơn là tạo mới, để không gửi mail hay gọi hệ thống ngoài.
6. Tool tự xếp nhóm. Case chỉ xem bản ghi của chính nó chạy song song. Case xem số liệu cả DB chạy lần lượt, sau các case kia. Không chắc thì coi là xem cả DB. Các case cùng một bộ dữ liệu dùng chung một lần nạp.
7. Nạp qua `odoo shell`, chỉ với Odoo trên cùng máy. Odoo ở server khác: hiện BLOCKED kèm lý do. Nhánh RPC cho tài khoản có quyền tạo chưa làm.
8. Mỗi DB chỉ một phiên chạy một lúc. Phiên bấm sau xếp hàng và cho biết đang đợi phiên nào.
9. Không nạp được dữ liệu thì case là BLOCKED, không chạy trên dữ liệu sai.
10. Case xem số liệu cả DB mà vướng thì không giữ browser: thu hồi dữ liệu, nhường chỗ cho case khác, AI sửa xong thì nạp lại và chạy từ đầu. Đây là ngoại lệ của điểm 1 và 3 trong [run-goi-ai-ngay](run-goi-ai-ngay.md).

**Why:** Chạy D0064 ngày 2026-12-23, nút Run không nạp dữ liệu nên dashboard hiện `0件`. Khi nạp bằng script ngoài cùng lúc, TC-10 hiện dữ liệu của TC-09. Đo trên DB thật (rollback sau khi đo): 12.000 bản ghi `helpdesk.sla.status` tạo 2,1 giây, gắn external_id 0,5 giây, xóa 0,7 giây, nên SQL không đáng đổi lấy việc bỏ qua ORM. Tài khoản admin không có quyền tạo `helpdesk.sla.status`, nên RPC không đủ. Mỗi lần mở `odoo shell` mất khoảng 9 giây, nên giữ một tiến trình suốt lượt chạy.

**How to apply:** Khi sửa cách xếp case trong `run/pool.py`, recipe hoặc bước analyze. Tiến trình `odoo shell` sửa dữ liệu có cache (system parameter) phải gọi `registry.signal_changes()` sau commit, không thì Odoo đang chạy vẫn đọc giá trị cũ. `odoo shell` đọc hết stdin rồi mới chạy code, nên không gửi lệnh tiếp qua stdin được, phải dùng socket.
