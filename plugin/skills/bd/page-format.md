# Mẫu trang Basic Design

Thay dữ liệu ví dụ bằng nội dung của workbook đang đọc. Giữ đủ sáu mục theo thứ tự. Mục không có dữ liệu ghi `Không có.` thay cho bảng hoặc danh sách. Mục đích cần ít nhất một câu mô tả màn hình.

```markdown
---
format: oqa.bd/1
source: Sales/BD.xlsx
sha256: <giá trị khi đọc>
sheet: Báo giá
screen: Báo giá
model: sale.order
action: sale.action_quotations
menu: Bán hàng/Báo giá
---
# Báo giá
## Mục đích
Nhân viên bán hàng lập và xác nhận báo giá.
## Field
| Field | Nhãn | Kiểu | Bắt buộc | Điều kiện | Ghi chú | Ref |
|---|---|---|---|---|---|---|
| partner_id | Khách hàng | many2one | Có | Khi tạo | - | Báo giá!B5:G5 |
## Nút và thao tác
| Nút | Nhãn | Điều kiện hiện | Kết quả | Ref |
|---|---|---|---|---|
| action_confirm | Xác nhận | Nháp | Đã xác nhận | Báo giá!B9:F9 |
## Trạng thái và luồng
| Từ | Đến | Điều kiện | Ref |
|---|---|---|---|
| Nháp | Đã xác nhận | Bấm Xác nhận | Báo giá!D9:F9 |
## Quy tắc nghiệp vụ
- Phải chọn khách hàng trước khi lưu. (Ref: Báo giá!E5)
## Câu hỏi còn mở
Không có.
```

Các khóa `model`, `action`, `menu` có thể bỏ nếu chưa xác định. Cột Field dùng tên kỹ thuật hoặc `-`. Dùng `\|` cho ký tự phân cách trong nội dung ô. Nhiều nguồn trên cùng dòng ngăn bằng dấu chấm phẩy. Mỗi câu hỏi cũng cần kết thúc bằng `(Ref: Sheet!B5)`.
