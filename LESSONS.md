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
