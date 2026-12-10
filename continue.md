# Trạng thái tiếp tục

> Đây là nhật ký lỗi lúc phát hiện (P0.1–P1), không phải danh sách việc còn mở: dòng đầu nói P0/P1 đã xử lý trong mã. Chưa đối chiếu từng mục với mã; trước khi dựa vào mục nào, kiểm lại bằng test.

Các mục P0 và P1 bên dưới đã có phần xử lý trong mã. Đã kiểm tra trên Windows bằng pytest và dùng Edge với DOM mô phỏng để kiểm tra màn Import, preview CSV, thẻ Kanban nhúng và phạm vi đếm bản ghi.

Trên máy này, người dùng chọn workspace `astralink_local` đã dùng từ v1 để kiểm tra trên Odoo thật. Dùng Python và trình duyệt Windows với Odoo của workspace tại cổng 8081. Xem [HANDOFF.md](HANDOFF.md).

Lượt kiểm tra nhanh Import trên Contacts đã PASS cả ba bước trên Odoo thật. Cần workbook gốc để chạy và kết luận riêng cho Case 06.

## Ghi chép lúc phát hiện lỗi

Lỗi đã xác nhận trên Odoo 19 (ưu tiên sửa trước)
P0.1 — open_import() luôn fail, nên Case 06 vẫn không chạy được

Chạy thật: ToolError: The screen did not open (.o_import_data_content) sau 26s.
Nguyên nhân: oqa/ui/listview.py:93 chờ .o_import_data_content, nhưng Odoo 19 chỉ render vùng này sau khi upload (template import_action.xml: t-if="isPreviewing"). Trước upload chỉ có .o_import_action / button.o_import_file ("Upload Data File").
Đã kiểm chứng: sau khi bấm Import menu → .o_import_action=1, .o_import_file=1, .o_import_data_content=0; upload CSV xong → preview=1, cột Name/Email nhận đúng (BOM utf-8-sig không phá header).
Sửa: open_import chờ .o_import_action, .o_import_file; thêm guard idempotent (đang ở import screen thì return); test tests/test_list_widgets.py:73 đang khẳng định hành vi sai (_wait_view.call_count == 2) nên phải sửa theo.
P0.2 — cards() / count() / Form.read tính cả thẻ "Add"

Chạy thật trên res.partner.child_ids (3 contact): cards() trả 4 gồm 'Add Contact', count() = 4, read() cũng dính Add Contact.
Nguyên nhân: nút thêm của x2many kanban là div.o_kanban_record.o-kanban-button-new (kanban_renderer.xml:111), còn ghost là .o_kanban_ghost. Selector ở oqa/ui/lines.py:191 và oqa/ui/widgets.py:76-80 không loại hai loại này.
Sửa: :not(.o-kanban-button-new):not(.o_kanban_ghost) ở cả 2 chỗ; test dùng đúng class thật.
P0.3 — expect_line trên kanban đang trả FAIL thay vì báo "tool chưa hỗ trợ"

oqa/ui/expect.py:104-129 đếm .o_data_row → 0 → ExpectFailed. Đây là lỗi tool nhưng bị ghi FAIL, trái với quy tắc "lỗi tool không bao giờ là FAIL".
Sửa: hoặc kiểm card (khớp text/field widget trong card, field không hiển thị trên card thì ToolError), hoặc tối thiểu raise ToolError chỉ sang o.expect_field(..., contains=...)/cards(). lines.set trên kanban cũng nên báo rõ "card mở dialog, mở card rồi sửa" thay vì "Table has 0 visible rows".
P0.4 — _add_kanban chưa xử lý many2many và bỏ rơi replace_tags

Với o2m, đường dialog đã đúng (đã thử: card "Add Contact" → dialog có name/email/..., có Save, Cancel đóng sạch).
Với m2m, Odoo mở SelectCreateDialog (.o_create_button "New" → dialog form). Code hiện tại thấy modal rồi gọi form.set(**values) trên chính dialog chọn → lỗi field không có.
lines.add(field, replace_tags=...) trên kanban đang im lặng bỏ replace_tags (oqa/ui/lines.py:32).
Sửa: xử lý dialog chọn (bấm New rồi mới điền/save) hoặc raise ToolError rõ ràng; truyền hoặc từ chối replace_tags có chủ đích.
P0.5 — Cơ chế "bắt buộc observe" vẫn có thể qua mặt

