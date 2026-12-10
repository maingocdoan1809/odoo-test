# Bài học từ v1 (oqa 0.2.x, nhánh `ref/new_stategy`, 19/11–03/12/2026)

Tổng hợp từ 54 commit, `references/*.md`, knowledge của các workspace (`astralink_local`, `astragate`,
`astralink-is-odoo-v19`), `temp/HANDOFF.md` và `perf.jsonl` của các phiên ngày 03/12/2026.
Mỗi mục ghi: chuyện đã xảy ra, rồi v2 xử lý thế nào. Đây là đầu vào cho test hồi quy của v2.

## 1. Số liệu v1 (mốc để so)

| Phiên | Case | Thời gian | Lệnh | Lệnh lỗi |
|---|---|---|---|---|
| `20261203-123139-f429` (Codex) | 10 | 22.5p | 466 | 70 (15%) |
| `20261203-134652-0724` | 10 | 27.4p | 435 | 31 (7%) |
| `20261203-150638-c82f` | 2 PASS khi dừng | 13.4p | 276 | 58 (21%) |

- AL01 mất 4:04, AL02 mất 7:07 (54 lệnh, 15 bị từ chối, chỉ khoảng 2:35 trong trình duyệt).
- Lỗi nhiều nhất do chính tool đặt ra: `Final checkpoint was not confirmed` (11), `Use --checkpoint...` (6),
  `Not found after 10 s` (7), `plan-1 is not a live executor` (vai trò agent).
- Script đầu ra (`AL08-e2f475508d5d.spec.js`) ghi cứng `TMR00008250`, `/action-221/`, tên bản ghi của phiên,
  giữ lại 5 lần tìm thử sai, bước 2 không có lệnh kiểm tra.

## 2. Điều phối agent

| Đã xảy ra | v2 |
|---|---|
| API lỗi, mọi agent chết cùng lúc, oqa thay agent 330 lần; một vòng lặp tạo hơn 300 executor (`f9ec185`, `9049eca`) | Tối đa 3 agent hỏng mỗi case. Agent trả lỗi API thì dừng cả phiên, báo người dùng |
| Agent kết thúc lượt sau `next-case`, không ai gọi lại, oqa ghi `agent_lost` (HANDOFF mục 3) | Tiến trình Python giữ vòng lặp, không chờ agent tự quay lại |
| Coordinator làm thay việc của agent, nên phải thêm hook chặn, kiểm vai trò, directive JSON (`6997fb2`) | Bỏ coordinator là AI. Không cần hook canh |
| Tên tool khác nhau giữa các host: Claude `Agent/SendMessage`, Copilot `task/write_agent`, Codex `spawn` (`5878d1f`) | Một adapter cho mỗi host, có test riêng |
| `needs_user` dừng mọi worker (`f9ec185`) | Chỉ giữ lại case đó. Hỏi người dùng một lần, khi không còn việc nào khác để chạy |
| Planner trả về không có kế hoạch nhưng vẫn được giao việc mãi | Có giới hạn số lần, quá thì case BLOCKED kèm lý do |
| Stop phải đóng worker, daemon Playwright, Chromium và trả lại claim (`2c5327b`) | Mỗi case là một tiến trình con. Stop thì kill cả nhóm tiến trình |
| Hook stop có thể nhận cùng một sự kiện hai lần (skill và plugin) | Nếu còn hook thì xử lý phải lặp lại được mà không đổi kết quả |

## 3. Môi trường và nền tảng

- Hook gọi Python qua `sh -c`, nên chạy được trên Windows chỉ khi có Git Bash. v2 có `oqa.cmd` cho cmd và PowerShell.
- v1 cần cả Python lẫn Node (`playwright-cli`, `replay.mjs`, `replay_browser.cjs`). v2 chỉ cần Python.
- Windows: `python3` có thể là bản giả của Windows Store (`ae9eef6`). Đọc file lúc Windows đang thay file phải thử lại (`13dd956`).
  Console sai encoding, file có BOM, CRLF với `autocrlf`. v2: dùng SQLite thay cho nhiều file JSON, mọi file ghi UTF-8 không BOM, LF.
- Thông báo timeout che lỗi thật (`Timeout 1ms exceeded`, `8f89a34`): agent thử 6 kiểu `--target`. v2: luôn trả lỗi gốc đầu tiên kèm chẩn đoán.
- Đoạn lệnh nhiều dòng chỉ được lưu khi mọi dòng chạy được, nên mất dòng Save đã chạy thật (`8f89a34`). v2: chỉ lưu code của bước đã đạt, theo từng bước.
- Mã màu terminal làm hỏng workbook (`e375047`). v2: lọc ANSI ở mọi chỗ nhận output của tiến trình con.
- Một viewport cố định 1920x1080 cho cả bằng chứng và replay (`e375047`).

## 4. Odoo (dùng cho mọi dự án, chỉ phần Odoo base)

### Đăng nhập và điều hướng
- Trang sau đăng nhập khác nhau: `/web` (16–17), `/odoo` (18+), `/odoo/action-N`, có dự án dùng prefix riêng (`/system/web`). Đọc từ server, không đoán.
- Server nhiều database có `/web/database/selector`. 2FA (`input[name=totp_token]`) chặn script, cần tài khoản test không có 2FA.
- Trang đầu có thể là website public (`localhost:8081`), không phải backend.
- Số action (`action-221`, `action-625`) đổi theo database. Mở màn hình theo xmlid (`c521cc8`).

