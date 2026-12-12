# Kế hoạch oqa v2

Nhánh `v2` (orphan, không chung lịch sử với `main`), thư mục `/home/doanmn/odoo-test-v2`.
Bài học và lỗi của v1: [LESSONS.md](LESSONS.md). Mã v1 vẫn ở nhánh `ref/new_stategy` để tra cứu, không copy sang.

## 1. Mục tiêu và thước đo

| Mục tiêu | Thước đo để nghiệm thu |
|---|---|
| Case đơn giản xong trong 1–3p, case cần file chuẩn bị 4–5p | Thời gian từ lúc case bắt đầu đến lúc có kết luận, đo trên AL01–AL10 và H01–H20 |
| Ít lỗi do tool | Lệnh lỗi do tool dưới 5% (v1: 7–21%) |
| Script chạy được ở môi trường khác, ngày khác | Script đạt khi chạy lại lần 2 với dữ liệu mới, và đạt trên môi trường thứ hai: từ 90% |
| Dùng cho nhiều dự án Odoo | Không có tên module, model hay nhãn riêng của dự án trong code lõi. Bộ test chạy trên Odoo 17, 18, 19 |
| Cài được trên máy người dùng không cần sửa tay | `oqa doctor --fix` chạy được trên Windows (Store Python, python.org, không có Python), WSL, macOS |
| Code gọn, test đáng tin | Lõi Python dưới 5k dòng, mỗi file khoảng 400–600 dòng. Mỗi lỗi ở LESSONS.md có một test |

## 2. Nguyên tắc thiết kế

1. **Script là cách chạy, không phải bản ghi lại.** AI viết code từng bước bằng thư viện có sẵn. Tool chạy code đó. Bước nào đạt thì code của bước đó thành script. Thử sai không lọt vào script.
2. **Tool biết Odoo trước khi bấm.** Metadata đọc qua JSON-RPC: field, kiểu, field bắt buộc, điều kiện ẩn hiện, nút, action theo xmlid. AI không tự dò selector.
3. **Bấm theo định danh kỹ thuật.** Field theo `name`, nút theo thuộc tính `name`, màn hình theo xmlid. Trước khi bấm, kiểm tra chỉ có một mục tiêu. Sau khi bấm, kiểm tra trạng thái đổi đúng.
4. **Lỗi nhanh, nói rõ.** Chờ theo tín hiệu của Odoo (hết request `call_kw`, hết loading), tối đa 2–3 giây. Hết giờ thì trả chẩn đoán: field nào đang ẩn hoặc chỉ đọc và vì sao, trên màn hình đang có gì.
5. **Bằng chứng do thư viện tự chụp** tại mỗi lệnh kiểm tra, có khoanh đúng field hoặc dòng. AI không phải thương lượng khung ảnh với tool.
6. **Python điều phối, AI chỉ làm phần cần suy nghĩ**: phân tích case, viết code bước, sửa bước lỗi, kết luận khi kết quả mơ hồ.
7. **Một nơi lưu trạng thái**: SQLite cho mỗi workspace, thay cho `state.json`, `claims.json`, `flow.json`, `directives.json`, `agents.json`, `events.jsonl`.

## 3. Luồng chạy (giữ như v1, đổi phần bên trong)

```
Workbook ──> 1. Nhận case ──> 2. AI phân tích + chấm chất lượng ──> 3. Người dùng duyệt trên dashboard
                                                                        │
          6. Báo cáo Excel + script <── 5. Kết luận + replay nền <── 4. Chạy song song, mỗi case một worker
```

| Giai đoạn | Ai làm | Ra cái gì |
|---|---|---|
| 1. Nhận case | Python | `cases`: đọc nhiều sheet, ô gộp, chọn vùng ô |
| 2. Phân tích | AI (Sonnet) | Mỗi case: điểm rõ ràng, điểm đủ thông tin, bước đã tách, căn cứ (BD > testcase), mâu thuẫn, dữ liệu cần, chỗ mơ hồ |
| 3. Duyệt | Người dùng | Chọn case, chọn theo BD hay testcase khi mâu thuẫn, sửa từng case, xác nhận (gắn mã băm kế hoạch) |
| 4. Chạy | Python + AI (Haiku/Sonnet) | Mỗi case: script nháp, chạy từng bước, sửa bước lỗi, ảnh, kết luận |
| 5. Kiểm script | Python, không có AI | Chạy lại script với khóa dữ liệu mới, ở nền |
| 6. Báo cáo | Python | Workbook kết quả ghi vào đúng dòng gốc, sheet bằng chứng, file script |

