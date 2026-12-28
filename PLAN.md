# odoo-test v3: kế hoạch

Trạng thái: các lệnh CLI, skill và dashboard đã có. Kết quả chạy trên Odoo thật ghi ở [NOTES.md](NOTES.md). Code cũ để tham khảo ở branch `studio-hybrid` (`git show studio-hybrid:plugin/oqa/<file>`).

## 1. Mục tiêu và phạm vi

Một plugin cho Claude Code, Codex và Antigravity. Người dùng đưa file Excel testcase, plugin chạy trên Odoo có sẵn và trả kết quả kèm ảnh. Mọi thứ xoay quanh CLI `oqa`. Skill chỉ nói cho agent biết gọi `oqa` lệnh nào, theo thứ tự nào.

Bỏ hẳn: Studio (backend, web, packaging), sqlite `oqa.db`, knowledge, judge, regress. Giữ lại ý tưởng: Hybrid (recipe, journal, repair), bộ đọc ô gộp, sitemap/metadata Odoo, ảnh bằng chứng.

Dashboard v3 là một web server cục bộ nhỏ, không phụ thuộc framework nặng, làm hai việc: form tạo workspace (mục 3.3, vì mật khẩu không nên đi qua khung chat) và trang xem kết quả, ảnh bằng chứng của session (mục 3.6). Nó chỉ đọc file trong `~/.odoo-test`, không điều khiển phiên chạy.

## 2. Command và chức năng

Một binary `oqa`, mỗi skill ứng với một nhóm lệnh. Mọi lệnh in JSON ra stdout khi có `--json`, mặc định in chữ cho người đọc. Exit code: 0 xong, 2 lỗi dùng sai, 3 thiếu điều kiện (ví dụ chưa init), 10 có case FAIL, 11 có case BLOCKED, 20 tạm dừng chờ AI sửa.

| Skill | Lệnh | Chức năng |
|---|---|---|
| `init` | `oqa init [--fix]` | Kiểm tra và tạo `~/.odoo-test`, venv, browser, thêm `oqa` vào PATH. Có rồi thì chỉ báo |
| `create-workspace` | `oqa workspace create NAME --mode ask\|dashboard` | Tạo workspace |
| | `oqa workspace list`, `oqa workspace check NAME` | Liệt kê, thử đăng nhập và đọc version Odoo |
| | `oqa workspace sitemap NAME [--env E --profile P]` | Dựng sitemap menu/action/model mà profile thấy |
| | `oqa sitemap find TEXT --ws NAME`, `oqa sitemap screen XMLID --ws NAME [--fields a,b]` | Tìm action, mô tả field, nút và modifier của màn hình (chỉ đọc) |
| | `oqa survey XMLID --ws NAME [--source DIR]` | **Khảo sát trước khi điền dữ liệu**: mọi loại view của action (form, list, search, kanban, calendar, pivot, graph, activity), nút, tab, bộ lọc, thuộc tính hành vi (calendar `date_start`, kanban `quick_create`...), field bắt buộc luôn luôn và có điều kiện, ràng buộc Python trong source. Lưu `surveys/XMLID.json` |
| | `oqa form required XMLID --ws NAME [--set f=v]` | Field bắt buộc ba nhóm: luôn luôn, theo điều kiện (kèm biểu thức và trạng thái với giá trị đang nhập), còn thiếu trước khi lưu |
| | `oqa workspace source NAME PATH` | Đăng ký thư mục source Odoo để quét ràng buộc Python |
| | `oqa form plan XMLID --ws NAME --set f=v [--add-line t:c=v] [--edit-line t:i:c=v]` | Chạy thử form bằng onchange thật của Odoo, không lưu gì |
| | `oqa workspace bd add NAME PATH` | Đăng ký file Excel hoặc thư mục Basic Design của workspace |
| `bd` | `oqa bd status --ws NAME` | Liệt kê file mới, đã đổi, đã đọc một phần và đã xử lý đủ các sheet |
| | `oqa bd read FILE --ws NAME [--sheet SHEET]` | Đọc Excel BD, lưu ô gốc và in thông tin để viết trang theo màn hình |
| | `oqa bd submit PAGE.md --ws NAME [--key KEY]` | Kiểm tra trang Markdown và các ô được trích trước khi lưu |
| | `oqa bd skip KEY --ws NAME --sheet SHEET --reason TEXT` | Ghi lý do bỏ qua sheet phụ của phiên bản đã đọc |
| | `oqa bd search [WORDS ...] --ws NAME [--model MODEL] [--action XMLID]` | Tra màn hình, field và quy tắc còn hiệu lực |
| | `oqa bd show PAGE --ws NAME` | Xem trang đã lưu cùng nội dung ô gốc được dẫn |
| `analyze` | `oqa analyze read FILE.xlsx --ws NAME` | Đọc cả file, in từng sheet với ô gộp đã giải. Không đoán, không viết lại |
| | `oqa analyze progress DRAFT --ws NAME --total N` | Gửi bản nháp gồm các case đã phân tích và tổng số case trong file. Dashboard hiển thị tiến độ. Chỉ bản submit mới mở được phiên |
| | `oqa analyze submit ANALYSIS.json --ws NAME` | Kiểm tra JSON AI viết và lưu thành một analysis |
| | `oqa analyze show ID --ws NAME` | In analysis đã lưu |
| `start` | `oqa start NAME --analysis ID` | Tạo session, đóng băng analysis, in `session_id` |
| | `oqa recipe check SID [--case C]` | Kiểm tra recipe AI soạn (kiểu, tham chiếu, thao tác cho phép) |
| | `oqa recipe approve SID` | Người dùng duyệt, ghi digest. Sau bước này recipe không đổi |
| | `oqa browser open --ws NAME [--name N] [--headless]` | Mở browser đã đăng nhập Odoo (mặc định cửa sổ phóng to vừa màn hình), giữ sống ở nền để khảo sát |
| | `oqa browser do OP --args '{…}' [--name N] [--case C --step N]` | Thực hiện một thao tác UI giống hệt một lệnh recipe (`menu`, `open`, `set`, `click`, `expect.field`…). In kết quả và cho phép dán nguyên lệnh vào recipe |
| | `oqa browser snapshot [--name N]` | In màn hình hiện tại: model, view, field (widget, giá trị, có sửa được không), nút, dialog |
| | `oqa browser shot --caption TEXT`, `oqa browser state`, `oqa browser close` | Chụp ảnh, xem URL/model/view, đóng browser |
| `run` | `oqa run SID [--case C] [--headless] [--parallel N]` | Chạy các case được chọn trên tối đa N browser, giao AI những bước chưa có script |
| | `oqa run SID --resume` | Chạy tiếp sau khi AI đã ghi bản sửa |
| | `oqa run SID --stop` | Dừng sau lệnh đang chạy |
| | `oqa run SID --rerun [--case C]` | Quên kết quả của case chưa PASS (hoặc case chỉ định) rồi chạy lại. Case PASS được giữ |
| | `oqa run SID --headless`, `--no-live` | Không mở cửa sổ browser, không mở màn hình lệnh trực tiếp |
| | `oqa session show SID` | Trạng thái từng case, bước thiếu ảnh, lỗi |
| | `oqa report SID` | Xuất `report.xlsx` từ `result.json` và ảnh |
| | `oqa dashboard --session SID` hoặc `--browser NAME` | Mở màn hình lệnh trực tiếp: từng lệnh với input, output, ảnh, và trạng thái từng case |

