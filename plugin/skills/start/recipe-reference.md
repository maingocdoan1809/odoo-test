# Tham chiếu recipe

Một recipe là danh sách lệnh UI của một case. `oqa recipe check` loại mọi thao tác hoặc tham số ngoài danh sách dưới đây.
Thử từng lệnh trước bằng `oqa browser do OP --args '{...}'`: tên thao tác và tham số y hệt, dán nguyên vào recipe được.

## Định dạng

```json
{
  "format": "oqa.recipe/1",
  "case": "TC-TICKET-01",
  "commands": [
    {"id": "c1", "step": 1, "op": "open", "args": {"action": "nev_helpdesk.sh_helpdesk_ticket_action"}},
    {"id": "c2", "step": 1, "op": "expect.text", "args": {"text": "Tickets"}},
    {"id": "c3", "step": 2, "op": "new", "args": {}},
    {"id": "c4", "step": 2, "op": "set", "args": {"values": {"case_record_type_id": "01_Helpdesk"}}},
    {"id": "c5", "step": 2, "op": "expect.visible", "args": {"field": "subject"}},
    {"id": "c6", "step": 3, "op": "set", "args": {"values": {"subject": "AUTO_TEST_Ticket"}}},
    {"id": "c7", "step": 3, "op": "save", "args": {}},
    {"id": "c8", "step": 3, "op": "read", "args": {"field": "case_number"}},
    {"id": "c9", "step": 3, "op": "expect.field", "args": {"name": "case_number", "matches": "^INC\\d+$"}}
  ],
  "expected": [
    {"step": 1, "check": "c2"},
    {"step": 2, "check": "c5"},
    {"step": 3, "check": "c9"}
  ]
}
```

- `id` duy nhất trong case. `step` là số `n` của một step trong analysis, tăng dần.
- Mỗi lệnh `expect.*` (và `save` với `expect_error`) phải nằm trong `expected` đúng một lần, cùng step. Mỗi step mà script hoàn thành phải có ít nhất một mục `expected` nếu analysis có kỳ vọng. AI kiểm tra các bước còn lại khi có `handoff`.
- Giá trị đọc ở lệnh trước dùng lại bằng `{"ref": "c8"}` (chỉ ref tới lệnh `read` đứng trước).
- Không CSS, id kỹ thuật, số action, sleep. Dữ liệu tạo ra có tiền tố `AUTO_TEST_`.
- `{run}` trong chữ của tham số được thay bằng khóa của lượt chạy: `AUTO_TEST_KH_{run}`. Mọi bản ghi recipe tự tạo đều đặt tên như vậy để chạy lại không trùng. Case ghi dữ liệu mà không dùng `{run}` không được chạy song song với case khác.
- `{num}` là số nguyên riêng của lượt chạy, dùng cho field số phải duy nhất (thứ tự hiển thị): `{"sequence": "{num}"}`. Cần số liền kề thì `{num+1}`, `{num-2}` (từ -2 đến +7). Đừng để giá trị mặc định khi tạo bản ghi, hai browser cùng tạo sẽ trùng số. So lại bằng `expect.field {"name": "sequence", "equals": "{num}"}`.
- Analysis tách mỗi step thành một thao tác, nên thường mỗi step ứng với một lệnh.
- Xóa hết thẻ của field many2many (ví dụ thuế mặc định): `set {"values": {"taxes_id": ""}}`.

## Thao tác

Cột "ghi" cho biết lệnh có thể thay đổi dữ liệu (điều hướng cũng tính, vì rời form chưa lưu có thể tự lưu). Lệnh ghi mà không rõ kết quả thì case BLOCKED, không gửi lại.

