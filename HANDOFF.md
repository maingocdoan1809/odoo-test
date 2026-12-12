# Bàn giao oqa v2

> **Lịch sử (03/12/2026, máy WSL).** Môi trường hiện hành là Windows, workspace `rtd`, Odoo của `C:\Users\maido\odoo-dev` (xem CLAUDE.md). `astralink_local`, cổng 8081, `~/.odoo-test-v2` trên WSL và việc chọn host bằng `OQA_HOST` không còn áp dụng. Quy trình chạy hiện hành: COORDINATOR.md và skills/odoo-test/SKILL.md.

Mã v2 nằm trên nhánh độc lập `v2`. Worktree trên máy đang thử là `/home/doanmn/odoo-test-v2`.
Đọc [CLAUDE.md](CLAUDE.md), [PLAN.md](PLAN.md) và [LESSONS.md](LESSONS.md) trước khi tiếp tục.

## 0. Tiến trình cập nhật ngày 12/12/2026 (Windows, workspace `rtd`, commit `517f885`)

- **Phiên 50 case `20261212-063534-5879` (`rtd`, Odoo 19.0 `rtd_dev`)**: `DONE` — **46/46 PASS + replay PASS**, **4/4 FAIL đối chứng** (`NEW-47`–`NEW-50`, bắt đúng sai khác kỳ vọng), **0 BLOCKED**.
  - File Excel kết quả: `temp/odoo-business-40-rtd/extracted/Odoo19-50-case-moi-benchmark.result-20261212-063534-5879.xlsx`.
- **Các lỗi common đã sửa và có unit test**:
  - `oqa/run/mailbox.py`: retry khi gặp `PermissionError` thoáng qua trên Windows lúc đọc/ghi đồng thời file `turn-*.md` / `answer-*.txt` / `done.json` (`tests/test_advisor_reviewer_runlog.py`).
  - `oqa/ui/lines.py`: trong `Lines._fill`, kiểm tra lại và điền lại các cột số (`price_unit`, `quantity`, ...) nếu `onchange` bất đồng bộ của cột trước (như `product_id`) ghi đè sau khi gõ (`tests/test_line_widgets.py`). Đã xác nhận live trên `NEW-30` (`replay: PASS`).
  - `oqa/ui/data.py`, `oqa/run/verdict_evidence.py`, `oqa/run/repair.py`, `oqa/run/context.py`, `oqa/run/lint.py`: hỗ trợ `data.create(model, vals_dict)`, nhận định dạng `VERDICT`/`CHECK` gộp cùng dòng, bổ sung case artifacts trên dashboard (`oqa/web/case_artifacts.py`) và chạy theo deadline (`oqa/run/deadline.py`, `oqa/run/dispatch.py`).
- **Kiểm thử & phát hành plugin**:
  - `python -m pytest -q` trên Windows (Python 3.12 hệ thống): **581/581 passed** (lưu ý: `~/.odoo-test-v2/venv` chưa cài `pytest`).
  - Đã merge fast-forward sang `v2`, push `origin/v2`, và cập nhật plugin cho **agy**, **Claude** (`2.3.1`), **Codex**.
- **Lưu ý môi trường**:
  - Khi chạy các case dùng addon benchmark `harness/oqa_logic_lab` (`NEW-40`–`NEW-50`, đang giữ ở local chưa commit vào plugin), cần chạy Odoo với `--addons-path` có thêm `C:\Users\maido\odoo-test\harness` vì `C:\Users\maido\odoo-dev\odoo.conf` gốc chưa khai báo đường dẫn này.
  - Quy ước độ dài module đã cập nhật: **400–600 dòng** chấp nhận được (không ép cứng 400 dòng).

## Môi trường hiện hành và Case 06

