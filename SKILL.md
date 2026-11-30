---
name: odoo-test
description: Run Odoo testcase workbooks with workspace selection, per-case review, live Playwright evidence, saved replay scripts and Excel results. Use for Odoo testcase requests or /odoo-test.
hooks:
  PreToolUse:
    - matcher: "Bash|PowerShell|Write|Edit|MultiEdit|Read|Grep"
      hooks:
        - type: command
          command: "sh -c 'for P in python3 python py; do \"$P\" -c \"\" >/dev/null 2>&1 && exec \"$P\" \"${CLAUDE_PLUGIN_ROOT}/hooks/guard.py\"; done; echo \"odoo-test hook: no working python\" >&2; exit 1'"
  Stop:
    - hooks:
        - type: command
          command: "sh -c 'for P in python3 python py; do \"$P\" -c \"\" >/dev/null 2>&1 && exec \"$P\" \"${CLAUDE_PLUGIN_ROOT}/hooks/stop.py\"; done; echo \"odoo-test hook: no working python\" >&2; exit 1'"
---

# odoo-test

Use `python "<folder containing this SKILL.md>/oqa.py" <command>`, abbreviated as `oqa`. Keep the workspace and session ID from intake and pass them explicitly to worker commands.

## Ngôn ngữ

- Bước testcase, kết quả mong đợi, phân tích, câu hỏi và quan sát do AI viết: tiếng Việt.
- Text hiển thị trong Odoo: trích nguyên văn, đúng ngôn ngữ gốc của giao diện.
- Mỗi bước replay được: điền `captions.en` và `captions.ja`, ngắn gọn, tương đương hành động tiếng Việt.
- `--caption` bổ sung trên ảnh chụp: dùng Evidence caption language của workspace.
- Mỗi case phân tích có tiêu đề tiếng Việt ngắn nêu hành vi được kiểm tra, ví dụ "Chặn số lượng âm khi lưu phiếu". Giữ ID của workbook để truy vết.

## Căn cứ: BD (thiết kế) > testcase > app

- Mỗi bước phân tích ghi `oracle` = `{source: bd|testcase, ref, quote}`.
- `bd`: trích đúng đoạn BD (ref là tài liệu đã đánh dấu ok kèm mục).
- `testcase`: chỉ khi không BD nào bao phủ điểm đó; case điền `bd_searched` (đã tìm BD nào, vì sao không bao phủ).
- App sai so với BD, hoặc sai so với testcase khi không có BD, là FAIL. `oqa live end` ghi căn cứ vào lý do.
- Testcase mâu thuẫn BD: ghi `testcase_conflicts` `[{step, testcase, bd, ref}]`, bước đó chạy theo BD, người dùng được cảnh báo khi nộp phân tích và trong strategy.
- Hành vi hiện tại của app không bao giờ là căn cứ.

## Model sub-agent