Tên đầy đủ khớp bảng này. Không thêm lệnh ngoài bảng khi chưa sửa PLAN.md.

## 3. Flow từng command

### 3.1 init

1. Xác định `~/.odoo-test` (hoặc `$ODOO_TEST_HOME`). Chưa có thì tạo, có rồi thì báo "đã có".
2. Tìm Python 3.10+. Không có thì dừng, hướng dẫn người dùng cài, không tự cài.
3. Tạo `venv/` nếu chưa có, cài dependency (`playwright`, `openpyxl`, `pydantic`). Có rồi thì so version, thiếu mới cài.
4. Cài browser Chromium cho Playwright nếu chưa có.
5. Ghi launcher vào `bin/` và thêm `bin/` vào PATH người dùng (Windows: biến môi trường User, Linux: dòng trong `~/.profile`). Mở terminal mới mới có hiệu lực, lệnh báo rõ điều này.
6. In bảng OK/FAIL từng mục. `--fix` sửa mục sửa được.

### 3.2 Basic Design và Analyze

Khi có BD, agent đọc workbook theo [skill bd](plugin/skills/bd/SKILL.md), lưu một trang Markdown cho mỗi sheet có nội dung nghiệp vụ và ghi lý do bỏ qua các sheet phụ. Trang mô tả màn hình, field, thao tác, chuyển trạng thái, quy tắc và câu hỏi còn mở. Từng dòng có Ref để xem lại nội dung gốc. Trong workspace, `bd/cells/` lưu các ô Excel, `bd/docs/` lưu các trang, `bd/index.json` dùng để tra cứu. Mỗi file có khóa theo đường dẫn và SHA-256 theo nội dung. File đổi thì trang cũ không còn xuất hiện khi tra cứu.

Analyze tra cứu theo action, model hoặc từ khóa rồi lưu căn cứ trong `bd_refs` của từng case. Nếu có trang khớp `entry_action`, agent dẫn nguồn hoặc giải thích trong `bd_note` vì sao trang đó không áp dụng. Tool đối chiếu Ref và quote với ô gốc của đúng phiên bản. Agent đánh giá mâu thuẫn nghiệp vụ. Case còn mâu thuẫn chưa giải quyết phải hỏi người dùng trước khi chuyển sang `ready`. Nguồn của expected vẫn là testcase.

Hai pha, vì AI không nên tự tạo script cho từng file.

1. `oqa analyze read`: bộ đọc ô gộp in mỗi sheet thành lưới có tọa độ. Ô gộp được tách rõ: ô `D5:D9` có chữ, các ô con trỏ về khối gốc. Sao chép file vào `analyses/<id>/source.xlsx`.
2. AI đọc toàn bộ đầu ra, cộng với context của workspace (sitemap, BD, tên model/field thật). AI viết `analysis.json`: tách case, tách bước đến đơn vị nhỏ nhất (mở một màn hình, bấm một nút, nhập một field, hoặc `Xác nhận: A = B`), gắn kết quả mong đợi đúng bước, viết lại câu viết tắt hoặc ngầm hiểu cho rõ, đổi tên màn hình thành menu/model thật của Odoo.
3. `oqa analyze submit` kiểm tra: schema cố định, mỗi `quote` có trong ô mà `ref` trỏ tới (so sánh sau khi gộp khoảng trắng, ref nằm trong ô gộp vẫn đúng), mỗi `expected` có `expected_source`, mỗi `ref` tồn tại, không bước nào chứa hai dòng đánh số hoặc hai câu, chỉ bước `Xác nhận` có `expected`. Sai thì trả lỗi cụ thể để AI sửa và gửi lại.
4. Chỗ không suy ra được (thiếu vai trò, dữ liệu mẫu, tiền đề) thì AI ghi vào `questions`, `verdict` là `needs_info`. Không bịa.