| Thao tác | Bắt buộc | Tùy chọn | Ghi |
|---|---|---|---|
| `open` | `action` | `record` | có thể ghi |
| `menu` | `path` | `model` | có thể ghi |
| `switch` | `mode` | - | có thể ghi |
| `back` | - | `label` | có thể ghi |
| `reload` | - | - | chỉ đọc |
| `search` | `field`, `value` | `label`, `open_unique` | chỉ đọc |
| `where` | `field`, `operator`, `value` | - | chỉ đọc |
| `filter` | `label` | `enabled`, `option` | chỉ đọc |
| `group` | `label` | `enabled`, `option` | chỉ đọc |
| `clear` | - | - | chỉ đọc |
| `row.open` | `text` | - | có thể ghi |
| `row.select` | `text` | `selected` | có thể ghi |
| `new` | - | - | có thể ghi |
| `set` | `values` | - | có thể ghi |
| `save` | - | `expect_error` | có thể ghi |
| `discard` | - | - | có thể ghi |
| `line.set` | `field`, `values` | `row` | có thể ghi |
| `line.add` | `field` | `values`, `control` | có thể ghi |
| `line.remove` | `field` | `row`, `record` | có thể ghi |
| `tab` | - | `name`, `label`, `notebook` | chỉ đọc |
| `click` | - | `name`, `label`, `confirm` | có thể ghi |
| `action-menu` | `label` | `confirm` | có thể ghi |
| `dialog.confirm` | - | `accepted` | có thể ghi |
| `dialog.choose` | `text` | - | có thể ghi |
| `dialog.choose_many` | `texts` | - | có thể ghi |
| `upload` | `name`, `file` | - | có thể ghi |
| `chatter.note` | `text` | - | có thể ghi |
| `expect.chatter` | `text` | `search`, `note`, `visible` | chỉ đọc |
| `dialog.click` | `label` | `section` | có thể ghi |
| `read` | `field` | - | chỉ đọc |
| `expect.count` | `n` | `current_page` | chỉ đọc |
| `expect.rows` | - | `contains`, `absent` | chỉ đọc |
| `expect.record` | `text` | `exists`, `field`, `filter`, `domain` | chỉ đọc |
| `expect.rpc` | `column`, `model`, `domain`, `field` | - | chỉ đọc |
| `expect.field` | `name` | `equals`, `shown`, `contains`, `matches`, `empty` | chỉ đọc |
| `expect.text` | `text` | - | chỉ đọc |
| `expect.absent` | - | `button`, `text`, `field` | chỉ đọc |
| `expect.visible` | - | `button`, `field`, `view` | chỉ đọc |
| `row.click` | `text`, `label` | - | có thể ghi |
| `label.fill` | `label`, `value` | - | có thể ghi |
| `label.choose` | `label`, `option` | - | có thể ghi |
| `download` | `label` | - | có thể ghi |
| `expect.file` | - | `contains`, `absent`, `count`, `split`, `header`, `rows`, `filename` | chỉ đọc |
| `expect.columns` | `labels` | - | chỉ đọc |
| `expect.sorted` | `field` | `direction` | chỉ đọc |
| `expect.choices` | `source`, `contains` | `unique` | chỉ đọc |
| `expect.state` | `name` | `visible`, `readonly`, `required` | chỉ đọc |
| `expect.control` | `label` | `visible`, `enabled` | chỉ đọc |
| `expect.page` | `first`, `last`, `total` | - | chỉ đọc |
| `expect.groups` | `counts` | - | chỉ đọc |
| `read.count` | - | - | chỉ đọc |
| `shot` | `caption` | - | chỉ đọc |
| `look` | `ask` | `full` | chỉ đọc |
| `playwright` | `code`, `why` | - | có thể ghi |
| `expect.playwright` | `code`, `why` | `highlight` | chỉ đọc |
| `sort` | `field` | `direction` | chỉ đọc |
| `pager` | `first` | `last` | chỉ đọc |
| `group_by` | `field` | - | chỉ đọc |
| `filter.fields` | - | - | chỉ đọc |
| `favorite` | `label` | `enabled` | có thể ghi |
| `favorite.save` | `label` | `default`, `shared` | có thể ghi |
| `favorite.delete` | `label` | - | có thể ghi |
| `press` | `key` | `times` | có thể ghi |
| `expect.tooltip` | `text`, `contains` | - | chỉ đọc |
| `export.fields` | - | - | chỉ đọc |
| `export.add_all` | - | - | chỉ đọc |
| `window` | `number` | - | chỉ đọc |
| `account` | `profile` | - | chỉ đọc |

## Giá trị khi điền (`set`, `line.set`)

