# OQA Hybrid v1 — kiểm tra trên Windows

Bản triển khai đang ở chế độ bật theo từng kịch bản. Tham chiếu [kế hoạch](OQA-HYBRID-PLAN.md) và [40 ca nghiệm thu](OQA-HYBRID-TESTCASES.md). Các mã dưới đây mô tả phần đã kiểm tra và giới hạn còn lại. Số test pytest gồm nhiều biến thể và test hồi quy nên không quy đổi thành số ca nghiệm thu.

## Kết quả nghiệm thu

**40/40 ca đạt trong phạm vi ghi ở bảng.** Lượt nghiệm thu Studio Web ngày 20/12 bổ sung bằng chứng thật cho R1-01 và R4-08. Kết quả của 38 ca còn lại lấy từ các lượt kiểm trước, gồm cả những ca dùng fixture.

Studio Web trên Windows đã kiểm tra bản recipe do Codex soạn từ testcase và metadata. Người chạy chỉnh tham chiếu đầu ra và cách kiểm trên form trước khi duyệt. R1-01 tạo báo giá nháp S00612, dùng đúng đầu ra lệnh đọc, có một lượt AI soạn và 0 lượt AI trong job chạy.

Trong R4-08, S00610 tạm dừng ở lệnh đọc mã sau Save. Codex đề xuất đổi locator thành `name`, Studio tiếp tục cùng attempt từ revision 2. Lượt hồi quy S00611 dùng recipe đã vá và có 0 lượt AI. Mỗi lượt gửi Save một lần, có một hiệu ứng đã xác nhận, và mở lại đúng một báo giá nháp qua bộ lọc Customer Reference. Studio phát sự kiện qua SSE và phát lại đúng sự kiện sau khi kết nối lại. [Đối chiếu lượt AI, Save và SSE](../temp/studio-hybrid-web-live/acceptance.json) · [Ảnh đề xuất sửa](../temp/studio-hybrid-web-live/03-attempt-A.png)

Lượt thăm dò S00609 lưu đúng một báo giá nháp, rồi FAIL vì phép kiểm sản phẩm chạy khi form đang ở tab Other Info. Sau khi đổi phép đọc sang trường `order_line`, hai lượt nghiệm thu dùng dấu mới.

Trên Windows, lượt Studio Web đạt [104 test backend](../temp/studio-hybrid-web-live/backend-final.xml), [108 test Hybrid Engine](../temp/studio-hybrid-web-live/engine.xml), 52 test frontend và build production. Các lần kiểm trước đạt [147/147 trên Python 3.12](../temp/hybrid-r408/test-review.xml) và [108/108 trên Python 3.10](../temp/hybrid-r408/py310-review.xml). Các bộ có phần trùng nhau.

### Hai báo giá trên rtd_dev

Phiên 20261220-183251-5678 chạy với trình duyệt hiển thị. Mỗi lượt dùng dấu riêng trong Customer Reference. Khi mở lại từ List bằng bộ lọc bằng chính xác, mỗi dấu trả về một dòng. ID khớp kết quả Save, mã khớp đầu ra Number, khách và sản phẩm khớp [kịch bản gốc](../temp/hybrid-r408/original.json). Cả hai báo giá vẫn là nháp. Không xác nhận đơn hoặc gửi thư.

- [Lượt A](../temp/hybrid-r408/A.json) lưu S00607, ID 628 một lần ở sự kiện 164. Sau [checkpoint](../temp/hybrid-r408/checkpoint.json), Number [tạm dừng](../temp/hybrid-r408/pause.json) ở cursor 7. [Bản vá trực tiếp](../temp/hybrid-r408/operator-patch.json) chỉ đổi locator thành name. Revision 2 giữ nguyên bảy kết quả đầu và kết thúc PASS. Xem [đối chiếu A](../temp/hybrid-r408/A-check.json), [List](../temp/hybrid-r408/A-list.png), [Form](../temp/hybrid-r408/A-form.png) và [dấu A](../temp/hybrid-r408/A-ref.png).
- [Lượt B](../temp/hybrid-r408/B.json) chạy lại từ đầu bằng kịch bản đã sửa, lưu S00608, ID 629 một lần ở sự kiện 199. [Bộ đếm](../temp/hybrid-r408/B-ai.json) ghi 0 lần gọi tại SessionWorker._turn và ba adapter trong tiến trình gateway. Xem [đối chiếu B](../temp/hybrid-r408/B-check.json), [List](../temp/hybrid-r408/B-list.png), [Form](../temp/hybrid-r408/B-form.png) và [dấu B](../temp/hybrid-r408/B-ref.png).
- Dữ liệu test khác còn trên local gồm crm.tag 1, 2 và res.partner 8990, 8991, 8992.