### 3.3 create-workspace

- Mode `ask`: agent hỏi URL, tên DB, login. Mật khẩu không hỏi qua chat. Agent nhắc người dùng chạy `! oqa workspace create NAME --url URL --db DB --login LOGIN`, lệnh tự hỏi mật khẩu bằng `getpass`.
- Mode `dashboard`: `oqa workspace create NAME --mode dashboard` mở web server cục bộ `127.0.0.1` trên cổng trống, mở browser tới một form (URL, DB, login, mật khẩu). Gửi form thì server ghi workspace rồi tự tắt. Chỉ nghe loopback, token dùng một lần trong URL.
- Cả hai: gọi `workspace check` ngay sau khi tạo. Lỗi kết nối báo nguyên văn. Không tạo, copy hay xóa database.
- Skill hỏi mode trước nếu người dùng chưa nói.

### 3.4 start

1. `oqa start NAME --analysis ID`: kiểm tra workspace và analysis cùng tồn tại, copy analysis sang `sessions/<sid>/analysis.json` (đóng băng), tạo `session.json`, in `session_id`.
2. **Khảo sát trước.** Với mỗi action mà case đi qua, AI chạy `oqa survey ACTION` (và `oqa form required ACTION --set ...` cho các nhánh điều kiện). Nhờ đó recipe điền đủ field bắt buộc, kể cả bắt buộc có điều kiện và ràng buộc Python, thay vì thử lưu rồi đọc lỗi. Khi chạy thử trên astralink_local, source v19 cho thấy `check_case_type` (Incident cần Major/Minor Incident Classification) và `check_approval_process_error_check_error_048` (Submit cần Temporary Solution); lần đầu mình phát hiện chúng chỉ sau khi Odoo từ chối lưu.
3. Khi bước đầu có `entry_action` thuộc sitemap của profile hoặc tên menu khớp duy nhất, phiên tạo sẵn lệnh mở màn hình. AI lưu các thao tác chắc chắn trước, gồm cả mở form và nhập dữ liệu, rồi hoàn thiện từng `recipes/<case>.json`. Nếu chỉ soạn được phần đầu, giữ `"handoff": true` để AI tiếp tục. Nếu chưa biết mở màn hình nào, AI nhận case từ đầu khi chạy.
4. `oqa recipe check SESSION --case CASE` kiểm tra từng script riêng. Các bước script hoàn thành phải có đủ lệnh kiểm tra cho kỳ vọng tương ứng. Bước còn dang dở và các bước sau do AI kiểm tra khi chạy. Chỉ case `ready` thuộc phạm vi đã chọn mới được chạy.
5. Trên dashboard, người dùng xác nhận danh sách testcase, agent duyệt từng script hợp lệ. Nếu gọi skill thủ công, agent tóm tắt và hỏi trước khi duyệt. Hệ thống lưu digest của từng script trong `approval.json`.

### 3.4b browser (khảo sát Odoo)

Agent dùng nhóm này để biết màn hình thật trước khi soạn recipe, và để thử từng lệnh.

1. `oqa browser open --ws rtd`: đăng nhập bằng profile của workspace, mở daemon nền giữ browser, ghi `browsers/<name>.json` (cổng loopback, token). Chạy lại với cùng `--name` thì dùng lại.
2. `oqa browser do menu --args '{"path":"Bán hàng > Báo giá"}'`: tên thao tác và đối số y hệt recipe, cùng bộ kiểm tra `recipe/ops.py`. Trả `status` (`ok`, `mismatch`, `refused`, `locator`, `unknown`) và `actual`.
3. `oqa browser snapshot`: cho agent thấy tên kỹ thuật của field và nút để viết recipe, thay vì đoán.
4. Browser chỉ ghi dữ liệu khi lệnh `do` được gọi. `snapshot`, `state`, `shot` không đổi gì.

### 3.5 run

Theo cơ chế Hybrid hiện có (R1–R4 ở `studio-hybrid:docs/OQA-HYBRID-PLAN.md`), rút gọn còn những phần CLI cần.

