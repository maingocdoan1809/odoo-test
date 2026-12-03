# oqa v2 (odoo-test)

Odoo testcase workbook → AI review → user approval → parallel UI runs → evidence, verdicts, replayable Python scripts, Excel result.
Design: [PLAN.md](PLAN.md). What v1 taught: [LESSONS.md](LESSONS.md).

## Layout

| Path | What |
|---|---|
| `bin/oqa`, `bin/oqa.cmd`, `bootstrap.py` | launchers: find a working Python 3.10+ (skip the Store stub), build `~/.odoo-test-v2/venv`, run `python -m oqa` |
| `oqa/cli.py` | commands |
| `oqa/store.py` | all state in `~/.odoo-test-v2/oqa.db` (SQLite) |
| `oqa/workbook.py` | read cases (header synonyms EN/VI/JA, or the agent maps any layout; text always copied from cells), write results |
| `oqa/odoo/` | JSON-RPC, sitemap (menus/actions by XML ID), view metadata and modifier evaluation |
| `oqa/ui/` | the Odoo UI library scripts use: form, list, checks, evidence, data, PgAdmin |
| `oqa/run/` | run a script (`case.py`), script rules (`lint.py`), regression |
| `oqa/agents/` | host adapters (claude / codex / copilot) and prompts |
| `oqa/analyze.py`, `oqa/flow.py`, `oqa/report.py` | analysis, orchestration, Excel |
| `oqa/web/` | dashboard |

## Develop

`~/.odoo-test/venv/bin/python -m pytest` (or any Python with playwright + openpyxl). Real-Odoo checks: `oqa script <file> --ws <ws>`.