- Một field mỗi lệnh `set`, để lỗi chỉ ra đúng field.
- `name` của field, nút phải là **tên kỹ thuật** (`partner_id`, `action_confirm`), không phải nhãn.
- Many2many dạng thẻ: danh sách tên thẻ, ví dụ `{"value_ids": ["Đỏ", "Xanh"]}`. `""` xóa hết thẻ.
- Selection: nhãn hiển thị (`Medium`) hoặc khóa. Many2one: tên hiển thị khớp đúng một bản ghi. Lỗi in ra danh sách lựa chọn hợp lệ.
- Date và datetime theo định dạng hiển thị của user: `12/28/2026`, `12/21/2026 14:00`.
- Field chỉ hiện sau khi điền field khác (ví dụ chọn loại bản ghi xong mới hiện các field còn lại): điền field điều khiển trước. `oqa form required` cho biết thứ tự.

## Mẫu thao tác đã chạy trên Odoo thật (Odoo 19)

- **Danh sách con many2many** (Relate Issues, Releases...): `line.add {"field": F}` mở hộp chọn bản ghi, rồi `row.select {"text": "<mã>"}` và `dialog.click {"label": "Select", "section": "footer"}`. Hoặc `dialog.choose_many {"texts": ["<mã 1>", "<mã 2>"]}`.
- **Danh sách con one2many có hộp tạo** (Ticket Comment): `line.add {"field": F}` mở form, `set` các field của hộp, `dialog.click {"label": "Save & Close", "section": "footer"}`. Sau đó lưu form gốc.
- **Nút "Add new" của một danh sách con** (tạo bản ghi liên quan, tên nút trùng giữa các bảng): chưa có thao tác riêng. `line.add` có tham số `control` chọn nút theo nhãn, nhưng mình chưa kiểm chứng với "Add new" trên Odoo thật. Thử bằng `oqa browser do` trước. Trong khi khám phá dùng `oqa browser controls --field F` để lấy ref và `click {"ref": ...}`; ref chỉ sống trong một snapshot nên không dùng trong recipe.
- **Hộp thoại lỗi** (Invalid Operation sau `click` hoặc `save`): lệnh vẫn báo ok vì lỗi là kết quả cần kiểm tra. Kiểm bằng `expect.text`, rồi `dialog.click {"label": "Close", "section": "footer"}`.
- **Nút luồng duyệt** (Submit, Approve): `click {"name": "<tên nút>"}`, hộp thoại comment: `set {"values": {"comment": "..."}}` rồi `click {"name": "action_send"}`.
- **Archive**: `action-menu {"label": "Archive", "confirm": true}`. Tìm bản ghi đã archive: `filter {"label": "Archived"}`.
- **Tìm nhiều field**: nhiều lệnh `search`, mỗi lệnh một facet. Field selection và many2one chọn đúng lựa chọn. Search không tạo bộ lọc nào thì lệnh báo lỗi.
- **Chatter**: `chatter.note {"text": "..."}` (ghi chú nội bộ), kiểm bằng `expect.chatter {"text": "..."}`.
- **Tệp đính kèm**: `upload {"name": "attachment_ids", "file": "<đường dẫn tuyệt đối>"}`.
- **Nút trong một dòng của danh sách** (Restore, Validate...): `row.click {"text": "<chữ của dòng>", "label": "<nút>"}`.
- **Màn hình tự viết, không có field Odoo**: `label.fill` cho ô chữ và `label.choose` cho ô chọn bản ghi, danh sách xổ xuống hoặc nhóm nút tròn (ví dụ chọn màu trong hộp "Configure your product"), tìm theo nhãn đang hiện.
- **Bản ghi còn hay không còn trên list**: dùng một lệnh `expect.record {"text": "AUTO_TEST_{run} X"}`. Không còn thì thêm `"exists": false`. Cần lọc thêm thì theo thứ tự: testcase nêu tên filter thì `"filter": "アーカイブ済"` (đúng nhãn trên màn hình), màn hình không có filter đó (xem mục "search view" của `oqa survey`) thì `"domain": [["active", "=", false]]`. Ghi cả hai thì filter được dùng trước. Lệnh tự xóa bộ lọc cũ, bật điều kiện lọc, tìm theo `field` (mặc định `name`), chờ Odoo tải xong rồi mới so. Không ghép `clear`, `filter`, `search`, `expect.rows` cho việc này. Sau lệnh, list vẫn đang tìm bản ghi đó nên `row.open`, `row.select` làm tiếp được. Riêng khi dùng `domain`, màn hình được tải lại vì tool phải bật rồi tắt debug mode.
- **Điều kiện nằm ở bản ghi mà list không hiện** (list Case mở từ dashboard, điều kiện nằm ở bản ghi SLA): dùng `expect.rpc`, không dùng `look`. `expect.rpc {"column": "sn_number", "model": "sn.task.sla", "domain": [["sn_has_breached", "=", true]], "field": "sn_task_number"}` đọc Odoo bằng RPC (chỉ đọc) rồi so đủ và đúng với cột `column` của list, và lưu ảnh ghi lại request, câu trả lời RPC. Domain dùng được `{month+0:first}`; giá trị cần tra trước (sys_id của một tên) viết `{"search": "<model>", "domain": [...], "field": "<field>"}`. List phải nằm trong một trang.
- **`expect.rows`** chỉ dùng khi testcase kiểm tra kết quả của chính bộ lọc hay ô tìm kiếm. Bản ghi `{run}` phải `search` trước, script thiếu bước này bị từ chối.
- **`row.open`, `row.select`** tự tìm theo tên khi dòng nằm ở trang khác và list chưa có từ khóa tìm.
- **Nhìn bằng mắt**: `look {"ask": "Layout list có bị vỡ không?"}` chụp màn hình đang mở rồi chạy tiếp. Câu hỏi về cả trang (layout khi zoom, phần phải cuộn) thì thêm `"full": true`: khung cuộn lớn nhất được cuộn và ghép thành một ảnh, không đổi kích thước cửa sổ. Tính như một lệnh kiểm tra, phải có trong `expected`. Mở đúng chỗ cần nhìn trước, vì AI chỉ thấy ảnh, không bấm thêm được.
- **Kiểm tra cả danh sách**: `expect.columns {"labels": ["コード", "名称"]}` đúng tên và thứ tự cột. `expect.sorted {"field": "sequence"}` so giá trị thật, cần ít nhất 2 giá trị khác nhau. `expect.page {"first": 1, "last": 2, "total": 5}`. `expect.groups {"counts": {"手動": 5}}`. `expect.choices {"source": "filter", "contains": ["コード"]}` với `source` là `filter`, `group`, `export`, mặc định báo lỗi cả khi có label trùng.
- **So giá trị hay so cách hiển thị**: mặc định dùng `equals`, tool so theo kiểu của field trong Odoo. Field số so theo giá trị: `900` khớp với `900.00`, `1500` khớp với `1.500,00` của user tiếng Việt. Field chữ so đúng từng chữ: mã `0900` không khớp với `900`. Field ngày nhận dạng năm trước (`2026-12-22`, `2026/12/22`) và tự đổi sang định dạng của user. Chỉ khi testcase hoặc BD **nói về cách hiển thị** (số lẻ, dấu phân cách, dạng ngày, ký hiệu tiền) mới dùng `expect.field {"name": "price_unit", "shown": "900"}`: tool so đúng từng chữ, `900.00` là FAIL. Chữ trong `shown` chép từ testcase hoặc BD, không lấy từ màn hình.
- **Số trong `contains`, `absent`, `expect.text`**: không khớp với một phần của số dài hơn, tìm `900` không ra `1900` hay `1,900`, tìm `Total: 900` không ra `Total: 900,000`. Riêng `expect.field` với `contains` theo kiểu field: field số so cả số, field chữ tìm như chuỗi thường nên `900` có trong `1900`, cần chặt thì dùng `equals`. Với `matches` thì tự viết đủ `^` và `$`.
- **Trạng thái**: `expect.state {"name": "code", "readonly": true}`, thêm `required`, `visible`. `expect.control {"label": "次へ", "enabled": false}` cho nút bị disable.
- **Độ dài tối đa**: `set` chuỗi 256 ký tự, `save`, rồi `expect.field {"name": "name", "matches": "^.{255}$"}`.
- **File export**: `expect.file {"header": ["コード", "名称"], "rows": 5}`. Số dòng bằng tổng trên list: `read.count` trước với id `c4`, rồi `"rows": {"ref": "c4"}`.
- **Chạy riêng**: khóa `"alone": "<lý do>"` ở ngoài cùng recipe, case chạy khi không còn case nào khác chạy cùng.
- **Trả lại như cũ**: khóa `"cleanup"` ở ngoài cùng recipe, là danh sách các nhóm lệnh `{"op", "args"}`, không có `id`, `step`, `expect.*` và `ref`. Chạy sau case dù PASS, FAIL hay bị dừng giữa chừng. Nhóm nào vướng thì bỏ qua nhóm đó, kết quả case không đổi. Ví dụ `"cleanup": [[{"op": "account", "args": {"profile": "admin"}}, {"op": "open", "args": {"action": "x.y"}}, {"op": "row.open", "args": {"text": "AUTO_TEST_{run} max"}}, {"op": "set", "args": {"values": {"sequence": "{num}"}}}, {"op": "save", "args": {}}]]`. Đừng đặt các lệnh này ở cuối `commands`: script dừng giữa chừng thì chúng không chạy.
- **Sắp xếp, phân trang, nhóm**: `sort {"field": "<cột>", "direction": "descending"}`, `pager {"first": 1, "last": 2}` đổi số record mỗi trang, `group_by {"field": "<field>"}` là "Custom Group". `group` chỉ dùng cho thẻ group có sẵn.
- **Bộ lọc yêu thích**: `favorite.save {"label": "...", "default": true}`, `favorite {"label": "..."}` bật lại, `favorite.delete {"label": "..."}`.
- **Bàn phím và tooltip**: `press {"key": "Tab", "times": 5}` trả về phần tử đang focus sau mỗi lần bấm. `expect.tooltip {"text": "<chữ để di chuột vào>", "contains": "<chữ trong tooltip>"}`.
- **Hai tab, hai tài khoản**: `window {"number": 2}` mở tab thứ hai trên màn hình đang xem, `window {"number": 1}` quay lại. `account {"profile": "english"}` đăng nhập tài khoản khác của workspace (thêm ở thẻ Tài khoản trên dashboard hoặc `oqa workspace update`), `account {"profile": "admin"}` quay về. Case mới luôn bắt đầu ở tài khoản và tab đầu.
- **Hộp export**: mở bằng `action-menu`, `export.fields` đọc field bên trái và bên phải, `export.add_all` chuyển hết sang bên phải, rồi `download`.
- **File tải về**: `download {"label": "<nút>"}` rồi `expect.file {"contains": ["..."], "absent": ["..."]}`. Đọc được `.xlsx`, `.csv`, `.docx` và `.zip`. `count` luôn là số file, không phải số dòng. Với `.zip`: `split` là danh sách chữ mà mỗi file chứa đúng một.
- **Tab ẩn**: `tab {"name": "<tên tab>"}`. Danh sách con trong tab đóng được mở tự động khi thao tác.