### Form
- Field phụ thuộc nhau: Ticket Record Type trống thì field sau bị ẩn hoặc chỉ đọc (AL01, AL02). Phải điền theo thứ tự phụ thuộc.
- Một field có thể có nhiều widget cùng `name` (một ẩn, một hiện). Chọn widget đang hiện và sửa được.
- Lỗi field bắt buộc (`Invalid field ... Name`) tự biến mất sau 2–3 giây. Phải kiểm tra ngay sau Save.
- Ribbon `Archived` không đọc được như text thường.
- Sau Save, form có thể chỉ đọc do state. Kiểm tra state trước khi sửa.
- Rời form đang sửa sẽ bật hộp thoại "Discard changes?".
- Many2one: gõ rồi chọn gợi ý (`.o-autocomplete--dropdown-item` từ 17). Gợi ý trùng tên thì phải chọn đúng một dòng.
- Bảng một-nhiều (`lines`), field kiểu `color`, `reference`, `code`, `domain` chưa từng được thử trên Odoo thật.

### List và tìm kiếm
- Ô tìm kiếm chỉ áp dụng khi chọn dòng gợi ý "Search X for: ...". Bấm Enter ngay có thể chạy trước khi gợi ý hiện ra.
- Sau Save không có ô tìm kiếm. Phải về list qua breadcrumb trước.
- Tìm theo số Ticket trùng trả 2 dòng. Không tự mở dòng khi kết quả chưa duy nhất.
- Custom Filter cần chế độ debug. Ở Odoo 19, sau khi chọn field hoặc toán tử phải chờ render lại, điền giá trị rồi bấm Tab.
- Filter Archived là `span[role=menuitemcheckbox]`, dễ bị bỏ sót khi liệt kê control.
- List mặc định có filter ẩn bản ghi. Mỗi trang 80 dòng.
- Delete trên Contacts thực chất là archive (`active = false`).
- Import có hai trạng thái. Màn tải tệp hiện trước, vùng preview chỉ xuất hiện sau khi upload. Có thể mở lại Import khi đã ở màn tải tệp mà không kích hoạt menu lần nữa.
- Kanban x2many có thẻ Add và thẻ đệm mang class của bản ghi. Loại cả hai khi đọc hoặc đếm thẻ. Các thẻ chỉ có text thì kiểm bằng nội dung hiển thị. Kanban many2many có thể thay hộp thoại chọn bản ghi bằng hộp thoại tạo mới.
- Chỉ đọc hàng, thẻ và pager của view bản ghi đang mở khi kiểm tra list hoặc kanban. Dữ liệu x2many trong form có API kiểm tra riêng.
- Nút `type="action"` có thể mang số action trong DOM. Sitemap cung cấp XML ID, thư viện tra lại số khi chạy trên từng database.
- Pager trong control panel có phạm vi khác pager của từng nhóm hoặc x2many. Tổng có dấu `+` chỉ là cận dưới. Dùng control của Odoo để hiện tổng chính xác trước khi xác nhận.
- Dòng tiêu đề nhóm tự hiển thị số bản ghi, kể cả khi nhóm đang gập. Chỉ đọc phần tên và số đếm của tiêu đề để tránh lấy nhầm số từ pager con.
- Odoo có hộp thoại chọn bản ghi many2many và hộp thoại chỉnh bản ghi x2many. Chọn bản ghi hiện có qua Select, và định phạm vi chỉnh thẻ theo đúng form con. Bản ghi trong danh sách nhúng có thể mở trong hộp thoại hoặc qua action mới.
- Trong Odoo 19, lớp `o_form_view` có thể nằm ngay trên phần nội dung hộp thoại. Dấu hiệu nhận form cần kiểm tra cả phần nội dung và các phần tử bên trong.
- Menu của SelectMenu được render bên ngoài widget. Ghép menu với widget bằng mã liên kết trong DOM trước khi chọn để tránh lấy gợi ý của trường khác.
- Tên tệp và nút gỡ thuộc từng thẻ trong widget Attachments. Đối chiếu tên đầy đủ và thao tác trong đúng thẻ để tránh gỡ nhầm tệp có tên gần giống.

### Ngôn ngữ
- Nhãn hiển thị đổi theo ngôn ngữ người dùng (Nhật, Việt, Anh). Luôn bám theo tên kỹ thuật.

## 5. Dữ liệu test

- Tên cố định va vào dữ liệu lần trước (ràng buộc duy nhất, bản ghi không xóa được). Mỗi lần chạy có khóa riêng. Lần thử lại trong cùng phiên thêm `a<attempt>-` (`c7c9088`).
- Ngày tính tương đối theo múi giờ Odoo.
- Có ràng buộc duy nhất trên tổ hợp field (D0039: Model + Rule Setting + Tag Action + Target Tag).
- Bản ghi có sẵn chỉ đọc. Tìm lại bằng tên hoặc mã lúc chạy, không lưu ID.
- Mọi thao tác gửi mail, thanh toán, gọi dịch vụ ngoài thì phải hỏi người dùng.

## 6. Căn cứ đánh giá và bằng chứng

- Thứ tự căn cứ: BD > testcase > app. Câu trích (`quote`) phải có thật trong BD đã đăng ký. Testcase mâu thuẫn BD thì người dùng chọn (`ff68b99`).
- Hành vi hiện tại của app không bao giờ là căn cứ.
- PASS phải chỉ ra đúng giá trị mà kỳ vọng nêu. Nhãn luôn có trên trang (tiêu đề cột, tag) không chứng minh được gì.
- Mã lỗi `ERR_xxx` nằm trong BD, không có trên giao diện. So theo nội dung câu báo lỗi.
- Ảnh phải khoanh đúng giá trị chứng minh. Bỏ ảnh trùng điểm ảnh. Không ghi nhãn "trung tính" trên ảnh hay trong báo cáo (yêu cầu của người dùng, 03/12).
- Control sẽ biến mất sau khi bấm (New, Save) thì chụp trước khi bấm.
- Kết luận cũ và ảnh cũ được giữ trong lịch sử, không ghi đè.

