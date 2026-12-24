---
slug: dung-lai-truoc-tao-sau
scope: oqa analyze, oqa run
updated: 2026-12-24
---

# Dữ liệu test: dùng lại bản ghi có sẵn, thiếu mới tạo, thừa thì ẩn

Doan chốt ngày 2026-12-24, là mặc định cho mọi case có `data`.

1. Bản ghi có sẵn khớp mọi field trong `values` thì dùng, không sửa.
2. Thiếu mới tạo. Bản ghi tạo thêm thì xóa khi xong.
3. Bản ghi có sẵn thừa trong phạm vi `none` thì ẩn tạm, xong trả lại giá trị cũ.

Giới hạn đi kèm:
- Case có ghi dữ liệu thì không dùng lại bản ghi thật.
- Bản ghi thật đang bị ẩn thì không bật lên.
- Không dùng bản ghi có external_id `__oqa__` của lượt khác, vì nó có thể bị xóa bất cứ lúc nào.
- Bản ghi dùng lại phải có id tăng dần theo thứ tự trong recipe. Dữ liệu đúng từng field mà sai thứ tự vẫn làm sai case kiểm tra "bằng nhau thì hiện số nhỏ hơn" (TC-029 của D0067).
- Bản ghi test Odoo chỉ ẩn được thì tool nhớ trong sổ `kept` và ghi giá trị mới lên cho lần sau. Không đoán theo tên: DB có nhiều bản ghi ẩn trùng tên.
- Ẩn tối đa 1.000 bản ghi mỗi phạm vi. Quá thì BLOCKED, vì `domain` đang rộng hơn cái màn hình đếm.

**Why:** Tạo mới mọi thứ thì dễ thiếu quyền, dễ kích hoạt mail và để lại rác. `sh.helpdesk.ticket` không xóa được, D0067 mỗi lượt để lại khoảng 875 ticket ẩn. Trước đó có bản ghi thật trong phạm vi đo là BLOCKED ngay, nên case ít khi sẵn sàng trên server có dữ liệu thật.

**How to apply:** Khi soạn `data` hoặc sửa `run/data/reuse.py`, `run/data/loader.py`. Nghi ngờ thì coi là không khớp và tạo mới: khớp nhầm làm sai kết quả, tạo thừa chỉ tốn thời gian. `sn.task.sla` không có `active` nên phải ghi `hide`. Trong lúc case chạy, người khác không thấy bản ghi bị ẩn, và nếu tiến trình chết thì chúng vẫn ẩn tới lượt chạy sau, `oqa workspace clean`, hoặc máy khác dọn hộ sau 1 ngày.