### Bên trong một case (giai đoạn 4)

1. Python chuẩn bị gói thông tin `cases/<ID>/context.md`: bước đã duyệt, phần sitemap của các màn hình case dùng (field có trong bước, field bắt buộc, field có điều kiện ẩn hiện hoặc chỉ đọc, nút, filter tìm kiếm), dữ liệu có sẵn tra qua RPC, knowledge liên quan đến model và màn hình đó. Trần khoảng 8 nghìn token.
   - File được tạo lúc phân tích, người dùng xem và sửa được ở bước duyệt.
   - Ngay trước khi giao việc, Python bổ sung bài học mới của phiên vào file, rồi ghép nội dung file thẳng vào prompt. Agent không phải tự đọc file (v1 cho agent tự lấy brief, nhiều agent bỏ dở lượt, xem LESSONS.md §2).
   - Lần sửa bước, lần chạy lại dùng cùng file này.
2. AI viết **script nháp cho cả case** trong một lượt.
3. `oqa run CASE` chạy script trên trình duyệt đang mở, dừng ở bước lỗi đầu tiên, **giữ nguyên trạng thái trình duyệt**.
4. Bước lỗi: AI nhận chẩn đoán và sửa nguyên nhân. Chỉ chạy tiếp từ bước lỗi khi bước đó chỉ đọc màn hình và phần script trước đó giữ nguyên. Nếu bước có thể đã đổi trạng thái, bắt đầu trên trình duyệt mới với dữ liệu mới. Mỗi bước tối đa 2 lần sửa.
5. Đủ bước thì Python ghép script, kiểm luật (mục 5), rồi đưa sang replay nền.

Mục tiêu: case đơn giản cần 1–2 lượt AI. v1 cần khoảng 50 lệnh.

## 4. Thư viện Odoo (`oqa.ui`) – phần quan trọng nhất

Script và AI chỉ dùng các hàm này. Mỗi lỗi Odoo ở LESSONS.md §4 được xử lý trong thư viện một lần.

```python
def test(o, data):                          # o: phiên Odoo, data: dữ liệu của lần chạy
    with o.step(1, "Mở form Ticket mới"):
        o.open("nev_helpdesk.action_ticket")     # xmlid lấy từ metadata, không viết cứng trong code lõi
        o.new()
        o.expect_form(new=True)

    with o.step(2, "Điền ô bắt buộc và lưu"):
        o.form.set(record_type=data.pick("ticket.record.type"),   # điền theo thứ tự phụ thuộc
                   subject=data.key("subject"))
        o.form.fill_required(data)                                # field bắt buộc còn trống
        o.form.save()
        ticket_no = o.form.value("ticket_no")
        o.expect_field("ticket_no", matches=r".+")                # tự chụp và khoanh field

    with o.step(3, "Tìm lại và mở"):
        o.list.search("subject", data.key("subject"), open_unique=True)
        o.expect_field("subject", equals=data.key("subject"))
        o.expect_field("ticket_no", equals=ticket_no)
```

| Nhóm | Hàm chính | Lỗi v1 được xử lý |
|---|---|---|
| Phiên | `login`, `open(xmlid)`, `goto_record(model, domain)` | Trang sau đăng nhập khác nhau theo version, action đổi số, chọn database, 2FA |
| Chờ | `settle()` theo request RPC đang chạy và loading | Chờ cố định, timeout 30 giây, `Timeout 1ms exceeded` |
| Form | `set`, `fill_required`, `save`, `discard`, `click_button(name)`, `value` | Thứ tự phụ thuộc, widget trùng tên, many2one, field chỉ đọc theo state, lỗi biến mất sau 2–3 giây |
| List | `search(field, value)`, `filter(ready|where)`, `group`, `open_unique`, `rows()` | Phải chọn gợi ý "Search X for", không có ô tìm sau Save, kết quả trùng, filter ẩn, phân trang |
| Hộp thoại | `dialog.confirm`, `dialog.text`, `wizard` | "Discard changes?", wizard import |
| Kiểm tra | `expect_field`, `expect_notification`, `expect_rows`, `expect_count`, `expect_absent` (đều kiểm trên giao diện) | PASS không chứng minh được giá trị, nhãn luôn có trên trang |
| Bằng chứng | tự chụp ở mỗi `expect_*` và trước nút sẽ biến mất | Khung sai, ảnh trùng, ảnh "trung tính" |
| Dữ liệu | `data.key(label)`, `data.pick(model, domain)`, `data.date(+3)`, `data.file(template)` | Tên cố định va dữ liệu cũ, ID cố định, ngày theo múi giờ |

