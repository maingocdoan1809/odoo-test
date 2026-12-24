# odoo-test v3

Plugin cho Claude Code, Codex và Antigravity (agy). Plugin đọc file testcase Excel, chạy test trên Odoo bằng UI thật và trả kết quả kèm ảnh bằng chứng. Mọi thứ xoay quanh CLI `oqa`. Skill chỉ là lớp mỏng gọi `oqa`.

Branch `v3` làm lại từ đầu. Code cũ nằm ở branch `studio-hybrid` và `v2`, chỉ để tham khảo (`git show studio-hybrid:<path>`), không copy nguyên khối.

Thiết kế, danh sách command và ví dụ input/output nằm ở [PLAN.md](PLAN.md). Đọc PLAN.md khi sửa code của tool. Khi chỉ chạy testcase bằng skill thì không cần đọc, mỗi file đọc thêm đều tốn context ở mọi lệnh sau.

## 1. Tool làm gì

Nhận file Excel testcase (định dạng không cố định), chạy từng case trên Odoo có sẵn, ghi PASS/FAIL/BLOCKED theo kết quả nhìn thấy trên màn hình, kèm ảnh từng bước.

Người dùng đi qua 5 skill, mỗi skill ứng với một nhóm lệnh `oqa`, hoặc làm tất cả trên dashboard (`odoo-test:dashboard`):

| Skill | Lệnh `oqa` | Việc |
|---|---|---|
| `odoo-test:init` | `oqa init` | Tạo `~/.odoo-test`, python env, thêm `oqa` vào PATH. Có rồi thì báo |
| `odoo-test:create-workspace` | `oqa workspace create` | Tạo workspace (URL, DB, login). Hai mode: `ask`, `dashboard` |
| `odoo-test:analyze` | `oqa analyze` | Đọc cả file Excel, viết lại thành `analysis.json` có cấu trúc cố định |
| `odoo-test:start <workspace>` | `oqa start` | Mở phiên test từ một analysis, soạn và duyệt recipe |
| `odoo-test:dashboard` | `oqa dashboard`, `oqa dashboard next/note/done/fail` | Mở dashboard web ở cổng 8787, nhận việc cần AI từ các nút trên trang (phân tích, soạn recipe, sửa lệnh) |
| `odoo-test:run <session_id>` | `oqa run`, `oqa report`, `oqa dashboard` | Chạy các recipe đã duyệt bằng cơ chế Hybrid, xuất báo cáo Excel, xem kết quả và ảnh |

## 2. Quy trình test

`init` → `create-workspace` → `analyze` → `start` → `run`. Chi tiết từng bước và ví dụ nằm ở PLAN.md mục 3 và 4.

- Analyze do AI đọc file, không có script parse theo mẫu. Script duy nhất là bộ đọc ô gộp để AI không đọc sai dòng. AI viết lại câu cho rõ nghĩa dựa vào BD và context của workspace, nhưng `quote` phải trích đúng chữ trong file.
- Analyze soạn luôn recipe (danh sách lệnh UI) cho case đủ thông tin. Trên dashboard người dùng chỉ trả lời chỗ chưa rõ rồi bấm Run, hệ thống đóng băng bằng digest. `start` chỉ còn dùng khi làm bằng chat.
- Run thực hiện từng lệnh, ghi journal bền vững. Mặc định chạy tối đa 3 case cùng lúc, mỗi case một browser. Case thiếu script hoặc không đặt tên dữ liệu bằng `{run}` chỉ chạy trên browser chính. Chỉ gặp lỗi kỹ thuật mới nhờ AI sửa cách thao tác: case vướng giữ nguyên browser và gọi AI ngay, các case khác chạy tiếp, sửa xong thì case đó làm tiếp từ đúng lệnh bị vướng (lý do ở `wiki/run-goi-ai-ngay.md`). Không bao giờ sửa kỳ vọng.
- Kết quả đến từ màn hình. Giá trị kỳ vọng lấy từ testcase, giá trị thực tế đọc từ UI. Dữ liệu test khai báo trong `data` của recipe đã duyệt, nạp qua RPC bằng tài khoản chính của workspace (thiếu quyền thì qua server action tạm) và thu hồi theo external_id `__oqa__`. Ngoài phần nạp và thu hồi này, RPC không ghi.

## 3. Thư mục dữ liệu `~/.odoo-test`

Mọi input và output của tool nằm trong thư mục này (đổi bằng biến `ODOO_TEST_HOME`). Không ghi vào thư mục dự án của người dùng. Không dùng AppData: Python Store trên Windows ảo hóa thư mục đó.

```
~/.odoo-test/
  config.json            phiên bản, đường dẫn plugin
  venv/                  python env của oqa
  bin/oqa, oqa.cmd       launcher, được thêm vào PATH khi init
  secrets.json           mật khẩu (quyền 600), không nằm trong workspace
  workspaces/<ws>/       workspace.json, sitemap, bd
    analyses/<id>/       source.xlsx, cells.json, analysis.json
    sessions/<sid>/      session.json, recipes, journal, evidence, result.json, report.xlsx
```

## 4. Cấu trúc repo