## 7. Script và replay

- Không có ID bản ghi trong URL. Dùng xmlid và tra bản ghi lúc chạy (`7c4bc45`).
- Chờ theo điều kiện, không chờ theo thời gian cố định.
- Live và Replay là hai kết quả riêng (`ac6eba2`).
- Replay dùng lại trình duyệt và phiên đăng nhập theo workspace, môi trường, database, tài khoản (`f283f4f`). Lưu trace khi FAIL.
- Regression theo nhiều môi trường, mỗi môi trường có tài khoản riêng. Thiếu tài khoản thì không đăng nhập, không lấy nhầm tài khoản khác (`6ff1bda`).
- Script chạy tay phải ghi `result.json` và thoát 0/1.

## 8. Workbook

- Chọn case qua nhiều sheet bằng vùng ô (`Sheet!A64:R64`). ID case có tên sheet. Ô gộp đọc từ ô đầu.
- Kết quả ghi đúng sheet, đúng dòng gốc, vào một bản copy.
- Add-in Excel (`--channel addin`) chưa hỗ trợ ghi nhiều sheet.

## 9. PgAdmin (giữ ở v2)

- Kiểm tra PgAdmin ngay lúc `connect`, không đợi đến bước database mới biết lỗi (`1205605`). Nói rõ nguyên nhân: server không có (liệt kê các server đang thấy), hai server trùng tên, PgAdmin hỏi mật khẩu của server khác, lỗi kết nối của chính PgAdmin. Thời gian chờ cây server 20 giây, không phải 60.
- Chỉ chạy một câu lệnh chỉ đọc. Câu lệnh ghi hoặc nhiều câu lệnh bị từ chối (`fb7d0d4`).
- Mỗi lần chụp mở một Query Tool mới trên đúng database.
- So kết quả với các dòng kỳ vọng đã duyệt: PASS, FAIL, hoặc UNVERIFIED khi câu lệnh lỗi hoặc không đọc được lưới kết quả (`20971d9`).
- Kỳ vọng so theo chuỗi chính xác, kể cả số 0 ở đầu. `null` khác chuỗi rỗng. Ngày và số thập phân dùng `to_char` hoặc ghi rõ định dạng.
- Mở rộng cột và xuống dòng mỗi mệnh đề SQL để ảnh đọc được (`e375047`). Câu lệnh đủ hẹp để lưới hiện hết dòng và cột cần so.
- Lọc theo khóa của lần chạy. Chạy ngay sau khi Odoo lưu, trước thao tác tiếp theo.
- Mật khẩu PgAdmin để trong kho bí mật, không ghi vào `workspace.json`.
- Agent chỉ có tool MCP thì không gọi được lệnh CLI `pgadmin shot` (`c7c9088`). v2 đưa PgAdmin vào thư viện nên không còn vấn đề này.

## 10. Những tính năng làm phình code mà ít dùng

Video có chú thích, caption nhiều ngôn ngữ, autonomy, scheduler theo độ giống nhau,
regenerate script bằng model mạnh hơn, MCP server cho worker.
v2 chỉ làm lại khi có nhu cầu thật và có số đo.

Phần nên giữ ý tưởng nhưng viết gọn lại: sitemap đã đọc menu, action, `get_views` qua RPC (`oqa/sitemap.py`, 787 dòng),
`odoo_ui.py` đã có RPC chỉ đọc (`search_read`, `fields_get`, `get_views`), `replay_targets.py` tra action và bản ghi lúc chạy.
Thiếu ở v1: chưa tính `invisible`/`readonly`/`required` theo giá trị hiện tại của form, và agent vẫn tự dò selector.

## Phục hồi khi thao tác UI lỗi

