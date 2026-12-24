---
slug: script-bam-testcase
scope: oqa analyze, run
updated: 2026-12-23
---

# Script kiểm tra đúng như testcase ghi, bài học từ D0064 (83 case)

Doan chốt ngày 2026-12-23: testcase ghi thế nào thì kiểm tra đúng thế. FAIL thì không nới điều kiện (tên màn hình, hover, tooltip). Danh sách thì xác nhận đúng bản ghi nào, không chỉ đếm dòng. Ưu tiên xác nhận trên màn hình, `expect.rpc` chỉ khi màn hình không hiện điều kiện hoặc không xác nhận được, xem [so-list-bang-rpc](so-list-bang-rpc.md).

**Why:** Nới điều kiện làm PASS không chứng minh được gì. Lần chạy đầu có 13 case sai vì script.

**Code chặn:** `submit` so chữ Nhật và chữ trong ngoặc kép của kỳ vọng với lệnh kiểm tra cùng bước (`recipe/strict.py`), thiếu thì phải sửa hoặc khai `loose`. Lời dặn trong skill không đủ: Sonnet vẫn đổi `ケース一覧` thành `ケース` cho PASS. Đo trên D0064, D0067: gắn cờ 30 trong 641 bước, trong đó 9 case D0067 bỏ qua tên màn hình `ケース一覧`.

**Gotcha khi viết script có `data`:**
- Trước khi tạo bản ghi danh mục (Group, Account), đọc **tên** các bản ghi đã có. Trùng tên thì dropdown chọn nhầm cái cũ và số liệu ra 0.
- `oqa analyze try` không nạp `data`, kết quả 0 ở đó không nói gì.
- `pick` hai tập khác nhau trên cùng field dùng chung danh sách đã mượn. Tập hiếm (ticket inactive) đừng lọc thêm điều kiện.

**How to apply:** Khi soạn hoặc sửa recipe. Chạy lại thì chạy từng case đã sửa (`--case`), `--rerun` không có `--case` kéo theo cả case lỗi thật.
