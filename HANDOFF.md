# Bàn giao oqa v2 (03/12/2026, 17:00 giờ Việt Nam)

Nhánh `v2` (orphan, không chung lịch sử với `main`), worktree tại `/home/doanmn/odoo-test-v2`. **Chưa commit.**
Đọc theo thứ tự: file này → [PLAN.md](PLAN.md) (thiết kế và các quyết định đã chốt) → [LESSONS.md](LESSONS.md) (bài học v1) → [CLAUDE.md](CLAUDE.md) (luật làm việc trong repo).

## 1. Tóm tắt trạng thái

| Hạng mục | Trạng thái |
|---|---|
| Khung v2 đủ luồng: workbook → AI phân tích → duyệt → chạy song song → báo cáo Excel → regression | Đã viết, đã chạy trọn trên Odoo 19 thật |
| Thư viện Odoo `oqa/ui` | Chạy được form, list, search, selection (select + menu 18/19 + radio), many2one, ngày, chụp ảnh có khung |
| Script viết tay AL08 (Release) | PASS 3/3 bước, 15–18 giây/lượt, chạy lại với dữ liệu mới vẫn PASS |
| AI tự làm trọn AL08 (phân tích, viết script, chạy) | PASS (phiên `20261203-165418-ee1e`) |
| AI tự làm AL01, AL02 (form Ticket) | BLOCKED: lỗi chung của tool, xem mục 4 |
| Unit test | 27 test đạt, không cần trình duyệt (`~/.odoo-test/venv/bin/python -m pytest`) |
| Kích thước | Lõi Python 4.066 dòng, file lớn nhất 444 dòng; dashboard 1 file HTML; test 467 dòng |
| 3 host AI | Đã gọi thật được: Claude Code 2.1.335, Codex 0.172.0 (5,8 giây), Copilot CLI 1.0.119 (11,9 giây) |
| PgAdmin | Đã port driver từ v1 (`oqa/ui/pgadmin.py`), **chưa chạy thử** trong v2 |
| Bootstrap Windows / Store Python | Đã viết `bin/oqa.cmd`, `bootstrap.py`, `oqa doctor`, **chưa thử trên Windows** |

## 2. Môi trường đang dùng để thử

- Odoo 19 `astralink_local`: `http://localhost:8081`, db `db_astralink_dev_223_v19`. Khởi động (nếu tắt):
  `cd /home/doanmn/astralink/v19 && PYTHONPATH=/home/doanmn/astralink/source_base/odoo_19 .venv/bin/python -m odoo -c odoo_v19.conf`
  (đang chạy nền từ phiên này).
- Thư mục dữ liệu v2: `~/.odoo-test-v2` (tách khỏi v1 `~/.odoo-test`). SQLite: `~/.odoo-test-v2/oqa.db`.
  Workspace `astralink_local` đã tạo, mật khẩu admin/PgAdmin được copy từ kho bí mật của v1 vào `~/.odoo-test-v2/secrets.json`.
- Python dùng khi phát triển: `~/.odoo-test/venv/bin/python` (đã có playwright, openpyxl, pytest). Chạy lệnh từ thư mục repo với `PYTHONPATH=.`.
- Workbook thử: `/home/doanmn/odoo-test/temp/astralink-itsm-ten-cases.xlsx` (AL01–AL10).
- Database Odoo 17 tạo nhầm (`oqa_v2_odoo17_test`) đã xóa cùng filestore. Người dùng chốt: chỉ tập trung Odoo 19 `astralink_local`.

## 3. Lệnh hay dùng

```sh
cd /home/doanmn/odoo-test-v2; export PYTHONPATH=.; PY=~/.odoo-test/venv/bin/python
$PY -m pytest                                                     # unit test
$PY -m oqa ws check astralink_local                               # đăng nhập RPC
$PY -m oqa sitemap build --ws astralink_local                     # ~1,4 giây, 307 action
$PY -m oqa sitemap screen --ws astralink_local nev_helpdesk.sh_helpdesk_ticket_action --fields subject
$PY -m oqa script FILE.py --ws astralink_local --case AL08 --plan plan.json   # chạy 1 script
$PY -m oqa lint FILE.py
OQA_HOST=claude $PY -m oqa run start --file WORKBOOK --ws astralink_local --cases AL01,AL02 --no-browser --yes   # trọn luồng, tự xác nhận (chỉ để thử)
$PY -m oqa dashboard --ws astralink_local                         # http://127.0.0.1:8765
```