- AST09/AST12: nút có thể chỉ hiện tên ở `title` hoặc `aria-label`. Khi thử trên trình duyệt đang mở, xác định control trong form, thanh công cụ hoặc hộp thoại hiện hành. Cùng quy tắc tìm tên áp dụng khi replay.
- AST14: lỗi gọi sai API và lỗi chọn SelectMenu ở cùng bước cần hai lượt chẩn đoán riêng. Khi giá trị gõ không khớp, đọc lựa chọn thực tế của widget rồi mới chọn. Khi kỳ vọng chỉ định vị trí trong bảng, bằng chứng phải ghi đúng vị trí và giá trị ở dòng đó.
- Một form có thể có nhiều notebook và các notebook có thể dùng cùng nhãn tab. Sitemap giữ trường theo đúng tab, kể cả trường lặp ở nhiều tab. Probe gọi `tabs` để đọc nhóm đang hiện rồi mở tab theo tên kỹ thuật hoặc notebook đã xác định.
- Trên Report Templates (Odoo 19), nút trạng thái có thể hiện nhưng bị khóa, còn File Format chỉ hiện trên bản ghi đã có tệp. Đọc trạng thái control và modifier trên form hoặc dialog đang mở. Mở đúng tab trước khi kiểm tra trường vắng mặt, và giữ trạng thái từng widget nếu cùng một field xuất hiện nhiều lần.
- Bộ lọc có sẵn là nút bật/tắt. Đọc `aria-checked` trước khi áp dụng trạng thái yêu cầu. Với quy tắc tùy chỉnh, chọn field và operator ngay trong hộp thoại của Odoo. Cột tùy chọn dùng tên kỹ thuật trên checkbox, còn hướng sắp xếp có thể nằm ở icon của tiêu đề cột.
- Client action có thể dùng nhãn cạnh ô nhập mà không có `name`, `for` hay `aria-label`. Ưu tiên liên kết nhãn chuẩn, rồi tìm ô duy nhất cạnh nhãn hiện trên màn hình. Giới hạn gợi ý autocomplete trong chính widget đó. Với nút tải file, đăng ký sự kiện download trước khi bấm và lưu bản trình duyệt nhận được cùng kết quả chạy.
- Trên danh sách chuẩn, Print và Actions có thể dùng chung toolbar. Khi có nhiều dropdown, định vị nút Actions theo icon bánh răng. Checkbox tiêu đề chọn trang hiện hành; nút Select all records matching the search mở rộng lựa chọn sang các trang còn lại.
- Search more của many2one mở danh sách riêng trong dialog đang hoạt động. Nhập vào thanh tìm kiếm của dialog, đọc gợi ý autocomplete có thể nằm ở overlay của trang, rồi chọn dòng trong dialog. Khi một field vắng mặt trong dialog, tìm field trên form phía sau có thể dẫn đến đọc hoặc ghi nhầm.
- Nút nối điều kiện ở Custom Filter đổi trực tiếp giữa nhãn all và any. Kiểm tra nhãn hiển thị sau khi bấm và xác nhận New Rule đã thêm đúng một dòng trước khi điền điều kiện tiếp theo.
- Trong Group By của Contacts, nút Properties và danh sách Custom Group dùng chung class. Chọn đúng phần tử select khi nhóm theo tên kỹ thuật của field.
- Tooltip có thể xuất hiện sau khi kiểm tra trạng thái ban đầu và chặn cú bấm. Chỉ chờ nó biến mất rồi thử lại khi cú bấm trước chưa được gửi. Cố định dòng trên list bằng text định danh trước khi đọc cell để tránh nhầm khi Odoo vẽ lại kết quả tìm kiếm.
- List editable có editor riêng, dùng nút Save/Discard của danh sách. Không điền widget ngoài dòng đang sửa. Pager của form, list và dialog chọn bản ghi có phạm vi riêng.
- Chọn ngày trong dialog chỉ đóng date picker nếu picker còn mở. Escape gửi sau khi picker đã đóng có thể đóng cả wizard Activity. Kiểm tra trạng thái Chatter và Activity grid trên bản ghi đã lưu.
- Odoo 19 quyết định cây menu debug theo chế độ của phiên web. Đọc cùng endpoint với web client sau khi chuyển chế độ, giữ riêng đường menu thường và debug, và gắn chưa xác minh nếu thiếu một cây. Cây menu vẫn cung cấp đường dẫn cho profile không đọc được danh mục kỹ thuật.
- Kiểm tra menu và công ty từ navbar của profile đang chạy. Đóng popup chọn công ty sau khi đọc. Hộp thoại chọn nhiều bản ghi cần định vị duy nhất từng dòng trước khi đánh dấu và xác nhận.
- SelectMenu Import cập nhật kết quả tìm kiếm sau khi nhập. Chờ đúng nhãn trường trong menu của cột đang sửa. Export dùng thứ tự field trong panel bên phải, bao gồm đường dẫn kỹ thuật của field lồng nếu có.
- Calendar có nút kỳ và nút đổi tháng riêng ở sidebar. Pivot có header nhiều tầng nên xác định ô theo cả hàng, measure và đường dẫn cột. Graph dùng vị trí điểm trên canvas để hiện tooltip rồi đọc giá trị hiển thị.
- Kanban quick create có thể dùng schema riêng, ví dụ ô Title mang technical name `display_name`. Đọc field trong editor của đúng nhóm. Nút Fold xuất hiện khi rê chuột lên header của nhóm.
- Calendar có thể mở ô Title hoặc form từ cùng một ô ngày. Dùng nút Edit của hộp thoại nhanh để vào form khi cần nhập thêm field. Sau khi kéo một event, kiểm tra ngày trên lịch và ngày trên form của bản ghi.
- Search panel có category chọn một mục và filter dùng checkbox. Lấy tên section từ nội dung gốc vì giao diện có thể hiển thị chữ in hoa. Kiểm tra trạng thái lựa chọn và kết quả trong view.
- Trong Calendar Day/Week, đọc hàng giờ và cột ngày đã render để định vị khung 15 phút. Đo tọa độ sau khi chụp ảnh vì ảnh cuộn đến control. Kéo thân sự kiện để dời lịch và rê chuột lên sự kiện để hiện tay nắm đổi giờ kết thúc.
- Calendar Month có hộp More riêng của từng ngày. Ưu tiên các phần tử trong hộp khi hộp đang mở để tránh đếm trùng sự kiện trên lịch. Calendar Year hiển thị danh sách sự kiện khi chọn một ô ngày có đánh dấu.
- Bộ lọc sidebar Calendar đổi trạng thái checkbox trước, rồi mới tải lại sự kiện sau debounce. Chờ request tải do giao diện phát sinh, sau đó kiểm tra lịch hiển thị.
- List multi-edit áp dụng vào các dòng được chọn trong trang hiện hành. Chọn từng dòng theo nội dung định danh, đọc bảng thay đổi trong dialog rồi mới xác nhận. Với phép tính tương đối, đối chiếu kết quả theo giá trị ban đầu của từng dòng.
- Date range có thể mở một ô ban đầu và hiện ô thứ hai khi bật chế độ khoảng trong picker. Đọc ngày giờ đầy đủ từ tooltip của các nút endpoint, vì chữ trên nút có thể lược bỏ năm hoặc giây.
- Status bar có nút điều hướng trạng thái riêng và một số bước nằm trong menu thu gọn. Chỉ chọn bước có thể bấm, rồi mở lại bản ghi để xác nhận thay đổi có thể đã tự lưu.
- Chatter có editor riêng cho Log note và từng ghi chú đã đăng. Chọn Edit trong menu của đúng ghi chú, đợi composer đóng và xác nhận nội dung sau khi mở lại bản ghi. Xác định kết quả tìm kiếm trong panel kết quả, rồi dùng Jump để về hội thoại gốc.
- Nút kẹp giấy của Chatter mở hộp chọn tệp khi chưa có tệp nào. Chờ dấu đếm xuất hiện nếu mong đợi tệp, mở danh sách rồi so đúng tên trên thẻ. Kiểm tra tên trong dialog xóa trước khi xác nhận.
- Pivot có thể gộp Total với cột con khi chỉ còn một nhóm. Đọc đường dẫn từ các header đã render, tính cả ô gộp hàng/cột. Expand all dùng các nhóm còn cấu hình trên trục. Nếu gập làm mất một nhóm bổ sung riêng cho nhánh, dùng menu header để thêm lại.
- Graph dùng nút toolbar cho kiểu biểu đồ, thứ tự và tích lũy. Legend được vẽ trên canvas, nên dùng vị trí hitbox đã render và nhấp thật. Đọc số lượng và tỷ lệ của Pie từ tooltip hiển thị, với hai giá trị kiểm tra riêng.
- Many2one có hai luồng tạo riêng trong autocomplete. Create and Edit mở form của model liên kết trong dialog và chọn bản ghi sau khi lưu. Nút mở bản ghi liên kết có thể chỉ hiện khi rê chuột lên vùng chọn, và URL đích vẫn có thể giữ action cha.
- Section và Note trong báo giá Odoo 19 có thể nhập mô tả `name` trong ô ghép của cột sản phẩm. Đọc giá trị từ input hoặc textarea đã render. Chọn đúng nút thêm, rồi kéo tay nắm sequence để đổi thứ tự và mở lại báo giá sau Save.
- Phân trang bảng hoặc Kanban nhúng dùng pager bên trong field x2many. Kiểm tra cả dải trang lẫn bản ghi hiển thị sau khi chuyển.
- Smart button trên form có thể nằm trong menu More. Đọc riêng nhãn, counter và trạng thái nút, rồi dùng breadcrumb đang hiển thị để trở về bản ghi cha. URL form lồng có thể chứa cả ID bản ghi cha và ID bản ghi đang mở.
- Khi mở một window action, giữ tham số debug đang dùng. Có lần Odoo đưa trình duyệt về Discuss dù đã yêu cầu một action khác. Thử mở lại đúng URL một lần và báo lỗi điều hướng nếu vẫn về Discuss.
- Kanban nhóm tải thêm từng cột qua nút Load more hiển thị. Đọc số thẻ đã render và số còn lại trên nút của đúng cột, rồi kiểm tra thẻ đích thực sự xuất hiện sau khi tải.
- Chọn nhiều thẻ Kanban bằng Alt-click lên vùng trống của thẻ. Kiểm tra trạng thái trên mỗi thẻ và tổng số ở toolbar trước khi dùng Actions. Khi chuyển sang List để đối chiếu, mở nhóm đang gập để kiểm tra tên từng bản ghi.
- Thanh tiến độ Kanban lọc thẻ riêng trong cột. Tên phân đoạn nằm trong tooltip cùng số lượng. Kiểm tra trạng thái phân đoạn và thẻ biến mất hoặc quay lại sau khi đổi bộ lọc.
- Wizard tạo Activity của Odoo 19 dùng `activity_user_id` cho người được giao. Xác định widget trong wizard đang mở trước khi nhập; các form Activity cũ dùng `user_id`.
- Autocomplete trong modal có thể render một dòng `li` chứa liên kết `role=option`. Tính một lựa chọn cho dòng đó và vẫn báo trùng nếu có hai dòng độc lập cùng nhãn.
- Color Picker thu gọn hiển thị nút màu hiện tại. Palette mở đánh dấu màu đang chọn bằng lớp active. Đọc tên và giá trị từ chính các nút của field; kiểm tra lại màu sau Save.
- Palette trong menu thẻ Kanban đánh dấu màu đã chọn trên nút màu và tự lưu khi bấm. Mở lại menu của đúng thẻ để kiểm tra.
- Favorite là icon sao trong List và Kanban. Kiểm tra trạng thái icon và chỉ bấm khi cần đổi vì Odoo có thể tự lưu mỗi lần bấm.
- Ảnh mặc định của widget Image vẫn có kích thước. Kiểm tra ảnh thay thế của Odoo trước khi kết luận có ảnh tải lên; xác nhận lại kích thước ảnh trình duyệt đọc được sau khi mở lại form.
- Properties có nhãn động và nhập giá trị trong từng dòng của widget. Định nghĩa có thể dùng chung cho nhiều bản ghi, còn giá trị thuộc từng bản ghi. Dùng danh mục fixture riêng khi thêm, đổi tên hoặc xóa định nghĩa, rồi mở lại bản ghi để kiểm tra cả hai phạm vi.
- Bộ lọc ngày và nhóm theo thời gian có nút mở riêng. Chọn phương án trong đúng mục cha, đọc trạng thái checkbox của phương án và kiểm tra tập bản ghi. Mỗi action có thể dùng một Search view khác nhau.
- Khi chọn tháng, Odoo có thể tự thêm năm vào bộ lọc ngày. Tắt riêng tháng có thể giữ điều kiện năm. Dùng facet của điều kiện ngày đang hiển thị để xóa trọn bộ lọc và giữ các facet khác.
- Favorite của thanh tìm kiếm lưu cấu hình truy vấn. Nút sửa hiện khi rê chuột lên đúng mục và mở form bộ lọc. Kiểm tra tên, trạng thái chọn và kết quả trên view sau khi mở lại.
- Gợi ý tìm kiếm cho field liên kết có thể mở ra các bản ghi con. Chọn tên chính xác trong đúng danh sách con để tìm theo bản ghi đã chọn, rồi kiểm tra facet và các dòng hiển thị.
- Đến ngày cụ thể trên Calendar bằng điều hướng tháng và bộ chọn ngày ở sidebar. Odoo tự đổi scale khi bấm ngày; đặt scale yêu cầu sau khi chọn và kiểm tra ngày trên đúng lưới vừa hiển thị.
- Popover của sự kiện hiển thị các field và nút xóa riêng. Khi hủy, kiểm tra sự kiện còn trên lịch. Khi xác nhận, mở lại lịch để kiểm tra sự kiện đã biến mất.
- Checkbox đầu nhóm lọc Calendar chỉ được đánh dấu khi tất cả giá trị đang bật. Nếu nhóm đang bật một phần, tắt từng giá trị đang chọn để tránh bật lại các giá trị đã tắt.
- Kéo nhiều ô ngày trong Month tạo dải ngày có bao gồm ô cuối. Đọc ngày bắt đầu và ngày kết thúc trên form trước khi lưu và mở lại để xác nhận.
- Trong Day hoặc Week, dùng tay nắm đầu sự kiện để chỉnh giờ bắt đầu và tay nắm cuối để chỉnh giờ kết thúc. Sau khi kéo, mở lại sự kiện và kiểm tra cả hai đầu mốc giờ.
- Pager của Odoo cho phép bấm dải đang hiển thị rồi nhập vị trí hoặc dải bao gồm hai đầu. Đọc tổng chính xác để phát hiện dải vượt giới hạn trước khi nhập, và dùng pager của đúng view, dialog hoặc trường nhúng.
- Trong hộp thoại chọn nhiều bản ghi, trạng thái dòng có thể đổi trước khi nút Select khả dụng. Chờ chính nút đó bật trong dialog đang mở rồi mới xác nhận.
- Danh sách nhóm lồng nhau có thể dùng cùng nhãn con dưới các nhóm cha khác nhau. Dùng độ sâu do Odoo hiển thị để đọc đường dẫn và kiểm tra đúng nhánh trước khi gập hoặc mở.

