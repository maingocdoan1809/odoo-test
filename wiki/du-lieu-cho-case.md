---
slug: du-lieu-cho-case
scope: oqa analyze, oqa run
updated: 2026-12-31
---

# Case tự mang dữ liệu, tool nạp rồi thu hồi

Doan chốt ngày 2026-12-23, đổi điểm 2, 3, 7 ngày 2026-12-24: bỏ `odoo shell`, chỉ dùng RPC. Thiết kế ở PLAN.md mục 10.1 và 10.2.

## Đã chốt

1. Dữ liệu là khóa `data` trong recipe, được duyệt và tính vào digest cùng recipe. Không dùng script ngoài.
2. Mỗi bản ghi tạo ra có external_id, module `__oqa__`, ghi cùng transaction với bản ghi vì tạo bằng `load` (hàm import của Odoo). Sổ trên máy ghi mọi thứ đã tạo và đã sửa, nên lượt bị ngắt thì lượt sau vẫn dọn được.
3. Dùng ORM qua RPC, không dùng SQL. Giá trị RPC không đặt được (ví dụ `create_date`) thì chưa hỗ trợ.
   - Field bị `create` của Odoo ghi đè nhưng `write` giữ được thì khai báo `after` ở mục `records` (chốt 2026-12-31, `resolution_lead_time` của Case). Chỉ dùng cho đầu vào của màn đang test, xem [khong-nap-san-dap-an](khong-nap-san-dap-an.md).
4. Sửa bản ghi có sẵn thì lưu giá trị cũ trước, xong trả lại. External_id không lo được việc này.
5. Xem [dung-lai-truoc-tao-sau](dung-lai-truoc-tao-sau.md). Ưu tiên mượn bản ghi có sẵn (Case, khách hàng) hơn là tạo mới, để không gửi mail hay gọi hệ thống ngoài.
6. Tool tự xếp nhóm. Case chỉ xem bản ghi của chính nó chạy song song. Case xem số liệu cả DB chạy lần lượt, sau các case kia. Không chắc thì coi là xem cả DB. Các case cùng một bộ dữ liệu dùng chung một lần nạp.
7. Chỉ nạp qua RPC, bằng profile `admin` của workspace. Bản ghi để mượn (`pick`) thì tìm bằng tài khoản đang test.
   - Thiếu quyền trên model thì tạo server action tạm chạy bằng `sudo()` (`run/data/elevated.py`), chỉ trả lời đúng user tạo ra nó, chỉ xóa bản ghi có external_id `__oqa__`. Hết lượt thì xóa. Đủ quyền thì không tạo.
   - Chỉ thu hồi thứ có trong sổ của máy này. `__oqa__` của máy khác thì đếm và báo, quá 1 ngày mới dọn hộ. Giá trị cũ của `change` lưu cả trong DB để máy khác trả lại được.
   - Trả lại giá trị cũ chỉ khi giá trị hiện tại vẫn là giá trị tool ghi. Bản ghi có dữ liệu của người khác gắn vào (`cascade`) thì không xóa.
   - `{tag}` (đuôi mã phiên + mã case) cho tên tự do. Không tự gắn vào mọi tên, vì có case cần đúng tên trong testcase.
8. Mỗi DB chỉ một phiên chạy một lúc. Phiên bấm sau xếp hàng và cho biết đang đợi phiên nào.
9. Không nạp được dữ liệu thì case là BLOCKED, không chạy trên dữ liệu sai.
10. Case xem số liệu cả DB mà vướng thì không giữ browser: thu hồi dữ liệu, nhường chỗ cho case khác, AI sửa xong thì nạp lại và chạy từ đầu. Đây là ngoại lệ của điểm 1 và 3 trong [run-goi-ai-ngay](run-goi-ai-ngay.md).

**Why:** Người dùng thật test trên server dev ở máy khác, không có `odoo shell`, nên bản shell làm mọi case có `data` BLOCKED ở đó. Trước đó, chạy D0064 ngày 2026-12-23, nút Run không nạp dữ liệu nên dashboard hiện `0件`. Khi nạp bằng script ngoài cùng lúc, TC-10 hiện dữ liệu của TC-09.

**How to apply:** Khi sửa cách nạp, cách xếp case trong `run/pool.py`, recipe hoặc bước analyze. Mỗi lần gọi RPC là một transaction riêng: phải ghi sổ trước khi gửi, và lỗi giữa chừng thì tự thu hồi phần đã tạo. `load` coi ô trống là xóa giá trị, nên các dòng khác bộ field phải gửi riêng để giữ giá trị mặc định của Odoo. Khóa DB chỉ có tác dụng trên một máy, hai máy cùng test một DB vẫn thấy dữ liệu của nhau.

**Gotcha:** `unlink` trả về thành công chưa chắc đã xóa. `nev_helpdesk` ghi đè `unlink` thành `active = False` cho `sh.helpdesk.ticket`, `res.partner` và nhiều model khác, nên phải tìm lại sau khi xóa. `create` của ticket còn gửi mail khi có `assignment_group_id`. Vì vậy ưu tiên `pick` ticket có sẵn.

**Gotcha:** `load` lên bản ghi có sẵn (bản ghi test đã archive được dùng lại) không ghi field readonly, nên tool `write` thêm các field đó. Vì dùng lại bản ghi cũ, một case nạp đúng chưa chứng minh được bản ghi tạo mới cũng đúng.