1. Chạy theo thứ tự trong analysis. Script đã duyệt mà digest thay đổi phải được duyệt lại. Với case thiếu script, hoặc khi script có `handoff` đã chạy xong phần chuẩn bị, engine lưu yêu cầu `mode: drive` và giữ nguyên trình duyệt. AI tiếp tục trên màn hình hiện tại và ghi các bước còn lại bằng `oqa run SESSION --case CASE --record FILE`. Khi agent báo `oqa dashboard done ID`, dashboard tự chạy tiếp.
2. Mở (hoặc dùng lại) daemon giữ browser của session. Engine chạy trong tiến trình `oqa run`, gửi từng lệnh sang daemon. Tiến độ ghi vào `run-state.json` sau mỗi lệnh, nên tạm dừng rồi `--resume` ở một tiến trình mới vẫn tiếp tục đúng lệnh đang dừng. Mặc định có 3 browser (`--parallel N`): browser chính nhận mọi case theo thứ tự, browser phụ chạy ẩn và chỉ nhận case có đủ script, không ghi dữ liệu hoặc đặt tên bản ghi bằng `{run}`. Browser phụ ghi vào `browser-2/`, `browser-3/`. Case vướng giữ browser của nó (`browser` trong `run-state`), các case khác chạy tiếp trên browser khác (`run/pool.py`). Tối đa 5 browser bị giữ: quá mức đó, case đặt tên bằng `{run}` nhường browser và chạy lại từ đầu sau khi sửa, case khác vẫn giữ và các case cùng loại phía sau đợi. Case có `cleanup` luôn trả lại dữ liệu dùng chung rồi nhường browser. Khi còn case giữ browser, case `alone` đợi.
3. Với từng lệnh: ghi ý định vào journal (fsync) → daemon thực hiện một thao tác UI → ghi kết quả. Daemon ghi mỗi lệnh vào `browser/commands.jsonl` với input và output; đây là nguồn của màn hình lệnh trực tiếp. Ảnh của step kiểm tra được chụp ngay lúc so, có khung quanh giá trị, xanh lá khi đúng và đỏ khi sai, đánh số khớp với dải chú thích dán dưới ảnh (với file tải về là nội dung file). Step thao tác có ảnh khoanh xanh dương của từng nút đã bấm theo thứ tự (ví dụ nút New trên danh sách), các lệnh nhập field liền nhau chỉ giữ ảnh cuối, rồi màn hình sau thao tác (`evidence/<case>/step-N`). `report.xlsx` lấy tối đa ba ảnh mỗi step: ảnh đầu và hai ảnh cuối, thêm mọi ảnh của check sai. Recipe có `"keep_going": true` thì `expect.*` sai không dừng case: ghi vào `failures` rồi chạy tiếp, kết quả cuối vẫn FAIL. Thao tác lỗi vẫn dừng. Chạy tiếp một phiên bị ngắt thì đọc lại journal: lệnh ghi đã gửi mà chưa có kết quả sẽ không được gửi lần hai.

   **Mở browser để xem.** `oqa run` mặc định mở cửa sổ Chromium phóng to, ghim viewport theo cửa sổ thật để vừa màn hình, và mở thêm một tab màn hình lệnh trực tiếp (`oqa dashboard`) liệt kê từng lệnh đang chạy kèm input, output và ảnh. Tiến trình xem này sống tiếp sau khi `oqa run` thoát, tự tắt sau 30 phút không ai xem.
4. Lỗi kỹ thuật (không tìm thấy control, timeout đọc): thử lại một lần. Vẫn lỗi thì case sang PAUSED, ghi `repair/<case>.request.json` (script liên quan, lỗi, snapshot màn hình, ảnh) và tạo ngay yêu cầu `repair` nếu có agent đang nghe dashboard. Agent ghi `repair/<case>.patch.json`, `oqa run` đang chạy tự nhận và làm tiếp từ đúng lệnh đó. Case khác vướng cùng một nút đợi case đầu, sửa đúng thì dùng luôn. Patch là `{"args"}` (cách định vị mới), `{"retry": true}` (AI đã thao tác bù trên browser đó) hoặc `{"restart": true}`. Có `--wait-ai` (dashboard luôn dùng) thì lệnh đợi AI khi còn agent nghe. Không có thì thoát với code 20, lần sau chạy `oqa run SID --resume`. `running.json` cho biết phiên đang chạy, lệnh `oqa run` thứ hai bị từ chối. Chỉ được sửa cách định vị hoặc thao tác tương đương ở lệnh chưa chạy. Cấm sửa kỳ vọng, dữ liệu, thêm lệnh ghi. Tối đa hai lần sửa mỗi lệnh.
5. Lệnh có thể ghi mà không rõ kết quả (timeout, mất kết nối): không gửi lại lệnh đó. Script đặt tên dữ liệu bằng `{run}` thì xếp xuống cuối hàng và làm lại từ đầu với tên mới, tối đa 2 lần, sau đó để sang một bên cho AI. Script khác thì dừng ở `mode: drive`, giữ browser để AI xem màn hình, các case còn lại chạy tiếp trên browser khác. Browser bị đóng giữa chừng thì case đã ghi dữ liệu mà không dùng `{run}` cũng giao AI, không tự chạy lại. Case chắc chắn cần AI chạy sau cùng. Tự đối soát bằng marker và postcondition như thiết kế cũ để sau 3.0. Không lặp lại Save để chụp ảnh.
   **Không kết luận khi Odoo còn đang tải.** Mọi lệnh chờ màn hình tải xong (tối đa 45 giây) rồi mới làm, trừ lệnh đọc thông báo vì thông báo tự tắt. So sai mà Odoo còn tải thì chờ xong và so lại. Khóa `cleanup` của recipe chạy sau case trong mọi trường hợp để trả lại dữ liệu dùng chung.
6. Với step do AI điều khiển, AI chạy `expect.*` kèm `--case` và `--step`. `--record` đọc log của browser: check sai thì không nhận PASS, step PASS hoặc FAIL phải có ảnh. Step được check xác nhận ghi `judged_by: tool`, còn lại ghi `ai` và hiện "AI đánh giá" trong báo cáo Excel và dashboard. Kết quả theo từng điểm kỳ vọng: PASS cần actual đọc từ UI khớp expected từ testcase. Sai nghiệp vụ có bằng chứng là FAIL. Thiếu proof hoặc lỗi công cụ là BLOCKED.
7. Ghi `result.json` (từng case, từng bước, expected, actual, ảnh) và in tóm tắt.

### 3.6 report và dashboard

- `oqa report SID`: đọc kết quả hiện có của từng case (phiên đang chạy cũng xuất được) và `evidence/`, ghi `report.xlsx` vào thư mục session. Mỗi case một sheet, cột Step, Action, Expected, Actual, Status, ảnh và Checked by (lệnh đã so, hoặc AI đánh giá). Case có `data` thêm các dòng `Data` phía trên bước 1. Chạy lại được bất kỳ lúc nào, không đụng đến kết quả đã ghi. Run xong tự gọi `report`, lỗi xuất báo cáo không đổi kết quả test.
- `oqa dashboard`: mở `127.0.0.1` trên cổng trống, token dùng một lần trong URL. Trang gồm danh sách workspace, session, từng case với bước, expected, actual và ảnh. Đọc trực tiếp `result.json` và journal nên xem được cả khi session đang chạy hoặc tạm dừng. Cùng server này phục vụ form tạo workspace ở 3.3.