## Phiên `20261205-075825-bf27` (O19, Sales → Invoice)

- O19-B01 bị FAIL sai: "Create Draft" của wizard hóa đơn mở thẳng hóa đơn (`create_invoices` trả `action_view_invoice`). Script bấm tiếp smart button "Sale Orders" trên hóa đơn, quay lại đơn bán, rồi so `state` của đơn bán với "Draft". v2: mỗi lệnh, kiểm tra và ảnh ghi màn hình đang ở (model, id, view, tiêu đề, dialog) từ action service của Odoo (`oqa/ui/location.py`). Kiểm tra selection với giá trị không phải lựa chọn của field trên model đang mở là lỗi script, không phải FAIL (`oqa/ui/field_reasons.py`). `smart_open(..., to=model)` báo lỗi khi nút mở model khác.
- O19-B02 chạy 7 lần, hỏi AI 19 lần, mỗi lần tạo khách hàng và dịch vụ mới: cột `discount` có `groups="sale.group_discount_per_so_line"`, profile chưa bật Settings "Discounts" nên `get_views` bỏ cột. v2: như `Form` trong `odoo/tests/form.py`, kiểm tra field và cột của script với view của profile trước khi mở trình duyệt (`oqa/run/preflight.py`). Thiếu vì group thì case BLOCKED (ENV) với tên Settings, không chạy, không tạo dữ liệu. Khi chạy, field thiếu vì group cũng thành `SettingMissing` (`oqa/odoo/access.py`).
- Lỗi được phân loại bằng code trước khi đưa cho AI: ENV, SCRIPT, SETUP, UI, PRODUCT (`oqa/run/taxonomy.py`). SCRIPT không mở probe trình duyệt.
- Dữ liệu setup dùng lại giữa các lần sửa của cùng một lượt chạy case khi bản ghi chưa bị ghi sau lúc tạo (`oqa/ui/fixtures.py`). Khóa `data.key` dùng trong `o.setup()` giữ nguyên trong lượt chạy, khóa chỉ dùng trong bước đổi theo từng lần. Replay nền vẫn tạo dữ liệu mới.
- Mỗi lượt chạy case có ngân sách: 3 lần mở trình duyệt mới và 12 lần gọi AI (`max_live_runs`, `max_agent_calls` trong `workspace.json`).
- `o.expect_text("18")` khớp cả 180 và 198: lint từ chối số trần trong `expect_text`.
- Hai action cùng form view (Quotations, Sales Orders) làm context dài gấp đôi: form chỉ mô tả một lần.

