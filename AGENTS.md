# oqa v2: instructions for coding agents (Codex, Copilot, Claude)

Same rules as [CLAUDE.md](CLAUDE.md). Read PLAN.md, LESSONS.md and HANDOFF.md **only when you change the code of this tool**. When you only run testcases with the `odoo-test` skill, read nothing else: every file you read stays in your context and is paid again on every command (a run that read them used 120k tokens per call).

## Environment rules (set by the user, 2026-12-03)

- **Windows is the primary platform.** WSL is only a workaround for Windows, never the target. Verify every change on Windows first.
- **Odoo is the user's existing install:** config `C:\Users\maido\odoo-dev\odoo.conf` (http_port 8069, Postgres 127.0.0.1:5432, data_dir `C:\Users\maido\odoo-dev\data`). Use the databases that already exist there.
- **Never create, clone, copy, drop or restore a database or filestore.** Do not create a new Odoo/Docker environment. Use only what the user already has. If something is missing, ask.
- The WSL workspace `astralink_local` (port 8081) mentioned in HANDOFF.md is not the Windows environment.

- Test on Windows: `& "$env:USERPROFILE\.odoo-test-v2\venv\Scripts\python.exe" -m pytest` (no browser needed).
- Every Odoo-base lesson goes into `oqa/ui/` with a test. Scripts never contain CSS, ids, action numbers, sleeps or values of one run.
- RPC writes only in `o.setup()`; what a testcase checks is verified on the screen.
- Host-specific code lives only in `oqa/agents/host.py`. Modules around 400–600 lines (no strict 400-line cap), core under 5k lines.
- Test on WSL: the env is already there, do not report python/pytest as missing. `python` is not on PATH, use the existing venv:
  `cd /home/doanmn/odoo-test-v2; PYTHONPATH=. ~/.odoo-test-v2/venv/bin/python -m pytest` (has playwright, openpyxl, pytest). See HANDOFF.md sections 2–3.
- Install the plugin for Claude, Codex and agy from git (`maingocdoan1809/odoo-test`, branch `v2`), not from a local folder. Commit and push first, then:
  Claude `claude plugin update odoo-test@odoo-test-marketplace` + `/reload-plugins`; Codex `codex plugin marketplace upgrade odoo-test-marketplace`;
  agy (no marketplace, always overwrites) `agy plugin install https://github.com/maingocdoan1809/odoo-test/tree/v2`.
