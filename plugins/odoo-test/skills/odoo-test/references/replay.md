# Replay và script lưu

## Live và Replay là hai kết quả riêng
Live PASS/FAIL là lần chạy tạo ra evidence. Replay PASS/FAIL/BLOCKED/CANCELLED/NOT RUN (`oqa live replay CASE|all`) hiển thị riêng trên dashboard và trong Excel. Replay BLOCKED ghi lỗi chuẩn bị như thiếu action, dữ liệu khớp duy nhất hoặc phiên của vai trò. Replay có cửa sổ hiển thị bước hiện tại và tự đóng khi xong. Đóng cửa sổ đó là hủy replay và dừng các case còn lại của lượt. Chế độ nhanh (`--fast`, hoặc công tắc "Chạy nhanh" trên dashboard) đặt cả hai khoảng dừng xem về 0.

## Tốc độ
Chỉnh trên dashboard hoặc `oqa live replay ID --action-delay-ms 1000 --step-delay-ms 2000`. Mặc định 700 ms sau mỗi hành động và 1500 ms sau mỗi bước kiểm tra; 0 là tắt khoảng dừng đó. Không đưa các khoảng dừng xem này vào code hành động đã lưu. `timeout_s` vẫn là thời gian chờ tối đa cho một điều kiện của ứng dụng, không điều khiển tốc độ xem. `run start` lặp lại dùng lại phiên duyệt đang chờ khớp; chỉ dùng `--new-session` cho một lần chạy riêng.

`oqa live replay all --headless --fast --reuse-browser` giữ một tiến trình Playwright cho cả lượt. Mỗi case có context riêng cho từng vai trò. Phiên đăng nhập được dùng lại theo workspace, môi trường, database và tài khoản. Nếu case thay đổi cấu hình tài khoản hoặc đăng xuất, dùng tài khoản test riêng. Dashboard bật dùng lại browser cho replay hàng loạt.

Nếu bước có một trạng thái đích quan sát được, script có thể ghi `// transition: await page.waitForFunction(...);`. Điều kiện này thay khoảng chờ giao diện lắng, sau đó runner vẫn chạy kiểm tra kết quả đã lưu. Chọn một điều kiện chứng minh trạng thái mới trên đúng record. Khi fixture bấm Lưu bị timeout, runner tra lại khóa độc nhất của lượt để xác nhận bản ghi trước khi kết luận.

## Script chạy lại ngày khác
Mỗi case khai báo `replay_records`: danh sách `{record, how, detail}` cho mọi bản ghi case tạo hoặc dùng, với `how` là `run_key` (khóa riêng của lần chạy từ `oqa fixture key`), `captured` (id lưu vào biến bằng `capture_id`, `detail` là tên biến, dùng `$OQA_ID(tên)`) hoặc `existing_ref` (`detail` là text của một tham chiếu đã khai báo). Case không dùng bản ghi nào thì ghi lý do vào `replay_records_none_reason`. Trình kiểm tra chỉ xét khai báo này, không đọc câu chữ của bước; script có sống qua lần chạy sau hay không do lần replay kiểm chứng.

Ghi luồng chạy bằng `oqa live act ... --record`. Các helper như `capture_id` và `upload_csv` tự ghi hành động. Bước đầu bắt đầu bằng `await page.goto(...)`. Nếu nộp `--verified-code FILE`, giữ các hành động đã ghi đúng thứ tự.

Khi sitemap có XML ID của window action, dùng `oqa live act CASE --agent AGENT --browser-command open-screen --browser-arg contacts.action_contacts` để mở màn hình. Nếu biết selector của một control duy nhất cần hiển thị, truyền thêm `--browser-arg '<selector>'`. Lệnh ghi XML ID và điều kiện chờ cho lần replay. Khi testcase yêu cầu kiểm tra đường đi qua menu hoặc quyền thấy menu, mở màn hình xuất phát rồi bấm menu theo testcase.

```js
await page.goto($OQA_ACTION("oqa_harness.request_action"));
await page.goto($OQA_ACTION("oqa_harness.request_action", "oqa.harness.request", "name", "RUN_FIXTURE_KEY"));
```

Dùng khóa do `oqa fixture key` trả về thay cho `RUN_FIXTURE_KEY`. Runner truy vấn action và bản ghi bằng quyền của profile trên môi trường đang chạy. Dùng `$OQA_RECORD("model", "field", "value")` khi cần ID và `$OQA_LABEL("model", "field", "value")` khi cần tên hiển thị. Tham chiếu văn bản của fixture `$ref` được tra lại bằng tên hoặc mã lúc chạy. Các biểu thức dùng chuỗi JSON dấu nháy kép và áp dụng cả cho script xuất ZIP.

Khi replay đạt, bản tổng kết knowledge có thể đề xuất các XML ID và locator kỹ thuật đã dùng dưới đúng profile và môi trường. Duyệt lại ứng viên trước khi lưu vào workspace. Căn cứ nghiệp vụ vẫn lấy từ BD hoặc testcase.

Khi nộp bước, dùng `--target LOCATOR --shows TEXT` với vùng kết quả và nội dung quan sát được. Oqa kiểm tra các số và giá trị trích dẫn trong kỳ vọng trên vùng đó. Với điều kiện cần đếm, so sánh hoặc xác nhận phần tử vắng mặt, truyền `--assert-code FILE` gồm các dòng `await page.waitForFunction(...)` chỉ đọc. Kiểm tra này chạy ở cả Live và replay. Bước PgAdmin dùng kết quả truy vấn khi chạy Live. Khi replay, bước đó kiểm tra phần kết quả hiển thị trên Odoo.

`oqa live replay all` trả mã thoát 1 nếu có case replay lỗi hoặc bị hủy.

## Độ phủ workbook

`oqa coverage --ws WORKSPACE --session SESSION` đọc từng bước của phiên. Mỗi bước đã duyệt liên kết tới các số bước và dòng kỳ vọng gốc. Planner mô tả cách thao tác và kiểm tra hoặc ghi rõ khoảng trống. Số bước có phương án bao gồm các bước có kế hoạch đầy đủ và các bước đã có script được replay thành công. Số bước thực chạy đếm các bước PASS hoặc FAIL của lượt gần nhất có quan sát và ảnh còn trên đĩa, kể cả bằng chứng được mang tiếp khi chạy nối. Hai số dùng cùng mẫu số là số bước của kế hoạch đã duyệt, hoặc số bước gốc với case chưa phân tích. Một dòng không có bước vẫn xuất hiện với lý do. Bảng cuối sheet tổng hợp chỉ ra dòng workbook, bước và lý do, rồi xếp các thao tác còn thiếu theo số lần xuất hiện.