## Phiên `20261205-085906-78b0` (O19, bản có preflight)

- O19-B01: phần chuẩn bị được duyệt làm trên giao diện, nhưng script chọn khách hàng theo `data.key` chưa ai tạo, lặp 3 lần như lỗi UI. v2: many2one không có lựa chọn nào cho một khóa của lượt chạy thì báo SETUP, kèm cách tạo bằng `o.form.create_related` (`never_created`).
- O19-B05: `data.pick(..., relation_id=True)` trả tên hiển thị (tên công ty) nên `partner_id` nhận chuỗi và Postgres báo lỗi. v2: `relation_id=True` không chỉ định field thì trả id. Giá trị setup được kiểm với `fields_get` trước khi gửi (`oqa/ui/setup_values.py`), Odoo từ chối giá trị setup là lỗi SCRIPT.
- O19-B09: `detailed_type` là field của Odoo 17, Odoo 19 dùng `type`. Preflight kiểm tên field trong `data.create` và gợi ý field gần đúng.
- O19-B03: `o.form.set(type="service")` với selection: form nhận cả mã lẫn nhãn.
- O19-B06: kéo dòng lên rồi thả "sau" một dòng thì Odoo chèn trước dòng con trỏ đi vào. v2 nhắm dòng bên dưới khi kéo lên, dòng bên trên khi kéo xuống (`drop_row`), kiểm trên Odoo 19 cho cả ba chiều.
- O19-B07/B08: form đơn bán Odoo 19 không có `amount_untaxed`/`amount_total`; tổng nằm trong widget `tax_totals`. `expect_field` đọc hai giá trị này từ widget, preflight chấp nhận chúng khi form có `tax_totals`.
- O19-B11: `equals='posted'` so với nhãn `Posted` ra FAIL giả. Chỉ khác hoa thường so với nhãn là lỗi SCRIPT, có gợi ý nhãn đúng.
- O19-B04: lần chạy PASS mà bên kiểm tra yêu cầu viết lại không tính vào ngân sách lần chạy (trần cứng gấp đôi). Lint từ chối số chứng từ của một lượt chạy như `S00176`.
- Odoo hiện hộp lỗi "Oops! Something went wrong" khi mở action không mở được: thông báo của tool nêu nội dung hộp lỗi.

