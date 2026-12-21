---
name: analyze
description: Đọc cả file testcase Excel (định dạng không cố định, có ô gộp) và viết lại thành analysis.json có cấu trúc cố định, dựa vào sitemap, Basic Design và source của workspace.
argument-hint: "<file.xlsx> --ws NAME"
---

# /odoo-test:analyze

Đầu vào: một file `.xlsx` và tên workspace (hỏi nếu thiếu, `oqa workspace list` để chọn). Đầu ra: một analysis đã lưu, có `id`.

Định dạng và ví dụ của `analysis.json` nằm ở [analysis-format.md](analysis-format.md). Đọc file đó trước khi viết.

1. `oqa analyze read FILE --ws NAME`. Lệnh in id của analysis, từng sheet với ô gộp đã giải (`D5:D9 [merged]` là một khối áp dụng cho cả 5 dòng), cộng phần context (ngôn ngữ, file sitemap, thư mục Basic Design). **Đọc hết**, kể cả sheet ẩn. Không cắt đầu ra bằng `head`.
2. Hiểu ngữ cảnh trước khi viết: đọc file sitemap để biết menu và model thật, đọc Basic Design nếu có. Với mỗi màn hình case đi qua, chạy `oqa survey ACTION --ws NAME` để biết field và nút có thật, field nào bắt buộc.
3. Viết `analysis.json` vào `~/.odoo-test/workspaces/NAME/analyses/ID/draft.json` (không ghi vào thư mục dự án). Việc của bạn:
   - Tách case. Mỗi dòng đánh số (`1. ... 2. ...`) trong một ô là một step riêng.
   - Gắn kết quả mong đợi đúng step của nó. Dòng con ("- Layout") thuộc dòng cha ngay trên nó.
   - Viết lại câu viết tắt hoặc ngầm hiểu cho rõ nghĩa, dùng tên menu, model, field thật của Odoo.
   - `quote` phải trích đúng chữ trong ô `ref`. Phần viết lại nằm ở `action` và `expected`, không nằm ở `quote`.
   - Thiếu vai trò, dữ liệu mẫu hay tiền đề mà không suy ra được: không bịa. Ghi vào `questions`, `verdict` là `needs_info`.
   - Không phải testcase hoặc không kiểm tra được trên giao diện: `verdict` là `skip` kèm `skip_reason`.
4. `oqa analyze submit DRAFT --ws NAME`. Lệnh trả mọi lỗi một lượt (quote không có trong ô, step chứa hai dòng đánh số, thiếu `expected_source`...). Sửa hết rồi gửi lại.
5. `oqa analyze answers ID --ws NAME` cho biết người dùng đã trả lời câu nào và bỏ qua case nào (làm trên dashboard). Có thì phân tích lại theo đó rồi gửi lại cùng id.
6. `oqa analyze show ID --ws NAME` để xem lại. Có case `needs_info` thì hỏi người dùng các câu trong `questions`, cập nhật rồi gửi lại.
7. Báo cho người dùng: id, số case `ready`, `needs_info`, `skip`. Bước tiếp theo: `/odoo-test:start NAME`.

Không thêm step hay điểm kiểm tra mà file không có.
