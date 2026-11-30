# Regression

Workspace liệt kê các môi trường (`main` cùng staging, production... với tài khoản và mật khẩu riêng) trong `oqa init`.

- `oqa regress --env NAME` chạy lại mọi script đã lưu ở môi trường đó, đổi URL của Odoo sang môi trường được chọn và ghi kết quả theo script và môi trường. Mã thoát 1 khi có case FAIL, BLOCKED hoặc CANCELLED.
- `oqa regress --env NAME --fast --reuse-browser` giữ một browser cho cả lượt, nạp phiên đúng tài khoản vào context riêng cho từng case và vai trò. Thêm `--headed` để theo dõi trên cửa sổ thật. Kết quả JSON có số case pass ngay lượt đầu, p50, p95 và thời gian chuẩn bị, thao tác, assertion, kết thúc thu bằng chứng.
- `oqa regress --ws WORKSPACE --env QA --fast --jobs 4 --summary --json` chạy các script đã lưu bằng bốn worker headless, mỗi worker dùng lại browser và phiên đăng nhập. Dùng môi trường QA và nhóm case có dữ liệu độc lập, kể cả khi cùng vai trò. Dùng `--cases ID1,ID2` để chọn nhóm. Chạy tuần tự với `--jobs 1` cho nhóm có phụ thuộc, sửa cấu hình chung hoặc cập nhật cùng bản ghi.
- Đọc `metrics.wall_s` để đo thời gian cả lượt, `p50_s` và `p95_s` để tìm case chậm. `--fast` đưa các khoảng dừng dùng để xem về 0, giữ các điều kiện chờ và assertion của script.
- `--summary` trả số tổng và chi tiết các case có kết quả khác PASS. Kết quả từng case được lưu và có trong `--matrix`. Bỏ `--summary` để lấy chi tiết của toàn bộ case ngay trong đầu ra.
- Lượt replay dùng lại browser lưu trace nội bộ khi FAIL hoặc BLOCKED. Tải trace ở chi tiết testcase trên dashboard hoặc lấy đường dẫn từ kết quả JSON, rồi mở bằng `playwright show-trace <file.zip>`. Trace có nội dung của phiên kiểm thử.
- `oqa regress --matrix` và tab Scripts trên dashboard hiển thị bảng kết quả, mỗi script nối với testcase qua đường dẫn workbook và ID case.
- Script chạy tay (`node replay.mjs`, `OQA_ENV=NAME`) ghi `result.json` và thoát 0/1; `oqa results import <folder>` đưa kết quả lên dashboard.
- `--video on|fail` quay video kèm ghi chú từng bước (`fail` chỉ giữ video của cả lần chạy khi script FAIL, lần PASS không giữ video; tắt khi dùng `--fast`).