- Dọn dung lượng: trang `#/storage` của dashboard, hoặc `oqa session list` và `oqa session delete SID`. Liệt kê mọi phiên với workspace, trạng thái, dung lượng, và tổng của từng workspace. Phiên đã xong chỉ xóa được sau khi tải báo cáo từ dashboard (`exported.json`, mất hiệu lực khi có case chạy lại), `--force` bỏ qua điều này. Phiên đang chạy không xóa được. Xóa phiên giữ lại analysis, script của analysis và dữ liệu trên Odoo.

## 4. Ví dụ input/output và thay đổi ở `~/.odoo-test`

Giả sử file `ban-hang.xlsx` có sheet `TC`, case `TC-SO-01` ở dòng 5–9 với ô bước `D5:D9` gộp.

### Bước 1: `oqa init`

Input: không có.

Output (chữ):
```
OK    home        C:\Users\maido\.odoo-test
OK    python      3.12.4
OK    venv        playwright 1.49, openpyxl 3.1
OK    chromium    đã cài
OK    PATH        đã thêm ...\.odoo-test\bin (mở terminal mới để dùng)
```
`.odoo-test` sau bước:
```
config.json      {"version":"3.1.0-dev","plugin":"<đường dẫn plugin>"}
venv/  bin/oqa  bin/oqa.cmd
```

### Bước 2: `oqa workspace create rtd --mode dashboard`

Input: người dùng điền form (url `http://localhost:8069`, db `rtd`, login `admin`, mật khẩu).

Output: `Workspace rtd đã tạo. Kết nối OK, Odoo 17.0.` 

`.odoo-test` thêm:
```
secrets.json                    {"rtd/main/admin":"<mật khẩu>"}   (quyền 600)
workspaces/rtd/workspace.json
```
```json
{"name":"rtd","envs":{"main":{"url":"http://localhost:8069","db":"rtd"}},
 "profiles":{"admin":{"login":"admin"}},"lang":"vi","test_prefix":"AUTO_TEST_"}
```

### Bước 3: `oqa analyze read ban-hang.xlsx --ws rtd`

Output: `analyses/a-20261221-130501-3f2a/cells.json`, in ra màn hình:
```
sheet TC
  D5:D9 [merged, text từ D5]  "1. Mở Bán hàng > Báo giá\n2. Tạo báo giá mới, chọn KH\n3. Xác nhận"
  E5:E9 [merged]              "1. Danh sách báo giá hiện\n2. Form mở ở Nháp\n3. Trạng thái Đã xác nhận"
  B5 "TC-SO-01"   C5 "Xác nhận báo giá"
```
Sau khi AI viết `analysis.json` và `oqa analyze submit` thành công:
```json
{"format":"oqa.analysis/1","id":"a-20261221-130501-3f2a","workspace":"rtd",
 "source":{"file":"ban-hang.xlsx","sha256":"…"},
 "cases":[{"id":"TC-SO-01","title":"Xác nhận báo giá","sheet":"TC","verdict":"ready",
  "role":"Nhân viên bán hàng","precondition":"Có khách hàng Azure Interior",
  "steps":[
   {"n":1,"action":"Mở menu Bán hàng > Báo giá","expected":"Danh sách báo giá hiển thị",
    "action_source":{"ref":"TC!D5:D9","quote":"1. Mở Bán hàng > Báo giá"},
    "expected_source":{"ref":"TC!E5:E9","quote":"1. Danh sách báo giá hiện"}},
   {"n":3,"action":"Nhấn Xác nhận","expected":"Trạng thái là Đã xác nhận",
    "action_source":{"ref":"TC!D5:D9","quote":"3. Xác nhận"},
    "expected_source":{"ref":"TC!E5:E9","quote":"3. Trạng thái Đã xác nhận"}}],
  "questions":[]}]}
```
`.odoo-test` thêm `workspaces/rtd/analyses/a-20261221-130501-3f2a/{source.xlsx,cells.json,analysis.json}`.

Lỗi mẫu của `submit`: `TC-SO-01 bước 1: action chứa 3 dòng đánh số, tách thành 3 bước.`

### Bước 4: `oqa start rtd --analysis a-20261221-130501-3f2a`

Output: `session_id: s-20261221-9f3c` (kèm số case ready/needs_info).

Recipe AI soạn (`recipes/TC-SO-01.json`, rút gọn):
```json
{"format":"oqa.recipe/1","case":"TC-SO-01",
 "commands":[
  {"id":"c1","step":1,"op":"menu","args":{"path":"Bán hàng > Báo giá"}},
  {"id":"c2","step":1,"op":"expect.text","args":{"text":"Báo giá"}},
  {"id":"c3","step":3,"op":"click","args":{"name":"action_confirm"}},
  {"id":"c4","step":3,"op":"expect.field","args":{"name":"state","equals":"Đã xác nhận"}},
  {"id":"c5","step":3,"op":"shot","args":{"caption":"Báo giá đã xác nhận"}}],
 "expected":[{"step":1,"check":"c2"},{"step":3,"check":"c4"}]}
```
Sau `oqa recipe check` và `oqa recipe approve`:
```
OK    TC-SO-01  5 lệnh, 2 lệnh có thể ghi dữ liệu, digest 7be1…
```
`.odoo-test` thêm `workspaces/rtd/sessions/s-20261221-9f3c/{session.json,analysis.json,recipes/,approval.json}`.

