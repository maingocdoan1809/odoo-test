---
name: run
description: Chạy các case của một session (có recipe thì chạy hybrid, chưa có thì AI tự điều khiển browser) trên Odoo thật, mở browser và màn hình lệnh trực tiếp, xử lý tạm dừng để sửa, báo kết quả và xuất report.xlsx.
argument-hint: "<session_id> [--case CASE] [--resume | --rerun | --stop]"
---

# /odoo-test:run

Đầu vào: id session (`oqa session show SESSION` để xem tình trạng). Recipe chỉ là script chuẩn bị sẵn, không bắt buộc. Case có recipe đã duyệt (hoặc đã được người dùng xác nhận trên dashboard) chạy hybrid. Case chưa có recipe thì AI tự điều khiển, xem mục "Case chưa có script". Recipe đổi sau khi duyệt thì case đó bị từ chối chạy.

## Chạy

`oqa run SESSION`. Mặc định mở cửa sổ Chromium phóng to vừa màn hình để người dùng xem, và mở một tab màn hình lệnh trực tiếp (từng lệnh với input, output, thời gian, ảnh). `--headless` tắt cửa sổ, `--parallel N` đặt số browser chạy cùng lúc (mặc định 3, `1` để chạy lần lượt), `--no-live` tắt tab xem. Lệnh có thể chạy lâu, chạy ở nền nếu cần.

Trên dashboard (`/odoo-test:dashboard`) nút Chạy test làm đúng việc này, kèm ảnh trực tiếp và từng lệnh theo từng bước.

Mã thoát: 0 tất cả PASS, 10 có case FAIL, 11 có case BLOCKED hoặc bị dừng, 12 các case đã chạy đều PASS nhưng còn case bị từ chối vì recipe đổi sau khi duyệt, 20 tạm dừng (chờ sửa lệnh hoặc chờ AI điều khiển case chưa có script).

## Chạy song song

Browser chính (có cửa sổ) nhận case theo thứ tự trong file. Các browser phụ chạy ẩn và chỉ nhận case có đủ script, không `handoff`, đồng thời không ghi dữ liệu hoặc đặt tên bản ghi bằng `{run}`. Case còn lại chạy lần lượt trên browser chính. Case tạm dừng giữ browser của nó, các case khác vẫn chạy hết rồi lệnh mới thoát với mã 20. Có nhiều case tạm dừng thì sửa từng case, mỗi lần gọi `--resume`. Bộ case có thay đổi cài đặt chung của Odoo thì dùng `--parallel 1`.

## Case chưa có script (AI tự điều khiển)

Khi `repair/CASE.request.json` có `mode: drive`, AI điều khiển trình duyệt của phiên. Thiếu script thì bắt đầu từ bước đầu. Với script một phần, xem `executed`, `completed` và `remaining` rồi tiếp tục từ màn hình hiện tại. Không thực hiện lại các thao tác đã xong, kể cả phần đã nhập của bước dang dở. Nếu kết quả ghi chưa rõ, chỉ kiểm tra trạng thái trên UI, không gửi lại lệnh ghi.

1. Đọc `testcase` trong request, kèm context workspace (`oqa survey`, `oqa sitemap find`, Basic Design nếu có). Dùng đúng browser ghi ở `browser` trong request (gọi là BROWSER bên dưới), vì mỗi case chạy song song có browser riêng.
2. Làm từng step bằng `oqa browser do OP --args '{...}' --name BROWSER` (cùng thao tác như recipe), xem màn hình bằng `oqa browser snapshot`.
3. Kiểm tra một bản ghi có trên list hay không thì dùng `expect.record`, không nhìn mỗi trang 1. Tiền đề về dữ liệu chưa đạt (ví dụ cần list không quá 80 dòng) thì tự chuẩn bị trên giao diện bằng dữ liệu `AUTO_TEST_`, xong khôi phục lại. Chỉ ghi `BLOCKED` khi không chuẩn bị được.
   Ngay khi tới màn hình cần kiểm tra, để tool so kỳ vọng thay vì tự đọc rồi kết luận: `oqa browser do expect.field --args '{"name": "state", "equals": "Draft"}' --name BROWSER --case CASE --step N`. Dùng `expect.*` cho mọi kỳ vọng kiểm tra được bằng lệnh, giá trị lấy từ testcase. Tool đối chiếu bản ghi kết quả với log lệnh này: check cuối cùng sai thì step không thể PASS. Còn đang dò màn hình thì bỏ `--case` và `--step`. Chỉ khi không có lệnh phù hợp (nội dung file, hình ảnh, bố cục) mới tự đánh giá, và step đó được ghi "AI đánh giá" trong báo cáo.
