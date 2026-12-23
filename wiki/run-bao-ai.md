---
slug: run-bao-ai
scope: oqa run, dashboard
updated: 2026-12-23
---

# Bấm Run là báo AI giám sát

Doan chốt ngày 2026-12-23. Chưa làm. Thiết kế ở PLAN.md mục 10.5.

## Đã chốt

1. Mọi lượt chạy, từ trang hay từ terminal, đều báo cho agent đang nghe ngay lúc bắt đầu. Agent nhận thì trang hiện "AI đang giám sát".
2. Script không đợi AI mới chạy. Không có agent nào nghe thì trang báo và cho chọn chạy luôn hay chờ.
3. AI được gọi khi: bắt đầu, có ảnh cần chấm, có case vướng, có bất thường, kết thúc. Case PASS bình thường chỉ hiện trên trang, không đánh thức AI.
4. Ba case liên tiếp hỏng cùng một kiểu thì tạm dừng và gọi AI.
5. AI giám sát không tự mở lượt chạy khác trên cùng DB. Khóa DB chặn việc này.

**Why:** Ngày 2026-12-23 Doan bấm Run trên trang mà agent không biết, rồi tự chạy vòng của mình trên cùng DB, hỏng kết quả cả hai bên. `watch.py` chỉ báo khi phiên đổi trạng thái so với lần xem trước, nên phiên mới xuất hiện đã ở trạng thái chạy thì bị bỏ qua.

**How to apply:** Lượt giám sát kéo dài suốt lần chạy, nên không được tính là "agent đang bận" và không bị báo STUCK. Nếu tính thì các yêu cầu `look`, `repair` của chính lượt đó sẽ bị nén lại. Quy tắc gọi AI khi vướng vẫn theo [run-goi-ai-ngay](run-goi-ai-ngay.md).