### Bước 5: `oqa run s-20261221-9f3c`

Output:
```
TC-SO-01  PASS   5/5 lệnh   1 ảnh
Tổng: 1 PASS, 0 FAIL, 0 BLOCKED
```
Trường hợp lỗi kỹ thuật ở c4: thoát code 20 và in
```
TC-SO-01  PAUSED tại c3: không thấy nút "action_confirm". Yêu cầu sửa: repair/TC-SO-01.request.json
```
`.odoo-test` thêm:
```
sessions/<sid>/journal/TC-SO-01.log         append-only, fsync từng sự kiện
sessions/<sid>/evidence/TC-SO-01/c5.png
sessions/<sid>/result.json
sessions/<sid>/report.xlsx
sessions/<sid>/repair/TC-SO-01.request.json (chỉ khi tạm dừng)
```
`result.json` (rút gọn):
```json
{"session":"s-20261221-9f3c","cases":[{"id":"TC-SO-01","status":"PASS",
 "steps":[{"n":3,"expected":"Trạng thái là Đã xác nhận","actual":"Đã xác nhận",
           "shot":"evidence/TC-SO-01/c5.png","status":"PASS"}]}]}
```

## 5. Tổ chức code

```
plugin/oqa/
  __main__.py            python -m oqa
  cli.py                 argparse, nối lệnh với module trong commands/ (~150 dòng)
  home.py                đường dẫn trong ~/.odoo-test, đọc/ghi JSON nguyên tử, UTF-8
  errors.py              OqaError, exit code
  commands/
    init.py  workspace.py  start.py  run.py  session.py
    analysis/   analyze.py  bd.py
  workbook/
    reader.py            đọc xlsx, giải ô gộp -> cells.json     (nhập: file; xuất: lưới ô)
  analysis/
    schema.py            pydantic: analysis.json cố định
    validate.py          kiểm quote/ref/tách bước
  odoo/
    rpc.py  sitemap.py   chỉ đọc, dùng cho workspace check, sitemap, form plan
  recipe/
    schema.py  check.py  approve.py   kiểu, tham chiếu, digest
  browser/
    daemon.py            tiến trình nền giữ Playwright, API loopback có token
    client.py            gọi daemon
    driver.py            thực hiện từng thao tác trên Odoo
  run/
    engine.py  journal.py  repair.py  state.py
  report/
    xlsx.py              result.json + evidence -> report.xlsx
  dashboard/
    server.py            web server loopback, token một lần
    workspace_form.py    form tạo workspace
    results_view.py      trang xem session, case, ảnh
```

Quy tắc: `commands/` chỉ đọc đối số và gọi module khác, không chứa logic. Module ở dưới không import `commands/`. Mỗi module ~400–600 dòng. Mỗi input/output ở mục 4 là một test tương ứng trong `plugin/tests/`, dùng workbook mẫu nhỏ và Odoo giả (không cần Odoo thật), cộng một test live chạy bằng cờ riêng.

Cái lấy từ code cũ có chọn lọc: bộ đọc ô gộp (`workbook.py`), journal/runner/schema Hybrid, `command_spec.py` (danh sách thao tác cho phép), bài học trong `ui/`. Cái bỏ: sqlite store, daemon dashboard, session cũ, judge, knowledge, hơn 20 file trong `ui/` chỉ làm cho một widget.

## 6. Thứ tự làm

1. Khung: `home.py`, `cli.py`, `init`, test. Chạy được `oqa init` trên Windows.
2. `workspace` (ask, rồi dashboard) và `check`.
3. `workbook/reader` và `analyze` (read, submit, show) với validate.
4. `recipe` và `start`.
5. `hybrid` và `browser`, rồi `run` với một case thật trên Odoo `rtd`.
6. `report` và `dashboard` (trang kết quả).
7. Skill (5 file `SKILL.md`), thử qua Claude, rồi Codex và agy.
8. Release 3.0.0.

Mỗi bước kết thúc bằng test xanh và `deslop-please --lang python` sạch trên Windows, rồi commit riêng.

## 7. Quyết định đã chốt

1. `.odoo-test` ở home: `~/.odoo-test`, đổi bằng `ODOO_TEST_HOME`.
2. Bỏ sqlite, dùng file JSON thuần.
3. Soạn recipe nằm trong `start`.
4. Dashboard gồm cả form tạo workspace và trang xem kết quả, ảnh.
5. Có báo cáo Excel: `oqa report SID`.

## 8. Lớp thao tác Odoo (`oqa/ui`)

Đây là phần quan trọng nhất của các case. Mình port nguyên từ `studio-hybrid` cùng test, không viết lại: `ui/`, `odoo/{meta,formsim,formplan,formrow,formlines,access,notebooks,view_notes,rpc}`. Bộ test lớp này (tests/ui, 285 test ở bản cũ) đều xanh ở v3. Bỏ: `pgadmin`, các test script/lint/prompts/mail sim cũ.

- Các thao tác trong recipe (`recipe/calls.py`) ánh xạ sang `o.*` của lớp này qua `browser/dispatch.py`.
- Còn nợ: `ui/` 57 file ở một thư mục, cần tách thành gói con (ghi ở `deslop.allow`).
- Test tự động chạy trên DOM giả hình Odoo 17 và Odoo giả qua HTTP. Các lần chạy trên Odoo thật ghi ở NOTES.md.

## 9. Dashboard (`odoo-test:dashboard`)

