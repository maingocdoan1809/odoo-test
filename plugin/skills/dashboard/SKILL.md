---
name: dashboard
description: Mở dashboard web của plugin (cổng cố định 8787) và nhận việc từ các nút trên đó - phân tích testcase, soạn recipe, sửa lệnh bị dừng. Người dùng thao tác trên trang, agent làm phần cần AI.
---

# /odoo-test:dashboard

Dashboard là cái vỏ để thao tác với plugin: tạo workspace, tải file Excel, xem phân tích, trả lời chỗ chưa rõ, bấm Run và xem từng lệnh với ảnh trực tiếp. Phần cần AI thì trang gửi một yêu cầu vào hàng đợi và bạn, agent trong phiên này, làm nốt bằng skill tương ứng.

## 1. Mở

1. Chạy `oqa dashboard`. Lệnh bật máy chủ ở nền nếu chưa chạy rồi mở trình duyệt. Địa chỉ là `http://127.0.0.1:8787` (đổi cổng bằng biến `ODOO_TEST_DASHBOARD_PORT` chỉ khi người dùng yêu cầu).
2. Cổng 8787 đang bị chương trình khác dùng: lệnh báo lỗi rõ. Nói với người dùng chương trình nào đang chiếm (`ss -ltnp` hoặc `netstat`), không tắt hộ.
3. Chưa chạy `oqa init` thì dừng và gợi ý `/odoo-test:init`.
4. Nói với người dùng: thao tác trên trang. Giữ phiên này mở để bạn nhận việc. Góc phải trang hiện "Agent sẵn sàng" khi bạn đang nghe.

## 2. Nhận việc

Nghe cho đến khi người dùng bảo dừng.

**Claude Code (có công cụ Monitor): chờ ở nền.** Bật Monitor với lệnh `oqa dashboard watch`, `timeout_ms` 1800000. Lệnh báo ngay khi có yêu cầu mới, và mỗi phút tự đối chiếu lại toàn bộ trạng thái. Không có gì đổi thì im lặng. Bật xong thì kết thúc lượt bình thường, người dùng vẫn chat được. Chỉ bật một Monitor. Lệnh báo đã có agent khác đang nghe thì hỏi người dùng muốn bên nào nghe, họ chọn bạn thì thêm `--take-over`.

| Dòng nhận được | Việc |
|---|---|
| `NEW`, `STILL WAITING` | `oqa dashboard next` để nhận việc rồi làm. Đang làm dở việc khác thì làm xong mới nhận. |
| `STUCK r-...` | Yêu cầu bạn đã nhận mà lâu không báo gì. Còn làm thì ghi `note`, hỏng thì `fail`. |
| `STUCK s-...` | Phiên đứng lại mà không có yêu cầu nào. `oqa session show`, tìm nguyên nhân rồi báo người dùng. |
| `SESSION` | Phiên đổi trạng thái. Chạy xong thì báo kết quả cho người dùng. |
| `LISTENING ELSEWHERE` | Agent khác đã nhận nghe. Không bật lại, nói cho người dùng biết. |
| `DASHBOARD DOWN` | `oqa dashboard --no-browser` để bật lại, trừ khi người dùng đã bảo tắt. |

Monitor hết hạn thì bật lại ngay. Mỗi lần xong một yêu cầu, hoặc thấy không chắc mình đang ở đâu, chạy `oqa dashboard status`: lệnh liệt kê yêu cầu còn treo và phiên đang chạy hay tạm dừng. Còn việc chờ thì `oqa dashboard next` làm tiếp.

**Codex, agy, hoặc không có Monitor:** lặp `oqa dashboard next --wait 50` trong cùng lượt, không kết thúc lượt giữa chừng, kể cả sau `done` hoặc `fail`.

Cách nhận và làm một yêu cầu:

1. `oqa dashboard next`. Không có việc thì lệnh in `{"request": null}`, không cần báo người dùng.
2. Có việc thì lệnh in JSON gồm `request` (loại, tham số), `skill` và `instruction`. Làm theo `skill`, đọc đúng skill đó trước khi làm.
3. **Cho người dùng thấy bạn đang làm gì.** Trang ẩn ô nhập và hiện thanh loading cùng hai luồng bạn ghi:
   - Bước: `oqa dashboard note ID --message "Đọc sheet TC (14 case)"`. Một dòng cho mỗi mốc lớn (đọc file, đối chiếu sitemap, viết analysis, gửi analysis).
   - Suy nghĩ: `oqa dashboard note ID --kind thought --message "E5:E7 gộp ô, 3 dòng đánh số nên là 3 bước"`. Một câu ngắn về điều bạn nhận ra hoặc quyết định, ngôn ngữ của người dùng. Ghi khi có điều đáng nói, không ghi cho đủ, khoảng 3 đến 8 dòng cho một yêu cầu. Không dán dữ liệu nhạy cảm (mật khẩu, token) vào ghi chú.
   - Hai luồng này hiện trong khung chat của trang và trên card tiến độ. Làm việc không thuộc yêu cầu nào (người dùng nhờ qua chat của phiên, đang theo dõi một lần chạy) thì bỏ ID: `oqa dashboard note --kind thought --message "..."`.