**Chẩn đoán khi lỗi** (trả cho AI thay vì chỉ có thông báo lỗi):
- Field cần thao tác đang ẩn, chỉ đọc hay bắt buộc, kèm biểu thức gây ra (tính từ `get_views` và giá trị hiện tại của form).
- Thông báo hoặc hộp thoại đang mở, URL, view hiện tại, field đang báo lỗi.
- Ảnh màn hình và danh sách control đang thấy, có tên kỹ thuật.

## 4b. Ranh giới RPC và giao diện

Luật (chốt 03/12/2026):
- **Thao tác mà testcase kiểm tra phải làm trên giao diện.**
- **Mọi phép xác nhận kết quả luôn làm trên giao diện**, kể cả khi testcase nói về số lượng hay dữ liệu. Testcase yêu cầu đối chiếu database thì dùng PgAdmin (mục 4c), cũng là kiểm trên giao diện và có ảnh.
- RPC chỉ dùng cho phần chuẩn bị (tạo dữ liệu đủ điều kiện) và đọc hỗ trợ (lấy giá trị danh mục, tra bản ghi để mở). Kết quả đọc qua RPC không bao giờ là căn cứ để kết luận PASS hay FAIL.

Ví dụ:
- Testcase "tạo Ticket": bước tạo Ticket phải làm trên form. Danh mục mà form cần (Record Type, Category) được đọc qua RPC.
- Testcase "sửa Ticket đã có": Ticket ban đầu được tạo qua RPC, vì đó là điều kiện trước. Thao tác sửa làm trên form.
- Testcase "xác nhận có 80 bản ghi": 80 bản ghi được tạo qua RPC để đủ điều kiện. Việc xác nhận số bản ghi (pager, số đếm trên list) làm trên giao diện.

**Bảo đảm bằng code, không dựa vào việc AI tự giữ luật:**

1. **Phân tích đánh dấu, người dùng duyệt.** Mỗi bước có danh sách `under_test` gồm model và thao tác (`create`, `write`, `unlink`, tên nút hoặc method) mà testcase xác nhận. Phần chuẩn bị nằm trong `setup` và ghi rõ `via: rpc` hoặc `via: ui`. Mặc định là chặn: chỉ cột Precondition của workbook, hoặc mục mà người dùng đã duyệt là `setup`, mới được dùng RPC. Dashboard hiện hai danh sách này cạnh nhau ở bước duyệt.
2. **Thư viện chặn lúc chạy.** Lệnh ghi qua RPC (`data.create`, `data.write`, `data.call`) chỉ chạy trong khối `with o.setup():` đặt trước bước 1. Gọi bên trong `o.step(n)` thì báo lỗi ngay. Lệnh ghi trùng model và thao tác thuộc `under_test` cũng báo lỗi, kể cả khi nằm trong `setup`.
3. **Luật script kiểm lần nữa** trước khi lưu (mục 5).
4. **Ghi lại để kiểm tra sau.** Mỗi lệnh RPC được ghi vào sự kiện của case. Báo cáo Excel có cột "Chuẩn bị qua RPC" để người duyệt thấy.

Kèm theo:
- RPC chạy bằng tài khoản của profile trong case, không dùng admin, để quyền truy cập giống như người dùng thật.
- Chỉ tạo bản ghi mang khóa của lần chạy. Bản ghi có sẵn chỉ đọc (giữ luật v1).
- Thư viện không có hàm `expect_*` nào đọc qua RPC. Kết luận của một bước chỉ đến từ các `expect_*` trên giao diện hoặc từ `o.pgadmin.check`.

