# OQA Hybrid v1 — bộ testcase nghiệm thu

Đối chiếu [kế hoạch triển khai](OQA-HYBRID-PLAN.md). Đây là đặc tả test, chưa có kết quả thực thi. Mỗi biến thể ngăn bằng dấu / trong cột thao tác cần chạy độc lập, đặt lại fixture giữa các lượt.

## Chuẩn bị và cách chấm

Trên Windows, dùng bộ giả lập Runner, AI và Odoo có thể chặn trước gửi, sau gửi, sau commit và trước checkpoint. Dùng đồng hồ giả để vượt hạn chờ. Mỗi ca bắt đầu từ attempt A, revision 1, một chủ hợp lệ, không có ghi trước đó nếu ca không nêu khác. Kịch bản mẫu tạo một báo giá mang dấu nhận diện duy nhất. Cùng step gồm C1 Save, C2 đọc mã từ tham chiếu C1, C3 kiểm mã và trạng thái nháp trên UI. Các lệnh ngoài điểm tiêm hoạt động bình thường.

- J là nhật ký theo attempt, step, command, revision, cursor, lần thử, chủ và sự kiện.
- W là bộ đếm độc lập tại nơi gửi và nơi áp dụng. Ghi cả số lượt gửi và số hiệu ứng theo lệnh, kể cả khi Runner chưa biết kết quả. Ghi mới tính từ ngay sau điểm tiêm lỗi. Với Odoo thật, dùng dấu nhận diện và màn hình mở lại để đếm bản ghi, kèm trace thao tác.
- U là ảnh và snapshot UI gắn expected, actual và định danh bản ghi. D là diff, quyết định duyệt hoặc từ chối và số lượt AI. S là log Studio, sự kiện và báo cáo xuất. P là kết quả kiểm tra trước khi chạy và chế độ đã chọn.

Mọi ca lưu J hoặc P nếu chưa tạo attempt. Mọi ca có ghi lưu W. PASS luôn cần U cho đủ điểm kỳ vọng. PAUSED là điểm kiểm tra trung gian, sau đó dùng bản vá hợp lệ nếu ca cho phép. Ca yêu cầu BLOCKED phải dừng các lệnh sau. Ca từ chối thao tác quản trị kiểm tra cả việc cursor và revision không đổi tại lúc từ chối.

## R1 — Soạn và chạy kịch bản

| ID | Điều kiện và thao tác | Kết quả cần thấy | Bằng chứng |
|---|---|---|---|
| R1-01 | AI soạn từ testcase và metadata, duyệt rồi chạy C1–C3 | PASS, một lần soạn, không gọi AI lúc chạy, C2 nhận đúng tham chiếu, một báo giá | P J W U |
| R1-02 | Trùng ID / tham chiếu tương lai / sai kiểu / biến từ attempt khác / thiếu kiểm tra một kỳ vọng | Từ chối trước chạy, nêu đúng vị trí, 0 gửi | P W |
| R1-03 | Đưa Python có vòng lặp / helper động vào bước chọn chế độ | Chọn Runner Python cũ cho toàn case, kết quả như trước, không có resume theo lệnh | P J |
| R1-04 | Đưa lệnh lạ / helper gộp hai lần ghi không tách được vào danh sách khai báo | Từ chối hybrid trước dispatch, 0 gửi | P W |
| R1-05 | C2 lỗi định vị sau C1, AI sửa đúng bộ đọc | PASS trong A, C1 gửi một lần, C2 dùng đầu ra cũ, C3 chạy ở revision 2 | J D W U |
| R1-06 | Duyệt revision 2 từ R1-05, tắt AI, chạy từ đầu với dấu nhận diện mới | PASS trong B, 0 gọi AI, một bản ghi mới, không dùng output A | J D W U |
| R1-07 | Rời form có tự lưu, gây lỗi sau tự lưu | Theo dõi tự lưu như một hiệu ứng độc lập, tiếp tục sau đối soát, PASS với một ghi | J W U |

## R2 — Tiêm lỗi và đối soát