Một cái vỏ web để thao tác với plugin: người dùng mở Claude, Codex hoặc agy, gọi `/odoo-test:dashboard`, rồi làm mọi việc trên trang.

- **Giao diện**: lấy từ bản mẫu của bạn (`OQA-Dashboard-Source.zip`): giữ nguyên CSS, theme MUI, các component (header, hero, danh sách case, bước kiểm thử, bằng chứng). Thay lớp dữ liệu mô phỏng bằng API thật và thêm các màn còn thiếu. Nguồn ở `plugin/dashboard-ui/`, build ra một file HTML.
- **Khung chat**: tin của người dùng là yêu cầu loại `chat`. Việc Claude làm tự hiện nhờ hook `plugin/hooks/hooks.json` gọi `oqa dashboard hook`: chỉ của agent đang nghe, chỉ mô tả việc và tên file, lưu ở `agent-notes.jsonl`. Codex, agy ghi bằng `oqa dashboard note`.
- **Dữ liệu**: máy chủ chỉ đọc `~/.odoo-test` (workspace, analysis, session, recipe, kết quả, `browser/commands.jsonl`, ảnh).
- **Việc không cần AI** do máy chủ gọi CLI: tạo workspace (mật khẩu gõ trên trang, đi thẳng tới máy chủ, không qua chat), kiểm tra kết nối, dựng sitemap, tải file Excel, `recipe check/approve`, `run`, `--stop`, `--resume`, `--rerun`, `report`.
- **Việc cần AI** vào hàng đợi (`requests/`) gồm `bd` (đọc Basic Design), `analyze` (phân tích testcase), `answer` (xử lý câu trả lời), `start` (soạn recipe), `repair` (sửa định vị hoặc AI điều khiển). Agent lấy bằng `oqa dashboard next --wait 50`, báo tiến độ bằng `note`, kết thúc bằng `done` hoặc `fail`. Trang hiện "Agent sẵn sàng" khi có agent lấy việc trong 45 giây gần nhất.
- **Lúc chạy**: từng bước có log lệnh (input, output, thời gian). Bước đang chạy hiện lệnh mới nhất. Ảnh bằng chứng cập nhật trực tiếp mỗi giây (chụp màn hình browser đang mở), bấm phóng to thì ra toàn màn hình.
- **Bảo mật**: chỉ nghe 127.0.0.1, kiểm tra Host (chống DNS rebinding), mọi lệnh ghi cần header `X-OQA` và Origin của trang. Ảnh chỉ phục vụ từ thư mục session.
- **Quyết định của người dùng không đổi**: duyệt recipe vẫn do người dùng bấm, agent không tự duyệt.

## 10. Màn hình cần dữ liệu riêng và màn hình tự viết

Đã làm: 10.1, 10.2 (2026-12-23). Chưa làm: 10.3, 10.4 (mới có thay ngày trong `data`), 10.5.

Lý do của từng quyết định nằm ở `wiki/`: `du-lieu-cho-case`, `man-hinh-tu-viet`, `bu-ngay-va-so-luong`, `run-bao-ai`. Mục này chỉ ghi cách làm.

### 10.1 Dữ liệu trong recipe

```json
"data": {
  "none":   [{"model": "helpdesk.sla.status", "domain": [["sla_id.name", "=ilike", "Phản hồi đầu tiên"]]}],
  "change": [{"model": "ir.config_parameter", "domain": [["key", "=", "app.limit"]], "values": {"value": "10"}}],
  "records": [
    {"id": "sla", "model": "helpdesk.sla", "values": {"name": "Phản hồi đầu tiên", "duration_seconds": 1800}},
    {"id": "ok", "count": 1210, "model": "helpdesk.sla.status",
     "values": {"sla_id": {"record": "sla"}, "elapsed_seconds": 720, "start_time": "{month+0:10} 12:00",
                "ticket_number": {"pick": "helpdesk.ticket", "domain": [["priority.name", "=", "P1"]], "field": "number"}}}
  ],
  "fill": [{"model": "res.partner", "domain": [], "page": 80, "over": 1}]
}
```

- `records`: dùng bản ghi có sẵn khớp mọi field trước, thiếu mới tạo (`run/data/reuse.py`). `none`: phạm vi chỉ có bản ghi của case, bản ghi thật thì ẩn tạm bằng `hide` rồi trả lại. `change`: sửa rồi trả lại. `pick`: mượn bản ghi có sẵn, mỗi lần một bản ghi khác. `fill`: tạo thêm tới mốc `k × page + over` gần nhất phía trên.
- External_id: `__oqa__.<phiên>__<nhóm>__<id>_<số>`. Bắt đầu lượt chạy thì thu hồi những gì máy này còn để sót, không đụng tới `__oqa__` của máy khác.
- Module mới: `recipe/data.py` (kiểm tra `data`), `recipe/moments.py` (thay ngày), `recipe/scope.py` (phân loại case), `run/data/values.py` (đổi `data` thành dòng import, mượn bản ghi), `run/data/loader.py` (nạp bằng `load` của Odoo qua RPC, ghi sổ, thu hồi), `run/data/lock.py`. `run/case_data.py` quyết định lúc nào nạp và thu hồi. `run/prepared.py` lưu `sessions/<sid>/data/<case>.json` (yêu cầu gì, Odoo lưu gì khi đọc lại, thu hồi lúc nào) cho `report.xlsx` và trang báo cáo.
- Sổ của mỗi lần nạp nằm ở `~/.odoo-test/data/<băm url và db>/<scope>.json`, ghi trước và sau từng lần gọi. Chỉ thu hồi những gì có trong sổ của máy này. Dọn tay: `oqa workspace clean NAME`.
- Trang hiện danh sách model và số bản ghi của từng case trước khi duyệt.

