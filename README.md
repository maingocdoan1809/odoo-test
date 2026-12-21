# odoo-test v3

Plugin Claude Code / Codex / Antigravity chạy testcase Excel trên Odoo bằng UI thật, kèm ảnh bằng chứng.

Luồng: `init` → `create-workspace` → `analyze <file.xlsx>` → `start <workspace>` → `run <session_id>`.

Thiết kế: [PLAN.md](PLAN.md). Quy tắc cho người và agent làm việc trên repo: [AGENTS.md](AGENTS.md).

## Cài

- Claude Code: `claude plugin marketplace add maingocdoan1809/odoo-test#v3`, rồi `claude plugin install odoo-test@odoo-test-marketplace`.
- Codex: `codex plugin marketplace add maingocdoan1809/odoo-test --ref v3`, rồi `codex plugin add odoo-test@odoo-test-marketplace`.
- agy: `agy plugin install https://github.com/maingocdoan1809/odoo-test/tree/v3`.

Rồi chạy `/odoo-test:init`. Code cũ ở branch `studio-hybrid` và `v2`.
