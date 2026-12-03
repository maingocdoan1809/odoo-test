# odoo-test v2 (`oqa`)

Branch `v2` of the odoo-test repository, checked out as a worktree in this folder. v1 stays on `ref/new_stategy` for reference: do not copy its code wholesale.
Read PLAN.md (design and decisions) and LESSONS.md (what v1 taught) before changing behaviour.

- Test: `~/.odoo-test/venv/bin/python -m pytest` (no browser needed). Real Odoo: workspace `astralink_local` (Odoo 19, http://localhost:8081),
  `PYTHONPATH=. python -m oqa script FILE --ws astralink_local`.
- Every Odoo-base lesson goes into `oqa/ui/` with a test, never only into prompts or knowledge.
- Scripts never contain CSS, ids, action numbers, sleeps or values of one run (`oqa/run/lint.py` enforces it).
- What a testcase checks is done and verified on the screen; RPC writes only in `o.setup()` for approved setup.
- Host-specific code lives only in `oqa/agents/host.py`.
- Keep modules under 400 lines and the core under 5k lines.
