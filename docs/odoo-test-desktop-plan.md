# Kế hoạch app desktop quản lý test Odoo

## 1. Luồng tester sử dụng

1. **Tạo phiên.** Chọn workspace, môi trường, tài khoản test và file Excel. App dùng bộ đọc workbook của `oqa` để giữ nguyên nội dung đầu vào và vị trí sheet/hàng. Với file chưa nhận diện được bố cục, tester xem trước và xác nhận lại cách đọc.
2. **Phân tích và chỉnh testcase.** AI đề xuất mục tiêu, bước chạy, kỳ vọng, màn hình và template phù hợp. Tester có thể thêm, sửa, xóa và chọn case cần chạy. Mỗi lần sửa ảnh hưởng đến cách chạy sẽ đưa case về trạng thái cần phân tích hoặc chuẩn bị lại.
3. **Duyệt và chạy.** App hiển thị workspace, profile, testcase được chọn và phiên bản template sẽ dùng. Tester xác nhận trước khi chạy. Chi tiết phiên có tiến độ theo case và bước, lý do lỗi, kỳ vọng, kết quả thực tế và bằng chứng. Tester có thể dừng, tiếp tục, chạy lại case lỗi và xuất Excel theo phiên.
4. **Quản lý workspace.** Xem URL, database hiện có, phiên bản Odoo, thông tin kết nối, profile tài khoản và ngôn ngữ. Workspace có sitemap riêng, nút nạp lại theo profile, lịch sử thay đổi, thư viện BD và thư viện custom command.

## 2. Dùng lại `oqa` ở đâu

| Nghiệp vụ | Dùng lại | Phần app bổ sung |
| --- | --- | --- |
| Nhập workbook, tạo và sửa phiên | Bộ đọc workbook, các thao tác `session new`, `read-layout`, `patch-cases`, `import-cases`, `drop-cases` và trạng thái phiên hiện có | Bộ chọn file, bảng xem trước, thông báo lỗi có vị trí ô và giao diện sửa testcase |
| Phân tích và chuẩn bị script | `session prompt`, `import-analysis`, env-check, sitemap và quy trình điều phối hiện có | Một hàng đợi AI theo phiên. Worker lấy dữ liệu case, BD và template tương thích, trả phân tích có cấu trúc rồi chuẩn bị script bằng API `oqa`. App hiển thị lỗi để chạy lại đúng công đoạn |
| Duyệt, thực thi và bằng chứng | Gate xác nhận, `oqa batch`, event stream, cơ chế dừng/chạy lại, kiểm tra bằng chứng trên UI và xuất Excel hiện có | Một tiến trình runner chạy nền độc lập với cửa sổ. App nối lại theo mã phiên và chỉ hiển thị trạng thái đã được engine ghi nhận |
| Môi trường, profile và BD | `oqa.workspace`, trình build sitemap theo profile, chỉ mục BD của workspace và liên kết BD theo model | Màn hình cấu hình, đồ thị sitemap, phần ghi chú nghiệp vụ theo màn hình, và xem chênh lệch khi nạp lại |
| Custom command | Các helper UI, lint, preflight và replay của `oqa` | Recorder cho người dùng, kho template có phiên bản, bộ chọn template tương thích và đăng ký custom command. Telemetry của `oqa.run.commands` hiện ghi lệnh từ script đang chạy. Luồng ghi thao tác tay cần được xây thêm |

App Windows gọi engine qua lớp adapter có kiểu dữ liệu ổn định. Có thể bắt đầu bằng các lệnh JSON hiện có và chuyển các thao tác chia sẻ sang API Python dùng chung khi cần. Desktop và plugin tiếp tục mở cùng phiên qua kho trạng thái của `oqa`. Thông tin đăng nhập đi qua cơ chế lưu bí mật của workspace. Worker AI nhận profile và thông tin màn hình cần thiết cho testcase.

## 3. Custom logic cho phiên bản và dự án Odoo

### Từ thao tác tay thành template

1. Chọn workspace, profile và nút trên sitemap, rồi **Bắt đầu ghi**. App mở một trình duyệt Odoo dành cho buổi ghi. Recorder lưu các thao tác nghiệp vụ có thể review như mở màn hình, điền trường và chọn hành động. Giá trị nhạy cảm được loại tại nơi thu thập. Tester chủ động đánh dấu bước xác nhận và nhập kỳ vọng.
2. **AI tạo bản nháp** từ thao tác, metadata màn hình, BD và API `oqa`. Ví dụ `Xác nhận báo giá` nhận `quotation` và `expected_state`, mở báo giá, xác nhận và kiểm tra trạng thái bằng UI. Template dùng semantic fields và helper sẵn có, với input, output, điều kiện trước và bằng chứng có thể kiểm tra.
3. Người dùng xem lại sự kiện, biến đầu vào, script và phạm vi áp dụng. **Chạy thử** trên workspace kiểm thử có sẵn bằng lint, preflight và runner. Chỉ bản đã được người dùng xác nhận mới xuất hiện trong danh sách AI được phép gọi. Bản đang dùng có thể được thay bằng revision mới sau một lần duyệt riêng.

