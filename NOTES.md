# Ghi chú kiểm thử OQA v3

## 21/12/2026 · Odoo 19 trên Windows

**Cả 12 case Sales đều PASS sau khi chạy lại hai case bị chặn.** Bộ này kiểm tra chuyển dạng xem, tìm kiếm và cách runner xử lý nhãn nút sai. Các case chỉ đọc dữ liệu nghiệp vụ.

### Thời gian thực thi

| Tình huống | Số case | Thời gian mỗi case |
| --- | ---: | ---: |
| Script không cần sửa nhãn nút | 4 | 3–7 giây |
| Gặp nhãn sai lần đầu trên một màn hình | 3 | 13–15 giây |
| Dùng lại cách sửa đã kiểm chứng | 5 | 4–5 giây |

Tổng thời gian của 12 lượt đạt là **82 giây**, trung bình **6,8 giây/case**. Với mỗi case, lấy mốc từ lệnh đầu đến khi ghi kết quả ở lượt chạy thành công cuối cùng. Phép tính này bỏ qua thời gian mở trình duyệt, các lượt chạy trước, thời gian điều tra lỗi và xuất Excel. Trong bài thử, script kiểm tra nút đích rồi gửi bản sửa đã định trước. Khi agent phải tự tìm cách sửa, thời gian có thể dài hơn.

### Các lỗi đã kiểm chứng

- **Lặp lại lỗi nhãn nút.** Sau khi case PASS, các case trong cùng phiên có thể dùng lại cách sửa `click` hoặc `dialog.click` nếu gặp cùng nhãn sai, kể cả khi khác chữ hoa hoặc khoảng trắng. Runner kiểm tra màn hình, hộp thoại và nút đích. Nếu nút gốc còn hiện, hoặc nút thay thế không duy nhất hay đã bị vô hiệu hóa, runner giữ cách tìm ban đầu. Tra sự kiện `patch-reused` trong `journal.jsonl` để biết case nguồn. Kỳ vọng của testcase và recipe đã duyệt vẫn giữ nguyên.
- **Danh sách có nhiều nút.** Trên màn Báo giá, đọc từng nút mất 5,84 giây, vượt giới hạn 5 giây nên runner bỏ lỡ cách sửa. Khi đọc nhãn theo nhóm rồi kiểm tra lại nút đích, cùng thao tác mất 0,17 giây trong lần đo lại.
- **Báo cáo bán hàng.** Hai case chuyển giữa biểu đồ và bảng tổng hợp bị chặn vì PostgreSQL trên máy thử không nhận múi giờ `Asia/Saigon` của tài khoản Odoo. Sau khi chọn `Asia/Ho_Chi_Minh` trong **My Preferences → Calendar**, đăng nhập lại và chạy `oqa run SID --rerun`, cả hai đều đạt. Nếu Odoo trả lỗi khi tải dữ liệu của màn hình, kiểm tra lý do `BLOCKED` trước khi sửa locator.

Một phiên riêng có ba case PASS đã kiểm tra đường chạy khi có đủ script, chỉ có script mở màn hình và khi AI điều khiển từ đầu. Thời gian phiên này không tính vào bảng trên.

### Đợt kiểm thử tiếp theo

Ưu tiên độ ổn định và khả năng tự xử lý lỗi. Dự kiến thử 30–50 case có nhập liệu, onchange, bảng con, hộp thoại và phân quyền. Ghi riêng thời gian chạy script, thời gian chờ AI và số lần phải sửa lại cùng một lỗi. Đo thêm thời gian toàn phiên từ lúc bấm chạy đến khi có báo cáo Excel.