## Dữ liệu cho case (`data`)

Dùng khi case cần bản ghi mà màn hình không tạo được, hoặc màn hình cộng số liệu của cả DB (dashboard, báo cáo). Tạo được bằng `new`, `set`, `save` với tên có `{run}` thì vẫn dùng cách đó.

```json
"data": {
  "none": [{"model": "helpdesk.sla.status", "domain": [["sla_id.name", "=ilike", "Phản hồi đầu tiên"]]}],
  "change": [{"model": "ir.config_parameter", "domain": [["key", "=", "app.limit"]], "values": {"value": "10"}}],
  "records": [
    {"id": "sla", "model": "helpdesk.sla", "values": {"name": "Phản hồi đầu tiên", "duration_seconds": 1800}},
    {"id": "row", "model": "helpdesk.sla.status",
     "values": {"code": "OQA-{n}", "sla_id": {"record": "sla"}, "start_time": "{month+0:10} 12:00",
                "ticket_number": {"pick": "helpdesk.ticket", "domain": [["priority.name", "=", "P1"]], "field": "number", "unique": true}},
     "each": [{"elapsed_seconds": 360}, {"elapsed_seconds": 720}]}
  ],
  "fill": [{"model": "res.partner", "domain": [["is_company", "=", true]], "values": {"name": "AUTO_TEST_{n}", "is_company": true}, "page": 80, "over": 1}]
}
```

