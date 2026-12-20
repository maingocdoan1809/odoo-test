# OQA Hybrid v1 — kế hoạch triển khai

AI soạn toàn bộ kịch bản trước khi chạy. Runner thực hiện từng lệnh, giữ browser và chỉ gọi AI sửa thao tác khi gặp lỗi kỹ thuật đủ điều kiện. Mục tiêu là tiếp tục ngay tại lệnh bị vướng mà vẫn chứng minh được kết quả nghiệp vụ. Đây là thiết kế để triển khai. [Bộ testcase nghiệm thu](OQA-HYBRID-TESTCASES.md) dùng cùng mã R1–R4.

Ví dụ một step có ba lệnh Save, đọc mã báo giá, kiểm trạng thái. Nếu bộ đọc mã lỗi sau Save, Runner giữ báo giá vừa tạo, sửa cách đọc và chạy tiếp hai lệnh cuối. Nếu đã đọc đúng báo giá nhưng trạng thái khác kỳ vọng, Runner giữ bằng chứng và báo FAIL.

## R1 — Kịch bản có thể tiếp tục

AI dùng testcase gốc, sitemap và metadata để soạn danh sách lệnh. CLI hỗ trợ khảo sát màn hình chưa biết trong phiên riêng. Trước khi chạy, người duyệt xác nhận phiên bản, môi trường, profile, công ty, dữ liệu, phạm vi ghi và từng kỳ vọng gắn với hàng nguồn. Runner đóng băng các thông tin này.

- Mỗi case có phiên bản và danh sách step theo thứ tự. Mỗi lệnh có ID duy nhất ổn định trong case, step ID, thao tác, đối số có kiểu, điều kiện trước, loại hiệu ứng, hậu điều kiện và đầu ra có kiểu. Ví dụ Save trả tham chiếu bản ghi, ReadNumber nhận tham chiếu đó và trả chuỗi. Chỉ tham chiếu đầu ra đã xác nhận của lệnh trước trong cùng attempt.
- Kiểm tra trước khi chạy phải loại ID trùng, biến chưa định nghĩa, sai kiểu, thao tác ngoài danh sách cho phép và điểm kỳ vọng thiếu kiểm tra UI. Ánh xạ thao tác qua plugin/oqa/cli_commands.py và helper trong plugin/oqa/ui/. Runner tự xác định khả năng ghi, kể cả tự lưu khi rời form. Tách từng hiệu ứng thành lệnh riêng. Chặn helper có nhiều hiệu ứng không tách được trong chế độ hybrid.
- plugin/oqa/run/case.py hiện thực thi cả khối Python trong namespace chung. Giữ luồng cũ cho script tùy ý, vòng lặp và helper động. Chỉ chuyển toàn bộ case khi biểu diễn được mọi thao tác và kiểm tra. Báo rõ chế độ trước khi chạy, không tự chuyển giữa chừng.
- Bản đã sửa lưu thành revision mới để duyệt. Regression chạy từ đầu bằng attempt mới, dữ liệu riêng đã duyệt, không gọi AI. Chỉ đưa bản sửa vào thư viện sau khi regression độc lập đạt đủ kỳ vọng.

## R2 — Ghi dữ liệu và phục hồi

Mỗi lần chạy có attempt ID. Resume giữ ID, rerun tạo ID mới. Runner giữ nhật ký bền vững theo attempt, step, command, revision, lần thử và số thứ tự sự kiện. Lưu chủ chạy, thế hệ khóa, đích thao tác, dữ liệu nhận diện đã che thông tin nhạy cảm, trạng thái gửi, kết quả, đầu ra và liên kết bằng chứng.

1. Một chủ giữ quyền chạy mỗi attempt. Khi đổi chủ, tăng thế hệ khóa. Bộ gửi duy nhất kiểm tra chủ, thế hệ và cursor ngay tại điểm gửi, tuần tự hóa việc thu hồi quyền và gửi. Chặn cả chủ cũ đã qua kiểm tra sơ bộ. Lệnh cũ đang chạy vẫn phải đối soát.
2. Ghi bền ý định trước khi gửi. Nếu ghi thất bại thì dừng trước thao tác. Sau thao tác, lưu kết quả, đầu ra và cursor kế tiếp trong cùng giao dịch. Khi thiếu bằng chứng, giữ kết quả ghi và dừng ở phần thu bằng chứng. Không lặp lại Save để chụp ảnh. Khi cập nhật checkpoint, kể cả sau đối soát, giao dịch chỉ được ghi nếu chủ hiện hành, thế hệ khóa, attempt, revision, cursor, ID lệnh, lần thử và trạng thái đang chờ kết quả hoặc đang đối soát đều khớp với điều kiện đã đọc. Chỉ chủ hiện hành được xác nhận kết quả một lần. Phản hồi muộn của chủ cũ chỉ được nối vào nhật ký để đối soát, không được thay đổi trạng thái, đầu ra hay cursor.
3. Khi timeout, WRITE_OUTCOME_UNKNOWN, RECORD_FAILED hoặc khởi động lại với ý định chưa có kết quả, khóa mọi lệnh ghi của attempt. Đối chiếu nhật ký gửi, trạng thái tác vụ và UI bằng định danh duy nhất, đúng model, công ty, dữ liệu cùng hậu điều kiện. Một danh sách trống chưa đủ chứng minh chưa ghi.