## Đối chiếu từng ca

PASS ghi nhận kiểm tra tự động đạt ở phạm vi nêu trong hàng. PARTIAL còn thiếu biến thể hoặc bằng chứng. BLOCKED chưa đủ điều kiện chạy. Cột bằng chứng trỏ tới tên hàm trong [test plugin](../plugin/tests/test_hybrid.py) hoặc [test worker Studio](../studio/tests/backend/test_hybrid.py). Các ca ghi trên rtd_dev dùng Odoo thật. Bằng chứng mô phỏng được ghi riêng.

| Mã | Kết quả | Bằng chứng | Đã kiểm tra và giới hạn |
|---|---|---|---|
| R1-01 | PASS | [Studio Web và lượt AI](../temp/studio-hybrid-web-live/acceptance.json), [mở lại báo giá](../temp/studio-hybrid-web-live/R1-quote-check.json) | Codex soạn một lượt qua Studio từ testcase và metadata. Người chạy chỉnh cách tham chiếu rồi duyệt bản đã lưu. Job chạy có 0 lượt AI, kiểm tra mã dùng đầu ra Read, Save một lần và lọc được đúng một báo giá nháp. |
| R1-02 | PASS | `test_preflight` | Từ chối ID trùng, tham chiếu sai, thiếu kiểm tra, sai thứ tự và thao tác ngoài danh sách. |
| R1-03 | PASS | `test_python_script_legacy_execution` | Live.run thực hiện helper và vòng lặp trong Python cũ. CLI Hybrid nhận riêng kịch bản khai báo. |
| R1-04 | PASS | `test_model_only_write_rejected` | test_model_only_write_rejected chặn line.add gộp nhiều hiệu ứng và ghi khi chỉ có tên model. Dùng line.new để mở một dòng và line.input để nhập một trường. test_line_commands_require_same_parent_and_single_field và test_embedded_line_rechecks_record_and_row kiểm đích và số thao tác trên UI giả. |
| R1-05 | PASS | test_worker_hybrid_job_events_and_export[AFTER_SAVE] | Worker Studio và gateway thật với agent và UI giả. C1 Save một lần. C2 tạm dừng, nhận propose_locator qua bridge rồi đọc ID từ C1. C3 dùng đầu ra C2 ở revision 2. Export và SSE giả lập cùng PASS. |
| R1-06 | PASS | [B.json](../temp/hybrid-r408/B.json) | Regression trên rtd_dev dùng dấu mới, ID mới, một Save và 0 lượt gọi AI trong tiến trình gateway. |
| R1-07 | PASS | [Trước gián đoạn](../temp/hybrid-r408/auto-before.json), [sau phục hồi](../temp/hybrid-r408/auto.json) | Tự lưu res.partner 8992 trên rtd_dev. Tiêm OSError sau intent Navigate. Chỉ thử lại điều hướng, một lần gửi Auto và một hiệu ứng. |
| R2-01 | PASS | `test_failed_intent_never_dispatches` | Gây lỗi ghi intent, xác nhận 0 dispatch. |
| R2-02 | PASS | `test_durable_intent_resume_before_send` | Phục hồi intent chưa gửi, chủ cũ bị từ chối, chủ mới chỉ ghi một lần. |
| R2-03 | PASS | `test_browser_owner_dispatch` | test_browser_owner_dispatch qua Owner, Browsers, Dispatcher, giả lập Odoo mất ACK rồi khởi động lại Owner. Đối soát đúng một lần ghi, không gọi lại Save. |
| R2-04 | PASS | `test_torn_subprocess` | Cắt file intent và checkpoint, mở lại bằng subprocess Windows. Kiểm thêm lỗi checksum và phục hồi bị ngắt. |
| R2-05 | PASS | `test_reconcile_after_error` | RECORD_FAILED và lỗi ảnh sau ghi qua adapter giả lập. |
| R2-06 | PASS | test_browser_owner_dispatch[late_commit] | Owner và Dispatcher thật với backend giả. Chặn commit đến sau timeout và đổi chủ. Nhả commit, đối soát PASS với một lần gửi và một hiệu ứng. |
| R2-07 | PASS | `test_browser_owner_dispatch` | test_browser_owner_dispatch nhánh unknown chặn lượt mới cả khi Owner đã khởi động lại. |
| R2-08 | PASS | `test_verified_effect_and_late_commit` | test_verified_effect_and_late_commit thử marker có sẵn, trùng và hậu điều kiện sai trên cả Save và autosave. test_uncertain_commit_never_replays kiểm thêm trạng thái mơ hồ. |
| R2-09 | PASS | `test_no_output_after_commit` | Thiếu output của Save thì BLOCKED. |
| R2-10 | PASS | `test_stale_owner_two_threads` | Hai luồng giành quyền resume, chỉ một luồng ghi. Đã thử chủ cũ gửi sau đổi quyền ở Runner. |
| R2-11 | PASS | `test_retry_before_dispatch` | Kiểm giới hạn một lần retry khi thiếu dispatch-start. |
| R2-12 | PASS | test_late | Chủ mới đối soát và lưu một checkpoint C1. Phản hồi cũ chỉ vào log. Cursor và output giữ nguyên, C2 và C3 chạy đến PASS. C1 chỉ gửi và ghi một lần. |
| R3-01 | PASS | `test_read_timeout` | Lỗi đọc tạm thời thành công ở lượt thứ hai. |
| R3-02 | PASS | `test_browser_owner_dispatch` | Qua Owner và Dispatcher với browser giả, sửa locator Save hợp lệ và gửi một lần. |
| R3-03 | PASS | `test_worker_hybrid_job_events_and_export` | Bridge từ chối attempt, revision và cursor cũ rồi nhận bản vá hợp lệ. |
| R3-04 | PASS | `test_patch_cannot_change_recipe` | Từ chối sửa nội dung ngoài locator, không dispatch. |
| R3-05 | PASS | test_two_agent_timeouts_block_command, test_two_accepted_repairs_exhaust_limit | Tiêm hai timeout tại _turn và thử hai lần đổi revision vẫn lỗi. Mỗi biến thể dừng BLOCKED sau hai lượt, không ghi. |
| R3-06 | PASS | `test_worker_hybrid_job_events_and_export` | test_worker_hybrid_job_events_and_export chạy worker, gateway và Owner với UI giả. Đọc lại luồng SSE hai lần qua SessionEvents.stream, không chạy thêm lệnh hoặc batch. Có kiểm resume giữ attempt. Chưa ngắt mạng trình duyệt thật. |
| R3-07 | PASS | `test_browser_owner_dispatch` | test_browser_owner_dispatch đổi instance, khởi động lại Owner và mở lại bản ghi bằng định danh sau đối soát. Browser và Odoo giả. |
| R3-08 | PASS | `test_lost_draft` | Kiểm tra mất trạng thái draft bằng adapter giả. |
| R3-09 | PASS | `test_wrong_context` | Kiểm DB, user, công ty, workspace, env, profile bằng adapter. |
| R3-10 | PASS | `test_worker_stop_reconciles_only` | Dừng trong khi chờ Save, Resume chỉ đối soát. Không tiến cursor. Khi có proof, export ghi đúng một hiệu ứng. Khi thiếu proof, khóa vẫn giữ. Xem thêm test_stopped_report_requires_proof. |
| R3-11 | PASS | `test_worker_hybrid_job_events_and_export` | Bridge chặn thay script đã duyệt, worker tách case Hybrid trước PREPARE và gateway loại khỏi batch. Test worker xác nhận không mở batch cho case Hybrid. |
| R3-12 | PASS | `test_two_concurrent_patches` | Hai luồng gửi patch cùng revision, chỉ lưu một patch. |
| R3-13 | PASS | test_two_wrong_click_targets[record/button] | BrowserUI giả lập hai tình huống độc lập. Đổi record cùng model hoặc chọn nút khác qua Runner.patch. Mỗi lần từ chối ghi lý do, giữ revision 1 và cursor 0. Lần hai BLOCKED, không gửi lệnh, không bấm nút. |
| R4-01 | PASS | `test_negative_proof` | Giả lập đúng thông báo từ chối lưu và bằng chứng. |
| R4-02 | PASS | `test_refusal_effects` | Thông báo khác kỳ vọng hoặc Save thành công ngoài dự kiến trả FAIL khi có proof. Lệnh chưa xác minh được giữ khóa. |
| R4-03 | PASS | `test_proof` | Thiếu proof thì BLOCKED, hiệu ứng chưa rõ tiếp tục chặn chạy lại. Xem thêm test_refusal_effects. |
| R4-04 | PASS | test_block_before_write_with_reason | BrowserUI đọc dấu trống hoặc gặp lỗi chưa phân loại từ trường giả lập. Journal và export ghi lý do BLOCKED, không gọi Dispatcher. |
| R4-05 | PASS | [Ba vòng menu](../temp/hybrid-r408/menus-brand.json) | Chờ đúng ứng dụng trước khi chọn mục con. Trên rtd_dev, CLI và Hybrid đều đạt 15/15. Sai model giả lập bị chặn trước thao tác kế tiếp. |
| R4-06 | PASS | [CLI List](../temp/hybrid-r408/cli-list-verified.json), [CLI Form](../temp/hybrid-r408/cli-form-verified.json), [Hybrid List](../temp/hybrid-r408/hybrid-list-verified.json), [Hybrid Form](../temp/hybrid-r408/hybrid-form-verified.json) | New inline crm.tag và Form res.partner trên rtd_dev. Mỗi dấu có một ID khi đọc qua RPC. Đã mở lại Form và kiểm tên trên UI. |
| R4-07 | PASS | `test_worker_hybrid_job_events_and_export` | So sánh journal, projection API, SSE và export khi lệnh đầu ghi đúng một lần, lệnh sau mất phản hồi và bước cuối chưa chạy. Kiểm cả PASS, FAIL, BLOCKED. Kho sự kiện và UI dùng dữ liệu giả. |
| R4-08 | PASS | [A](../temp/studio-hybrid-web-live/attempt-A-events.json), [B](../temp/studio-hybrid-web-live/attempt-B-events.json), [đối chiếu](../temp/studio-hybrid-web-live/acceptance.json) | Qua Studio Web thật, Codex vá locator sau Save. A tiếp tục cùng attempt và PASS ở revision 2. B chạy recipe đã vá trong attempt mới, 0 lượt AI. Hai dấu trả về đúng một báo giá mỗi dấu, có ảnh form và bằng chứng kết nối lại SSE. |

## Đường chạy hiện có

Trong Studio, chọn Hybrid ở testcase, gọi AI soạn recipe rồi kiểm tra và lưu. Nút **Duyệt và chạy** xác nhận recipe theo revision của phiên. Tab **Lệnh Hybrid** hiển thị input, output, lỗi, ảnh và diff locator theo attempt. Có thể chạy hồi quy từ một lượt Hybrid PASS với AI tắt. Luồng Python vẫn dùng bộ chạy cũ.

CLI tiếp tục dùng `oqa hybrid check recipe.json` và duyệt riêng trước khi chạy. Runner dùng dấu riêng `{attempt}.C1` để xác minh hiệu ứng của lệnh Save có ID C1. Khi chưa xác định được kết quả ghi, khóa theo DB và công ty có thể khiến case khác phải chờ. Stop/Resume qua kiểm thử worker, còn lượt trình duyệt thật xác nhận tự tiếp tục sau khi vá và phát lại SSE. Các phiên nghiệm thu thật ở trên đều có một testcase.
