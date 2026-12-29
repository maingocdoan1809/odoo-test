---
name: analyze
description: Đọc cả file testcase Excel (định dạng không cố định, có ô gộp) và viết lại thành analysis.json có cấu trúc cố định, dựa vào sitemap, Basic Design và source của workspace.
argument-hint: "<file.xlsx> --ws NAME [--agents 0|2|3]"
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
   - Testcase chỉ ghi giá trị ("Tổng tiền = 900") thì kỳ vọng là giá trị, màn hình hiện `900.00` vẫn đạt. Chỉ khi testcase hoặc BD nói về cách hiển thị ("hiển thị 900, không có số lẻ", "ngày dạng 2026/12/22") mới viết `expected` là `hiển thị đúng "900"`, trích đúng câu đó ở `expected_source` hoặc `bd_refs`, và script dùng `shown`. Không tự suy ra yêu cầu hiển thị từ màn hình.
   - Kỳ vọng viết cho ngôn ngữ nào thì chạy bằng tài khoản dùng ngôn ngữ đó. Không tự dịch nhãn hay thông báo để so.
   - Viết lại câu viết tắt hoặc ngầm hiểu cho rõ nghĩa, dùng tên menu, model, field thật của Odoo.
   - `quote` phải trích đúng chữ trong ô `ref`. Phần viết lại nằm ở `action` và `expected`, không nằm ở `quote`.
   - Thiếu vai trò, dữ liệu mẫu hay tiền đề mà không suy ra được: không bịa. Ghi vào `questions`, `verdict` là `needs_info`.
   - Không phải testcase hoặc không kiểm tra được trên giao diện: `verdict` là `skip` kèm `skip_reason`.
   - Với mỗi căn cứ BD, lưu `bd_refs` theo [định dạng analysis](analysis-format.md). So từng expected với quote gốc và quy tắc BD. Nếu mâu thuẫn, ghi rõ hai yêu cầu trong `conflict`, đặt `needs_info` và hỏi người dùng, dẫn ô testcase trong `questions`. Chỉ ghi `resolution` sau khi có câu trả lời. Nếu không có trang phù hợp, ghi lý do vào `bd_note`. Thiếu BD vẫn phân tích được testcase đủ thông tin. Không dùng hành vi Odoo hiện tại để sửa kỳ vọng.