```python
def test(o, data):
    with o.setup():                                   # chỉ phần chuẩn bị, đã duyệt
        data.create("helpdesk.ticket", key="ticket", subject=data.key("subject"))
    with o.step(1, "Sửa Subject và lưu"):             # under_test: helpdesk.ticket write
        o.goto_record("helpdesk.ticket", data.ref("ticket"))
        o.form.set(subject=data.key("subject-moi"))
        o.form.save()
        o.expect_field("subject", equals=data.key("subject-moi"))
```

## 4c. Bằng chứng database (PgAdmin)

Giữ ảnh chụp PgAdmin như v1, viết lại gọn. Các bài học ở LESSONS.md §9 giữ nguyên.
- `o.pgadmin.check(sql, expect=[...])` trong một bước: chạy đúng một câu lệnh chỉ đọc, so từng dòng và từng ô với kỳ vọng đã duyệt, chụp màn hình Query Tool có câu SQL và kết quả, gắn vào bước.
- Kỳ vọng (`database`) do bước phân tích khai báo và người dùng duyệt, giống v1.
- Lúc replay và regression: chạy lại cùng câu SQL trên PgAdmin của môi trường đó. Môi trường không có PgAdmin thì bước đó ghi BLOCKED kèm lý do, không thay bằng RPC.
- `oqa connect` kiểm tra PgAdmin ngay đầu phiên và nói rõ nguyên nhân khi lỗi.

## 4d. Môi trường cài đặt: tool tự lo, người dùng không phải sửa tay

Người dùng hay có Python của Microsoft Store, bản giả `python3` của Windows, đường dẫn có dấu hoặc chữ Nhật, thư mục bị OneDrive chuyển hướng, mạng công ty có proxy. Tool phải tự chạy được trong các trường hợp này.

**Một lệnh khởi động, không đòi Python có sẵn đúng phiên bản**
- Có sẵn `oqa.cmd` (Windows cmd và PowerShell) và `oqa` (sh) để khởi động. Thứ tự tìm Python: `py -3` → `python` → `python3`. Mỗi ứng viên phải chạy thật được `-c "import sys; print(sys.version)"` và có phiên bản từ 3.10.
- Nhận ra bản giả của Store: đường dẫn nằm trong `WindowsApps` mà không chạy được, hoặc chạy là mở Store. Gặp bản này thì bỏ qua, không báo lỗi khó hiểu.
- Không tìm được Python phù hợp thì dùng `uv` (một file chạy, không cần quyền admin) để tải Python riêng cho tool.
- Môi trường riêng của tool luôn nằm ở `<home>/.odoo-test-v2/venv`, không cài vào Python của người dùng.

**Python của Microsoft Store dùng được, nhưng có điểm cần tránh**
- Store Python ghi vào `%LOCALAPPDATA%` qua một thư mục ảo, nên tiến trình khác (trình duyệt, Excel) có thể không thấy file. Thư mục làm việc của tool đặt ở `%USERPROFILE%\.odoo-test-v2`, không đặt trong AppData.
- Venv được tạo từ Store Python bằng `--copies` (không dùng symlink) và được kiểm tra chạy lại được ngay sau khi tạo.

**Bớt phụ thuộc**
- v2 chỉ cần Python. Không cần Node: v1 cần Node cho `playwright-cli` và `replay.mjs`, v2 không còn hai thứ này.
- Trình duyệt: ưu tiên Chromium do Playwright tải về. Không tải được (proxy, máy không có mạng) thì dùng Edge có sẵn trên Windows (`channel="msedge"`) hoặc Chrome đã cài.
- Proxy: đọc `HTTPS_PROXY` và cấu hình proxy của hệ thống. Cho phép đặt nguồn tải trình duyệt khác qua `PLAYWRIGHT_DOWNLOAD_HOST`.

**Chữ và đường dẫn**
- Luôn bật `PYTHONUTF8=1` và đặt stdout, stderr về UTF-8. Đọc output của tiến trình con bằng UTF-8, lọc mã màu ANSI.
- Mọi đường dẫn dùng `pathlib`, chấp nhận dấu cách, tiếng Việt, tiếng Nhật. Ghi file UTF-8 không BOM, xuống dòng LF.
- WSL: mở dashboard bằng trình duyệt của Windows. Trình duyệt test chạy trong WSL, thiếu thư viện hệ thống thì `doctor` chỉ đúng lệnh cài.