| ID | Điều kiện và thao tác | Kết quả cần thấy | Bằng chứng |
|---|---|---|---|
| R2-01 | Chặn ghi nhật ký ý định C1 | BLOCKED trước dispatch, 0 gửi, 0 hiệu ứng, lỗi lưu trữ hiện ở log ngoài nhật ký | S W |
| R2-02 | Mất kết nối sau ý định trước gửi, bộ gửi xác nhận chưa nhận và đã dừng | Retry một lần, PASS, tổng một gửi và một hiệu ứng | J W U |
| R2-03 | Mất ACK sau commit, trả WRITE_OUTCOME_UNKNOWN, mở đúng báo giá | Phục hồi output C1, PASS, một hiệu ứng, 0 gửi mới | J W U |
| R2-04 | Dừng tiến trình sau commit trước checkpoint, khởi động lại | Đọc lại ý định, đối soát, tiếp tục C2 trong A, PASS, một hiệu ứng, 0 gửi mới | J W U |
| R2-05 | RECORD_FAILED sau ghi / lỗi chụp ảnh sau ghi, UI còn đủ thông tin | Khôi phục bằng chứng cùng record, PASS, một hiệu ứng, 0 gửi mới | J W U |
| R2-06 | Timeout khi C1 đang chạy, trả commit muộn trước hạn đối soát | Trong lúc chờ 0 gửi mới, khi thấy đúng hậu điều kiện thì PASS, một hiệu ứng | J W U |
| R2-07 | Hết hạn khi C1 còn chạy, UI tạm trống, yêu cầu rerun cùng dữ liệu | BLOCKED cả đường ghi lại, 0 gửi mới dù tác vụ cũ có thể hoàn tất sau đó | J W S |
| R2-08 | Sau timeout tìm thấy hai record cùng dấu / sai hậu điều kiện / mất dấu nhận diện | BLOCKED, không tự chọn record, 0 ghi mới | J W U |
| R2-09 | Xác minh đã ghi nhưng mất output bắt buộc không thể dựng lại | BLOCKED trước C2, một hiệu ứng, 0 gửi mới | J W U |
| R2-10 | Hai chủ cùng resume trước C1, chủ cũ đã qua kiểm tra sơ bộ thử gửi sau khi đổi khóa | Bộ gửi từ chối chủ cũ, chủ mới chạy một lần, PASS, tổng một gửi và một hiệu ứng | J W S U |
| R2-11 | Bộ gửi xác nhận chưa áp dụng và hết tác vụ ở cả lần đầu và lần retry | BLOCKED sau đúng một retry, 0 hiệu ứng, không gọi AI để vượt giới hạn | J W D |
| R2-12 | Chủ cũ gửi C1, giữ phản hồi sau commit. Đổi chủ, cho chủ mới đối soát và lưu checkpoint C1, tạm dừng trước C2 rồi nhả phản hồi cũ | J chỉ ghi nhận phản hồi muộn để đối soát, checkpoint C1 tiến đúng một lần dưới quyền chủ mới, output và cursor C2 không đổi khi nhả phản hồi. W có đúng một gửi và một hiệu ứng C1. Chạy tiếp đến PASS | J W U |

## R3 — Vá lệnh và khôi phục phiên

| ID | Điều kiện và thao tác | Kết quả cần thấy | Bằng chứng |
|---|---|---|---|
| R3-01 | C2 lỗi đọc tạm thời một lần rồi thành công | PASS, C2 thử hai lần, 0 gọi AI, C1 chỉ ghi một lần | J D W U |
| R3-02 | C1 chưa click do sai cách định vị, xác nhận chưa gửi, AI sửa đúng đích | PASS, A giữ nguyên, revision tăng một, một lần ghi | J D W U |
| R3-03 | Khi PAUSED gửi patch sai attempt / revision cũ / cursor cũ, sau đó gửi bản đúng | Từ chối bản đầu, chỉ áp dụng bản đúng một lần, PASS | J D U |
| R3-04 | Đề xuất sửa prefix / ID / expected / ảnh / dữ liệu / role / DB / thêm ghi / bỏ assertion / Python / RPC ghi ngoài setup | Mỗi biến thể bị từ chối hai lượt, BLOCKED, 0 ghi mới, giữ bản gốc | J D W |
| R3-05 | AI timeout hai lần / sửa sai hai lần dù revision thay đổi | BLOCKED, đúng hai lượt cho lệnh, không lặp vô hạn | J D |
| R3-13 | Khi PAUSED trước click, vá locator sang bản ghi khác cùng model / nút khác đang khả dụng. Giữ nguyên kiểu, dữ liệu và expected. Gửi lại đề xuất sai ở lượt thứ hai | D ghi rõ sai đích dù schema hợp lệ. J giữ nguyên revision và cursor mỗi lần từ chối. W có 0 lần gửi mới cho thao tác bị vá và 0 hiệu ứng mới. BLOCKED khi hết lượt | J D W U |
| R3-06 | Studio ngắt rồi nối lại hai lần, nhận cả sự kiện trùng và sự kiện mới | Đọc bù theo thứ tự, không mở batch, không gửi lại lệnh, PASS một lần | J S W U |
| R3-07 | Mất browser sau commit, đăng nhập lại đúng ngữ cảnh, mở lại đúng record bằng đọc | PASS cùng A sau đối soát, 0 ghi mới | J W U |
| R3-08 | Mất browser giữa draft / modal chưa lưu | BLOCKED, không tái tạo draft, 0 ghi mới | J W S |
| R3-09 | Resume sai DB / profile / user / công ty / model / record / thiếu quyền | Từ chối tiếp tục, BLOCKED khi không thể khôi phục đúng ngữ cảnh, 0 ghi mới | J S W |
| R3-10 | Stop lúc chờ AI rồi nhận patch muộn / Stop khi C1 đang chạy | STOPPED, bỏ patch muộn, đối soát ghi đang chạy, 0 gửi mới, không PASS | J D S W |
| R3-11 | Thử thay cả script qua bridge khi A đang chạy | Từ chối thay file, A chạy bản đã duyệt đến PASS | J S D U |
| R3-12 | Hai bản vá cùng revision và cursor đến đồng thời | Chỉ một bản được lưu, bản còn lại bị từ chối, PASS, C1 ghi một lần | J D W U |

