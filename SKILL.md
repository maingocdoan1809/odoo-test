---
name: odoo-test
description: Run Odoo testcase workbooks with workspace selection, per-case review, live Playwright evidence, saved replay scripts and Excel results. Use for Odoo testcase requests or /odoo-test.
hooks:
  PreToolUse:
    - matcher: "Bash|PowerShell|Write|Edit|MultiEdit|Read|Grep|Agent|SendMessage"
      hooks:
        - type: command
          command: "sh -c 'for P in python3 python py; do \"$P\" -c \"\" >/dev/null 2>&1 && exec \"$P\" \"${CLAUDE_PLUGIN_ROOT}/hooks/guard.py\"; done; echo \"odoo-test hook: no working python\" >&2; exit 1'"
  Stop:
    - hooks:
        - type: command
          command: "sh -c 'for P in python3 python py; do \"$P\" -c \"\" >/dev/null 2>&1 && exec \"$P\" \"${CLAUDE_PLUGIN_ROOT}/hooks/stop.py\"; done; echo \"odoo-test hook: no working python\" >&2; exit 1'"
  SubagentStop:
    - hooks:
        - type: command
          command: "sh -c 'for P in python3 python py; do \"$P\" -c \"\" >/dev/null 2>&1 && exec \"$P\" \"${CLAUDE_PLUGIN_ROOT}/hooks/subagent_stop.py\"; done; echo \"odoo-test hook: no working python\" >&2; exit 1'"
---


# odoo-test

Dùng `python "<thư mục chứa SKILL.md>/oqa.py" <lệnh>`, viết tắt `oqa`. Giữ workspace và session ID từ lúc bắt đầu.

## Quy trình

1. Người dùng đưa workbook testcase: `oqa run start --file <workbook> [--cases <chọn>]` chạy nền. Lệnh mở workspace picker và trả về khi người dùng lưu (`--channel addin` khi gọi từ Excel; thiếu phụ thuộc: `oqa doctor`).
2. Từ đây chỉ lặp một việc: **`oqa next`**. Nó trả JSON `directives[]` cho việc phải làm bây giờ (phân tích, kết nối, tạo agent kèm model và prompt hoàn chỉnh, gửi việc tiếp cho agent đã có, chạy một lệnh, hỏi người dùng, chờ). Làm đúng nguyên văn từng directive rồi gọi lại `oqa next`. Khi một agent báo xong: `oqa next --done AGENT --directive ID --report-file FILE` (file chứa báo cáo cuối của agent).
3. Dừng lượt chỉ khi directive là `wait`, `ask_user` hoặc `done`. Hook Stop giữ phiên lại nếu `oqa next` còn việc cho bạn.

Mọi quyết định điều phối đã nằm trong script: bước nào, agent nào, model nào, prompt nào, case nào giao cho agent nào, khi nào dùng lại agent cũ, khi nào chạy lại, khi nào phải hỏi người dùng. Bạn không chọn, không rút gọn prompt, không đổi model, không tự làm việc của agent (hook chặn và `oqa` từ chối).

| action | bạn làm |
|---|---|
| `spawn_agent` | dùng tool sub-agent của host (Claude Code: `Agent`; Copilot CLI: tool `task`) một lần cho mỗi phần tử `agents`, đúng `prompt` và `model` của host đang chạy (`subagent_type` chỉ Claude Code), chạy nền |
| `message_agent` | gửi tin tới `to` đúng nguyên văn bằng cách nhắn agent đang chạy của host (Claude Code: `SendMessage`; Copilot CLI: `write_agent`); không tạo agent mới |
| `self` | làm việc `prompt` nói (phân tích sơ các case) |
| `run` | chạy đúng lệnh `run` |
| `ask_user` | nói với người dùng điều họ cần làm kèm link dashboard, chạy lệnh `then.wait` ở nền rồi dừng |
| `wait` | chạy lệnh `then.wait` ở nền rồi dừng |
| `done` | báo kết quả |

Chỉ người dùng chọn case, duyệt phân tích và strategy (`confirm`), dừng hoặc tiếp tục, lưu knowledge: trên dashboard hoặc terminal của họ.

## Căn cứ: BD (thiết kế) > testcase > app

Mỗi bước ghi `oracle` = `{source: bd|testcase, ref, quote}`; `quote` phải có trong tài liệu BD đã đăng ký. App sai so với BD (hoặc testcase khi không có BD) là FAIL. Hành vi hiện tại của app không bao giờ là căn cứ. Testcase mâu thuẫn BD thì ghi `testcase_conflicts` và người dùng chọn.

Giữ mỗi lần đối chiếu database thành một bước. Khai báo các dòng kỳ vọng trong `database` để người dùng duyệt cùng strategy. Planner giao bước này cho executor chạy trên trình duyệt với PgAdmin. [Bằng chứng database](references/evidence.md#database-evidence-pgadmin)

## Điều chỉnh

- `oqa workers N`: số executor chạy cùng lúc (mặc định 5, 1–32; mỗi executor là một trình duyệt, máy yếu thì giảm).
- `OQA_AGENT_CASES`: số case tối đa một executor nhận liên tiếp (mặc định 6).
- `oqa status`: phase và tiến độ.
- `oqa coverage`: số bước có phương án thao tác và đối chiếu, số bước thực chạy có ảnh, dòng thiếu và lý do. Có thể xem khi phiên đang dừng. Báo cáo Excel có cùng bảng theo bước.

## Tham chiếu (agent đọc theo prompt, không cần nhớ)

[evidence](references/evidence.md) · [replay](references/replay.md) · [fixtures](references/fixtures.md) · [regression](references/regression.md) · [Odoo](references/odoo.md) · [định dạng](references/contract.md) · [agent và model theo host](references/agents.md)
