# Theo dõi lượt thử reply vào ticket đã đóng

Phiên `20261211-170303-ce82` ngày 11/12/2026 dùng plugin oqa `2.3.1` trên Windows và workspace `astralink_local`. Backend `localhost:8081` được xác nhận riêng cho lượt này. Bộ gồm 10 case trong workbook `D0007_Reply_Closed_Ticket_10_Cases.xlsx`, dựa trên D0007, sheet `Ticket Logic`, và luồng Mail to Ticket CR0006.

## Kết quả lúc dừng

| Case | Kết quả lưu trong tool | Bằng chứng |
| --- | --- | --- |
| `MAIL-CLOSED-01` | `STOPPED`, chưa có verdict cuối | Lượt đầu chạm giới hạn 16 lượt gọi agent và trả về `BLOCKED`. Lượt thử lại qua cả 3 bước UI trong 78,7 giây. Origin Incoming Emails hiển thị `Success`, có đúng một ticket mới theo Subject thử, số ticket mới khác ticket gốc và ticket gốc vẫn `Closed`. Phiên dừng trước khi xác nhận verdict. |
| `MAIL-CLOSED-02` | `PASS`, replay `PASS` | Reply giữ nguyên Subject được xử lý thành công. Related Email của ticket gốc có thêm email thử và danh sách vẫn chỉ có một ticket khớp Subject. |
| `MAIL-CLOSED-03`–`04` | `STOPPED` | Đã mở trình duyệt để thăm dò. Chưa có verdict. |
| `MAIL-CLOSED-05`–`10` | `QUEUED` | Chưa chạy. |

Từ lúc xác nhận đến lúc dừng mất khoảng 17 phút, tính cả việc kiểm tra lại endpoint và các lần sửa script. Tool ghi 19 lượt gọi agent và 8 lần sửa script cho case 01 qua các lượt chạy. Số liệu này là mốc so sánh cho lần kiểm chứng sau.

## Vấn đề quan sát được

| Vấn đề | Quan sát tại phiên |
| --- | --- |
| Endpoint chỉ được phát hiện khi mở trình duyệt | Launcher và dashboard chạy trên Windows, còn workspace trỏ tới backend ở cổng `8081`. Phiên đã phải dừng để xác nhận lại backend trước khi ghi dữ liệu thử. |
| Brief thiếu cách chuẩn bị có thể chạy được | BD nêu điều kiện Subject, còn sitemap chỉ ra các trường và màn hình. Agent phải dò thêm loại Contact hợp lệ, các trường bắt buộc theo Contract và Category, cùng thứ tự lưu trước khi chuyển ticket sang Closed. |
| Kế hoạch chưa khớp với API chạy test | Bước 2 nói nạp reply, nhưng linter chỉ cho phép `data.mail_in` trong `o.setup()` trước bước 1. Script phải chuẩn bị ticket, đóng ticket, nạp reply theo đúng thứ tự rồi thu bằng chứng ở các bước UI đã duyệt. |
| Kiểm tra nhắm vào dữ liệu UI không hiển thị | Related Email chỉ hiện người gửi, người nhận, thời gian và trạng thái trong danh sách dùng ở case 01. Form Origin Incoming Email không hiện nội dung body mà script dùng làm dấu nhận diện. Cả hai lỗi đều làm gián đoạn case dù luồng mail đã chạy. |
| Retry làm trùng dữ liệu thử | Một số lượt sửa tạo thêm ticket gốc với cùng Subject. Tìm gần đúng theo Subject mở nhầm hoặc gặp nhiều bản ghi. Mở ticket gốc theo mã bản ghi vừa tạo và dùng mã riêng trong Subject của reply đã khắc phục được vòng chạy lại. |
| Dashboard thiếu tiến độ chuẩn bị | Các thao tác chuẩn bị diễn ra trước bước có số. Trong thời gian agent đang tạo Contact, đóng ticket hoặc sửa script, người dùng chưa thấy bước nào chạy trên dashboard. |

Trong phiên đã lưu một ghi chú chung về cách chuẩn bị được kiểm chứng. Contact cần được tạo từ màn Customer Information có `partner_type=contact`. Ticket gốc cần lưu Contract, Contract Type, Large Category và Medium Category khi còn mở, rồi mới chuyển sang `Closed`. Origin Incoming Emails dùng Subject có mã riêng và trạng thái `Success` để nhận diện lượt thử. Case 02 đã dùng lại cách chuẩn bị này và qua được cả lượt chạy và replay.

## Checklist cải thiện

- [ ] Hiện workspace, endpoint Odoo thực tế và phiên bản plugin ngay khi duyệt. Nếu endpoint thay đổi, xác nhận lại trước khi chạy các thao tác ghi.
- [ ] Đưa cách chuẩn bị đã kiểm chứng vào preflight hoặc brief dùng chung theo workspace. Kiểm tra sớm Contact phù hợp, alias thử, các trường phụ thuộc và cách chuyển sang Closed.
- [ ] Sinh kế hoạch hợp lệ với API ngay ở bước phân tích. Ghi rõ thứ tự tạo thread, đóng ticket, nạp reply và sau đó thu bằng chứng UI. Kiểm tra vị trí `o.setup()` trước khi giao script cho runner.
- [ ] Đối chiếu phép kiểm tra với widget và cột thật sự dùng để lấy bằng chứng. Với bộ này, liên kết mail bằng Subject có mã riêng và `Success` ở Origin Incoming Emails, rồi kiểm tra Ticket No cùng lịch sử email trên form ticket.
- [ ] Khi retry, giữ định danh bản ghi đã tạo nếu có thể tiếp tục an toàn. Nếu cần tạo lại dữ liệu, sinh khóa riêng cho lần chạy mới. Kiểm chứng lỗi sửa phép kiểm tra không làm phát sinh bản ghi trùng.
- [ ] Hiện trạng thái chuẩn bị, bước đang thực hiện, lỗi gần nhất và lần retry trên dashboard. Tách thời gian chuẩn bị và thời gian chạy các bước kiểm tra.
- [ ] Chạy lại case 01 và 02 trên môi trường đã xác nhận, ghi thời gian tới bước UI đầu tiên, số lượt gọi agent, số lần tạo fixture và verdict cuối. Chỉ mở rộng sang case 03–10 sau khi hai case đầu có bằng chứng lặp lại được và giảm số vòng sửa.

Tệp cục bộ để đối chiếu là workbook đã nhập và thư mục phiên `20261211-170303-ce82` của workspace. Bằng chứng case 01 ở `cases/MAIL-CLOSED-01/retry3/live1/result.json`. Kết quả đã xác nhận của case 02 nằm trong phiên và các tệp replay.
