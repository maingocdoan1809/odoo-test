# odoo-test v2 (`oqa`)

Branch `v2` of the odoo-test repository, checked out as a worktree in this folder. v1 stays on `ref/new_stategy` for reference: do not copy its code wholesale.
Read PLAN.md (design and decisions) and LESSONS.md (what v1 taught) before changing behaviour of the tool. Running testcases with the `odoo-test` skill does not need them: do not read them (cost).

- Test on Windows: `python -m pytest` (no browser needed). Use workspace `rtd` for real Odoo:
  `$env:PYTHONPATH='.'; python -m oqa script FILE --ws rtd`.
- Use the CLI that is currently coordinating the work to analyze, write and repair testcases.
- Every Odoo-base lesson goes into `oqa/ui/` with a test, never only into prompts or knowledge.
- Scripts never contain CSS, ids, action numbers, sleeps or values of one run (`oqa/run/lint.py` enforces it).
- What a testcase checks is done and verified on the screen; RPC writes only in `o.setup()` for approved setup.
- Host-specific code lives only in `oqa/agents/host.py`.
- Keep modules under 400 lines and the core under 5k lines.

## Environment rules (set by the user, 2026-12-03)

- **Windows is the primary platform.** WSL is only a workaround for Windows, never the target. Verify every change on Windows first.
- **Odoo is the user's existing install:** config `C:\Users\maido\odoo-dev\odoo.conf` (http_port 8069, Postgres 127.0.0.1:5432, data_dir `C:\Users\maido\odoo-dev\data`). Use the databases that already exist there.
- **Never create, clone, copy, drop or restore a database or filestore.** Do not create a new Odoo/Docker environment. Use only what the user already has. If something is missing, ask.
- The WSL workspace `astralink_local` (port 8081) mentioned in HANDOFF.md is not the Windows environment.
- Coordinated mode (no agent CLI, sub-agents per case): see COORDINATOR.md. `oqa/run/mailbox.py` replaces the agent call in `run_case`.
