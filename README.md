# odoo-test v3

Plugin Claude Code / Codex / Antigravity chạy testcase Excel trên Odoo bằng UI thật, kèm ảnh bằng chứng.

Luồng: `init` → `create-workspace` → `analyze <file.xlsx>` → `start <workspace>` → `run <session_id>`.

Sau khi xác nhận testcase, bạn có thể bấm **Chạy test** kể cả khi chưa có đủ script. Với script một phần, hệ thống chạy các lệnh đã chuẩn bị rồi giao AI tiếp tục trên cùng màn hình. Case chưa có script thì AI điều khiển từ đầu. Giữ phiên `/odoo-test:dashboard` mở để agent nhận việc và ghi kết quả.

## Phân tích Basic Design

Trong workspace, chọn **Tải file BD** để phân tích một file Excel. Nếu tài liệu nằm trong thư mục trên máy, nhập đường dẫn và bấm **Phân tích BD**. Giữ phiên agent mở. Bạn có thể xem từng màn hình và ô Excel gốc trong mục **Basic Design**.

Trong chat, dùng `/odoo-test:bd NAME PATH` với tên workspace và đường dẫn file hoặc thư mục. Dùng `oqa bd status --ws NAME` để xem sheet còn thiếu và `oqa bd search "khách hàng" --ws NAME` để tra cứu.

Khi phân tích testcase, agent đối chiếu các bước với BD của workspace. Nếu hai tài liệu mâu thuẫn, case chuyển sang **Cần thông tin** để bạn xác nhận. Workspace chưa có BD vẫn phân tích được testcase.

Xem [thiết kế](PLAN.md), [quy tắc làm việc trên repo](AGENTS.md) và [ghi chú kiểm thử v3](NOTES.md).

## Cài

- Claude Code: `claude plugin marketplace add maingocdoan1809/odoo-test#v3`, rồi `claude plugin install odoo-test@odoo-test-marketplace`.
- Codex: `codex plugin marketplace add maingocdoan1809/odoo-test --ref v3`, rồi `codex plugin add odoo-test@odoo-test-marketplace`.
- agy: `agy plugin install https://github.com/maingocdoan1809/odoo-test/tree/v3`.

Rồi chạy `/odoo-test:init`. Code cũ ở branch `studio-hybrid` và `v2`.