4. Đếm số case trong toàn bộ file, kể cả case cần hỏi và case bỏ qua. Ngay sau case đầu tiên, sau mỗi nhóm tối đa 5 case và khi xong một sheet, chạy `oqa analyze progress DRAFT --ws NAME --total N`. Thay N bằng tổng số case. DRAFT chứa **tất cả case đã phân tích** theo cùng schema với bản cuối, giữ nguyên id. Dashboard cập nhật danh sách từ bản nháp này. Nếu cần sửa tổng số case, gửi lại progress trước khi submit.
5. **Soạn script chạy được đến hết** cho từng case `ready`: `analyses/ID/recipes/CASE.json`, theo [định dạng recipe](../start/recipe-reference.md). Người dùng bấm Run là chạy, không còn bước soạn riêng. AI chỉ làm được một case một lúc, nên mỗi script viết dở làm cả lượt chạy chậm lại.
   - Sub-agent **chỉ dùng khi người dùng cho phép**, vì nhanh hơn nhưng tốn token hơn. Chạy bằng chat: tham số `--agents 2` hoặc `--agents 3`. Từ dashboard: `params.agents`. Không có hoặc bằng `0` thì tự soạn hết, không hỏi lại. Được phép thì chạy `oqa analyze split DRAFT --ws NAME --agents N`: lệnh chia theo lượng case và sheet, có thể trả về ít con hơn số cho phép. Mở đúng số đó. Mỗi con nhận danh sách case, đường dẫn DRAFT, browser riêng `write-N`, và phải đọc [định dạng recipe](../start/recipe-reference.md), thêm [data-reference.md](../start/data-reference.md) nếu case cần `data`. Sub-agent chỉ ghi file trong `recipes/` của các case được giao, không submit, không gọi `oqa dashboard`.
   - Khảo sát mỗi màn hình **một lần** (`oqa survey`, `oqa browser snapshot`) để biết tên field, nút, hộp thoại, filter và group by có sẵn (nhãn Nhật, Anh và domain), rồi viết script theo đó và theo bảng thao tác. **Không chạy thử từng script**: lần Run đầu tiên là lần thử, 3 browser chạy song song, case vướng được để sang một bên cho AI sửa. Chỉ dùng `oqa analyze try` khi cả một nhóm case dựa vào một chỗ chưa chắc, và thử một case của nhóm.
   - Script **tự tạo dữ liệu nó cần** (`new`, `set`, `save` với tên có `{run}`), kể cả tiền đề ở cột điều kiện. Tìm theo `{run}` mà không tạo bản ghi nào thì luôn ra 0 dòng. Tên có `{run}` cũng là điều kiện để chạy song song. Field có số thứ tự mặc định thì nhập giá trị riêng, vì hai browser cùng tạo sẽ nhận trùng số.
   - Bước phải nhìn bằng mắt (layout có vỡ không, dấu ba chấm) dùng `look {"ask": "<câu hỏi>"}`: script chụp ảnh rồi chạy tiếp, AI chấm cả loạt ảnh sau khi chạy xong. Trước đó thử hết các lệnh `expect.*`: cột, thứ tự sắp xếp, chỉ xem, bắt buộc, nút disable, danh sách lựa chọn, header và số dòng của file đều có lệnh.
   - `"handoff": {"4": "<lý do>"}` giao hẳn từ bước đó cho AI bấm, chỉ khi không có thao tác tương ứng. "Chưa rõ", "phức tạp", "thiếu dữ liệu" không phải lý do.
   - Case chỉ soi giao diện (nhãn, tooltip, cột, thứ tự, field bắt buộc hoặc chỉ xem) đặt `"keep_going": true`: một `expect.*` sai thì script vẫn chạy tiếp để liệt kê hết lỗi, case vẫn FAIL. Case nghiệp vụ, bước sau phụ thuộc kết quả bước trước, thì không đặt. Không dùng cùng `handoff`.
   - Case đổi thứ dùng chung (cài đặt, ngôn ngữ, bộ lọc mặc định, số bản ghi của cả list) đặt `"alone": "<lý do>"` để chạy riêng, và trả lại như cũ trong khóa `"cleanup"`.
   **Màn hình tự viết.** Trước khi viết script, hiểu bố cục màn hình trên trang thật:
   - Mở browser, đi tới màn hình, chạy `oqa browser map`: mọi phần tử đáng đọc hoặc bấm được, kèm vị trí, thuộc tính, CSS selector, dữ liệu biểu đồ. Bấm mở combo, hộp thoại rồi `map` lại để thấy phần ẩn.
   - Viết `playwright` cho thao tác và `expect.playwright` cho kỳ vọng, chọn selector bền nhất có trong `map` (id, name, role, chữ trước, class sau).
   - Thử từng đoạn code khác loại bằng `oqa browser do playwright` trước khi nộp.
   - `look` chỉ cho thứ code không đọc được (thẩm mỹ). Không `handoff`.

   **Ưu tiên khi chọn lệnh.** Testcase ghi thế nào thì kiểm tra đúng thế (tên màn hình, định dạng, hover, tooltip). Màn hình hiện chữ khác testcase thì vẫn kiểm tra đúng chữ của testcase và để FAIL: đó là lỗi cần báo. Cấm viết kiểm tra theo chữ thấy trên màn hình. `submit` từ chối bước mà lệnh kiểm tra thiếu chữ của testcase. Chữ đó không phải chữ trên màn hình (tên khái niệm) thì ghi lý do ở khóa `"loose": {"<step>": "<lý do>"}`, người dùng sẽ thấy. Dùng mức trên trước:
   1. Thao tác chuẩn và `expect.*` (`expect.field`, `expect.record`, `expect.columns`...): view Odoo thường, màn hình hiện đủ thứ cần so. Danh sách thì xác nhận đúng những bản ghi nào, đếm số dòng không đủ.
   2. `playwright`, `expect.playwright`: màn hình tự viết. Đọc giá trị thật (kể cả dữ liệu biểu đồ), không chỉ kiểm tra phần tử còn hiển thị.
   3. `expect.rpc`: chỉ khi màn hình không hiện điều kiện hoặc không có cách nào xác nhận trên đó.
   4. `look`: thứ chỉ mắt đánh giá được (vỡ layout, chồng chữ). Câu hỏi về cả trang thì thêm `"full": true`.
   5. `handoff` cho AI bấm tay: không có lệnh nào làm được.

   **Dữ liệu của case.** Tạo trên giao diện bằng `new`, `set`, `save` trước. Chỉ dùng khóa `data` khi giao diện không tạo được, hoặc màn hình cộng số liệu cả DB. Không hỏi người dùng tự nạp, không viết script ngoài. Trước khi viết `data` đầu tiên, **đọc [data-reference.md](../start/data-reference.md)**. Bốn điều bắt buộc:
   1. Không nạp đáp án: `data` chỉ chứa đầu vào của logic đang kiểm tra.
   2. Không chọn giá trị theo kỳ vọng. Mỗi field ghi nguồn trong `from`: ô Excel, `BD ...`, hoặc `assumed: <lý do>`.
   3. Ghi đủ mọi field màn hình lọc, nhóm hoặc cộng, kể cả khi trống.
   4. Màn hình cộng số liệu cả DB thì khai báo `none` đúng điều kiện màn hình đếm.

   Ngưỡng và đường mục tiêu của testcase khác BD thì đặt `needs_info`, đừng để tới lúc chạy mới lộ.

6. `oqa analyze submit DRAFT --ws NAME`. Lệnh từ chối case thiếu script, script viết dở và bước giao cho AI mà không có lý do. Nó in số script chạy hết và số case cần AI: số cần AI cao thì soạn tiếp, đừng nộp cho xong. Lệnh trả mọi lỗi một lượt (quote không có trong ô, step chứa hai dòng đánh số, thiếu `expected_source`, field của `data` không có nguồn, phạm vi đo thiếu điều kiện, model hoặc field không có trên Odoo...). Sửa hết rồi gửi lại.
7. `oqa analyze answers ID --ws NAME` cho biết người dùng đã trả lời câu nào và bỏ qua case nào (làm trên dashboard). Có thì phân tích lại theo đó rồi gửi lại cùng id.
8. `oqa analyze show ID --ws NAME` để xem lại. Có case `needs_info` thì hỏi người dùng các câu trong `questions`, cập nhật rồi gửi lại.
9. Báo cho người dùng: id, số case `ready`, `needs_info`, `skip`. Kèm số script chạy hết, số case cần AI với lý do, và mọi field `assumed` để người dùng xác nhận. Bước tiếp theo: bấm Run trên dashboard, hoặc `/odoo-test:start NAME` khi làm bằng chat.

Không thêm điểm kiểm tra mà file không có. Tách nhỏ thao tác để làm được điều file yêu cầu thì không phải là thêm.
