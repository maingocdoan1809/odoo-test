---
slug: monitor-luong-phu
scope: oqa run, dashboard
updated: 2026-12-28
---

# Case hỏng được AI xem, sửa và chạy lại ngay trong lượt đang chạy

Doan chốt ngày 2026-12-28.

- Luồng chính chạy tiếp. Case FAIL hoặc BLOCKED báo AI ngay. AI sửa script thì case chạy lại ngay ở luồng phụ, song song luồng chính.
- Xong là khi cả hai luồng hết case và AI không còn xem case nào.
- AI chỉ đổi cách tìm và thao tác. Bước kiểm tra, vị trí của nó so với thao tác ghi, giá trị nhập và `data` giữ nguyên, tool từ chối nếu đổi (`run/live.py`, `run/history.py`).
- Mỗi case tự chạy lại 1 lần. Case đã ghi bản ghi không có `{run}` thì không chạy lại.
- Chạy lại ở luồng phụ, hoặc sau lượt với script đã đổi, mà đạt: trạng thái `REVIEW` (Cần duyệt), chỉ người dùng duyệt thành PASS. Script không đổi chạy sau lượt thì PASS bình thường, lịch sử lần fail vẫn ghi.
- Lần fail được giữ kèm ảnh trong `history/` của session.

**Why:** Đợi hết lượt mới sửa thì tốn thêm một lượt. Chạy lại mà được sửa kỳ vọng thì PASS không chứng minh gì. Giữ kỳ vọng thôi chưa đủ: mở màn hình khác, đổi ô được kiểm tra hay bỏ bước Lưu vẫn cho PASS giả (Doan hỏi và chốt ngày 2026-12-28).

**How to apply:** Khi sửa `run/pool.py`, `run/live.py` hoặc yêu cầu `review`. Không mở lượt chạy thứ hai trên cùng database.
