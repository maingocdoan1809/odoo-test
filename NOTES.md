# Ghi chú kiểm thử OQA v3

## 22/12/2026 · Chạy song song trên `rtd_dev`

**19/19 case PASS với 3 browser, 271 giây.** Sau khi bật Discounts và Variants, O19-11 và O19-17 cũng đạt. O19-15 vẫn chưa chạy vì cần hai tài khoản.

| Số browser | Thời gian 19 case | Kết quả |
| ---: | ---: | --- |
| 1 | 475 giây | 17 PASS, 2 BLOCKED (chưa bật Discounts và Variants) |
| 3 | 271 giây | 19 PASS |
| 4 | 227 giây | 18 PASS, 1 FAIL sai do lỗi nhập dòng bên dưới |
| 4, sau khi sửa | 235 giây | 19 PASS |

Mặc định là 3. Ở lượt 4 browser đầu tiên, tiến trình Odoo dùng trung bình 0,68 nhân CPU. Chưa đo lại 3 browser sau khi sửa lỗi nhập dòng.

- **FAIL sai ở O19-11.** Nhập xong cột cuối, phím Tab mở một dòng mới và tool gõ tiếp số lượng, chiết khấu vào dòng đó. Tool giờ bám đúng dòng đang nhập, quay lại dòng đó nếu bị nhảy đi.
- **Hộp "Configure your product"** hiện khung trước, nội dung sau. `label.fill` và `label.choose` chờ nhãn xuất hiện tối đa 3 giây.

## 22/12/2026 · 20 case nhiều module trên `rtd_dev`

**17 PASS, 2 BLOCKED, 1 case chưa chạy.** Bộ case có bán hàng, hóa đơn, thanh toán, mua hàng, danh bạ, nhân sự và module thiết kế báo cáo. Mỗi case tự tạo dữ liệu riêng với tiền tố `AUTO_TEST_`.

| Chỉ số | Kết quả |
| --- | ---: |
| Case có recipe chạy hết, không cần AI | 17/19 |
| Lần AI phải sửa lệnh hoặc điều khiển thay | 0 ở lượt cuối |
| Tổng thời gian 19 case | 475 giây |
| Thời gian mỗi case PASS | 9–42 giây |
| Thời gian mỗi lệnh UI | khoảng 0,86 giây |

Thời gian tính từ lệnh đầu đến khi ghi kết quả của lượt cuối, không gồm lúc soạn recipe, sửa tool và chạy lại. Recipe đã được chỉnh qua các lần chạy thử trên cùng database, nên con số 0 lần nhờ AI chưa đại diện cho một file testcase mới. Khi đối chiếu kỳ vọng với giá trị đọc được của 17 case PASS, chưa thấy PASS sai. Chưa có người kiểm tra lại độc lập trên Odoo.

- **O19-11** dừng vì Odoo đang tắt tùy chọn Discounts, **O19-17** dừng vì tắt Variants.
- **O19-15** cần hai tài khoản: trưởng phòng nhân sự và nhân viên thường.
- **Menu Print giữ dữ liệu cũ.** Mẫu báo cáo vừa Publish chỉ hiện trong menu Print của danh sách đã mở trước đó sau khi tải lại trang. Recipe dùng lệnh `reload`.
- **Ghi file trên Windows.** Phiên chạy từng dừng đột ngột vì dashboard đang đọc file trạng thái đúng lúc engine ghi đè. Hàm ghi JSON giờ thử lại trong tối đa một giây.
- **Browser bị đóng giữa case.** Lượt chạy sau làm lại case đó từ lệnh đầu với dữ liệu mới, thay vì chạy tiếp trên màn hình trống.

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