**`oqa doctor` kiểm tra và tự sửa**
- Kiểm: Python và venv, gói Python, trình duyệt, CLI của host đã đăng nhập chưa (`claude`, `codex`, `copilot`), truy cập được Odoo và PgAdmin chưa, số CPU và RAM để gợi ý số worker.
- `oqa doctor --fix` tự sửa những gì sửa được (tạo lại venv, cài gói, tải trình duyệt). Việc nào không tự làm được thì in ra đúng một lệnh để người dùng chạy.
- Lần chạy đầu tiên của mọi lệnh tự gọi `doctor` ở chế độ nhanh nếu venv chưa có.

**Test môi trường**
- CI chạy trên Windows (python.org, `py` launcher, Python của Store giả lập bằng một bản giả trong `WindowsApps`), Ubuntu và macOS.
- Có test cho đường dẫn tiếng Việt và tiếng Nhật, có dấu cách, và trường hợp không có mạng (dùng Edge).

## 4e. Ý định của testcase và mô phỏng Form (08/12/2026)

**Ẩn, khóa hay thiếu control phải được phán theo yêu cầu của testcase, không theo loại ngoại lệ** (`oqa/ui/intent.py`).
- Phân tích khai báo thêm cho từng bước: `inputs` (field phải điền), `buttons` (nút phải bấm hoặc phải có), `hidden` (field phải KHÔNG hiện), `when` (điều kiện testcase nêu bằng lời, `field: giá trị`). Cùng với `fields` (field cần kiểm), tool dựng `Intent` cho từng bước.
- Control mà testcase yêu cầu nhưng view ẩn (`invisible`), khóa (`readonly`), không hiển thị, hoặc bị group/setting của profile ẩn: **FAIL** (`ProductDefect`, class PRODUCT), có ảnh form, biểu thức và giá trị gây ra, và **không đi qua vòng sửa của AI** (`repair.review` chốt thẳng, `verdict_source=view_proof`). Thiếu hẳn module vẫn là BLOCKED.
- Nếu biểu thức ẩn chỉ đúng vì một điều kiện `when` chưa được đặt trên màn hình: lỗi script (sửa script), không phải FAIL. Biểu thức tool không đánh giá được: giữ hành vi cũ.
- Control không nằm trong yêu cầu (đường đi, chuẩn bị) giữ hành vi cũ. `preflight` không còn chặn field mà testcase yêu cầu: để chạy lấy ảnh rồi kết luận.

**`FormSim` (`oqa/odoo/formsim.py`) là `odoo.tests.form.Form` chạy qua RPC.** Cùng method `onchange` của web client nên module nào cũng đúng như trên màn hình. Mở form mới = một lần `onchange` không field; bản ghi mới gửi mọi field ở các lần sau, bản ghi đã lưu chỉ gửi phần sửa. Điểm hơn Form: kiểm domain của many2one (client mới có domain, `onchange` không trả `domain`).
- `oqa/ui/shadow.py` phát lại từng `o.form.set` vào `FormSim` và chỉ **cảnh báo** (`o.log["findings"]`, `result.json`, từng bước, prompt sửa): set vào field ẩn/chỉ đọc, `onchange` có warning, record ngoài domain, thiếu field bắt buộc khi lưu (màn hình cũng trống, bước không kỳ vọng bị từ chối), màn hình lệch với kết quả `onchange`. Không bao giờ raise, không đổi kết luận. Tắt bằng `OQA_SHADOW=0`.
- Dòng one2many/many2many giữ như `O2MValue` của Form (`oqa/odoo/formlines.py`): dòng mới là lệnh create (`virtual_N`), dòng sửa là update chỉ gồm giá trị đã đổi, dòng có sẵn đọc bằng `web_read`. `o.form.lines.add/set` phát lại vào mô phỏng (`add_line`, `set_line`): `onchange` của form cha trả mặc định của dòng và tổng (`amount_total`); cột ẩn/chỉ đọc/bắt buộc tính theo giá trị dòng và `parent`.
- `oqa form plan XMLID --ws W --set a=v --add-line "table:col=v,col=v" --edit-line "table:0:col=v"` chạy thử theo đúng thứ tự gõ, không cần trình duyệt, không lưu gì.
- Chỉ Odoo 17+; `name_search` nhận domain bằng `args` (17, 18) hoặc `domain` (19) theo phiên bản server, có đường lùi. Không phủ được (tool im lặng, không đoán): logic chỉ nằm ở JS, ràng buộc và override `create/write` lúc lưu, nút, wizard.

