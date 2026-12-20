# odoo-test v2 (`oqa`)

Branch `v2` of the odoo-test repository, checked out as a worktree in this folder. v1 stays on `ref/new_stategy` for reference: do not copy its code wholesale.
Read PLAN.md (design and decisions) and LESSONS.md (what v1 taught) before changing behaviour of the tool. Running testcases with the `odoo-test` skill does not need them: do not read them (cost).

- Layout: `plugin/` holds the `oqa` engine, skills, and plugin tests; `studio/` holds OQA Studio (`backend/`, `web/`, `packaging/`, `tests/`); `docs/` holds Studio and Hybrid design/plan docs.
- Test on Windows:
  - Plugin: `$env:PYTHONPATH='plugin'; & "$env:USERPROFILE\.odoo-test-v2\venv\Scripts\python.exe" -m pytest plugin/tests` (no live Odoo needed).
  - Studio backend: `$env:PYTHONPATH='plugin;studio\backend'; & "$env:USERPROFILE\.odoo-test-v2\venv\Scripts\python.exe" -m pytest studio/tests/backend`
  - Studio web: `Set-Location studio\web; npm test -- --run`
  - Live Odoo check (workspace `rtd`): `$env:PYTHONPATH='plugin'; & "$env:USERPROFILE\.odoo-test-v2\venv\Scripts\python.exe" -m oqa script FILE --ws rtd`.
- Use the CLI that is currently coordinating the work to analyze, write and repair testcases.
- Every Odoo-base lesson goes into `plugin/oqa/ui/` with a test, never only into prompts or knowledge.
- Scripts never contain CSS, ids, action numbers, sleeps or values of one run. `plugin/oqa/run/lint.py` reports it as warnings, and a PASS with warnings waits for a person. What is hard-gated is the result: expected values come from the text or `o.oracle`, actual values come from the screen (`plugin/oqa/ui/proof.py`).
- What a testcase checks is done and verified on the screen; RPC writes only in `o.setup()` for approved setup.
- Keep modules focused (~400–600 lines where practical, no strict 400-line cap).

## Environment rules (set by the user, 2026-12-03)

- **Windows is the primary platform.** WSL is only a workaround for Windows, never the target. Verify every change on Windows first.
- **Odoo is the user's existing install:** config `C:\Users\maido\odoo-dev\odoo.conf` (http_port 8069, Postgres 127.0.0.1:5432, data_dir `C:\Users\maido\odoo-dev\data`). Use the databases that already exist there.
- **Never create, clone, copy, drop or restore a database or filestore.** Do not create a new Odoo/Docker environment. Use only what the user already has. If something is missing, ask.
- The WSL workspace `astralink_local` (port 8081) mentioned in HANDOFF.md is not the Windows environment.
- Run model: the coordinating CLI writes one script per case, `oqa batch` runs them in one browser per group (no agent per case): see `plugin/COORDINATOR.md`.
- **Chạy test trên WSL:** WSL đã có đủ env, đừng báo "thiếu python/pytest". `python` không có trong PATH, dùng venv có sẵn:
  `cd /home/doanmn/odoo-test-v2; PYTHONPATH=plugin ~/.odoo-test-v2/venv/bin/python -m pytest plugin/tests` (đã có playwright, openpyxl, pytest). Chi tiết ở HANDOFF.md mục 2–3.
- **Cài plugin cho Claude, Codex, agy từ git** (repo `maingocdoan1809/odoo-test`, nhánh `v2`), không trỏ vào thư mục local. Commit và push trước, rồi:
  - Claude: `claude plugin update odoo-test@odoo-test-marketplace`, sau đó `/reload-plugins`.
  - Codex: `codex plugin marketplace upgrade odoo-test-marketplace`.
  - agy (không có marketplace, luôn cài đè): `agy plugin install https://github.com/maingocdoan1809/odoo-test/tree/v2`.
  - Lần đầu trên máy mới: `claude plugin marketplace add maingocdoan1809/odoo-test#v2` rồi `claude plugin install odoo-test@odoo-test-marketplace`; `codex plugin marketplace add maingocdoan1809/odoo-test --ref v2` rồi `codex plugin add odoo-test@odoo-test-marketplace`.