```
AGENTS.md  CLAUDE.md  README.md  PLAN.md  pyproject.toml  deslop.allow
.claude-plugin/  .codex-plugin/  .agents/      manifest cho từng client
plugin/
  plugin.json  bootstrap.py  bin/oqa, oqa.cmd
  skills/<tên>/SKILL.md                        (chưa viết)
  oqa/
    cli.py  home.py  errors.py  process.py  session.py  workspace.py
    commands/    mỗi nhóm lệnh một file, chỉ đọc đối số rồi gọi module khác
    testcase/    đọc Excel (ô gộp), schema và kiểm tra analysis.json
    recipe/      thao tác cho phép, kiểm tra recipe, digest, dữ liệu của case (data.py), ngày tương đối (moments.py), phân loại case (scope.py)
    run/data/    nạp và thu hồi dữ liệu qua RPC, khóa DB
    run/         engine, repair, executor, pool (chia case cho browser, gọi AI), session_run, report.xlsx
    browser/     daemon giữ browser, client, dispatch thao tác
    dashboard/   máy chủ cổng 8787 (app.py), đọc dữ liệu (readmodel.py), job và hàng đợi cho agent (jobs.py, inbox.py, helper.py), dung lượng và xóa phiên (storage.py), web/index.html đã build
    odoo/        rpc, sitemap, meta, formsim (chỉ đọc)
    ui/          thư viện thao tác Odoo (port từ bản cũ, 57 file)
  tests/         test của oqa; tests/ui/ là test của lớp ui và odoo
```

Module nhỏ, mỗi module một trách nhiệm. Chi tiết ở PLAN.md.

## Dashboard

Máy chủ Python (`plugin/oqa/dashboard/`) phục vụ một file `web/index.html` đã build và một API JSON trên `127.0.0.1:8787`. Nút nào không cần AI thì máy chủ gọi thẳng CLI `oqa` (chạy, dừng, duyệt, báo cáo). Nút cần AI ghi một yêu cầu vào `~/.odoo-test/requests/`, agent của phiên Claude, Codex hoặc agy lấy bằng `oqa dashboard next` rồi chạy skill tương ứng.

Mã nguồn giao diện: `plugin/dashboard-ui/` (React 18, TypeScript, MUI, Vite). Sửa giao diện xong phải build và commit cả `plugin/oqa/dashboard/web/index.html`, vì plugin cài từ git không có bước build.

- Dev: `cd plugin/dashboard-ui && npm ci && npm run dev` (proxy `/api` tới `oqa dashboard` đang chạy).
- Build: `npm run build` (kiểm tra kiểu rồi ghi `../oqa/dashboard/web/index.html`).
- Cổng đổi bằng `ODOO_TEST_DASHBOARD_PORT` (dùng trong test). Mặc định 8787 cố định.

## 5. Develop, build, release

Plugin không có bước build: skill là markdown, `oqa` là Python chạy trực tiếp từ `plugin/`.

Chạy test (Windows là nền tảng chính, chạy ở đây trước):

- Windows: `$env:PYTHONPATH='plugin'; & "$env:USERPROFILE\.odoo-test\venv\Scripts\python.exe" -m pytest plugin/tests`
- WSL: `PYTHONPATH=plugin ~/.odoo-test/venv/bin/python -m pytest plugin/tests`
- Kiểm tra với Odoo thật: `oqa run <session_id>` trên workspace đã có.

Release (cài từ git, không trỏ vào thư mục local):

1. Sửa version ở `plugin/plugin.json`, `.codex-plugin/plugin.json` cho khớp nhau.
2. Chạy lint và test, commit theo `[TAG] module: tóm tắt`, push `v3`.
3. Cập nhật từng client:
   - Claude: `claude plugin update odoo-test@odoo-test-marketplace`, rồi `/reload-plugins`.
   - Codex: `codex plugin marketplace upgrade odoo-test-marketplace`.
   - agy: `agy plugin install https://github.com/maingocdoan1809/odoo-test/tree/v3`.
4. Máy mới: `claude plugin marketplace add maingocdoan1809/odoo-test#v3` rồi `claude plugin install odoo-test@odoo-test-marketplace`. Codex: `codex plugin marketplace add maingocdoan1809/odoo-test --ref v3` rồi `codex plugin add odoo-test@odoo-test-marketplace`.

Lint: chạy `deslop-please --lang python --allow deslop.allow` từ gốc repo (cần `pyproject.toml` ở gốc) và sửa hết lỗi trước khi commit. Các lint: module-cycle, tangle, field-leak, shallow-module, wide-directory, long-file, time-in-test. `deslop.allow` ghi nợ cũ: hiện chỉ có `plugin/oqa/ui/` (57 file, port từ bản cũ, cần tách thành gói con). Lỗi mới vẫn fail, không thêm vào allow. Trên WSL gọi `/mnt/c/Users/doanmn/.local/bin/deslop-please.exe`.

## 6. Quy tắc

- Windows là nền tảng chính. WSL chỉ là đường vòng, không phải đích. Kiểm tra mọi thay đổi trên Windows trước.
- Odoo là bản người dùng đã cài: config `C:\Users\maido\odoo-dev\odoo.conf` (http_port 8069, Postgres 127.0.0.1:5432, data_dir `C:\Users\maido\odoo-dev\data`). Dùng các database có sẵn.
- Không tạo, clone, copy, drop hay restore database hoặc filestore. Không dựng môi trường Odoo/Docker mới. Thiếu gì thì hỏi.
- Mật khẩu chỉ nằm trong `secrets.json`, không vào log, journal, recipe hay báo cáo.
- Script và recipe không chứa CSS selector, id kỹ thuật, số action, sleep hay giá trị của một lần chạy cụ thể. Locator theo role, label, text, tên field. Ngoại lệ: lệnh `playwright`, `expect.playwright` cho màn hình tự viết được dùng CSS selector lấy từ `oqa browser map`.
- Mỗi bài học về Odoo vào code của tool kèm test, không chỉ viết vào prompt.
- Dùng CLI đang điều phối công việc để phân tích, viết và sửa recipe.
- Commit theo skill `odoo-commit-message-guidelines`, nội dung tiếng Việt.