## 5. Script đầu ra

- Một file Python cho mỗi case, chỉ dùng `oqa.ui`, chạy được bằng `python -m oqa.script FILE --env QA` mà không cần AI.
- **Luật kiểm trước khi lưu** (kiểm bằng code, không nhờ AI):
  - Không có ID bản ghi, không có số `action-N`, không có chuỗi có khóa của phiên.
  - Không có giá trị chụp lúc chạy dùng làm kỳ vọng (ví dụ `TMR00008250`). Kỳ vọng phải lấy từ testcase, BD, `data` hoặc giá trị đọc ở bước trước.
  - Mỗi bước có ít nhất một `expect_*` trên giao diện. Giá trị đọc qua RPC không được dùng làm kết luận.
  - Không có `sleep`.
  - Không có lệnh ghi RPC trong `o.step(n)`. Lệnh ghi trong `o.setup()` chỉ đúng các mục `setup` đã duyệt, không trùng `under_test` (mục 4b).
- **Script chỉ được nhận khi chạy lại lần 2 với khóa dữ liệu mới mà vẫn đạt.** Lượt chạy lại này chạy ở nền, không làm worker phải chờ.
- Regression theo môi trường (`oqa regress --env NAME --jobs N`), ghi `result.json`, thoát 0/1, giữ trace khi FAIL.

## 6. Điều phối agent

> **Đã thay (07/12/2026, xem §12 mục 6):** `oqa` không còn tự gọi `claude`/`codex`/`copilot`; `agents/host.py` chỉ còn tách code từ câu trả lời. Bảng lệnh bên dưới là lịch sử, không còn chạy. Quy trình hiện hành: COORDINATOR.md.

- `oqa` là một tiến trình Python giữ vòng lặp. Mỗi case chạy trong một tiến trình con, kèm một trình duyệt riêng.
- **Không phụ thuộc host.** Lõi chỉ biết một hàm `ask(role, prompt, tools) -> text`. Mọi khác biệt giữa các host (lệnh, tên model, cách giới hạn tool) nằm trong `agents/host.py`, mỗi host một adapter khoảng 50 dòng. Thêm host mới thì chỉ thêm adapter.
- Khi mở `oqa` từ Claude Code, Codex hoặc Copilot CLI, dùng chính CLI đang điều phối để phân tích, viết và sửa script. Khi mở từ terminal thường, dùng `OQA_HOST`, `settings`, hoặc CLI có trên máy theo thứ tự đó.
- Mỗi adapter có một bài test nghiệm thu riêng: chạy H01 qua đúng host đó.
- Gọi AI ở chế độ không giao diện:

| Host | Lệnh (đã chạy thử 03/12/2026) | Giới hạn tool | Ghi chú |
|---|---|---|---|
| Claude Code 2.1.335 | `claude -p PROMPT --model <m> --allowedTools "Bash(oqa:*)"` | Theo từng lệnh | Lệnh ngoài danh sách bị từ chối. Thử: 10 giây |
| Codex 0.172.0 | `codex exec -m <m> -s workspace-write -c sandbox_workspace_write.network_access=true --skip-git-repo-check -o OUT PROMPT` | Theo sandbox, không theo từng lệnh | **Mặc định chặn mạng**: không có `network_access=true` thì không gọi được Odoo trên máy (thử: 000, có cờ: 200). Thử: 11 giây |
| Copilot CLI 1.0.119 | `copilot -p PROMPT --model <m> --allow-tool 'shell(oqa)' -s --usage-output-file U.json` | Theo từng lệnh | Mỗi lần gọi tính 1 premium request (model mặc định `gpt-5.3-codex`). `--usage-output-file` cho biết số request để đo. Lệnh chỉ đọc có thể chạy mà không cần cho phép. Thử: 20 giây |