## Một cuộc hội thoại cho mỗi lượt chạy case (05/12/2026)

- Mỗi lần gọi `claude -p` / `codex exec` là một phiên mới, nên prompt sửa gửi lại toàn bộ API, context và ảnh trang: O19-B01 tốn 11 lần gọi, khoảng 1,09 triệu ký tự. v2: `host.Conversation` mở một phiên cho mỗi lượt chạy case (claude `--session-id` rồi `--resume`, codex `exec --json` lấy `thread_id` rồi `exec resume`, copilot `--session-id`). Lượt đầu gửi bản tóm tắt gồm write.md, API, context, `session.md`, luật sửa và danh sách PROBE; các lượt sau chỉ gửi kết quả mới (`oqa/run/prompts.py`). Mất phiên thì mở phiên mới với bản tóm tắt cộng lượt đó. Đã thử hai lượt thật với claude `sonnet` và codex `gpt-6.2-sol`.
- Bước lỗi chưa lưu gì (chỉ mở, điền, đọc, kiểm tra, hoặc bấm một nút không tìm thấy) thì script sửa chạy tiếp ngay ở bước đó trên cùng trình duyệt: tool đóng dialog, bỏ thay đổi chưa lưu, quay về URL lúc bước bắt đầu (`oqa/ui/rewind.py`, `nothing_saved`). Không chạy lại setup, không tạo lại bản ghi của các bước trước. Đã thử trên Odoo 19 với form chưa lưu.
- PROBE `sitemap(text)` và `screen(xmlid)` cho AI tra bản đồ Odoo thay vì đoán action và field.
- Odoo chỉ render tab đang mở: `form.set` và `expect_field` tự mở đúng tab chứa field trên form chính (`Notebook.reveal`).
- O19-B09 (05/12): khách hàng setup được dùng lại sau một lần chạy đã tạo hóa đơn, nên lần sau tìm theo tên khách ra hai dòng. v2 chỉ dùng lại bản ghi setup khi lần chạy trước chưa ghi gì trên màn hình (`wrote_on_screen`); nếu đã ghi thì trình duyệt mới nhận khóa setup mới.
- O19-B05 (05/12): AI viết `CHECK 1 [..]:` rồi các dòng gạch đầu dòng và bị từ chối vì sai định dạng. Dạng khối này giờ được chấp nhận.

## Rà log Windows `rtd` ngày 06/12/2026

- O19-B21: xác nhận thẻ trên Kanban chính không cần tên cột. Chỉ truyền `group` khi kỳ vọng chỉ định cột. Nếu có nhiều thẻ khớp, yêu cầu định danh duy nhất.
- O19-B18: xác nhận nhãn trong nhóm gợi ý tìm kiếm trước khi chọn. Sau khi chọn một gợi ý, Odoo đóng nhóm và lọc danh sách theo facet vừa thêm. Dùng `expect_search_suggestions` để chụp đúng trạng thái đã duyệt.
- O19-B12: khi có wizard, thông tin đưa cho agent ưu tiên field, nút và cây trợ năng của dialog đang hoạt động. Metadata của form phía sau có thể mô tả một model khác.
- O19-B32/B33: khi Odoo từ chối lưu, ghi tên kỹ thuật của các trường bị đánh dấu cùng thông báo trên màn hình. Bỏ các thông báo rỗng.
- O19-B40: nếu JSON phân tích bị cắt, thử lại mỗi case trong nhóm một lần với riêng nội dung case đó.
- Mỗi lần replay lưu kết quả và bằng chứng vào thư mục theo mã lượt chạy để tiến trình bị ngắt không thể đọc nhầm kết quả của replay cũ.
- B13/B18 cho thấy một check sai trên UI chỉ cho biết lượt chạy cần được xem xét. Trước khi chốt FAIL, AI đối chiếu điều kiện đầu vào, đúng thao tác và thời điểm của check với kế hoạch đã duyệt. Nếu thiếu bằng chứng, AI điều tra và sửa script trong ngân sách chạy.
- Lượt sửa mới cần nêu nguyên nhân quan sát được và đổi phần script chạy đến thao tác lỗi. Runner chặn bản sửa chỉ đổi phần sau lỗi hoặc quay lại chuỗi thao tác đã thử. Các giới hạn `max_live_runs` và `max_agent_calls` chỉ áp dụng khi workspace khai báo.
- Nếu bước đầu bắt đầu ở trang chính Odoo, khi quay lại chờ thanh điều hướng hoặc màn hình ứng dụng. Trang này có thể chưa mở một form hay danh sách.
- Quyền quản trị Invoicing trên Odoo chuẩn không đồng nghĩa với đầy đủ Accounting. Khi kiểm tra thấy profile thiếu nhóm Accounting và addon chuẩn `accountant` chưa được cài, ghi rõ thiếu module; nếu module đã cài thì đối chiếu nhóm thực tế của profile. Tùy chọn Discounts thuộc cấu hình Sales.

