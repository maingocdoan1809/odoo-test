# chup-luc-loading

Muốn kiểm tra màn hình đang loading thì dùng `hold {"method": ...}`, bấm nút, `expect.playwright`, rồi `release`.

**Why:** sau mỗi lệnh tool đợi `.o_blockUI` biến mất (`ui/screen.js`), nên check và ảnh luôn rơi vào lúc đã load xong. TC-56 từng PASS với ảnh không có overlay, do script lưu trạng thái vào `window.__snap` rồi đọc lại sau. `hold` giữ request ở browser và `settle` bỏ qua trong lúc giữ.

**How to apply:** khi testcase đòi Block UI, loading, không thao tác được lúc đang xử lý. Không tự làm chậm RPC bằng JS. (2026-12-31)