_observe_in_step (oqa/run/case.py:79) chỉ kiểm có o.observe() trong bước lỗi. Agent có thể thêm o.observe() rồi bấm lại đúng nút ẩn; can_resume vẫn cho resume (case.py:112-127) → lặp lỗi, tốn lượt.
Sửa: nếu script sửa vẫn còn o.click(name="<nút ẩn>") trong bước lỗi thì từ chối ngay (đúng ý commit "do not retry the hidden control"); nên kiểm control mới có trong inspection.page.controls (trừ trường hợp control chỉ xuất hiện sau bước trước). Thêm test cho nhánh rejected (hiện chỉ có test nhánh accepted).
P0.6 — Thông báo điều kiện ẩn không nói được giá trị thật

Chạy thật sale.order draft: lỗi chỉ ghi Live view condition: action_view_invoice is invisible when 'invoice_count == 0' (could not evaluate it from the screen), không có invoice_count=0.
Vì khi invoice_count == 0, chính stat button (kèm field) bị remove khỏi DOM → form.values() không có khóa đó. Test tests/test_setup.py:141 pass chỉ vì mock sẵn invoice_count.
Thêm: _form_meta() (oqa/ui/session.py:349) trả None nếu plan không liệt kê screen đó → mất luôn điều kiện. Nên lazy-load meta.screen(self.rpc, self.action_xmlid) và cache; khi record đã có id, đọc read-only các field trong biểu thức để nói đúng invoice_count=0 (chỉ dùng chẩn đoán, không dùng kết luận).
P0.7 — Sitemap subview còn mơ hồ/trùng

Output thật base.action_partner_form: child_ids is embedded as kanban... rồi lại ... as form..., field bị lặp (child_ids.type 2 lần, khác flags), câu "its controls depend on that view type" không hành động được.
Sửa oqa/odoo/meta.py:352-361: nêu loại một lần (kanban + form), nhóm field theo từng loại, và ghi control thêm thực tế ("Add Contact" card; card mở dialog với các field này).
Lines._relation (oqa/ui/lines.py:23) nên lấy rpc.fields(parent_model)[field]["relation"] thay vì phụ thuộc sitemap, để dialog luôn đúng model.
P0.8 — Nút type="action" hiện tên số (DB-specific)

Sitemap in 346 "Create Invoice" (do arch có name="%(sale.action_view_sale_advance_payment_inv)d"). Đây chính là đường đúng của Case 13, nhưng name="346" sẽ chết ở DB khác và lint không chặn.
Sửa: describe in xmlid; cho o.click(name="sale.action_view_...") resolve action id lúc chạy; thêm luật lint cấm tên nút chỉ gồm số.
P1 — sau khi P0 xanh
Bắt buộc sinh file như bắt buộc observe: thêm _file_needed_failure + kiểm AST có data.file(<tên>, text=...) trước step 1; từ chối bản sửa vẫn gọi data.file(name) không text. Hiện preflight chỉ là câu chữ trong context (oqa/flow.py:72-80).
Hỗ trợ .xlsx trong data.file (openpyxl đã là dependency) — Case 06 có thể yêu cầu xlsx; hiện chỉ csv/txt/json/xml/docx (oqa/ui/data.py:159-168).
Helper cho bước Import/Test trên màn import (hiện chỉ upload; agent phải tự o.click(label="Import"/"Test") — phụ thuộc ngôn ngữ UI).
Tách records view khỏi x2many nhúng: RECORDS (oqa/ui/js.py:4) và expect_count/expect_rows/list.rows/open_row đang quét cả row/card nhúng trong form.
Ghi bài học Odoo-base mới vào LESSONS.md + test tương ứng (add card/ghost, import screen, nút action theo xmlid), cập nhật HANDOFF.md (vẫn đang mô tả WSL/astralink_local).
