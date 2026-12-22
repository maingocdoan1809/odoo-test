---
name: dashboard
description: Mở dashboard web của plugin (cổng cố định 8787) và nhận việc từ các nút trên đó - phân tích testcase, soạn recipe, sửa lệnh bị dừng. Người dùng thao tác trên trang, agent làm phần cần AI.
---

# /odoo-test:dashboard

Dashboard là cái vỏ để thao tác với plugin: tạo workspace, tải file Excel, xem phân tích, trả lời chỗ chưa rõ, bấm Run và và xem từng lệnh với ảnh trực tiếp. Phần cần AI thì trang gửi một yêu cầu vào hàng đợi và bạn, agent trong phiên này, làm nốt bằng skill tương ứng.

## 1. Mở

1. Chạy `oqa dashboard`. Lệnh bật máy chủ ở nền nếu chưa chạy rồi mở trình duyệt. Địa chỉ là `http://127.0.0.1:8787` (đổi cổng bằng biến `ODOO_TEST_DASHBOARD_PORT` chỉ khi người dùng yêu cầu).
2. Cổng 8787 đang bị chương trình khác dùng: lệnh báo lỗi rõ. Nói với người dùng chương trình nào đang chiếm (`ss -ltnp` hoặc `netstat`), không tắt hộ.
3. Chưa chạy `oqa init` thì dừng và gợi ý `/odoo-test:init`.
4. Nói với người dùng: thao tác trên trang. Giữ phiên này mở để bạn nhận việc. Góc phải trang hiện "Agent sẵn sàng" khi bạn đang nghe.

## 2. Nhận việc

Lặp lại cho đến khi người dùng bảo dừng. **Không bao giờ kết thúc lượt giữa chừng**: sau mỗi `done` hoặc `fail`, gọi `oqa dashboard next --wait 50` ngay trong cùng lượt. Khi bạn không nghe, một lần chạy test bị dừng (mục "Tạm dừng") sẽ kẹt ở "chưa có agent nhận" và case không được sửa. Trong lúc làm một yêu cầu dài, các request khác (nhất là `repair`) phải đợi, nên làm xong rồi quay lại nghe ngay.

1. `oqa dashboard next --wait 50`. Không có việc thì lệnh in `{"request": null}`: chạy lại, không cần báo người dùng.
2. Có việc thì lệnh in JSON gồm `request` (loại, tham số), `skill` và `instruction`. Làm theo `skill`, đọc đúng skill đó trước khi làm.
3. **Cho người dùng thấy bạn đang làm gì.** Trang ẩn ô nhập và hiện thanh loading cùng hai luồng bạn ghi:
   - Bước: `oqa dashboard note ID --message "Đọc sheet TC (14 case)"`. Một dòng cho mỗi mốc lớn (đọc file, đối chiếu sitemap, viết analysis, gửi analysis).
   - Suy nghĩ: `oqa dashboard note ID --kind thought --message "E5:E7 gộp ô, 3 dòng đánh số nên là 3 bước"`. Một câu ngắn về điều bạn nhận ra hoặc quyết định, ngôn ngữ của người dùng. Ghi khi có điều đáng nói, không ghi cho đủ, khoảng 3 đến 8 dòng cho một yêu cầu. Không dán dữ liệu nhạy cảm (mật khẩu, token) vào ghi chú.
4. Xong: `oqa dashboard done ID --message "<kết quả ngắn>" --result '{"analysis": "<id>"}'`. Với `analyze` thì `--result` có `analysis` để trang hiện nút "Xem phân tích"; với `start` thì `{"session": "<id>"}`. Không làm được: `oqa dashboard fail ID --message "<lý do>"`. Luôn kết thúc yêu cầu, đừng để nó treo ở "đang làm".

## 3. Từng loại yêu cầu

| Loại | Skill | Việc |
|---|---|---|
| `bd` | `/odoo-test:bd` | Workspace đã nhận tài liệu. Kiểm tra trạng thái, đọc các sheet mới hoặc thay đổi, gửi trang có dẫn nguồn, báo số màn hình và câu hỏi còn mở. |
| `analyze` | `/odoo-test:analyze` | `params.file` là file đã tải lên máy này, `params.workspace` là workspace. Chạy analyze trên file đó. Sau case đầu và sau mỗi nhóm tối đa 5 case, gửi toàn bộ case đã phân tích bằng `oqa analyze progress DRAFT --ws W --total N`. Soạn luôn script cho mọi case `ready` trước khi submit, vì người dùng bấm Run là chạy ngay. Chỉ đánh dấu xong sau khi submit thành công. Kết quả: id analysis, số case sẵn sàng, cần thông tin, bị loại. |
| `answer` | `/odoo-test:analyze` | `params.workspace`, `params.analysis`. Người dùng đã trả lời các câu hỏi và chọn case bỏ qua trên trang, gửi một lần. Đọc hết bằng `oqa analyze answers ANALYSIS --ws W` (có `answers` và `skipped`), phân tích lại một lượt: case bỏ qua có `verdict` `skip` và `skip_reason` "Người dùng bỏ qua", case đã trả lời đủ thì thành `ready` (đưa nội dung câu trả lời vào step, precondition, data, quote vẫn trích từ ô gốc), câu chưa trả lời vẫn `needs_info`. Soạn luôn script cho các case vừa thành `ready` vào `analyses/ID/recipes/`. `oqa analyze submit` cùng id rồi `done` với `--result '{"analysis": "<id>"}'`. |
| `start` | `/odoo-test:start` | `params.workspace`, `params.analysis`, và `params.session` nếu có (phiên đã mở, còn case thiếu recipe: chỉ soạn cho các case đó, không mở phiên mới). Làm theo skill start cho từng case được chọn. Lưu phần mở màn hình và nhập liệu trước, bổ sung những bước chắc chắn. Nếu `params.confirmed` là `true`, tự duyệt từng script hợp lệ, kể cả script một phần có `handoff`. Báo rõ case nào AI sẽ điều khiển từ đầu. Thiếu script không làm cả yêu cầu thất bại. |
| `repair` | `/odoo-test:run`, mục "Tạm dừng" | `params.session`, `params.case`, `params.command`. Đọc `repair/CASE.request.json`. Với `mode: drive`, AI tiếp tục trên cùng browser theo mục Case chưa có script, ghi kết quả bằng `--record`, rồi gọi `oqa dashboard done ID` để phiên tự chạy tiếp. Với lỗi định vị, chỉ viết patch định vị rồi chờ người dùng bấm Tiếp tục. |

## 4. Việc trang tự làm, không cần agent

Tạo workspace, kiểm tra kết nối, dựng sitemap, mở phiên từ analysis, chạy, dừng, tiếp tục, chạy lại, xuất báo cáo. Trang gọi thẳng các lệnh `oqa` tương ứng. Chỉ khi một lần chạy dừng để sửa thì trang mới nhờ agent.

## 5. Kiểm tra

`oqa dashboard status` cho biết trang có chạy không, có agent đang nghe không, có bao nhiêu việc chờ. Dữ liệu nằm trong `~/.odoo-test`: `requests/` là hàng đợi, `uploads/` là file đã tải lên.
