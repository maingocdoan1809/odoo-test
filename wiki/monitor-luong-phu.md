---
slug: monitor-luong-phu
scope: oqa run, dashboard
updated: 2026-12-28
---

# Case hỏng được AI xem, sửa và chạy lại ngay trong lượt đang chạy

Doan chốt ngày 2026-12-28.

- Luồng chính chạy tiếp. Case FAIL hoặc BLOCKED báo AI ngay. AI sửa script thì case chạy lại ngay ở luồng phụ, song song luồng chính.
- Xong là khi cả hai luồng hết case và AI không còn xem case nào.
- AI chỉ đổi cách tìm và thao tác. Kỳ vọng, giá trị nhập và `data` giữ nguyên, tool từ chối nếu đổi (`run/live.py`).
- Mỗi case tự chạy lại tối đa 2 lần. Case đã ghi bản ghi không có `{run}` thì không chạy lại.
- Báo cáo ghi kết quả lần đầu và các lệnh đã đổi.

**Why:** Đợi hết lượt mới sửa thì tốn thêm một lượt. Chạy lại mà được sửa kỳ vọng thì PASS không chứng minh gì.

**How to apply:** Khi sửa `run/pool.py`, `run/live.py` hoặc yêu cầu `review`. Không mở lượt chạy thứ hai trên cùng database.
