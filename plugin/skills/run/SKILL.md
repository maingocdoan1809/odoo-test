---
name: run
description: Chạy các case của một session (có recipe thì chạy hybrid, chưa có thì AI tự điều khiển browser) trên Odoo thật, mở browser và màn hình lệnh trực tiếp, xử lý tạm dừng để sửa, báo kết quả và xuất report.xlsx.
argument-hint: "<session_id> [--case CASE] [--resume | --rerun | --stop]"
---

# /odoo-test:run

Đầu vào: id session (`oqa session show SESSION` để xem tình trạng). Recipe chỉ là script chuẩn bị sẵn, không bắt buộc. Case có recipe đã duyệt (hoặc đã được người dùng xác nhận trên dashboard) chạy hybrid. Case chưa có recipe thì AI tự điều khiển, xem mục "Case chưa có script". Recipe đổi sau khi duyệt thì case đó bị từ chối chạy.

## Chạy

`oqa run SESSION`. Mặc định mở cửa sổ Chromium phóng to vừa màn hình để người dùng xem, và mở một tab màn hình lệnh trực tiếp (từng lệnh với input, output, thời gian, ảnh). `--headless` tắt cửa sổ, `--parallel N` đặt số browser chạy cùng lúc (mặc định 3, `1` để chạy lần lượt), `--no-live` tắt tab xem. Lệnh có thể chạy lâu.

**Để sửa case ngay lúc vướng:** nghe dashboard trước (mục 2 của `/odoo-test:dashboard`), rồi chạy `oqa run SESSION --wait-ai` **ở nền**. Case vướng thì yêu cầu `repair` đến ngay, các case khác vẫn chạy. Không chạy `--wait-ai` ở foreground: lệnh đợi bạn, còn bạn đợi lệnh.

Trên dashboard (`/odoo-test:dashboard`) nút Chạy test làm đúng việc này, kèm ảnh trực tiếp và từng lệnh theo từng bước.

Mã thoát: 0 tất cả PASS, 10 có case FAIL, 11 có case BLOCKED hoặc bị dừng, 12 các case đã chạy đều PASS nhưng còn case bị từ chối vì recipe đổi sau khi duyệt, 20 còn case chờ AI mà không có agent nào đang nghe, hoặc còn ảnh chờ chấm.

## Chạy song song

Browser chính (có cửa sổ) nhận case theo thứ tự trong file. Các browser phụ chạy ẩn và chỉ nhận case có đủ script, không `handoff`, đồng thời không ghi dữ liệu hoặc đặt tên bản ghi bằng `{run}`. Case còn lại chạy lần lượt trên browser chính. Case vướng giữ browser của nó (tối đa 5 browser), các case khác chạy tiếp trên browser khác. Case vướng cùng một nút đợi case đầu tiên: sửa đúng thì các case sau dùng luôn, không hỏi lại. Bộ case có thay đổi cài đặt chung của Odoo thì dùng `--parallel 1`.

**Case có `data`.** Màn hình cộng số liệu cả DB thì các case chạy lần lượt trên browser chính, sau các case thường. Mỗi DB chỉ một phiên chạy một lúc, phiên sau in `Waiting for SESSION` rồi tự chạy khi tới lượt: không dừng phiên kia, không mở lượt chạy thứ hai. Case vướng thu hồi dữ liệu và nhường chỗ, sửa xong chạy lại từ đầu. Case do AI điều khiển thì dữ liệu còn nguyên trong lúc bạn thao tác. Không nạp được dữ liệu thì case BLOCKED kèm lý do. Lượt chạy bị ngắt để lại dữ liệu thì lượt sau tự dọn, hoặc `oqa workspace clean NAME`.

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

## Case vướng (yêu cầu `repair`, hoặc mã 20)

Một lệnh không tìm thấy control (đã thử lại một lần) thì case đó dừng, browser giữ nguyên màn hình, các case khác chạy tiếp. `repair/CASE.request.json` có lệnh bị vướng, lỗi, danh sách control đang hiện, ảnh, và `browser` là tên browser đang giữ màn hình đó. `browser` rỗng thì chỉ còn ảnh, case sẽ chạy lại từ đầu sau khi sửa.