- Chạy `& "$env:USERPROFILE\.odoo-test-v2\venv\Scripts\python.exe" -m pytest` trên Windows trước. Trên máy này, người dùng chọn workspace `astralink_local` đã dùng từ v1. Windows truy cập Odoo của workspace qua `http://localhost:8081`. Cấu hình v2 hiện có trỏ vào database `db_astralink_dev_223_v19`.
- Case 06 tách bước mở màn Import khỏi bước tải tệp để xem trước. Có hỗ trợ tạo fixture XLSX từ nội dung testcase đã duyệt. Khi chạy lại, kiểm tra cả bước Test hoặc Import theo yêu cầu của case.
- Có thể chạy CLI từ Windows với `OQA_HOME` trỏ vào thư mục cấu hình v2 hiện có ở `\\wsl.localhost\Ubuntu\home\doanmn\.odoo-test-v2`.
- Kiểm tra nhanh trên Odoo thật đã PASS 3 bước bằng Python Windows. Mở Import từ Contacts, xem trước tệp XLSX rồi bấm Test và thấy “Everything seems valid.” Lượt này dùng dữ liệu mẫu để xác nhận luồng Import.
- Qua lượt kiểm tra kế tiếp trên Odoo 19, pager và nhóm Contacts, mở Import từ Kanban, hộp thoại Create Contact và lựa chọn Major Case Category trên Release đều hoạt động. Cả bộ workbook cần chạy lại trên runtime đã sửa để xác nhận kết quả.
- Worker chụp ảnh từ trang Playwright vẫn mở sau mỗi lượt và chuyển ảnh kèm snapshot cho Codex hoặc Copilot khi yêu cầu sửa hoặc chấm. Claude tiếp tục nhận snapshot có cây accessibility.
- Kết quả testcase là PASS, FAIL hoặc BLOCKED. Lỗi công cụ và thiếu dữ liệu là chẩn đoán của lượt chạy. AI phải thử sửa theo bằng chứng UI trước khi có thể kết thúc với BLOCKED vì không thực thi được.
- AI có tối đa ba lượt khám phá trên trình duyệt Playwright đang mở cho mỗi lần sửa. Mỗi lượt có thể ghép tối đa sáu thao tác và nhận kết quả từng thao tác. AI có thể xem control theo phạm vi, đọc hoặc chọn giá trị của widget, điền ô, mở tab và phân trang. Các thao tác lưu hoặc xác nhận phải đi qua script sửa. Script chạy lại phần cần kiểm chứng trước khi chốt kết quả.
- AI chốt dựa trên bằng chứng của lượt chạy. PASS cần dẫn check UI của mỗi kỳ vọng đã duyệt. FAIL cần dẫn check sai và giải thích mâu thuẫn với kỳ vọng có liên quan. Với dòng hoặc thẻ nhúng, bằng chứng ghi vị trí đã mở.
- Dashboard nhận gợi ý theo từng testcase. Gợi ý đi vào lượt AI kế tiếp. Gửi gợi ý cho case BLOCKED sẽ xếp hàng thử lại với kế hoạch đã duyệt, và lịch sử mỗi lượt vẫn được giữ.

## 1. Trạng thái ghi nhận ngày 03/12/2026

| Hạng mục | Trạng thái |
|---|---|
| Luồng workbook → phân tích → duyệt → chạy UI → Excel → replay | Đã chạy trọn trên Odoo 19 với AL08. Lượt Codex đủ 10 case đang chờ duyệt |
| Giữ trình duyệt và sửa script tại bước lỗi | Đã có trong commit `8ca4b56`. Cùng commit bổ sung cách chọn giá trị mặc định và many2one dùng chung |
| Phân tích song song | Mỗi nhóm tối đa 3 case, chạy tối đa 4 nhóm. Lỗi host ở một nhóm được ghi theo case để các nhóm khác tiếp tục |
| Dashboard | Sidebar theo phiên, tab Duyệt và Tiến độ. Có kết quả, lịch sử, bằng chứng, xuất Excel và giao diện mobile |
| `needs_info` | Nhập và lưu câu trả lời theo case. Xác nhận khi các case đã chọn đủ thông tin. Câu trả lời đi vào ngữ cảnh viết và sửa script |
| Sitemap | Cây menu, tìm toàn bộ 307 action của `astralink_local`, chọn view để xem trường, nút, bộ lọc và điều kiện. Tickets có 216 trường Form, 167 trường Danh sách và 12 trường Tìm kiếm |
| Kiểm thử | 30 unit test đạt. Đã kiểm tra dashboard trên Chromium desktop/mobile, luồng lưu câu trả lời với dữ liệu thử, sitemap trên Odoo thật và truy cập từ Windows |
| PgAdmin và bootstrap Windows | Driver PgAdmin đã có, chưa chạy PgAdmin trong v2. Launcher Windows đã viết, chưa kiểm tra cài mới trên Windows |

### Các phiên gần nhất