| Kết quả đối soát | Quyết định |
|---|---|
| Đã áp dụng đúng một lần, nhận diện chắc chắn | Khôi phục đầu ra, lưu checkpoint rồi tiếp tục. Thiếu đầu ra bắt buộc thì BLOCKED |
| Chứng minh chưa áp dụng và không còn yêu cầu đang chạy | Cho gửi lại tối đa một lần, ghi lần thử mới. Hết lượt thì BLOCKED |
| Còn đang chạy | Chỉ theo dõi đến hạn chờ đã cấu hình, hết hạn thì BLOCKED và giữ khóa ghi |
| Không rõ, nhiều bản ghi trùng hoặc mất dấu hiệu nhận diện | BLOCKED, giữ lịch sử để người phụ trách đối soát trước mọi lần ghi tiếp theo |

Rerun cũng phải kiểm tra hiệu ứng chưa rõ của lần trước trên cùng dữ liệu. Không dùng attempt mới để vượt khóa. V1 không giả định Odoo hỗ trợ chống ghi trùng ở máy chủ.

## R3 — Tạm dừng, vá và kết nối lại

Runner chuyển từ RUNNING sang PAUSED khi gặp lỗi kỹ thuật. Đối soát R2 trước khi sửa. Với lỗi đọc tạm thời, thử lại một lần. Nếu vẫn lỗi và có thể sửa, gửi AI phần kịch bản liên quan, lỗi, snapshot và ảnh đã lọc. AI chỉ đề xuất thay đổi. Runner kiểm tra lại trước khi chạy.

- Bản vá mang attempt, revision gốc, cursor, ID lệnh và thay đổi thao tác. Chỉ cho thay cách định vị hoặc thao tác UI tương đương trên đúng đích tại lệnh chưa chạy hoặc đã chứng minh chưa có hiệu ứng. Cấm sửa lịch sử, ID, kỳ vọng, dữ liệu, quyền, bằng chứng, thêm ghi hoặc bỏ kiểm tra. Cấm Python tùy ý và RPC ghi ngoài o.setup().
- Kiểm tra lại kiểu, phụ thuộc, phạm vi duyệt và trạng thái UI. So sánh revision và cursor khi lưu nguyên tử. Từ chối bản cũ hoặc trái phép, giữ nguyên phiên bản và ghi lý do. Đề xuất tối đa hai lượt AI mỗi lệnh trong một attempt, tính cả bản bị từ chối và timeout, không đặt lại khi đổi revision. Hết lượt mà chưa giải quyết được thì BLOCKED.
- Khi chấp nhận, lưu diff và revision mới, giữ đầu ra cùng bằng chứng của phần đã chạy. Tiếp tục cùng attempt ở lệnh đủ điều kiện. Stop chặn gửi mới, đối soát lệnh đang chạy và bỏ bản vá đến muộn. Phiên dừng hiển thị STOPPED, case dở dang không được PASS.
- Studio hiện mở batch khi resume trong studio/backend/oqa_studio/oqa_gateway.py và bridge/oqa_tools.py cho ghi cả script. Thêm đường điều khiển riêng cho hybrid. Reconnect chỉ đọc sự kiện sau số cuối, loại trùng. Resume kiểm quyền và cursor. Khóa đường thay cả file khi attempt đang hoạt động.
- Mất browser thì xác thực lại DB, profile, người dùng, công ty, model, record và trạng thái bằng đọc hoặc điều hướng an toàn. Chỉ tiếp tục khi tái lập được toàn bộ điều kiện và R2 cho phép. Mất draft, modal hay sai ngữ cảnh thì BLOCKED. Không tự tạo lại dữ liệu.

## R4 — Kết quả và nghiệm thu

Runner quyết định theo từng điểm kỳ vọng gốc. PASS cần đủ bằng chứng UI, kể cả trường hợp mong đợi Odoo từ chối lưu. Sai nghiệp vụ có bằng chứng thì FAIL và đưa vào triage. Thiếu proof, thiếu tiền điều kiện hoặc chưa phân biệt được lỗi công cụ với lỗi nghiệp vụ thì BLOCKED. Giữ các bước chưa chạy ở trạng thái chưa thực hiện. Không dùng kết quả RPC làm bằng chứng thay UI.

Báo cáo nối từng kỳ vọng với actual UI, ảnh, attempt, step, command, revision thực thi và số hiệu ứng xác nhận được. Giữ cả lỗi ban đầu, lần thử, bản vá và quyết định đối soát. Hiệu ứng chưa rõ ghi là chưa xác định. Studio và báo cáo xuất phải thống nhất với nhật ký.

### Thứ tự triển khai trên Windows

1. Làm R1 và bộ thực thi giả lập. Chốt định dạng bằng các ca R1, giữ bộ test Python cũ chạy được.
2. Làm R2 trong Runner và daemon. Chạy toàn bộ ca tiêm lỗi R2 trước khi mở quyền ghi hybrid.
3. Nối R3 với Studio và AI. Kiểm tra đồng thời, dừng, kết nối lại và giới hạn sửa bằng ca R3.
4. Chạy R4 qua CLI, Runner và Studio. Nghiệm thu khi mọi ca đạt kết quả dự kiến, có ít nhất một luồng thật trên Odoo sẵn có và regression tắt AI. Theo dõi thời gian, số lần gọi AI, số lệnh lặp và số ghi trùng. Chưa đạt thì giữ hybrid tắt, bảo toàn nhật ký và xử lý các ghi chưa rõ trước khi chuyển luồng.
