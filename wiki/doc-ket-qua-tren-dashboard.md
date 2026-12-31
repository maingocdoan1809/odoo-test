# doc-ket-qua-tren-dashboard

Case không đạt hiện theo lời người test: loại lỗi, bước, nguyên văn ô Excel, mong đợi và thực tế. Log Playwright và code để trong "Chi tiết kỹ thuật". Testcase gốc xem được ngay dưới case và tải được.

**Why:** Doan không biết testcase gốc nằm đâu để đối chiếu, và lỗi toàn chữ kỹ thuật (2026-12-31).

**How to apply:** thêm chỗ hiện kết quả thì không in thẳng `reason` hay code recipe. Câu phân loại nằm ở `dashboard-ui/src/findings.tsx`, đọc từ chuỗi `reason`, nên đổi câu lỗi của tool thì kiểm tra lại chỗ này.
