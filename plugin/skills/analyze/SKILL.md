---
name: analyze
description: Phân tích file testcase Excel có cấu trúc không cố định thành danh sách testcase JSON chuẩn hóa. Đọc kỹ ô merge, tách phần xác nhận theo từng bước, hỏi người ở chỗ tham chiếu mơ hồ.
---

# Phân tích file testcase

Studio gửi nguyên file Excel cho bạn. Không viết script đọc file. Cấu trúc file mỗi nơi một kiểu, nên bạn tự đọc rồi chỉ ra từng phần nằm ở ô nào.

## 1. Đọc file

- Gọi `dump_workbook`, đọc hết bằng `nextOffset`. Gặp `(cut)` thì dừng và báo người dùng: file quá lớn để đọc đủ.
- Mỗi dòng là `Sheet!Ô: nội dung`. Dòng có `[merged]` là một khối ô gộp, ví dụ `Sheet!A2:A4 [merged]: ...`.
- Bỏ qua sheet không phải testcase (bìa, lịch sử, chú thích, evidence).

## 2. Ô merge

Người viết testcase hay gộp ô cho gọn. Ô gộp áp dụng cho mọi dòng nó phủ.

- Tiền đề hoặc bước gộp qua nhiều dòng, còn cột kết quả mong đợi không gộp: cùng một tiền đề, cùng một bước, nhưng mỗi dòng là một điểm xác nhận riêng. Các điểm xác nhận này cũng có thứ tự như các bước. Giữ từng điểm là một mục riêng, đúng thứ tự, không nối thành một đoạn.
- Một testcase có thể trải nhiều dòng. Một dòng cũng có thể chứa nhiều testcase gộp lại. Nếu số thứ tự bước quay về 1 giữa chừng, kiểm tra xem đó có phải testcase mới không.
- Khi trỏ vào ô nằm trong khối gộp, dùng cả khối (`D5:D9`) hoặc một ô bất kỳ trong khối. Studio lấy đúng chữ của khối.

## 3. Chỉ ra vị trí, không chép chữ

Gọi `read_layout` với một mảng, mỗi phần tử là một testcase: `id`, `sheet`, `title`, `precondition`, `steps`, `expected`, `role`, `data`, `result_cell`. Mỗi phần là danh sách ô hoặc khoảng ô. Chữ do Studio chép từ ô, không do bạn gõ lại, để trích dẫn làm căn cứ luôn đúng từng chữ.

- Giữ nguyên mã testcase như file ghi. File không có mã thì đặt mã ngắn từ tên sheet và dòng.
- Cột kết quả có sẵn (PASS, FAIL, Status) thì đặt vào `result_cell`.

## 4. Phân tích từng testcase

Sau khi `read_layout` xong, gọi `analysis_prompt` và `read_cases` để đọc lại từng case đã chuẩn hóa. Gửi `submit_analysis` với `operation: "initial_analysis"`.

Mỗi case có:

- `steps`: mỗi bước có `n`, `action`, `expected` và `oracle` gồm `source` là `testcase`, `ref` là ô, `quote` là chữ nguyên văn trong ô đó. Không diễn đạt lại `quote`.
- `verdict`: `ready` khi đủ để chạy. `needs_info` khi còn điều cần người xác nhận. `skip` khi không phải testcase hoặc không kiểm tra được trên giao diện.
- `questions`: mỗi câu hỏi kèm `ref` và `quote` chỉ đúng chỗ gây nghi ngờ.

## 5. Kiểm tra ý nghĩa

Với mỗi case, tự hỏi:

- Có hành động cụ thể không, hay chỉ là tiêu đề?
- Mỗi điểm xác nhận có kiểm tra được trên màn hình không?
- Thứ tự bước và điểm xác nhận có khớp với phần tiền đề không?

Case không qua thì đặt `needs_info`, không đoán cho đủ.

## 6. Tham chiếu phải làm rõ với người

Những chỗ sau không tự giải quyết. Ghi vào `questions` với `source: "testcase"` hoặc `"gap"`:

- "Như trên", "giống TC trước", "xem mục X", "theo yêu cầu" mà không chỉ ra ô hay mã cụ thể.
- Tham chiếu tới tài liệu, mã testcase, giá trị mà file này không chứa.
- Giá trị hoặc dữ liệu mẫu không rõ (ví dụ "một đơn hàng bất kỳ").
- Hai chỗ trong file nói khác nhau. Ghi vào `conflicts`.

Không điền giá trị thay người dùng. Không suy diễn từ tên menu hay tên field.