Vì Codex không giới hạn được theo từng lệnh, các luật quan trọng (ranh giới RPC, luật script) phải nằm trong `oqa`, không dựa vào host.

- Giới hạn: số worker chạy cùng lúc (mặc định 4), tối đa 3 lần AI lỗi mỗi case, lỗi API thì dừng phiên, có ngân sách thời gian cho mỗi case.
- Case cần người dùng chỉ giữ lại case đó. Các case khác vẫn chạy.

## 7. Dashboard (giữ chức năng, viết lại gọn)

| Tab | Chức năng giữ từ v1 |
|---|---|
| Workspace | Tạo và sửa workspace, nhiều môi trường, tài khoản theo profile, mật khẩu trong kho bí mật |
| Duyệt | Bản gốc và bản AI phân tích của từng case, điểm chất lượng, mâu thuẫn BD/testcase, chọn case, sửa, xác nhận |
| Tiến độ | Trạng thái từng case khi đang chạy, bước hiện tại, ảnh, kết luận và lịch sử, dừng hoặc chạy tiếp từng case |
| Scripts | Danh sách script, kết quả theo môi trường, nút chạy lại, trace |
| Knowledge | Bản nháp bài học sau phiên, người dùng sửa và lưu |
| Màn hình | Menu, action, field của Odoo đọc qua RPC (thay tab site_map) |

- Server: Python `http.server` hoặc Starlette, API JSON đọc thẳng từ SQLite, cập nhật bằng Server-Sent Events thay cho polling.
- Giao diện: một file HTML và JS thuần như v1, nhưng tách theo tab.

## 8. Knowledge

- **Lỗi của Odoo base thì sửa trong `oqa.ui`**, có test kèm. Không lưu thành câu chữ.
- **Kiến thức riêng của dự án** lưu trong SQLite của workspace: model hoặc màn hình, loại, nội dung, bằng chứng. Python tự đưa vào gói của case theo model và màn hình, AI không phải tự tìm.
- Cuối phiên AI soạn bản nháp, người dùng duyệt trên dashboard (giữ như v1).

## 9. Cấu trúc mã

```
oqa/
  cli.py              lệnh: session | knowledge | sitemap | ws | status | regress | report | dashboard | doctor | script
  store.py            SQLite: workspace, session, case, step, evidence, event, knowledge
  workbook.py         đọc case, ghi kết quả vào bản copy
  odoo/rpc.py         đăng nhập, call_kw, version
  odoo/meta.py        menu, action, fields_get, get_views, điều kiện ẩn hiện
  ui/                 session, wait, form, list, search, dialog, expect, evidence, data, pgadmin
  run/case.py         chạy script từng bước, dừng ở bước lỗi, giữ trình duyệt
  run/lint.py         luật script
  run/replay.py       chạy lại, regression
  agents/host.py      adapter claude / codex / copilot
  agents/prompts/     analyze.md, write.md, fix.md, session.md, api.md
  analyze.py          phân tích và chấm chất lượng testcase
  report.py           Excel
  web/                server + dashboard
harness/              module Odoo mẫu + bộ case H01–H20, Docker cho Odoo 17/18/19
tests/
```

## 10. Lộ trình (làm phần rủi ro nhất trước)

| Giai đoạn | Nội dung | Công | Điều kiện để đi tiếp |
|---|---|---|---|
| P0 | Khung repo, khởi động và `doctor` (mục 4d), `store.py`, `odoo/rpc.py`, `odoo/meta.py`, Docker Odoo 17/18/19 với `oqa_harness` | 2 ngày | `oqa doctor --fix` dựng được môi trường từ đầu trên Windows (có Store Python) và WSL. Đọc được metadata và điều kiện ẩn hiện của form `oqa_harness` trên cả 3 version |
| P1 | `oqa.ui` + `run/case.py`. Viết tay script cho AL01, AL02, AL08 và H01, H02, H11 | 3 ngày | 6 script đạt 2 lần liên tiếp với dữ liệu mới. Lỗi có chẩn đoán đọc được |
| P2 | AI viết và sửa script (`agents/`), chạy song song | 2 ngày | AL01–AL10: case đơn giản dưới 3p, lệnh lỗi do tool dưới 5%. **Không đạt thì dừng lại xem lại thiết kế, chưa làm tiếp** |
| P3 | Nhận case, phân tích, dashboard duyệt và tiến độ | 3 ngày | Chạy trọn từ workbook đến kết luận trên dashboard |
| P4 | Báo cáo Excel, regression, tab Scripts, knowledge, PgAdmin | 3 ngày | Workbook kết quả đúng dòng gốc. `regress` chạy trên môi trường thứ hai. PG01–PG04 đạt, có ảnh PgAdmin |
| P5 | Đóng gói skill và plugin (`publish`, `repo`), tài liệu | 1 ngày | Cài từ GitHub và chạy được trên Claude Code, Codex, Copilot CLI |

