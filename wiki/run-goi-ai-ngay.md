---
slug: run-goi-ai-ngay
scope: oqa run, dashboard
updated: 2026-12-23
---

# Case vướng thì gọi AI ngay, các case khác vẫn chạy

Doan chốt ngày 2026-12-23.

## Đã chốt

1. Case vướng thì giữ nguyên browser, vào hàng đợi, AI được gọi ngay. Không đợi `oqa run` thoát.
2. Browser khác được mở thay để các case còn lại chạy tiếp.
3. AI sửa xong, `oqa run` đang chạy tự nhận patch. Case làm tiếp từ đúng lệnh bị vướng, trên browser đó, không chạy lại từ đầu, không cần `--resume`.
4. Case khác đang chờ vì cùng một nút thì dùng luôn cách sửa đó, không gọi AI lại.
5. Hết case mà AI còn đang sửa thì `oqa run` đợi. Không có AI nào đang nghe thì thoát với mã 20, browser vẫn mở.
6. Giữ tối đa 5 browser cho case vướng. Quá mức đó, case có `{run}` nhường browser rồi chạy lại từ đầu sau khi sửa. Case không có `{run}` vẫn giữ browser, các case cùng loại phía sau đợi.
7. Browser bị đóng hoặc crash: case có `{run}` chạy lại từ đầu. Case không có `{run}` mà đã ghi dữ liệu thì giao AI xem dữ liệu trước, không tự chạy lại.
8. Script thiếu bước hoặc thiếu dữ liệu: AI thao tác bù trên chính browser đó rồi cho script chạy tiếp. Không bù được mới chạy lại từ đầu.

Ngoại lệ: case xem số liệu cả DB không giữ browser, xem [du-lieu-cho-case](du-lieu-cho-case.md) điểm 10.

Giữ như cũ: màn hình sai kỳ vọng là FAIL, không vào hàng đợi. Odoo timeout với case có `{run}` tự chạy lại tối đa 2 lần rồi mới gọi AI. AI sửa từng case một, theo thứ tự.

## Phát sinh khi làm, Doan chưa xác nhận

- Case có `cleanup` (đã đổi dữ liệu dùng chung) không giữ browser: trả dữ liệu lại ngay rồi chạy lại từ đầu sau khi sửa, vì giữ nguyên thì case khác chạy trên dữ liệu sai.
- Case `alone` đợi tới khi không còn case nào giữ browser.
- `oqa run` gõ trong terminal chỉ đợi AI khi có `--wait-ai`. Agent chạy lệnh ở foreground mà lệnh lại đợi agent thì hai bên kẹt nhau. Dashboard luôn dùng cờ này.

**Why:** Trước đó AI chỉ được gọi khi cả lần `oqa run` thoát. Mô phỏng 100 case trên `SessionRun` cho thấy: case 5 vướng thì phải đợi 95 case kia; 20 case sai cùng một nút thì AI phải sửa 20 vòng; 20 case không dùng `{run}` thì tới case vướng thứ 4 là dừng, còn 92 case chưa chạy. Case có `{run}` trước đây nhường browser và chạy lại từ đầu để không chiếm máy, Doan muốn ngược lại: AI nhận đúng màn hình lúc lỗi.

**How to apply:** Khi sửa `plugin/oqa/run/` hoặc luồng `repair` của dashboard, giữ các điểm trên. Muốn đổi mức trần hoặc cho chạy lại từ đầu thì hỏi Doan trước.