## Rà các lượt chạy điều phối 08–10/12/2026 (rtd, Odoo 19)

Số liệu: 11 case chạy 3 lần, kết quả đổi giữa các lần ở 6/11 case. Nguyên nhân và cách xử lý, mỗi mục đã có test.

- **Sitemap sai giá trị ban đầu của form.** `meta.screen` gọi `default_get` không kèm context của action, nên form Invoices được mô tả như bút toán (`date` hiện, `invoice_date` ẩn). 104/298 action có `default_*` trong context. Giá trị ban đầu giờ lấy từ `default_*` của action rồi `onchange` của Odoo (trường tính toán như `has_active_pricelist`), giống web client. Danh sách đó là các field không bị ẩn, gồm cả field ở tab khác.
- **Vùng khoanh bằng chứng bị cắt thành hình chữ C.** `outline` trên phần tử bị cắt bởi cha có overflow và bị phần tử kề che. Khung giờ là lớp phủ cố định trên cùng trang (`ui/screen.js`).
- **`rewind` chờ view ở trang chủ.** Sửa ở bước 1 đưa browser về `/odoo/discuss` rồi chờ view của action, nên báo "screen did not open" trước mọi lệnh (9 lần). Trang đích của app giờ chờ thanh điều hướng.
- **Guard nút ẩn phạt bản sửa đúng.** Bắt `o.observe()` ở mọi bản sửa làm B11 bị BLOCKED dù agent đã chọn đúng nút. Giờ chỉ từ chối bản sửa còn bấm lại nút ẩn.
- **Agent bịa hàm hoặc sai tham số `o.*`.** Lint đối chiếu mọi lời gọi với lớp thật và gợi ý tên gần đúng (`run/api_check.py`).
- **Field luôn ẩn (`invisible="1"`).** Odoo gửi view như vậy khi thiếu setting, group hoặc app. Preflight chặn ngay; `session env-check` báo trước lúc duyệt.
- **Bản ghi do nút trên giao diện tạo** (Reverse, wizard) tính là dữ liệu của lần chạy theo `create_uid` và thời điểm tạo; RPC vẫn chỉ ghi bản ghi của `o.setup()`.
- **Giao thức:** `print` trong script làm hỏng dòng JSON của runner; gói giao việc 86KB bị shell cắt giữa chừng (nay chia trang 24KB, case đứng trước phần API); Write từ chối ghi đè file chưa đọc nên agent gửi lại script cũ (nay mỗi lượt một file trả lời mới).
- **Model của agent:** Haiku sai định dạng và đọc nhầm context; `oqa-case` chạy Sonnet.
- **Bản sửa chỉ gửi một bước** (`STEP n` kèm khối `with o.step`) rút ngắn câu trả lời sửa lỗi.
- **File vào ra:** `o.expect_download` đọc và so nội dung .xlsx/.csv; import và export tự chụp ảnh bảng nội dung file (`o.shot_file`).
- **Replay có giao diện** chạy viewport cố định 1920×1080 nên bị cắt trên màn hình nhỏ hoặc scale Windows 125%. Nay cửa sổ phóng to và viewport đúng bằng vùng nội dung. Thu nhỏ bằng CDP làm hỏng click nên không dùng.
- **Giám sát dashboard:** chỉ confirm, stop, hint, review phát sự kiện. Mọi thao tác trên dashboard nay phát `dashboard_action`; `session watch --follow` không thoát khi phiên đã xong.
- **Còn mở:** kết luận vẫn đổi giữa các lần chạy khi agent chọn đường vòng khác nhau; thuế mặc định 15% làm lệch kỳ vọng số tiền; định dạng ngày của list ("Dec 10", "Jan 9, 2027") chưa có hàm hỗ trợ; trần 16 lượt AI cắt case gần xong (B10); replay B35 không lặp lại ổn định; lỗi "screen did not open" còn xuất hiện ở lịch (B32).

---

## Measured on 2026-12-10 (11 hardest cases of the 40-case Odoo 19 session, before → after the changes below)

Agent calls 118 → 73, script repairs 92 → 42, summed case time 5990s → 3945s. ENV cases (B02, B09, B16, B23) BLOCKED in 68–131s instead of 126–910s. Changes: API check in lint, always-hidden field preflight, `session env-check`, UI-made records count as run data, protocol stdout, paged first message, default budget 16 calls, search-by-default-suggestion, one new answer file per turn.
Process lessons seen in the run: the coordinator must re-wake a case agent when the runner sends another turn after the agent reported (`agent_stalled`); an agent that writes to a file it has not read is refused and resends the old script (fixed by one file per turn); a reviewer must read the screenshots, not only the packet.
