---
slug: phien-bi-ngat
scope: dashboard
updated: 2026-12-23
---

# Lượt chạy bị ngắt giữa chừng thì coi như bỏ

Doan chốt ngày 2026-12-23. Lượt chạy không còn tiến trình thì không báo agent, không tính là đang chạy.

**Why:** Phiên bị ngắt từ sáng vẫn hiện `running` và cứ 10 phút lại báo `STUCK`, vì browser còn mở bị coi là còn chạy.

**How to apply:** Đang chạy hay không xét theo nhịp của `oqa run` (`running.json`) hoặc job của dashboard, không theo browser daemon. `watch.py` chỉ báo phiên còn sống hoặc đã xong.
