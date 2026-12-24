# Định dạng analysis.json

Khóa lạ hoặc thiếu khóa đều bị `oqa analyze submit` từ chối.

```json
{
  "format": "oqa.analysis/1",
  "id": "<id in bởi oqa analyze read>",
  "workspace": "<tên workspace>",
  "source": {"file": "<tên file xlsx>", "sha256": "<do oqa analyze read in ra>"},
  "cases": [
    {
      "id": "TC-SO-01",
      "title": "Xác nhận báo giá",
      "sheet": "TC",
      "verdict": "ready",
      "entry_action": "sale.action_quotations",
      "role": "Nhân viên bán hàng",
      "precondition": "Có khách hàng Azure Interior",
      "data": "",
      "steps": [
        {
          "n": 1,
          "action": "Mở menu Bán hàng > Báo giá",
          "action_source": {"ref": "TC!E5:E7", "quote": "1. Mở Bán hàng > Báo giá"}
        },
        {
          "n": 2,
          "action": "Xác nhận: danh sách báo giá hiển thị",
          "action_source": {"ref": "TC!F5:F7", "quote": "1. Danh sách báo giá hiện"},
          "expected": "Danh sách báo giá hiển thị",
          "expected_source": {"ref": "TC!F5:F7", "quote": "1. Danh sách báo giá hiện"}
        }
      ],
      "questions": []
    }
  ]
}
```

## Quy tắc

Khi có BD, thêm căn cứ vào case, tách riêng với `action_source` và `expected_source` của testcase. Lấy `page` từ kết quả tìm kiếm, `ref` và `quote` từ phần ô gốc của `oqa bd show PAGE --ws NAME`.

```json
{
  "bd_refs": [
    {
      "page": "<đường dẫn tương đối của trang>",
      "step": 2,
      "ref": "Báo giá!E5",
      "quote": "Phải chọn khách hàng trước khi lưu",
      "conflict": "",
      "resolution": ""
    }
  ],
  "bd_note": ""
}
```

Bỏ `step` nếu quy tắc áp dụng cho cả case. Lệnh submit lưu tên màn hình, file và SHA-256 của BD. Nếu đổi phiên bản, kiểm tra lại nguồn rồi cập nhật trích dẫn. Khi không có BD, có thể bỏ cả hai khóa.

- `verdict`: `ready` (đủ để chạy), `needs_info` (còn điều cần người xác nhận, bắt buộc có `questions`), `skip` (bắt buộc có `skip_reason`).
- `entry_action` là XML ID tùy chọn của action mở màn hình ở bước đầu tiên, lấy từ sitemap. Bỏ trống khi chưa rõ.
- `ready` không còn câu hỏi và cần ít nhất một step có `expected`.
- `n` của step duy nhất và tăng dần trong một case. Một step chỉ chứa một dòng đánh số và một thao tác. `submit` từ chối `action` hoặc `expected` gồm nhiều câu.
- Step thao tác không có `expected`. Step kiểm tra bắt đầu bằng `Xác nhận:`, có `expected`. Cột thao tác có dòng yêu cầu kiểm tra ("3. Kiểm tra 3 thẻ") thì `action_source` trích dòng đó, không thêm step độn. Không có thì lấy `action_source` cùng ô với `expected_source`.
- Mỗi dòng đánh số trong ô nguồn phải được ít nhất một step trích, ở `action_source` hoặc `expected_source`. Dòng chỉ là tiêu đề nhóm ("1. Mặc định:") thì trích liền cả tiêu đề và dòng con đầu tiên dưới nó trong một `quote`.
- `ref` là ô (`TC!D5`) hoặc khoảng (`TC!D5:D9`). Ref nằm trong ô gộp vẫn đúng.
- `quote` phải xuất hiện trong chữ của ô `ref`, so sánh sau khi gộp khoảng trắng. Mỗi `expected` phải có `expected_source`.
- `questions`: `{"ref": "TC!B5", "quote": "<chữ gây nghi ngờ>", "text": "<câu hỏi>"}`.
- Một step không có kết quả mong đợi (bước chuẩn bị) thì bỏ `expected` và `expected_source`.
