---
name: analyze
description: Đọc cả file testcase Excel (định dạng không cố định, có ô gộp) và viết lại thành analysis.json có cấu trúc cố định, dựa vào sitemap, Basic Design và source của workspace.
argument-hint: "<file.xlsx> --ws NAME"
---

# /odoo-test:analyze

Đầu vào: một file `.xlsx` và tên workspace (hỏi nếu thiếu, `oqa workspace list` để chọn). Đầu ra: một analysis đã lưu, có `id`.

Định dạng và ví dụ của `analysis.json` nằm ở [analysis-format.md](analysis-format.md). Đọc file đó trước khi viết.

1. `oqa analyze read FILE --ws NAME`. Lệnh in id của analysis, từng sheet với ô gộp đã giải (`D5:D9 [merged]` là một khối áp dụng cho cả 5 dòng), cộng phần context (ngôn ngữ, file sitemap, thư mục Basic Design). **Đọc hết**, kể cả sheet ẩn. Không cắt đầu ra bằng `head`.
2. Đối chiếu từng màn hình với sitemap và `oqa survey ACTION --ws NAME`. Nếu có Basic Design, chạy `oqa bd status --ws NAME`. Với tài liệu mới, đã đổi hoặc còn thiếu sheet liên quan, xử lý theo [skill bd](../bd/SKILL.md) trong cùng yêu cầu. Dùng `oqa bd search --action ACTION --ws NAME`, hoặc `oqa bd search TEXT --model MODEL --ws NAME` rồi `oqa bd show PAGE --ws NAME`. Đọc điều kiện, field, nút và câu hỏi còn mở của đúng màn hình. Dùng lại trang đã kiểm tra cho các case cùng màn hình.
3. Viết `analysis.json` vào `~/.odoo-test/workspaces/NAME/analyses/ID/draft.json` (không ghi vào thư mục dự án). Việc của bạn:
   - Đối chiếu số case, số bước và từng kỳ vọng với nội dung gốc. Ghi `entry_action` nếu bước đầu mở màn hình có XML ID xác định từ sitemap của đúng profile. Không xác định được thì để trống. Không gán màn hình của bước sau cho bước đầu.
   - Tách case, rồi tách từng case thành các step nhỏ nhất. Một step thao tác là đúng một việc trên màn hình: mở một màn hình, nhập một field, bấm một nút, chọn một dòng. Một step kiểm tra so đúng một điều và viết là `Xác nhận: A = B`. Câu nghiệp vụ như "Công ty có thêm người đại diện mới" phải được viết ra thành chuỗi thao tác thật, kể cả bước chuẩn bị dữ liệu lấy từ cột điều kiện. Nhiều step được trích cùng một ô.
   - Chỉ step kiểm tra mới có `expected`. Đặt nó ngay sau thao tác tạo ra kết quả đó. Dòng con ("- Layout") thuộc dòng cha ngay trên nó.
   - Viết lại câu viết tắt hoặc ngầm hiểu cho rõ nghĩa, dùng tên menu, model, field thật của Odoo.
   - `quote` phải trích đúng chữ trong ô `ref`. Phần viết lại nằm ở `action` và `expected`, không nằm ở `quote`.
   - Thiếu vai trò, dữ liệu mẫu hay tiền đề mà không suy ra được: không bịa. Ghi vào `questions`, `verdict` là `needs_info`.
   - Không phải testcase hoặc không kiểm tra được trên giao diện: `verdict` là `skip` kèm `skip_reason`.
   - Với mỗi căn cứ BD, lưu `bd_refs` theo [định dạng analysis](analysis-format.md). So từng expected với quote gốc và quy tắc BD. Nếu mâu thuẫn, ghi rõ hai yêu cầu trong `conflict`, đặt `needs_info` và hỏi người dùng, dẫn ô testcase trong `questions`. Chỉ ghi `resolution` sau khi có câu trả lời. Nếu không có trang phù hợp, ghi lý do vào `bd_note`. Thiếu BD vẫn phân tích được testcase đủ thông tin. Không dùng hành vi Odoo hiện tại để sửa kỳ vọng.
4. Đếm số case trong toàn bộ file, kể cả case cần hỏi và case bỏ qua. Ngay sau case đầu tiên, sau mỗi nhóm tối đa 5 case và khi xong một sheet, chạy `oqa analyze progress DRAFT --ws NAME --total N`. Thay N bằng tổng số case. DRAFT chứa **tất cả case đã phân tích** theo cùng schema với bản cuối, giữ nguyên id. Dashboard cập nhật danh sách từ bản nháp này. Nếu cần sửa tổng số case, gửi lại progress trước khi submit.
5. **Soạn luôn script** cho từng case `ready`: `analyses/ID/recipes/CASE.json`, theo [định dạng recipe](../start/recipe-reference.md). Người dùng bấm Run là chạy, không còn bước soạn riêng. Kỳ vọng nào không có lệnh `expect.*` so được thì viết script đến trước bước đó và đặt `handoff: true`. Lệnh ghi dùng tên có `{run}` để chạy song song được. Script phải **tự tạo dữ liệu nó cần** (`new`, `set`, `save` với tên có `{run}`) ở các bước đầu. Tìm theo `{run}` mà không tạo bản ghi nào thì luôn ra 0 dòng.
6. `oqa analyze submit DRAFT --ws NAME`. Lệnh kiểm tra cả script và in số case chưa có script. Lệnh trả mọi lỗi một lượt (quote không có trong ô, step chứa hai dòng đánh số, thiếu `expected_source`...). Sửa hết rồi gửi lại.
7. `oqa analyze answers ID --ws NAME` cho biết người dùng đã trả lời câu nào và bỏ qua case nào (làm trên dashboard). Có thì phân tích lại theo đó rồi gửi lại cùng id.
8. `oqa analyze show ID --ws NAME` để xem lại. Có case `needs_info` thì hỏi người dùng các câu trong `questions`, cập nhật rồi gửi lại.
9. Báo cho người dùng: id, số case `ready`, `needs_info`, `skip`. Kèm số case chưa có script. Bước tiếp theo: bấm Run trên dashboard, hoặc `/odoo-test:start NAME` khi làm bằng chat.

Không thêm điểm kiểm tra mà file không có. Tách nhỏ thao tác để làm được điều file yêu cầu thì không phải là thêm.