4. Mỗi step PASS hoặc FAIL phải có ảnh chụp tại màn hình chứng minh: `oqa browser shot --name BROWSER`. Thiếu ảnh thì tool từ chối bản ghi.
5. Giá trị thực đọc từ màn hình, kỳ vọng lấy nguyên từ testcase, không sửa. Lệnh ghi dùng giá trị có tiền tố `AUTO_TEST_`. Không tự gửi lại lệnh ghi khi không rõ kết quả: ghi step đó `BLOCKED`.
6. Ghi file JSON `{"steps": [{"n": 1, "status": "PASS|FAIL|BLOCKED", "actual": "<đọc từ màn hình>", "shots": ["evidence/..."]}], "reason": ""}` đủ các bước trong `remaining` (nếu thiếu danh sách thì ghi mọi bước của case), rồi `oqa run SESSION --case CASE --record FILE`.
7. Với yêu cầu dashboard, sau khi ghi thành công gọi `oqa dashboard done ID`. Dashboard tự chuyển sang case tiếp theo hoặc kết thúc. Nếu chạy bằng chat, gọi lại `oqa run SESSION` và giữ `--case CASE` nếu người dùng chỉ chọn một case.

## Tạm dừng (mã 20)

Một lệnh không tìm thấy control (đã thử lại một lần) thì case dừng, browser vẫn mở. Lệnh in đường dẫn `repair/CASE.request.json`: lệnh bị vướng, lỗi, danh sách control đang hiện và ảnh.

1. Đọc request và ảnh. Tìm control đúng trong danh sách.
2. Ghi `repair/CASE.patch.json` dạng `{"args": {...}}` với **toàn bộ args mới** của lệnh đó. Chỉ được đổi tham số định vị: `name`, `label`, `text`, `field`, `section`, `control`, `option`, `row`, `notebook`, `path`, `action`, `model`.
   Control không có vì **thiếu dữ liệu** (ví dụ list 0 dòng nên không có thanh phân trang): tạo dữ liệu bằng browser khác (`oqa browser open --headless`), rồi ghi `{"restart": true}`. Case chạy lại từ đầu với cùng khóa `{run}` (`run_key` trong `run-state/CASE.json`). Case đã lưu gì đó thì không chạy lại kiểu này được.
   **Script sai hoặc thiếu bước** (thiếu search, thiếu mở menu, hộp thoại chưa đóng): sửa `recipes/CASE.json` của phiên, dùng `id` mới cho lệnh mới, giữ nguyên điều testcase yêu cầu. Rồi `oqa recipe approve SESSION --case CASE` và ghi `{"restart": true}`. Cùng lỗi có ở case khác chưa chạy thì sửa luôn các case đó.
3. Không được đổi giá trị, kết quả mong đợi hay thêm lệnh. Assertion không sửa được: đó là kết quả đã duyệt.
4. Yêu cầu đến từ dashboard thì `oqa dashboard done ID`, phiên tự chạy tiếp. Chạy bằng chat thì `oqa run SESSION --resume`. Patch sai bị từ chối kèm lý do ở `repair/CASE.rejected.json`. Tối đa 2 lần sửa mỗi lệnh, sau đó case BLOCKED.

Với `click` và `dialog.click`, ưu tiên sửa bằng tên kỹ thuật ổn định hoặc đúng nhãn trên màn hình. Sau khi case PASS, runner tự dùng lại cách sửa cho các case cùng phiên có cùng lỗi nếu đúng màn hình, nút cũ không có và chỉ một nút thay thế khớp. Xem sự kiện `patch-reused` trong `journal.jsonl` để biết case nguồn. Giữ nguyên recipe đã duyệt và mọi kỳ vọng, kể cả khi testcase kiểm tra chính tả của nhãn.