- **Không nạp sẵn đáp án.** `data` chỉ chứa đầu vào của logic đang kiểm tra, không chứa kết quả của nó.
  - Case kiểm tra Odoo tính, chuyển trạng thái hay tự tạo bản ghi: nạp trạng thái trước đó rồi để thao tác trên màn hình tạo ra kết quả. Không gán trạng thái cuối.
  - Dashboard, báo cáo đọc bản ghi thô (ví dụ đồng bộ từ hệ thống khác): được nạp bản ghi thô, đúng giá trị testcase ghi. Testcase kiểm tra chính việc đồng bộ thì không.
  - Giá trị testcase không ghi thì lấy theo quy tắc nghiệp vụ trong BD, không chọn ngược từ kỳ vọng. FAIL thì không sửa `data` cho khớp.
  - Field Odoo tự tính (readonly, có `depends`) bị từ chối, case BLOCKED.
- **Tool tự kiểm tra bộ dữ liệu.** Nạp xong, mọi field trong `data` được so với giá trị Odoo lưu. Chạy xong case thì so lại, kèm bản ghi đã `pick` và phạm vi `none`. Có gì khác thì BLOCKED. Field không liên quan tới điều đang kiểm tra, hoặc chính case làm đổi, thì khai báo `"may_differ": ["subject", "state"]`. Field không có trong `data` thì không so..
- **Dùng lại trước, tạo sau.** `data` mô tả dữ liệu case cần, không phải lệnh tạo. Mặc định tool làm theo thứ tự:
  1. Bản ghi có sẵn khớp **mọi** field trong `values` thì dùng, không sửa gì. Bản ghi test do chính máy này tạo mà Odoo chỉ ẩn được thì ghi giá trị mới lên và dùng lại.
  2. Thiếu bao nhiêu tạo bấy nhiêu, xong case thì xóa.
  3. Bản ghi có sẵn thừa trong phạm vi `none` thì ẩn tạm, xong case thì trả lại giá trị cũ.