1. Đọc request và ảnh. Tìm control đúng trong danh sách.
2. Ghi `repair/CASE.patch.json` dạng `{"args": {...}}` với **toàn bộ args mới** của lệnh đó. Chỉ được đổi tham số định vị: `name`, `label`, `text`, `field`, `section`, `control`, `option`, `row`, `notebook`, `path`, `action`, `model`.
   **Màn hình chưa tới đúng chỗ** (hộp thoại che, thiếu một bước mở): làm bước đó ngay trên browser đang giữ bằng `oqa browser do ... --name BROWSER`, rồi ghi `{"retry": true}`. Script thử lại đúng lệnh đó và đi tiếp. Không làm hộ chính lệnh bị vướng, vì script sẽ làm lại nó.
   Control không có vì **thiếu dữ liệu** (ví dụ list 0 dòng nên không có thanh phân trang): tạo dữ liệu bằng browser khác (`oqa browser open --headless`), rồi ghi `{"restart": true}`. Case chạy lại từ đầu, case dùng `{run}` thì có tên dữ liệu mới. Case không dùng `{run}` mà đã ghi dữ liệu thì không chạy lại kiểu này được. Chỉ dùng khi không làm bù trên màn hình đang giữ được.
   **Script sai hoặc thiếu bước** (thiếu search, thiếu mở menu, hộp thoại chưa đóng): sửa `recipes/CASE.json` của phiên, dùng `id` mới cho lệnh mới, giữ nguyên điều testcase yêu cầu. Rồi `oqa recipe approve SESSION --case CASE` và ghi `{"restart": true}`. Cùng lỗi có ở case khác chưa chạy thì sửa luôn các case đó.
3. Không được đổi giá trị, kết quả mong đợi hay thêm lệnh. Assertion không sửa được: đó là kết quả đã duyệt.
4. Có yêu cầu thì `oqa dashboard done ID`, case tự làm tiếp từ lệnh đó. Không gọi `oqa run` khi phiên đang chạy, lệnh sẽ bị từ chối. Phiên đã thoát với mã 20 và không có yêu cầu nào thì `oqa run SESSION --resume`. Patch sai bị từ chối kèm lý do ở `repair/CASE.rejected.json`. Tối đa 2 lần sửa mỗi lệnh, sau đó case BLOCKED.

Với `click` và `dialog.click`, ưu tiên sửa bằng tên kỹ thuật ổn định hoặc đúng nhãn trên màn hình. Sau khi case PASS, runner tự dùng lại cách sửa cho các case cùng phiên có cùng lỗi nếu đúng màn hình, nút cũ không có và chỉ một nút thay thế khớp. Xem sự kiện `patch-reused` trong `journal.jsonl` để biết case nguồn. Giữ nguyên recipe đã duyệt và mọi kỳ vọng, kể cả khi testcase kiểm tra chính tả của nhãn.

## Xem lại case không PASS (yêu cầu `review`)

**Trong lúc lượt đang chạy** (yêu cầu có `case`): case FAIL hoặc BLOCKED được gửi tới ngay, các case khác vẫn chạy. Script sai thì sửa cách tìm và thao tác, `oqa recipe approve SESSION --case CASE`, rồi `oqa run SESSION --case CASE --rerun`: lượt đang chạy nhận case vào luồng phụ và chạy lại ngay, không dừng và không mở lượt mới. Lệnh bị từ chối khi một bước kiểm tra hoặc thao tác ghi (bấm, Lưu, nhập) bị đổi, thêm, bỏ hay chuyển chỗ, khi giá trị nhập hoặc `data` bị đổi, khi đã chạy lại 1 lần, hoặc khi chạy lại sẽ tạo bản ghi trùng: để nguyên kết quả và nói rõ trong `--message`. Case đạt sau khi chạy lại mang trạng thái `REVIEW` (Cần duyệt), chưa phải PASS. Chỉ người dùng duyệt: trên dashboard, hoặc họ bảo bạn chạy `oqa run SESSION --accept CASE` hay `--reject CASE`. Không tự chạy hai lệnh này. Lượt chạy đợi bạn `done` mới kết thúc. Báo cáo ghi kết quả lần đầu và các lệnh đã đổi.

**Sau khi lượt đã xong** (yêu cầu không có `case`):

Script chạy lần đầu có thể sai, nên FAIL và BLOCKED chưa chắc là lỗi màn hình. Với từng case: xem ảnh và lệnh cuối, tự hỏi người test làm tay có ra kết quả đó không.

- **Màn hình sai thật**: giữ nguyên kết quả.
- **Script sai** (nhìn nhầm trang, thiếu bước, so sai chỗ): sửa `recipes/CASE.json` của phiên, `oqa recipe approve SESSION --case CASE`, `oqa run SESSION --case CASE --rerun --headless --no-live`. Không đổi kỳ vọng của testcase để được PASS.
- **Màn hình hiện chữ khác testcase**: là lỗi thật. Không sửa lệnh kiểm tra theo chữ trên màn hình.
- **`data` sai**: chỉ sửa khi nó khác điều testcase hoặc BD ghi, và nêu được ô nào. Giữ nguyên `from`, thêm nguồn cho giá trị mới.
- **Không rõ vì sao FAIL**: để nguyên FAIL và nói rõ. **Cấm sửa `data` cho vừa kỳ vọng**: case sẽ PASS mà không chứng minh gì. Tool ghi lại mọi lần sửa `data` sau FAIL, báo đỏ trong báo cáo, và bạn phải nói với người dùng đã sửa gì, vì sao.

