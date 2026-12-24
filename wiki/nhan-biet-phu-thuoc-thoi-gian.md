---
slug: nhan-biet-phu-thuoc-thoi-gian
scope: oqa analyze, oqa survey, dashboard
updated: 2026-12-24
---

# Nhận biết case phụ thuộc thời gian

Đề xuất ngày 2026-12-24. **Chưa làm**, Doan hẹn làm sau.

## Hướng đề xuất

Không dò xem testcase có nhắc ngày không, mà bắt mọi case trả lời: chạy vào ngày khác thì kết quả có đổi không?

1. Mỗi case trong `analysis.json` có khóa `time`: `none`, `relative`, `browser_clock`, `blocked`, kèm một câu lý do. Thiếu thì `oqa analyze submit` từ chối. Bản phân tích cũ không có `time` vẫn phải đọc được.
2. `oqa survey` quét source, liệt kê chỗ màn hình phụ thuộc giờ server (`context_today`, `now()`, filter theo ngày, cron). Ví dụ `astra_dashboard/wizard/dashboard_wizard.py` dùng `context_timestamp`. Màn hình có dấu hiệu mà case khai `none` thì `submit` bắt giải thích.
3. Ngày cứng trong script nằm gần ngày phân tích (khoảng 45 ngày) thì cảnh báo, không từ chối.
4. Dashboard gắn nhãn case phụ thuộc thời gian kèm lý do.

Khuyến nghị làm 1 và 2 trước. Kèm một dòng ở skill analyze trỏ sang mục "Testcase ghi Ngày hệ thống = X" trong `skills/start/data-reference.md`.

**Why:** Hướng dẫn về ngày hệ thống hiện chỉ nằm trong `data-reference.md`, AI chỉ đọc khi case cần `data`. Dò từ khóa không bắt được testcase nói ngầm ("đã quá hạn", "sang năm tài chính mới"). Browser giả được giờ, server thì không.

**How to apply:** Đọc trước khi sửa cách analyze xử lý ngày giờ. Giới hạn đã biết: quét source không thấy logic JavaScript và automation tạo trên giao diện. Liên quan [bu-ngay-va-so-luong](bu-ngay-va-so-luong.md).