4. Xong: `oqa dashboard done ID --message "<kết quả ngắn>" --result '{"analysis": "<id>"}'`. Với `analyze` thì `--result` có `analysis` để trang hiện nút "Xem phân tích"; với `start` thì `{"session": "<id>"}`. Không làm được: `oqa dashboard fail ID --message "<lý do>"`. Luôn kết thúc yêu cầu, đừng để nó treo ở "đang làm".

## 3. Từng loại yêu cầu

| Loại | Skill | Việc |
|---|---|---|
| `bd` | `/odoo-test:bd` | Workspace đã nhận tài liệu. Kiểm tra trạng thái, đọc các sheet mới hoặc thay đổi, gửi trang có dẫn nguồn, báo số màn hình và câu hỏi còn mở. |
| `analyze` | `/odoo-test:analyze` | `params.file` là file đã tải lên máy này, `params.workspace` là workspace. Chạy analyze trên file đó. Sau case đầu và sau mỗi nhóm tối đa 5 case, gửi toàn bộ case đã phân tích bằng `oqa analyze progress DRAFT --ws W --total N`. Soạn luôn script cho mọi case `ready` trước khi submit, vì người dùng bấm Run là chạy ngay. Chỉ đánh dấu xong sau khi submit thành công. Kết quả: id analysis, số case sẵn sàng, cần thông tin, bị loại. |
| `answer` | `/odoo-test:analyze` | `params.workspace`, `params.analysis`. Người dùng đã trả lời các câu hỏi và chọn case bỏ qua trên trang, gửi một lần. Đọc hết bằng `oqa analyze answers ANALYSIS --ws W` (có `answers` và `skipped`), phân tích lại một lượt: case bỏ qua có `verdict` `skip` và `skip_reason` "Người dùng bỏ qua", case đã trả lời đủ thì thành `ready` (đưa nội dung câu trả lời vào step, precondition, data, quote vẫn trích từ ô gốc), câu chưa trả lời vẫn `needs_info`. Soạn luôn script cho các case vừa thành `ready` vào `analyses/ID/recipes/`. `oqa analyze submit` cùng id rồi `done` với `--result '{"analysis": "<id>"}'`. |
| `start` | `/odoo-test:start` | `params.workspace`, `params.analysis`, và `params.session` nếu có (phiên đã mở, còn case thiếu recipe: chỉ soạn cho các case đó, không mở phiên mới). Làm theo skill start cho từng case được chọn. Lưu phần mở màn hình và nhập liệu trước, bổ sung những bước chắc chắn. Nếu `params.confirmed` là `true`, tự duyệt từng script hợp lệ, kể cả script một phần có `handoff`. Báo rõ case nào AI sẽ điều khiển từ đầu. Thiếu script không làm cả yêu cầu thất bại. |
| `repair` | `/odoo-test:run`, mục "Case vướng" | `params.session`, `params.case`, `params.command`. Đọc `repair/CASE.request.json`. Với `mode: drive`, AI tiếp tục trên cùng browser theo mục Case chưa có script, ghi kết quả bằng `--record`, rồi gọi `oqa dashboard done ID` để phiên tự chạy tiếp. Với lỗi định vị, chỉ viết `repair/CASE.patch.json` rồi gọi `oqa dashboard done ID`. Yêu cầu đến ngay lúc case vướng, các case khác vẫn đang chạy: làm liền, không đợi phiên xong, không gọi `oqa run`. Cả hai trường hợp case **tự chạy tiếp**, không bảo người dùng bấm Tiếp tục. Không sửa được thì `oqa dashboard fail ID --message "<lý do>"`: case thành BLOCKED và phiên chạy sang case khác. Người dùng đã bấm Dừng thì phiên giữ nguyên. |
| `look` | `/odoo-test:run`, mục "Chấm ảnh" | `params.session`. Script đã chạy xong hết. Xem cả loạt ảnh, ghi kết quả bằng `--judge`, rồi `done`. |
| `chat` | không cần skill riêng | Người dùng nhắn từ khung chat của trang. `params.text` là tin nhắn, `params.about` là màn hình đang xem. Coi như họ gõ trong phiên này: trả lời hoặc làm việc được nhờ, việc nào bình thường phải hỏi thì vẫn hỏi. Câu trả lời nằm ở `oqa dashboard done ID --message "<trả lời>"`. |
| `review` | `/odoo-test:run`, mục "Xem lại case không PASS" | `params.session`. Phiên đã chạy xong. Phân loại từng FAIL, BLOCKED là lỗi màn hình hay lỗi script, sửa script sai rồi chạy lại. |

## 4. Việc trang tự làm, không cần agent

Tạo workspace, kiểm tra kết nối, dựng sitemap, mở phiên từ analysis, chạy, dừng, tiếp tục, chạy lại, xuất báo cáo, xem dung lượng và xóa phiên (nút Dung lượng ở trang chủ). Không tự xóa phiên thay người dùng khi họ chưa yêu cầu. Trang gọi thẳng các lệnh `oqa` tương ứng. Chỉ khi một case vướng thì trang mới nhờ agent.

## 5. Kiểm tra

`oqa dashboard status` cho biết trang có chạy không, có agent đang nghe không, có bao nhiêu việc chờ. Dữ liệu nằm trong `~/.odoo-test`: `requests/` là hàng đợi, `uploads/` là file đã tải lên.