Xong thì `oqa dashboard done ID`, báo số lỗi thật và số script đã sửa. Script sửa đúng thì chép về `analyses/ID/recipes/` để lần sau dùng.

## Troubleshoot

| Thấy gì | Nguyên nhân hay gặp | Làm gì |
|---|---|---|
| Chọn dropdown xong số liệu ra 0 | `data` tạo bản ghi trùng tên với bản ghi có sẵn | Dùng `pick` lấy bản ghi có sẵn |
| `not enough existing records` | `pick` lọc hẹp quá, hai `pick` cùng field đã mượn hết, hoặc tài khoản đang dùng ngôn ngữ khác nên tên không khớp | Xem ngôn ngữ của tài khoản trước, rồi mới bỏ bớt điều kiện |
| `real record(s) ... are where this case measures` | Có bản ghi thật trong phạm vi `none` mà tool không ẩn được: model không có `active`, hoặc quá 1.000 bản ghi | Thêm `hide`, hoặc thu hẹp `domain` cho đúng điều kiện màn hình đếm. Không xóa bản ghi thật |
| `are still in ... after they were hidden` | `hide` đổi field mà `domain` không hỏi tới | Thêm điều kiện của field đó vào `domain` |
| `oqa analyze try` ra 0 ở case có `data` | `try` không nạp `data` | Bình thường. Dữ liệu chỉ có khi `oqa run` |
| `has no right to create MODEL, and may not make a server action` | Tài khoản chính (`admin`) của workspace thiếu quyền trên model đó và không có quyền Settings | Báo người dùng cấp một trong hai quyền, rồi chạy lại case. Không đổi sang tài khoản khác |
| `its own logic changed the test data` | Code Python hoặc automation của Odoo lưu khác giá trị trong `data` | Đọc code của model. Nạp đầu vào để logic đó tự ra giá trị cần, không ép giá trị cuối. Chỉ dùng `may_differ` khi field không liên quan tới kỳ vọng |
| `test record(s) are archived, because Odoo never deletes them` | Code của dự án ghi đè `unlink`, bản ghi test bị ẩn chứ không mất | Không phải lỗi, lần sau tool dùng lại. Chỉ báo người dùng |
| `the test data changed while the case ran` | Cron, người khác, hoặc chính case đổi dữ liệu | Do case: khai báo `may_differ`, trừ field mà kỳ vọng dựa vào. Do cron hoặc người khác: chạy lại case, không chấm theo ảnh cũ |
| `test record(s) of another computer` | Máy khác cũng đang test trên DB này | Số liệu của màn hình cộng cả DB có thể lẫn. Báo người dùng, không xóa dữ liệu đó |
| Menu báo `The screen did not open` | Màn hình tự viết không có view chuẩn | Đi bằng `playwright`, đợi một phần tử của màn hình |
| Ảnh thiếu phần phải cuộn | `look` chỉ chụp một màn hình | Thêm `"full": true` |
| Ảnh loading chụp sau khi tải xong | Request về trước khi chụp | `page.route` giữ request, đọc trạng thái, rồi `continue_()` |
| Hover không ra tooltip | Điểm nằm ngoài cửa sổ | `scrollIntoView` phần tử trước khi `page.mouse.move` |

Chạy lại sau khi sửa script thì chạy từng case đã sửa (`--case CASE --rerun`). `--rerun` không có `--case` kéo theo cả case lỗi thật.

## Chấm ảnh (yêu cầu `look`)

Script chụp ảnh ở bước phải nhìn bằng mắt rồi chạy tiếp, không giữ browser. Chạy xong hết thì AI chấm một lượt:

1. `oqa run SESSION --looks` liệt kê từng bước: kỳ vọng, câu hỏi, đường dẫn ảnh.
2. Mở từng ảnh, so với kỳ vọng. Ghi `[{"case": "TC-1", "step": 3, "status": "PASS|FAIL|BLOCKED", "actual": "<ảnh cho thấy gì>"}]`. Ảnh không cho thấy điều cần biết thì `BLOCKED`, không đoán.
3. `oqa run SESSION --judge FILE`, rồi `oqa dashboard done ID`.

Case có `aside` trong request đã nhường browser (đã đủ 5 browser bị giữ, script có `cleanup`, hoặc Odoo không trả lời sau 3 lần). Sửa theo ảnh và danh sách control, hoặc mở browser riêng để xem. Case đó chạy lại từ đầu với dữ liệu mới.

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