Tổng khoảng 14 ngày công. Mốc P2 quyết định có đi tiếp với thiết kế này hay không.

Ranh giới RPC (mục 4b) làm ở P1 cho thư viện và luật script, ở P3 cho phần phân tích và dashboard. P1 có test riêng: lệnh ghi RPC trong `o.step(n)` và lệnh ghi trùng `under_test` đều bị chặn.

**Chưa làm, chỉ thêm khi có nhu cầu và có số đo:** video có chú thích, caption nhiều ngôn ngữ, mức tự chủ, xếp lịch theo độ giống nhau, MCP server.

## 11. Test

- **Unit**: `odoo/meta.py` (tính điều kiện ẩn hiện), `run/lint.py`, `workbook.py`, `store.py`. Không cần trình duyệt.
- **Tích hợp**: `oqa.ui` chạy trên Odoo thật trong Docker (17/18/19, module `oqa_harness`). Mỗi mục ở LESSONS.md §4 có một test.
- **Nghiệm thu**: H01–H20 và AL01–AL10 chạy với AI thật, ghi số liệu vào bảng ở mục 1. Chạy trước mỗi lần phát hành.
- Không dùng Odoo giả cho phần giao diện.

## 12. Việc cần người dùng quyết định

1. ~~Điều phối~~ **Đã chốt (03/12/2026):** `oqa` tự gọi AI qua adapter (`claude -p` / `codex exec` / `copilot -p`). Knowledge của case nằm trong `context.md`, được ghép thẳng vào prompt.
2. **Đã chốt (03/12/2026):** script, thư viện và RPC viết bằng Python với Playwright.
3. **Đã chốt có điều kiện (03/12/2026):** được dùng RPC cho phần không thuộc nội dung testcase xác nhận. Điều kiện: phải bảo đảm được ranh giới ở mục 4b. Nếu test ở P1 chưa chứng minh được thì chưa áp dụng.
4. **Đã chốt (03/12/2026):** giữ ảnh chụp PgAdmin (mục 4c).
5. ~~**Đã chốt (05/12/2026):** mỗi lượt chạy case giữ một cuộc hội thoại với CLI đang điều phối (resume phiên của claude, codex hoặc copilot, model trung bình: sonnet hoặc gpt-6.2-sol). Bản tóm tắt chỉ gửi một lần; các lần sửa chỉ gửi kết quả mới. Script sửa chạy tiếp ở bước lỗi khi bước đó chưa lưu gì. Không dùng sub-agent.~~ (bị mục 6 thay)

6. **Đang làm (07/12/2026), thay cho mục 5:** phiên Claude Code chính điều phối; `oqa` không tự mở CLI agent nào. Phiên chính đọc workbook và phân tích (`oqa session new / import-cases / prompt / import-analysis`), ghi `brief.md` cho từng case và `common/` cho cả session (`oqa session briefs`). Mỗi case chạy bằng một sub-agent đọc brief của case, chạy song song. Mất chế độ chạy không cần phiên Claude và hỗ trợ codex/copilot. Cả 3 bước đã viết (hộp thư `oqa/run/mailbox.py`, `oqa session next/reply/ask/ready/run/wait/digest`, `oqa knowledge add`, sub-agent `agents/oqa-case.md`); chưa chạy thử với Odoo thật. Đường CLI cũ (`oqa run start`, `host.ask`, `Conversation`) đã xóa ngày 07/12/2026.