- Bản ghi dùng lại phải mới dần theo thứ tự ghi trong `records`, như khi tạo lần lượt. Cái nào phá thứ tự thì tool tạo mới. Vì vậy ghi bản ghi theo đúng thứ tự testcase, nhất là khi kiểm tra hai bản ghi bằng nhau thì hiện cái nào.
- **Ghi đủ điều kiện.** Bản ghi dùng lại có thể mang giá trị khác ở field bạn không ghi. Field nào màn hình có lọc, nhóm hay cộng thì phải ghi, kể cả khi trống: `"account_id": false`.
- Nhãn tự đặt (`AUTO_TEST_...`, có `{n}`, `{run}`, `{tag}`) không tính là điều kiện, trừ khi lệnh trong recipe có nhắc tới. Muốn dùng lại được nhiều thì đừng tìm bản ghi theo nhãn.
- Case có ghi dữ liệu (`save`, `line.*`, nút bấm trên form, `handoff`) luôn dùng bản ghi tự tạo, để không sửa vào dữ liệu thật. Muốn luôn tạo mới cho một nhóm: `"reuse": false`.
- `none`: phạm vi chỉ được có bản ghi của case. Bắt buộc khi so trung vị, tỷ lệ, tổng.
  - `domain` ghi đúng điều kiện màn hình đếm (tháng, trạng thái, loại), càng hẹp càng ít bản ghi thật bị ẩn. Quá 1.000 bản ghi thì BLOCKED.
  - Mặc định ẩn bằng `active = false`. Model không có `active` thì ghi `"hide": {"sn_sla_active": false}`, và field đó phải nằm trong `domain`. Tool kiểm tra ẩn xong bản ghi có thật sự ra khỏi phạm vi.
  - Tránh được việc ẩn thì tránh: màn hình đọc tên hoặc ngưỡng từ system parameter thì dùng `change` trỏ sang tên của dữ liệu test.
