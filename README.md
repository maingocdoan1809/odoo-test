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

## Package the skill

Run `python bin/package_skill.py`. Extract `temp/dist/odoo-test-skill.zip` into your CLI's skills directory. For Codex on Windows, the user-level file is `%USERPROFILE%\.agents\skills\odoo-test\SKILL.md`. Keep the entire folder with the launchers and runtime.

On Windows, install and sign in to the AI CLI and make sure Python 3.10 or newer works from a new terminal. From the extracted skill folder run `.\bin\oqa.cmd doctor --fix`. The launcher creates oqa's own virtual environment and installs its Python packages and Chromium. Configure a workspace for an existing Odoo connection. Set `OQA_USE_SYSTEM_PYTHON=1` only when using a Python installation that already has the oqa dependencies.
