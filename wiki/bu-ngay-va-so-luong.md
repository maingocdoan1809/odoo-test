---
slug: bu-ngay-va-so-luong
scope: oqa analyze, oqa run
updated: 2026-12-23
---

# Bù ngày và số bản ghi theo lúc chạy

Doan chốt ngày 2026-12-23. Chưa làm. Thiết kế ở PLAN.md mục 10.4.

## Đã chốt

1. Ngày ghi cứng trong testcase đổi thành ngày tương đối, tính lại lúc case bắt đầu. Không phải phân tích lại khi sang ngày khác.
2. Bù theo ý nghĩa: tháng này sang tháng này, Thứ Hai sang Thứ Hai. Không cộng một số ngày cố định.
3. Luôn làm tròn lên: ngày không tồn tại thì lấy ngày cuối tháng, tháng 30 ngày chạy bằng tháng hiện tại, số dòng bù lên mốc kế tiếp (cần quá 80 dòng mà DB có 95 thì bù tới 161).
4. Trung vị, tỷ lệ %, tổng không bù bằng cách cộng thêm. Phải không có dữ liệu thật trong phạm vi đo, có thì BLOCKED.
5. Case cần đúng một thứ trong tuần thì không bù. Tool ghi ngày gần nhất chạy được.
6. Case cần giờ hoặc timezone máy khách khác server: đổi đồng hồ và timezone của browser bằng Playwright.
7. Báo cáo ghi cả giá trị gốc trong testcase và giá trị đã bù.

**Why:** Testcase viết cho 2026/09/17, chạy ngày 2026/12/23. Cộng số ngày cố định làm sai độ dài tháng, thứ trong tuần, và có khoảng vắt qua năm (08/15–10/15 thành 11/15–01/15 thì nhãn biểu đồ đổi định dạng).

**How to apply:** `quote` trong analysis vẫn giữ đúng chữ gốc, chỉ `action`, `expected`, dữ liệu và tham số lệnh dùng ngày tương đối. "Hôm nay" lấy theo giờ server và timezone của tài khoản chạy, không theo máy chạy tool.