### Cách AI chọn và dùng template

- Mỗi revision lưu khóa command, workspace hoặc phạm vi chia sẻ, phiên bản Odoo được hỗ trợ, module, model, XML ID của action/view, profile cần thiết, schema tham số, tham chiếu BD và kết quả chạy thử gần nhất.
- Lọc theo workspace, Odoo version, module và màn hình trước khi xếp hạng. Ưu tiên template của workspace hiện tại, sau đó mới đến template dùng chung đã khai báo tương thích. Khi nhiều template cùng phù hợp hoặc sitemap vừa thay đổi tại màn hình liên quan, đưa ra để tester kiểm tra lại.
- AI đề xuất template và lý do trong bản phân tích. Case khi chạy chốt `command@revision` cùng bộ tham số đã duyệt. Phiên cũ tiếp tục tham chiếu revision cũ để replay có thể tái hiện đúng logic. Khi không có template phù hợp, AI chuẩn bị script từ API có sẵn của `oqa` và ghi lý do.
- Giữ nguyên nguyên tắc `oqa`: kết quả testcase được xác minh trên UI. RPC write nằm trong `o.setup()` cho dữ liệu chuẩn bị đã được chấp thuận. Template được thực thi bằng runtime OQA với quyền của profile đã chọn.

## 4. Sitemap và BD trong workspace

- Đồ thị hiển thị module, menu, action và màn hình theo sitemap của profile. Chọn một nút để xem model, view type, XML ID, tài liệu BD liên kết, quy tắc riêng và custom command đang áp dụng. Có tìm kiếm và lọc module để làm việc với sitemap lớn.
- Tester thêm hoặc sửa ghi chú nghiệp vụ tại nút, kèm điều kiện, kết quả mong đợi và tài liệu nguồn. Gắn ghi chú theo workspace và định danh ổn định của màn hình. Khi refresh, màn hình bị đổi hoặc mất sẽ được gắn cờ để rà soát. Ghi chú và template vẫn liên kết với revision đã dùng khi chạy phiên cũ.
- Với tài liệu Basic Design đã lập chỉ mục, app dùng nguồn hiện có của `oqa`. Ghi chú thêm trên graph là phần quy tắc của workspace và có thể được đưa vào prompt theo màn hình.

## 5. Các mốc triển khai

| Mốc | Điều kiện nghiệm thu |
| --- | --- |
| 0. Duyệt prototype HTML | Bấm thử được tạo phiên, phân tích, sửa/xóa case, chạy mô phỏng, cấu hình workspace, nạp sitemap, gắn BD, ghi và xuất bản template, rồi thấy template được đề xuất ở phiên kế tiếp |
| 1. Desktop và adapter OQA | Mở được trên Windows. Nhập một workbook thật vào workspace hiện có, thấy đúng case và nguồn Excel. Phiên mở được từ app và CLI |
| 2. Điều phối AI và chạy test | Một workbook đi hết từ phân tích đến báo cáo Excel. Việc đóng/mở cửa sổ không làm mất tiến độ. Kết quả và ảnh được đối chiếu với runner OQA |
| 3. Workspace, sitemap và BD | Đổi profile, nạp lại sitemap, xem thay đổi, thêm quy tắc vào màn hình và xác nhận AI nhận đúng BD liên quan |
| 4. Recorder và custom command | Ghi một luồng thật, tổng quát hóa tham số, chạy thử bằng OQA, duyệt revision rồi áp dụng lại ở hai testcase. Case khác workspace hoặc version không tương thích không được tự gắn template |

Prototype dùng dữ liệu mẫu trong trình duyệt. Giao diện tham khảo mẫu Ledger của Forma UI cho điều hướng theo workspace, thanh tổng hợp, bảng và khung chi tiết. Chốt bố cục và các điểm xác nhận ở mốc 0 trước khi triển khai desktop. Các mốc sau dùng môi trường Odoo và database Windows hiện có. [Forma UI · Ledger](https://github.com/maingocdoan1809/minimal-tonal-ui/blob/5b9af7e933968870877a8f5c39ebe2d86fb75b7e/references/studio/ledger.md)