Mọi sub-agent của skill dùng model nhẹ nhất của host, kể cả case phức tạp, chạy lại, sửa hoặc viết lại script, chọn và tổng kết knowledge. Chỉ định model trong tham số tạo agent. Claude Code dùng `model: haiku` và profile `odoo-test:worker` nếu đã cài plugin. Codex dùng ID Luna thấp nhất có trong schema của công cụ, với context mới nếu công cụ yêu cầu để chọn model. Copilot CLI dùng ID Haiku có trong host. Nếu host không hỗ trợ model này hoặc báo đã thay model, dừng lượt giao việc đó và báo người dùng. Xem [tham số theo host](references/agents.md#worker-model).

## Workbook run

1. `oqa run start --file <workbook> [--cases <selection>]` chạy nền. Lệnh mở workspace picker và trả về khi người dùng lưu. Dùng `--channel addin` khi gọi từ Excel. Thiếu phụ thuộc thì xem `oqa doctor`.
2. `oqa analyze --template`. Đọc `_context.sitemap` (route khả dĩ) và `_context.knowledge` (validation, điều kiện, evidence, lỗi đã biết) của từng case; kiểm tra workbook và tài liệu trích dẫn trước khi nhận một quy tắc. Mở rộng bước thành hành động và kiểm tra quan sát được trên UI (bước xác nhận trên database vẫn giữ nguyên là một bước, bằng chứng là ảnh PgAdmin), mỗi bước có mô tả `evidence` và control/vùng cần khoanh. Đọc [evidence](references/evidence.md). Thiếu hoặc mơ hồ route/quy tắc: [case retrieval](references/contract.md#case-retrieval).
3. `oqa analyze --submit <file>`. Dashboard hiện case gốc và case đã phân tích; case cần input có câu hỏi và nút bỏ qua riêng. Theo dõi bằng `oqa wait --until reviews`. Xong review thì lấy lại template, đọc feedback/references và nộp lại **trong cùng workspace/session** (không gọi `session new` giữa chừng). Sau đó `oqa connect` (đăng nhập Odoo, và PgAdmin nếu workspace có khai báo; PgAdmin không kết nối được thì dừng ngay, báo người dùng chạy `oqa init` sửa), `oqa strategy`, và `oqa wait` chờ người dùng duyệt trên dashboard.
4. Trước khi giao: `oqa preflight` liệt kê case còn thiếu tệp hoặc profile thứ hai; hỏi người dùng một lần cho cả lô rồi chạy lại. Phiên chính làm mọi việc chuẩn bị và trả lời câu hỏi của sub-agent (`SendMessage` tới `main`). Chỉ hỏi người dùng (`oqa ask`) điều thật sự cần một con người quyết (dữ liệu hoặc tệp thiếu, quyền, đánh đổi nghiệp vụ); việc kỹ thuật (selector, lượt chạy lại, sửa script) phiên chính tự giải quyết, vì một câu hỏi đang chờ làm đứng MỌI worker; hỏi nhầm thì `oqa ask --withdraw`. Khi hỏi, nói rõ câu hỏi và liên kết dashboard ngay trong cuộc trò chuyện; sub-agent chỉ làm đúng các bước của case, ghi kết quả và báo lại, không khám phá, không ghi knowledge, không tự chẩn đoán. `oqa note "…"` không kèm `--case` đến mọi worker: dùng cho bài học chung (lưu: nút “Save manually”, tìm kiếm qua `oqa tool CASE search`). Chạy `oqa dispatch --plan` để giao một sub-agent lập operation plan và giao worker thực thi theo [luồng bên dưới](#kế-hoạch-operation-và-hàng-chờ). Worker xong thì `oqa dispatch --settle CASE --agent ID` (replay script, kiểm tra kết luận có do dữ liệu sót). Script PASS mà replay lỗi: giữ nguyên kết quả live, `oqa dispatch --repair CASE` in bản giao cho một agent chỉ sửa script (không chạy lại case), rồi `--settle` lại; không sửa được mới `--settle CASE --reopen`. Người dùng tích chọn case ở dashboard (mặc định tích hết); case chưa chọn chạy tiếp được bằng dashboard hoặc `oqa run-more`, trong cùng phiên. oqa không tự chạy model nào: mọi worker và mọi việc cần model (viết lại script, sửa script, chẩn đoán) đều do sub-agent của chính host đang chạy (Claude Code, Copilot CLI...) làm. Nút trên dashboard (điều phối, giao lại, tạo lại script) chỉ ghi yêu cầu; `oqa wait` báo cho host, host giao việc cho sub-agent. Tạo lại script generic: `oqa live regenerate CASE --brief` (hoặc `all`) in bản giao cho một sub-agent; sub-agent nộp script bằng `--candidate FILE` và nhận PASS, RETRY (kèm lý do) hoặc FAIL. Công cụ không có lệnh `oqa live` (save_download, upload_csv, open_import, capture_id, goto_fixture...): `oqa tool CASE NAME --args JSON`. Case phụ thuộc chỉ chạy sau khi case tiền đề PASS. Nếu tiền đề kết thúc với kết quả khác, case phụ thuộc hiện Chưa chạy và tự được xét lại khi tiền đề mở lại. Xem [worker](references/agents.md). Khi claim của worker hết hạn, dispatch giao lại attempt đang mở cùng các bước đã ghi. Dùng `oqa live recover ID --reason <chẩn đoán>` khi cần chạy lại từ đầu. Trao đổi bằng `oqa note` / `oqa notes`.
5. Worker thực thi bằng trình duyệt: `oqa live start ID`, đọc UI thật, ghi đường đi với `oqa live act --record` và kiểm tra kết quả từng bước bằng `oqa live step`. Xem [cách lưu hành động và assertion](references/replay.md#script-chạy-lại-ngày-khác). Chụp mọi hành động và trạng thái trung gian (mở form, điền trường, nút trước khi bấm, kết quả sau khi bấm) bằng `oqa live shot --caption TEXT`. Khoanh một đích nhìn thấy, duy nhất, liên quan ảnh; kiểm tra ảnh và sửa khung sai. Phần tử vắng mặt thì khoanh view cha nhỏ nhất. Bước testcase nói "xác nhận trên database" / "chụp kết quả query PgAdmin": `oqa pgadmin shot ID --n N --sql "SELECT ..."` TRƯỚC (đây là bước kế tiếp; ảnh PgAdmin thành một phần của bước), rồi ghi bước bằng `oqa live step` (khoanh bản ghi đang hiện trên màn hình, `--actual` nói kết quả truy vấn trả về gì) (chỉ truyền SQL đọc; không tự mở PgAdmin, không hỏi mật khẩu; đọc [evidence](references/evidence.md#database-evidence-pgadmin)). Kết thúc `oqa live end ID --status <status>`.
6. Trước khi báo cáo, ghi vào `oqa note --case CASE` mọi điều trong báo cáo cuối của sub-agent mà lần chạy sau cần biết (thao tác bị từ chối và cách đã xử lý, control hành xử lạ) nếu sub-agent chưa tự ghi: bản tổng kết knowledge chỉ viết từ các ghi chú này. `oqa report` và trả đường dẫn kết quả. Nếu lệnh báo còn nợ tổng kết knowledge: `oqa knowledge digest`, giao bản in ra cho MỘT sub-agent; agent soạn nháp bằng `oqa knowledge draft --file`; nhắc người dùng sửa, chọn phạm vi từng mục và Lưu hoặc Bỏ qua ở khung "Tổng kết knowledge" trên dashboard (`oqa wait`), rồi chạy `oqa report` lại để đóng phiên. Kênh path lưu kết quả cạnh file nguồn. Nếu workbook đã đổi trước khi tạo bản sao, trả file evidence và lý do. Chạy add-in: ghi vào workbook đang mở trong Excel desktop (Windows).

Mỗi khi cần người dùng làm gì trên dashboard (duyệt, resume, trả lời, xóa dữ liệu rồi cho chạy tiếp): chạy `oqa wait` ở nền ngay, nói rõ họ cần làm gì và đưa link dashboard. Không bảo họ "nhắn em khi xong": `oqa wait` tự báo khi họ bấm. Hook mở lại tab dashboard nếu không tab nào đang mở.

## Kế hoạch operation và hàng chờ

1. Sau khi duyệt strategy, `oqa dispatch --plan` giao cho **một planner sub-agent** các case chưa có operation plan, theo thứ tự đã duyệt. Planner dùng Haiku/Luna, đọc packet và catalog, rồi nộp **từng case ngay khi xong** với `oqa planned --submit FILE --cases CASE --planner TOKEN`. Case dùng PgAdmin hoặc ngoài catalog vẫn có kế hoạch từng bước cho worker chạy trình duyệt.
2. Mỗi lần nộp hợp lệ, case vào hàng chờ ngay. Phiên chính nhận thông báo qua `oqa wait --until dispatch` hoặc tin nhắn của planner, gọi lại `oqa dispatch --plan` và giao case đầu hàng cho **một sub-agent khác**. Chạy một case tại một thời điểm để giữ đúng thứ tự và chờ case tiền đề PASS. Planner vẫn lập kế hoạch cho các case sau trong lúc worker chạy.
3. Mỗi lần worker kết thúc, chạy `oqa dispatch --settle CASE --agent ID` rồi dispatch tiếp. Nếu worker rời đi mà chưa có kết quả, trả claim và giao lại qua luồng trình duyệt. Nếu planner rời đi sớm, `oqa dispatch --release-planner TOKEN` rồi dispatch lại; kế hoạch đã nộp vẫn trong hàng chờ. Theo dõi đến lúc mọi case đã có trạng thái. Với lượt chạy theo operation, dùng `oqa planned --replay --cases CASE` nếu cần replay riêng.

Xem [định dạng operation](references/contract.md#approved-operation-plans).

## Kết luận

- FAIL: app khác kỳ vọng; cần `--control` (phần tử đã thao tác và cách xác minh đó là đúng phần tử).
- Lỗi script, selector, trình duyệt hay thiếu điều kiện tiên quyết là BLOCKED/PENDING, cần `oqa live diagnose CASE --category automation|precondition ...` trước. Không đóng case chỉ vì không thấy selector hay hết thời gian.
- Mã thông báo (ERR_xxx) nằm trong tài liệu thiết kế: so text thông báo theo ngôn ngữ UI (`oqa case context` liệt kê), không đòi mã hiện trên màn hình.
- PASS phải hiện giá trị mà kỳ vọng nêu (số lượng, ngày, nội dung), không phải nhãn lúc nào cũng có.
- Chuyển case đang chạy cho worker khác mà không mất bước hay ngân sách phục hồi: `oqa live handover CASE --reason ... [--to WORKER]`, worker mới chạy `oqa live start CASE`.

## Dữ liệu và replay (quy tắc không được bỏ)

- Mọi tên/mã bản ghi do case tạo lấy từ `oqa fixture key`. Gõ tên cố định kiểu `AUTO_TEST_x` bị từ chối; bước kế hoạch không ghi tên hay mã cố định.
- Fixture tạo qua màn hình, không bằng ORM write hay sửa DOM. Chi tiết và lệnh: [fixtures](references/fixtures.md). `fixture_name` dùng thuật ngữ nghiệp vụ ngắn; công cụ tự thêm `AUTO_TEST_` và hậu tố.
- Kế hoạch phải sống được qua lần chạy lại. Mỗi case khai báo `replay_records` (hoặc `replay_records_none_reason`). Chi tiết, tốc độ, kết quả Live/Replay: [replay](references/replay.md).
- Chạy lại script trên môi trường khác: [regression](references/regression.md).
- Dùng `$OQA_ACTION("module.action")` với XML ID đã xác minh và khóa nghiệp vụ của bản ghi khi cần. Sau khi bấm, chờ giá trị hoặc trạng thái đích trên đúng bản ghi. Đọc lại khóa fixture nếu thao tác lưu bị timeout. Khi chạy regression trên QA cho nhóm script độc lập, dùng `oqa regress --env NAME --fast --jobs 4 --summary` với workspace và danh sách case đã chọn. Với nhóm case phụ thuộc, chạy tuần tự bằng `oqa live replay all --headless --fast --reuse-browser`.

## Knowledge

Knowledge có hai phạm vi: `workspace` (chỉ Odoo này, mặc định) và `shared` (đúng với mọi Odoo, dùng chung mọi workspace; `oqa knowledge learn --scope shared`). Khi chạy, AI đọc cả hai, mục riêng workspace được ưu tiên. Người dùng xem, sửa, xóa, chuyển phạm vi ở tab Knowledge của dashboard. Knowledge chỉ lưu qua tổng kết cuối phiên (người dùng duyệt) hoặc khi AI đã xác minh một điều dùng lại được.

Trước khi lưu quy tắc hay cách xử lý đã xác minh, đọc `oqa knowledge search --screen MODEL --kind KIND`. Cùng điều kiện nghiệp vụ thì dùng lại entry cũ; `oqa knowledge learn` bổ sung fact, evidence hoặc nguồn còn thiếu. Lưu quy tắc kèm tham chiếu thiết kế hoặc xác nhận của người dùng; verdict của case hiện tại vẫn ghi trong kết quả của nó.

Public formats: [contract](references/contract.md). Odoo conventions: [Odoo reference](references/odoo.md).
