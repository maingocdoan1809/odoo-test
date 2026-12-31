# Dữ liệu cho case (`data`)

Đọc file này trước khi viết hoặc sửa khóa `data` của bất kỳ recipe nào.

`data` mô tả **dữ liệu case cần có**, không phải lệnh tạo. Dùng khi giao diện không tạo được bản ghi, hoặc màn hình cộng số liệu của cả DB (dashboard, báo cáo). Tạo được trên giao diện bằng `new`, `set`, `save` thì tạo trên giao diện.

## Bốn quy tắc không được phá

1. **Không nạp đáp án.** `data` chỉ chứa đầu vào của logic đang kiểm tra. Case kiểm tra Odoo tính, chuyển trạng thái hay tự sinh bản ghi thì nạp trạng thái **trước đó**, để thao tác trên màn hình tạo ra kết quả. Dashboard đọc bản ghi thô thì được nạp bản ghi thô.
2. **Không chọn giá trị theo kỳ vọng.** Giá trị lấy từ testcase, rồi tới BD. Cả hai không ghi thì khai báo `assumed` kèm lý do, và lý do không được là "để ra đúng kết quả".
3. **Case FAIL thì không sửa `data` cho PASS.** Chỉ sửa khi `data` khác điều testcase ghi. Tool ghi nhận mọi lần sửa `data` sau FAIL và báo đỏ trong báo cáo.
4. **Ghi đủ field.** Tool dùng lại bản ghi có sẵn nếu khớp mọi field bạn ghi. Field nào màn hình lọc, nhóm hay cộng mà bạn bỏ trống thì bản ghi dùng lại có thể mang giá trị khác. Trống cũng phải ghi: `"account_id": false`.

## Cách làm

1. Đọc code hoặc BD của màn hình: nó đọc model nào, lọc theo điều kiện gì, field nào do Odoo tự tính.
2. Đọc `create` của model sắp tạo. Có gửi mail hoặc gọi hệ thống ngoài thì mượn bản ghi có sẵn bằng `pick`.
3. Viết `records` theo **đúng thứ tự** testcase. Hai bản ghi bằng nhau thì màn hình thường hiện cái tạo trước.
4. Màn hình cộng số liệu cả DB: giới hạn phạm vi, xem mục "Phạm vi đo".
5. Khai báo nguồn của từng field trong `from`.
6. `oqa analyze submit` kiểm tra nguồn, field, phạm vi và so với Odoo thật. Sửa hết lỗi, không đổi `assumed` thành ô Excel không chứa giá trị đó.

## Ví dụ

```json
"data": {
  "none": [{"model": "helpdesk.sla.status",
            "domain": [["sla_id.name", "=", "Phản hồi đầu tiên"], ["in_scope", "=", true], ["start_time", ">=", "{month+0:first} 00:00"]],
            "hide": {"in_scope": false}}],
  "change": [{"model": "ir.config_parameter", "domain": [["key", "=", "app.limit"]], "values": {"value": "10"}}],
  "records": [
    {"id": "sla", "model": "helpdesk.sla", "values": {"name": "Phản hồi đầu tiên", "duration_seconds": 1800}},
    {"id": "row", "model": "helpdesk.sla.status",
     "values": {"code": "AUTO_TEST_{tag}_{n}", "sla_id": {"record": "sla"}, "in_scope": true, "start_time": "{month+0:10} 12:00",
                "ticket_number": {"pick": "helpdesk.ticket", "domain": [["priority.name", "=", "P1"]], "field": "number", "unique": true}},
     "each": [{"elapsed_seconds": 360, "breached": false}, {"elapsed_seconds": 2400, "breached": true}]}
  ],
  "from": {
    "TC!C12": ["value", "name", "duration_seconds", "in_scope", "start_time"],
    "Data!B7:F9": ["elapsed_seconds", "ticket_number"],
    "assumed: BD 5.1 định nghĩa vi phạm là quá duration của SLA, testcase không ghi": ["breached"]
  }
}
```

## Tool tự làm gì

| Lúc | Việc |
|---|---|
| Trước case | Tìm bản ghi có sẵn khớp mọi field, giữ đúng thứ tự. Thiếu mới tạo. Bản ghi thật thừa trong phạm vi `none` thì ẩn tạm |
| Ngay sau khi nạp | So mọi field đã ghi với giá trị Odoo lưu. Khác thì BLOCKED |
| Sau case, trước khi chốt kết quả | So lại, kèm bản ghi đã `pick` và phạm vi `none`. Bị đổi thì BLOCKED |
| Xong case | Xóa bản ghi đã tạo, trả lại giá trị cũ của bản ghi đã sửa hoặc đã ẩn |

- Model mà dự án không cho xóa (`unlink` chỉ ẩn) thì tool nhớ bản ghi test đã ẩn và dùng lại ở lần sau. Không cần đổi recipe.
- Case có thao tác ghi (`save`, `line.*`, nút trên form, `handoff`) luôn dùng bản ghi riêng, không đụng bản ghi thật.
- Tự xếp case nào phải chạy lần lượt, không cần `alone`. Các case có `data` giống hệt nhau dùng chung một lần nạp, nên tiền đề giống nhau thì viết giống nhau.
- Nạp bằng profile `admin` của workspace qua RPC. Thiếu quyền trên model thì tool dùng server action tạm, cần quyền Settings.

