---
slug: chup-toan-trang
scope: oqa run, ui
updated: 2026-12-23
---

# `look` chụp toàn trang bằng cách cuộn rồi ghép ảnh

`look {"ask": ..., "full": true}` cuộn khung cuộn lớn nhất và ghép thành một ảnh (`ui/full_page.py`).

**Why:** Odoo cuộn một khung bên trong cửa sổ, `full_page` của Playwright chỉ thấy một màn hình. Kéo cao cửa sổ thì biểu đồ tự đổi kích thước, ảnh ra một bố cục người dùng không bao giờ thấy. Ở D0064 case 2 (zoom), ảnh một màn hình làm phải sửa script và chạy lại ba lần mà vẫn thiếu phần giữa.

**How to apply:** Câu hỏi về cả trang thì dùng `full`. Chỉ khung cuộn lớn nhất được theo, khung cuộn thứ hai (panel filter) vẫn chỉ thấy phần đầu.