- `change`: sửa đúng một bản ghi có sẵn, chạy xong trả lại giá trị cũ.
- `records`: cần `count` bản ghi giống nhau, hoặc `each` cho từng bản ghi. `{n}` là số thứ tự. `{"record": "<id>"}` trỏ tới bản ghi khai báo phía trên, thêm `"field"` để lấy một field.
- `pick`: mượn bản ghi có sẵn mà tài khoản chạy nhìn thấy, mỗi lần một bản ghi khác. `"as": "X"` để dùng lại đúng bản ghi đó. `"unique": true` khi giá trị field phải không trùng. Ưu tiên mượn hơn tạo mới, để không gửi mail hay gọi hệ thống ngoài.
- `fill`: tạo thêm tới mốc `k × page + over` gần nhất phía trên số đang có.
- Ngày: `{today}`, `{today-1}`, `{month+0:first}`, `{month-1:last}`, `{month+0:10}`, `{week+0:mon}`, `{month+0:days}`, thêm `|%Y/%m/%d` để đổi cách viết. Ngày giờ gõ theo timezone của tài khoản chạy.
- Tool tự nạp trước case, tự thu hồi sau case, tự xếp case nào phải chạy lần lượt. Không cần `alone`. Case có `data` giống hệt nhau dùng chung một lần nạp, nên viết giống nhau khi tiền đề giống nhau.
- Nạp và thu hồi qua RPC bằng profile `admin` của workspace, nên chạy được với Odoo ở máy khác. Tài khoản thiếu quyền trên model nào thì tool tạo một server action tạm chạy bằng superuser, xong lượt thì xóa. Cần quyền Settings, không có thì case BLOCKED.
- Tạo bản ghi có thể gửi mail hoặc gọi hệ thống ngoài: đọc `create` của model trước. Có model không cho xóa, `unlink` chỉ ẩn bản ghi (ví dụ `sh.helpdesk.ticket`), nên mỗi lượt chạy để lại bản ghi ẩn. Hai trường hợp này thì dùng `pick`. Người dùng thấy số bản ghi sẽ nạp trên trang trước khi bấm Run.
- `{tag}` thành đuôi mã phiên và mã case, ví dụ `a523-SLO-01`. Đặt vào field tên hoặc mã tự do: `"name": "AUTO_TEST_{tag}_{n}"`, tìm lại trong lệnh cũng bằng `{tag}`. Không dùng cho tên mà testcase hoặc màn hình yêu cầu đúng chữ. Có `{tag}` thì case nạp dữ liệu riêng, không dùng chung với case khác. Muốn chạy song song thì vẫn cần `{run}`.

## Script một phần

Ví dụ bước 1 yêu cầu mở form báo giá mới, nhập khách hàng và kiểm tra điều kiện thanh toán. Phần nhập làm được bằng lệnh, còn phần kiểm tra phải nhìn hình thì giao riêng bước đó cho AI.

```json
{
  "format": "oqa.recipe/1",
  "case": "TC-SO-01",
  "handoff": {"1": "nhìn xem khối điều kiện thanh toán có vỡ layout không"},
  "commands": [
    {"id": "open_sale", "step": 1, "op": "open", "args": {"action": "sale.action_quotations"}},
    {"id": "create", "step": 1, "op": "new", "args": {}},
    {"id": "customer", "step": 1, "op": "set", "args": {"values": {"partner_id": "Azure Interior"}}}
  ],
  "expected": []
}
```

Dùng action và dữ liệu của testcase thực tế. Các bước trước bước cuối của script phải đủ lệnh và assertion tương ứng. AI tiếp tục từ bước cuối còn dang dở, hoặc từ bước kế tiếp nếu assertion của bước cuối đã chạy thành công. `handoff` phải có đủ các bước còn lại, mỗi bước một lý do. `true` chỉ dùng cho script đang soạn dở, `oqa analyze submit` không nhận. Không đặt `handoff` khi toàn bộ case đã kiểm tra xong.

## Màn hình tự viết (client action)

Màn hình dự án tự vẽ không có cấu trúc cố định, nên không có thao tác riêng cho nó. View chuẩn của Odoo vẫn dùng các thao tác ở trên. Với màn hình tự viết chỉ dùng hai lệnh, `code` là Python Playwright bất kỳ, chạy trên browser đang mở:

- `playwright {"code": "page.locator('#g').click()\npage.get_by_role('menuitem', name='G1').click()", "why": "Chọn group G1"}`
- `expect.playwright {"code": "expect(page.locator('.card').first).to_contain_text('0.4')", "why": "Thẻ trung vị hiện 0.4", "highlight": ".card"}`

Trong `code` có `page`, `expect` và `cdp` (DevTools, ví dụ đổi timezone). Giá trị của dòng cuối là kết quả lệnh. `expect.playwright` FAIL khi `assert` hay `expect` không đạt, hoặc dòng cuối là `False`. Nó chỉ đọc, không bấm, không ghi. Code không được gọi RPC ghi dữ liệu Odoo. Được dùng CSS selector lấy từ `oqa browser map`. Cổng zoom, giờ máy: `page.set_viewport_size`, `page.clock.set_system_time`, `cdp.send("Emulation.setTimezoneOverride", ...)`; browser tự trả lại trước case sau, trừ giờ máy phải đặt lại trong `cleanup`.
