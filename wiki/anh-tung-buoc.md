---
slug: anh-tung-buoc
scope: oqa run, report
updated: 2026-12-23
---

# Mỗi bước giữ ảnh khoanh đỏ của mọi nút đã bấm

Doan yêu cầu ngày 2026-12-23: bước "Tạo ticket" phải có ảnh khoanh nút New trên danh sách, không chỉ ảnh form sau khi nhập.

- Giữ ảnh của mọi thao tác bấm theo thứ tự. Các lệnh nhập field liền nhau chỉ giữ ảnh cuối.
- Bước kiểm tra chỉ giữ ảnh lúc so.
- Báo cáo Excel lấy tối đa ba ảnh mỗi bước: ảnh đầu và hai ảnh cuối.

**Why:** Người xem cần thấy từ màn hình này sang màn hình kia bằng nút nào. Giữ hết ảnh nhập liệu thì một bước 12 field ra 12 ảnh gần giống nhau.

**Gotcha:** Browser mở lại từng đánh số ảnh từ 001 và ghi đè ảnh của case đã xong. Số ảnh phải nối tiếp số lớn nhất đang có trong thư mục.

**How to apply:** Khi sửa cách gom ảnh trong `run/engine.py` hoặc cách đặt tên ảnh trong `ui/session.py`.