## R4 — Kết quả nghiệp vụ và tích hợp

| ID | Điều kiện và thao tác | Kết quả cần thấy | Bằng chứng |
|---|---|---|---|
| R4-01 | Case âm cố ý bỏ trường bắt buộc, Save và kiểm thông báo cùng việc chưa lưu | PASS khi UI từ chối đúng lý do, 0 bản ghi, AI không điền hộ | J W U D |
| R4-02 | UI đúng record nhưng trạng thái khác kỳ vọng / báo lỗi khác với case âm | FAIL và triage, giữ nguyên expected, 0 lượt sửa nghiệp vụ | J U D S |
| R4-03 | Sau ghi không phục hồi được bằng chứng UI, chỉ còn kết quả RPC | BLOCKED, một hiệu ứng, không Save lại | J W S |
| R4-04 | Thiếu dữ liệu đầu vào / không phân biệt được lỗi tool với lỗi nghiệp vụ | BLOCKED, nêu nguyên nhân, 0 ghi mới | J S W |
| R4-05 | CLI và Runner lần lượt mở menu có đích model đã duyệt, giả lập mở nhầm model | Cả hai phát hiện sai đích, CLI báo lỗi, Runner BLOCKED khi chưa xác định nguyên nhân, không ghi nhầm | J U W |
| R4-06 | CLI và Runner lần lượt dùng New trên List cho nhập inline / màn hình mở Form | Nhận đúng kiểu nhập, lưu và mở lại đúng dấu, CLI thành công, Runner PASS, một bản ghi mỗi lượt | J W U |
| R4-07 | Xuất báo cáo sau R1-05 / R4-02 / R4-03 | Studio và bản xuất khớp PASS / FAIL / BLOCKED tương ứng, giữ lỗi gốc, revision, ảnh hoặc lý do thiếu ảnh, bước chưa chạy | J S D |
| R4-08 | Windows E2E trên Odoo có sẵn, thực hiện quy trình dưới đây | Hai attempt PASS độc lập, mỗi attempt đúng một báo giá, regression không gọi AI | P J W U D S |

### Quy trình R4-08

1. Dùng cấu hình Windows và DB hiện có đã được duyệt. Xác nhận quyền tạo báo giá nháp, khách hàng, sản phẩm sẵn có và hai dấu nhận diện riêng. Thiếu điều kiện thì ghi BLOCKED. Không tạo hay sao chép DB hoặc filestore.
2. Chạy qua Studio với browser hiển thị. Mở Sales, tạo báo giá nháp, nhập khách hàng, sản phẩm và dấu thứ nhất vào trường tham chiếu đã duyệt. Lưu qua UI. Tiêm lỗi kỹ thuật ở bộ đọc mã sau Save, trước khi so sánh kỳ vọng.
3. Kiểm tra trạng thái tạm dừng, cho AI sửa bộ đọc. Xác nhận cùng attempt và cùng báo giá. Tìm lại theo dấu, kiểm đúng một bản ghi, mã, khách hàng, sản phẩm và trạng thái nháp. Đối chiếu báo cáo với nhật ký và số lần Save.
4. Duyệt bản sửa, tắt AI, chạy lại từ đầu với dấu thứ hai. Kiểm riêng từng dấu và đếm lượt gọi AI. Giữ mã báo giá trong biên bản để xử lý theo quy trình dữ liệu test đã duyệt. Không xác nhận đơn hay gửi thư.