## Xem lại case không PASS (yêu cầu `review`)

Script chạy lần đầu có thể sai, nên FAIL và BLOCKED chưa chắc là lỗi màn hình. Với từng case: xem ảnh và lệnh cuối, tự hỏi người test làm tay có ra kết quả đó không.

- **Màn hình sai thật**: giữ nguyên kết quả.
- **Script sai** (nhìn nhầm trang, thiếu dữ liệu, so sai chỗ): sửa `recipes/CASE.json` của phiên, `oqa recipe approve SESSION --case CASE`, `oqa run SESSION --case CASE --rerun --headless --no-live`. Không đổi kỳ vọng của testcase để được PASS.

Xong thì `oqa dashboard done ID`, báo số lỗi thật và số script đã sửa. Script sửa đúng thì chép về `analyses/ID/recipes/` để lần sau dùng.

## Chấm ảnh (yêu cầu `look`)

Script chụp ảnh ở bước phải nhìn bằng mắt rồi chạy tiếp, không giữ browser. Chạy xong hết thì AI chấm một lượt:

1. `oqa run SESSION --looks` liệt kê từng bước: kỳ vọng, câu hỏi, đường dẫn ảnh.
2. Mở từng ảnh, so với kỳ vọng. Ghi `[{"case": "TC-1", "step": 3, "status": "PASS|FAIL|BLOCKED", "actual": "<ảnh cho thấy gì>"}]`. Ảnh không cho thấy điều cần biết thì `BLOCKED`, không đoán.
3. `oqa run SESSION --judge FILE`, rồi `oqa dashboard done ID`.

Case vướng một lệnh mà script chạy lại được thì được để sang một bên (`aside`), browser đi làm case khác. Sửa theo ảnh và danh sách control trong request, hoặc mở browser riêng để xem. Case đó chạy lại từ đầu với dữ liệu mới.

## Kết quả

- PASS cần giá trị thực đọc từ màn hình khớp kết quả mong đợi. FAIL là nghiệp vụ sai, có giá trị thực và ảnh. BLOCKED là không kiểm tra được (thiếu cài đặt, lệnh ghi không rõ kết quả).
- Lệnh không rõ kết quả (timeout, mất kết nối) không được gửi lại. Case dùng `{run}` tự làm lại từ đầu ở cuối hàng, tối đa 2 lần, rồi để sang một bên: xem ảnh, ghi `{"restart": true}` khi Odoo chạy lại bình thường. Case khác dừng ở `mode: drive`. **Kiểm tra bản ghi trên Odoo trước khi chạy lại**, vì chạy lại có thể tạo bản ghi trùng.
- Phiên bị ngắt đúng lúc đang gửi lệnh ghi (tắt máy, Ctrl+C): lần `oqa run` sau không gửi lại lệnh đó. Case đặt tên dữ liệu bằng `{run}` tự làm lại từ đầu với tên mới. Case khác tạm dừng ở `mode: drive` để AI xem màn hình rồi làm tiếp.
- Odoo từ chối lưu (hộp báo lỗi, thiếu field bắt buộc) là FAIL, không phải "không rõ kết quả". Script thiếu bước nhập thì sửa ở bước `review`.
- `oqa session show SESSION`: trạng thái từng case, step thiếu ảnh. `oqa report SESSION`: xuất `report.xlsx` (mỗi case một sheet, có ảnh). `oqa run` tự xuất khi xong.
- Chạy lại case không PASS: `oqa run SESSION --rerun` (hoặc `--case CASE --rerun`). Case đã PASS được giữ.
- Dừng giữa chừng: `oqa run SESSION --stop` (case dừng sau lệnh đang chạy).

## Báo cáo cho người dùng

Nêu từng case: trạng thái, và với FAIL thì step, giá trị mong đợi, giá trị thực, đường dẫn ảnh. Với BLOCKED nêu lý do và việc người dùng cần làm. Chỉ nói PASS khi `result.json` ghi PASS. Case có `ai_judged` thì nêu rõ step nào do AI đánh giá để người dùng xem lại ảnh. Dữ liệu đã tạo trên Odoo có tiền tố `AUTO_TEST_`, nói rõ để người dùng biết cần dọn.
