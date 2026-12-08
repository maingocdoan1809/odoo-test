# oqa v2: instructions for coding agents (Codex, Copilot, Claude)

Same rules as [CLAUDE.md](CLAUDE.md). Read PLAN.md, LESSONS.md and HANDOFF.md **only when you change the code of this tool**. When you only run testcases with the `odoo-test` skill, read nothing else: every file you read stays in your context and is paid again on every command (a run that read them used 120k tokens per call).

## Environment rules (set by the user, 2026-12-03)

- **Windows is the primary platform.** WSL is only a workaround for Windows, never the target. Verify every change on Windows first.
- **Odoo is the user's existing install:** config `C:\Users\maido\odoo-dev\odoo.conf` (http_port 8069, Postgres 127.0.0.1:5432, data_dir `C:\Users\maido\odoo-dev\data`). Use the databases that already exist there.
- **Never create, clone, copy, drop or restore a database or filestore.** Do not create a new Odoo/Docker environment. Use only what the user already has. If something is missing, ask.
- The WSL workspace `astralink_local` (port 8081) mentioned in HANDOFF.md is not the Windows environment.

- Test: `python -m pytest` (no browser needed).
- Every Odoo-base lesson goes into `oqa/ui/` with a test. Scripts never contain CSS, ids, action numbers, sleeps or values of one run.
- RPC writes only in `o.setup()`; what a testcase checks is verified on the screen.
- Host-specific code lives only in `oqa/agents/host.py`. Modules under 400 lines, core under 5k lines.