### 10.2 Xếp case và khóa DB

- Phân loại trong `recipe/`: `own` khi mọi lệnh kiểm tra đọc form, dùng `expect.record`, hoặc đọc list sau khi `search` theo `{run}`. Còn lại là `whole`. Mở client action luôn là `whole`.
- Thứ tự: `own` song song như hiện nay, rồi từng nhóm `whole`. Nhóm là các case có `data` giống nhau sau khi thay ngày. Trong nhóm, script chỉ đọc thì chạy song song, có thao tác ghi thì chạy lần lượt và nạp lại.
- Khóa: `~/.odoo-test/locks/<băm của url và db>.json` ghi phiên, pid, nhịp như `running.json`. Quá 30 giây không có nhịp thì coi như đã nhả. Khóa chỉ có tác dụng giữa các phiên trên cùng máy.

### 10.3 Màn hình tự viết

- `odoo/sitemap.py` đọc thêm `ir.actions.client`. `commands/survey.py` rẽ sang khảo sát bằng browser, lưu cùng chỗ `surveys/<action>.json`.
- `expect.block {"title": "Tỷ lệ đạt", "contains": ["60.0%"]}`: từ phần tử bắt đầu bằng `title`, đi lên tới khối chứa thêm chữ, so sau khi gộp khoảng trắng.
- `expect.color {"text": "Mục tiêu 0.5 giờ", "color": "#00B050"}`: so mã màu có dung sai, hoặc họ màu (`xanh lá`, `cam`) khi testcase không ghi mã.
- `click {"block": "Tỷ lệ đạt"}`, `label.fill {"label": "Ngày", "position": 1, "value": "{month+0:5}"}`.
- Còn giao AI: di chuột vào điểm biểu đồ, zoom, layout. Ước tính với D0064: 27 case cần AI còn khoảng 5.

### 10.4 Ngày tương đối

- Dạng: `{today}`, `{today-1}`, `{month+0:first}`, `{month-1:last}`, `{month+0:10}`, `{week+0:mon}`, `{month+0:days}` (số ngày của tháng). Thêm `|%Y/%m/%d` để chọn cách hiển thị.
- Case có `anchor` (ngày testcase giả định) và `needs` (ví dụ `{"weekday": "sun"}`). `state` của case giữ một mốc "hôm nay" từ lúc bắt đầu, nên chạy qua nửa đêm không lệch.
- `submit` từ chối ngày ghi cứng trong `expected`, `data`, tham số lệnh nếu case có `anchor`, trừ khoảng ngày testcase cố ý nhập.
- `browser` của case: `{"timezone": "America/New_York", "clock": "{today-36} 12:00"}`, case chạy trong context riêng.

### 10.5 Báo AI khi chạy

- `commands/run.py` tạo yêu cầu loại `run` (phiên, số case, số case có dữ liệu, số case cần AI), nên trang và terminal dùng chung. Kết thúc lượt chạy thì tự đóng.
- `inbox.agent_busy`, `watch.requests`, `watch._session` bỏ qua loại `run` khi xét bận, STUCK và đang chờ. `watch` báo cả phiên mới xuất hiện đã ở trạng thái chạy.
- `Helper` tạo yêu cầu `look` ngay khi một case có ảnh chờ. Đã có một yêu cầu `look` đang chờ thì gộp vào. Kết quả `--judge` ghi trong lúc chạy phải được `pool` đọc lại trước khi ghi `result.json`.

Case FAIL hoặc BLOCKED trong lượt chạy `--wait-ai` tạo ngay yêu cầu `review` cho riêng nó. AI sửa script rồi `oqa run SESSION --case X --rerun`: `run/live.py` kiểm tra các bước kiểm tra, thứ tự thao tác ghi, giá trị nhập, `data` không đổi, ghi file `rerun/X.request.json`, pool đang chạy nhận vào luồng phụ (một browser riêng). Case không chạy song song được thì các case khác nhường chỗ. Lượt chạy kết thúc khi không còn case nào chạy, không còn yêu cầu chạy lại và AI không còn xem case nào. Case đạt sau khi đổi script mang trạng thái `REVIEW` (`run/history.py`, lịch sử ở `history/`), người dùng quyết bằng `oqa run SESSION --accept|--reject CASE` hoặc nút trên dashboard.

### 10.6 Thứ tự làm

1. 10.1 và 10.2. Xong khi TC-07–TC-26 của D0064 chạy từ nút Run và hiện đúng dữ liệu từng case.
2. 10.5. Xong khi bấm Run thì agent được báo, và ảnh được giao chấm trong lúc các case khác còn chạy.
3. 10.3. Xong khi các case D0064 chọn combo, nhập ngày, bấm thẻ chạy hết bằng script.
4. 10.4. Xong khi cùng một analysis chạy đúng ở hai ngày khác nhau (test bằng mốc "hôm nay" giả).

Mỗi bước có test riêng và một lần chạy trên Odoo thật.

## 11. Màn hình tự viết: một công cụ

Màn hình custom do người viết, không có selector hay cấu trúc cố định, nên tool không sinh thao tác riêng cho từng loại widget. Chỉ có `playwright` và `expect.playwright` (`ui/script.py`) chạy code tùy ý trên browser đang mở, cùng `oqa browser map` (`ui/screen_map.py`) để analyze nắm bố cục. Thay cho các lệnh `expect.block`, `expect.color`, `click {"block"}`, `label.fill {"position"}` ở mục 10.3. Code trong recipe chạy với quyền của người dùng máy đó, nên người duyệt recipe phải đọc được nó.