## Phạm vi đo (`none`)

Bắt buộc khi so trung vị, tỷ lệ, tổng, số đếm. Case chỉ xem layout, không so số thì không cần.

1. **Cách ly trước, ẩn sau.** Màn hình đọc tên hoặc ngưỡng từ system parameter thì dùng `change` trỏ sang tên của dữ liệu test, khỏi phải ẩn gì.
2. `domain` ghi đúng điều kiện màn hình đếm: loại, trạng thái, khoảng ngày. Càng hẹp càng ít bản ghi thật bị ẩn. Quá 1.000 bản ghi thì BLOCKED.
3. Model có `active` thì tool tự ẩn. Không có thì ghi `hide`, và field trong `hide` phải nằm trong `domain`.
4. Bản ghi trong `records` cùng model phải ghi mọi field mà `domain` hỏi tới.

## Các khóa

- `records`: `count` bản ghi giống nhau, hoặc `each` cho từng bản ghi. `{n}` là số thứ tự. `{"record": "<id>"}` trỏ tới bản ghi khai báo phía trên, thêm `"field"` để lấy một field. `"reuse": false` để luôn tạo mới.
- `"after": ["field"]`: ghi lại các field này sau khi tạo, dùng khi `create` của Odoo ghi đè giá trị đầu vào (ví dụ số phút Lead Time tính từ `create_date`). Đọc code xác nhận `write` không tính lại rồi mới dùng. Không dùng để gán đáp án của logic đang kiểm tra.
- `change`: sửa đúng một bản ghi có sẵn.
- `pick`: mượn một giá trị của bản ghi có sẵn mà tài khoản chạy nhìn thấy, mỗi lần một bản ghi khác. `"as": "X"` để dùng lại đúng bản ghi đó, `"unique": true` khi giá trị phải không trùng. Tên trong `domain` viết theo ngôn ngữ của tài khoản chạy.
- `fill`: tạo thêm cho list dài hơn vài trang đầy. `"page": 80, "over": 1` nghĩa là tới mốc `k × 80 + 1` gần nhất phía trên số đang có.
- `may_differ`: field không liên quan tới điều đang kiểm tra, hoặc chính case làm đổi. Không được liệt kê field mà kỳ vọng dựa vào.
- `from`: nguồn của từng field. Khóa là ô Excel (`TC!C12`, `Data!B7:F9`), `BD ...`, hoặc `assumed: <lý do>`. Tên field áp dụng cho mọi bản ghi, `"sla.name"` chỉ cho bản ghi có `id` là `sla`. `pick` có `domain` cũng phải ghi nguồn, nhất là khi điều kiện khác testcase (testcase ghi P5, DB không có nên mượn mức khác). Không cần ghi cho nhãn `AUTO_TEST_`, `{"record"}` và field trong `may_differ`. Người dùng thấy mọi field `assumed` trước khi bấm Run.
- Ngày: `{today}`, `{today-1}`, `{month+0:first}`, `{month-1:last}`, `{month+0:10}`, `{week+0:mon}`, `{month+0:days}`, thêm `|%Y/%m/%d` để đổi cách viết. Mọi ngày giờ trong `data`, kể cả trong `domain`, gõ theo timezone của tài khoản chạy. Không tự đổi sang UTC.

## Testcase ghi "Ngày hệ thống = X"

- `data` dùng ngày cố định quanh X, đúng như testcase.
- Lệnh đầu tiên, **trước khi mở màn hình**: `playwright` với `page.clock.set_system_time(...)` đặt giờ browser về X. Trả lại giờ thật trong `cleanup`.
- Chỉ đổi được giờ browser. Đọc code màn hình: ngày lấy ở server (`fields.Date.today`, `now()` trong SQL, cron) thì không giả được, dùng ngày tương đối `{today}`, `{month+0:...}` nếu kỳ vọng cho phép, không thì `needs_info`.
- Testcase không ghi ngày hệ thống thì dùng ngày tương đối, để lần chạy sau vẫn đúng.

## Đặt tên

- Tên hoặc mã tự đặt: `AUTO_TEST_{tag}_{n}`. `{tag}` là đuôi mã phiên và mã case, để người khác trên server biết dữ liệu của ai. Case có `{tag}` nạp dữ liệu riêng, muốn chạy song song thì thêm `{run}`.
- Testcase hoặc màn hình yêu cầu đúng chữ thì ghi đúng chữ đó.
- Bản ghi danh mục (Group, Account) đã có thì `pick`, không tạo trùng tên: dropdown sẽ chọn nhầm cái cũ.
- Đừng tìm bản ghi trên màn hình theo nhãn tự đặt nếu không cần. Lệnh có nhắc tới nhãn thì tool phải tạo đúng nhãn đó, không dùng lại được bản ghi có sẵn.