Ví dụ script đạt trên Odoo thật: `/tmp/claude-1000/-home-doanmn-odoo-test/f373cbe8-464a-4c0e-b1d9-819632607705/scratchpad/v2/al08.py`
(thư mục tạm, có thể đã bị xóa; nội dung tương tự nằm trong `~/.odoo-test-v2/workspaces/astralink_local/sessions/20261203-165418-ee1e/cases/AL08/script.py`).

## 4. Việc còn lại, theo thứ tự ưu tiên

Người dùng yêu cầu: **không vá riêng cho AL01**, chỉ sửa phần chung vì sau này còn nhiều case khó hơn.

1. **Giữ trình duyệt và chạy tiếp từ bước lỗi** (PLAN §3 bước 3–4). Hiện `flow.run_case` chạy lại script từ đầu sau mỗi lần AI sửa
   (mỗi vòng ~15–20 giây chạy + ~15 giây AI), nên ngân sách `MAX_FIXES = 4`, tối đa 2 lần/bước nhanh cạn trên form phức tạp.
   Cách làm: một tiến trình runner sống suốt case (nhận lệnh "chạy bước n với code này" qua stdin/socket), giữ `page`, chỉ chạy lại bước lỗi.
2. **`first_choice` trả "no choice" khi ô trống không gợi ý gì** (Contact Name trên Ticket: domain tĩnh
   `[('is_company','=',False),('partner_type','=','contact')]`). Cách chung: khi danh sách trống, gõ thử tên bản ghi đầu tiên lấy qua
   RPC `name_search` với domain tĩnh của field (đã có trong metadata, trường `domain`) rồi chọn như `_pick`.
3. **Giá trị field ẩn không có trên màn hình**, nên `meta.why` không tính được điều kiện dùng field ẩn (ví dụ `case_record_type`).
   Cách chung: đọc giá trị bản ghi đang mở từ web client, hoặc gọi `onchange`/`default_get` qua RPC với giá trị đang thấy.
4. **Thử PgAdmin trong v2** với `temp/pgadmin-four-cases.xlsx` (PG01–PG04) của repo v1.
5. **Đo 10 case AL01–AL10** khi mục 1–3 xong. Mốc P2 của PLAN: case đơn giản dưới 3 phút, lệnh lỗi do tool dưới 5%.
6. Thử bootstrap trên Windows (Store Python, python.org, không có Python) và `oqa doctor --fix`.
7. Dashboard: đã chạy được API và trang (HTTP 200), **chưa thử thao tác duyệt bằng tay trên trình duyệt** (chọn case, chọn BD/testcase, sửa JSON, xác nhận).
8. Đóng gói skill/plugin cho v2 (`publish`, `repo` như v1) chưa làm. `SKILL.md` của v2 đã viết.

## 5. Khác với PLAN.md (cần biết)

- Agent **không có tool nào**: oqa đưa toàn bộ thông tin trong prompt và tự chạy mọi thứ agent viết. Nhờ vậy không cần giới hạn tool theo host,
  và Codex không cần mở mạng. `agents/host.py` dùng `claude -p --disallowedTools ...`, `codex exec -s read-only`, `copilot --deny-tool shell --deny-tool write`.
- Mỗi lần sửa chạy lại cả script (xem mục 4.1).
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

## 7. Nhờ người tiếp theo

- Commit nhánh `v2` khi người dùng đồng ý (chưa commit theo luật của repo).
- Không chạy nhiều lượt AI liên tục: mỗi lượt 2–3 case dùng khoảng 6–10 lần gọi Sonnet (người dùng đang giới hạn hạn mức tuần).