| Phiên | Kết quả |
|---|---|
| `20261203-172118-4962` · Codex · AL01–AL10 | Đã phân tích 10/10. `REVIEW`: AL01 `ready`, AL02–AL10 `needs_info` với 13 câu hỏi. Chưa xác nhận chạy |
| `20261203-170831-ed8d` · Claude · AL01–AL10 | 10 `BLOCKED`. AL01 chọn `case_origin_id` xong vẫn trống. AL02–AL10 gặp lỗi rule CLI `MultiEdit` |
| `20261203-170520-f6e1` · Claude · AL01, AL02 | Cả hai PASS lần đầu. Replay AL02 PASS. Replay AL01 lỗi ô `case_classification` trống sau khi chọn |
| `20261203-165418-ee1e` · Claude · AL08 | PASS từ phân tích đến chạy UI |

## 2. Môi trường WSL của phiên cũ

- Các kết quả cũ dùng Odoo 19 `astralink_local` ở `http://localhost:8081`, db `db_astralink_dev_223_v19`.
- Thư mục dữ liệu v2: `~/.odoo-test-v2` (tách khỏi v1 `~/.odoo-test`). SQLite: `~/.odoo-test-v2/oqa.db`.
  Workspace `astralink_local` và thông tin đăng nhập Odoo/PgAdmin đã được cấu hình cục bộ.
- Python dùng khi phát triển: `~/.odoo-test-v2/venv/bin/python` (đã có playwright, openpyxl, pytest). Chạy lệnh từ thư mục repo với `PYTHONPATH=.`.
- Workbook thử: `/home/doanmn/odoo-test/temp/astralink-itsm-ten-cases.xlsx` (AL01–AL10).

## 3. Lệnh tham chiếu của phiên WSL cũ

```sh
cd /home/doanmn/odoo-test-v2; export PYTHONPATH=.; PY=~/.odoo-test-v2/venv/bin/python
$PY -m pytest                                                     # unit test
$PY -m oqa ws check astralink_local                               # đăng nhập RPC
$PY -m oqa sitemap build --ws astralink_local                     # ~1,4 giây, 307 action
$PY -m oqa sitemap screen --ws astralink_local nev_helpdesk.sh_helpdesk_ticket_action --fields subject
$PY -m oqa script FILE.py --ws astralink_local --case AL08 --plan plan.json   # chạy 1 script
$PY -m oqa lint FILE.py
# oqa run start (the old way, one CLI process per call) is removed: use `oqa session ...` as SKILL.md says
OQA_HOST=codex $PY -m oqa dashboard --ws astralink_local --port 8800 --no-browser
```

Dòng đầu tạo phiên mới. Dòng sau mở dashboard cho một phiên đã lưu. Dùng cổng còn trống. Từ Windows/WSL trên máy đang thử, `8800` và `8799` đã truy cập được. Để tiếp tục phiên Codex hiện tại, mở tab Duyệt tại
`http://127.0.0.1:8800/?ws=astralink_local&session=20261203-172118-4962&tab=review`.

Script AL08 đã chạy đạt được lưu tại `~/.odoo-test-v2/workspaces/astralink_local/sessions/20261203-165418-ee1e/cases/AL08/script.py`.

## 4. Việc tồn từ phiên AL01–AL10

1. Duyệt và trả lời các câu hỏi trong phiên Codex, rồi chạy AL01–AL10 trên Odoo 19. Đo theo mốc P2 trong PLAN.
2. Điều tra lỗi many2one sau khi chọn ở AL01. Sửa trong thư viện dùng chung. Kiểm tra cả điều kiện phụ thuộc vào giá trị field ẩn như `case_record_type`.
3. Sửa cấu hình Claude CLI từ chối rule `MultiEdit` nếu cần chạy lại với Claude.
4. Xử lý cấu hình Odoo của `spreadsheet.dashboard.group`. ACL đang tham chiếu nhóm `Dashboard / Admin` số 74 đã lưu trữ, nên `get_views` dừng với `KeyError: 74`. Sitemap lấy được 11 trường khai báo trên model qua `fields_get`. Chi tiết view phụ thuộc vào cấu hình Odoo.
5. Chạy thử PgAdmin với workbook PG01–PG04 của v1, thử bootstrap sạch trên Windows, rồi đóng gói skill/plugin v2.

## 5. Khác với PLAN.md (cần biết)

