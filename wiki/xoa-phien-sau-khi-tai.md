---
slug: xoa-phien-sau-khi-tai
scope: dashboard, oqa session
updated: 2026-12-23
---

# Phiên đã xong phải tải kết quả rồi mới xóa được

Doan yêu cầu ngày 2026-12-23: có trang xem dung lượng mọi workspace và phiên, tải kết quả của phiên đã xong, tải rồi thì cho xóa.

- "Đã tải" nghĩa là file báo cáo đã gửi xong từ dashboard. Có case chạy lại sau đó thì phải tải lại.
- Phiên chưa xong vẫn xóa được, có cảnh báo mất kết quả. Phiên đang chạy thì không. Phần này do AI chọn, Doan chưa xác nhận.
- `oqa report` không tính là đã tải, vì file nằm trong chính thư mục sẽ bị xóa.

**Why:** Ảnh chiếm gần hết dung lượng (một phiên D0036 khoảng 350 MB) nên phải xóa được, nhưng xóa là mất hẳn bằng chứng test.

**How to apply:** Thêm cách xóa mới (xóa hàng loạt, tự xóa phiên cũ) thì vẫn giữ điều kiện này ở máy chủ, không chỉ ẩn nút.
