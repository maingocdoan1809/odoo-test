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
      "role": "Nhân viên bán hàng",
      "precondition": "Có khách hàng Azure Interior",
      "data": "",
      "steps": [
        {
          "n": 1,
          "action": "Mở menu Bán hàng > Báo giá",
          "action_source": {"ref": "TC!E5:E7", "quote": "1. Mở Bán hàng > Báo giá"},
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

- `verdict`: `ready` (đủ để chạy), `needs_info` (còn điều cần người xác nhận, bắt buộc có `questions`), `skip` (bắt buộc có `skip_reason`).
- `ready` cần ít nhất một step có `expected`.
- `n` của step duy nhất và tăng dần trong một case. Một step chỉ chứa một dòng đánh số.
- `ref` là ô (`TC!D5`) hoặc khoảng (`TC!D5:D9`). Ref nằm trong ô gộp vẫn đúng.
- `quote` phải xuất hiện trong chữ của ô `ref`, so sánh sau khi gộp khoảng trắng. Mỗi `expected` phải có `expected_source`.
- `questions`: `{"ref": "TC!B5", "quote": "<chữ gây nghi ngờ>", "text": "<câu hỏi>"}`.
- Một step không có kết quả mong đợi (bước chuẩn bị) thì bỏ `expected` và `expected_source`.