- Agent **không có tool nào**: oqa đưa toàn bộ thông tin trong prompt và tự chạy mọi thứ agent viết. Nhờ vậy không cần giới hạn tool theo host,
  và Codex không cần mở mạng. `agents/host.py` dùng `claude -p --disallowedTools ...`, `codex exec -s read-only`, `copilot --deny-tool shell --deny-tool write`.
- Dashboard dùng polling 2,5 giây, chưa dùng Server-Sent Events.
- Đọc workbook: nhận diện tiêu đề cột trước (cần ít nhất 3 tiêu đề trên một dòng); nếu không, AI chỉ trả **vị trí ô**, code tự chép nội dung nguyên văn
  (`workbook.read_any`, `read_by_layout`). Người dùng yêu cầu không fix cứng theo template.
- Kết quả "ERROR" (tool chưa làm xong) được ghi là BLOCKED kèm "Automation could not finish", không bao giờ là FAIL.

## 6. Những lỗi chung đã sửa hôm nay (đều có test hoặc đã kiểm trên Odoo thật)

| Lỗi | Sửa ở |
|---|---|
| Action dùng view riêng (Ticket: view 568) nhưng tool đọc form mặc định | `meta.screen` dùng `views` / `search_view_id` của action |
| Field nằm trong group/div bị ẩn | `parse_arch` cộng dồn điều kiện `invisible` của khối cha |
| Một field hiện ở nhiều chỗ với điều kiện khác nhau | ẩn khi mọi chỗ đều ẩn (`_all`) |
| AI không biết field nào phải điền trước | `new_visible`: field hiện ngay sau New, tính từ `default_get` |
| Selection Odoo 18/19 là menu, không phải `<select>`; ô trống là `__None__` | `widgets.OPTIONS`, `_select`, `read` |
| Danh sách gợi ý vẽ lại trong lúc đọc (timeout 10 giây) | đọc một lần bằng `evaluate_all`, bấm theo chữ |
| Field phụ thuộc không nhận giá trị lấy qua RPC | `first_choice`: chọn đúng cái form đưa ra |
| Chọn xong không kiểm lại | `_confirm_choice` đọc lại giá trị sau mỗi lần chọn |
| Gán lại đúng giá trị cho field đã khóa | `_set_one` bỏ qua khi đã đúng giá trị |
| Thông báo lỗi nêu sai lý do (ẩn thay vì chỉ đọc) | `_why(name, mod)` |
| Domain của field không hiện cho AI | `parse_arch` lưu `domain`, `describe` in ra |
| Menu/breadcrumb đổi model mà tool không biết | `_sync_model` đọc từ URL |
| Ảnh chụp không thấy field được khoanh | cuộn tới field trước khi chụp |
| Chọn case `AL01` bị hiểu là ô `AL1` | `_regions` chỉ nhận vùng có `!` hoặc `:` |
| Sheet dạng dọc bị nhận nhầm là bảng | cần ít nhất 3 tiêu đề trên một dòng |

## 7. Dùng nhánh v2 trên máy khác

Clone nhánh từ cùng remote trên máy mới:

```sh
git clone --branch v2 https://github.com/maingocdoan1809/odoo-test.git odoo-test-v2
cd odoo-test-v2
./bin/oqa doctor
```

Nếu máy đích đã có clone và muốn giữ v1 trong thư mục hiện tại, chạy từ clone đó:

```sh
git fetch origin refs/heads/v2:refs/remotes/origin/v2
git worktree add --track -b v2 ../odoo-test-v2 origin/v2
```

Dùng `bin\oqa.cmd doctor` trên Windows, hoặc `./bin/oqa doctor` trên Linux/WSL. Cài và đăng nhập Codex CLI trên máy đích, cấu hình workspace trỏ tới Odoo mà máy đó truy cập được, rồi kiểm tra bằng `oqa ws check` và tạo sitemap. Đường dẫn workbook và địa chỉ `localhost:8081` ở trên thuộc máy thử hiện tại.

Git đồng bộ mã và tài liệu. Phiên đang chạy, SQLite, workbook, script sinh ra và bằng chứng nằm trong dữ liệu cục bộ. Nếu cần mang đúng phiên sang máy khác, sao lưu dữ liệu bằng cơ chế backup của SQLite và mang cả thư mục artifact đi cùng. Kiểm tra lại các đường dẫn tuyệt đối trong dữ liệu phiên và cấu hình thông tin đăng nhập riêng trên máy đích.
