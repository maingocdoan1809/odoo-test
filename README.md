# oqa v2 (odoo-test)

Odoo testcase workbook → AI review → user approval → parallel UI runs → evidence, verdicts, replayable Python scripts, Excel result.
Design: [PLAN.md](PLAN.md). What v1 taught: [LESSONS.md](LESSONS.md).

## Layout

| Path | What |
|---|---|
| `plugin/bin/oqa`, `plugin/bin/oqa.cmd`, `plugin/bootstrap.py` | launchers: find a working Python 3.10+ (skip the Store stub), build `~/.odoo-test-v2/venv`, run `python -m oqa` |
| `plugin/oqa/cli.py`, `cli_commands.py`, `cli_compiler.py` | CLI commands, semantic action dispatcher, JSONL recording compiler |
| `plugin/oqa/store.py` | all state in `~/.odoo-test-v2/oqa.db` (SQLite) |
| `plugin/oqa/workbook.py` | read cases (header synonyms EN/VI/JA, or the agent maps any layout; text always copied from cells), write results |
| `plugin/oqa/odoo/` | JSON-RPC, sitemap (menus/actions by XML ID), view metadata and modifier evaluation |
| `plugin/oqa/ui/` | the Odoo UI library scripts use: form, list, checks, evidence, data, PgAdmin, Hybrid `BrowserUI` |
| `plugin/oqa/run/` | case runner (`case.py`), batch (`batch.py`), judge/verdict/calibrate, lint, preflight, repair, regression |
| `plugin/oqa/hybrid/`, `plugin/oqa/daemon/` | Hybrid v1 declarative runner, framed journal, local browser daemon |
| `plugin/oqa/analyze.py`, `plugin/oqa/report.py` | analysis and Excel export |
| `plugin/oqa/web/` | standalone OQA dashboard |
| `studio/backend/`, `studio/web/`, `studio/packaging/` | OQA Studio FastAPI backend, React/Vite web UI, MCP bridge, packaging |
| `docs/` | Studio and Hybrid v1 design/plan/acceptance documents |

## Standard Odoo views

The [script API](plugin/oqa/prompts/api.md) documents the helpers and checks used by generated scripts. Available controls follow the loaded view and the signed-in profile.

| View | UI coverage |
| --- | --- |
| Search | Exact related-record suggestions, individual facets, filter and group options, custom rules, saved search favorites and search panel |
| List | Pager navigation and direct ranges, groups, selection, actions, optional columns, sorting, inline edits, bulk edit preview and confirmation, import and export |
| Form | Fields, dynamic property values and definitions, color palettes, image upload and removal, date ranges, status bars, notebook tabs, smart buttons, breadcrumbs, Actions menu, relation creation and links, embedded pagination and resequencing, save and discard |
| Kanban | Cards, favorite stars, color palettes, batch selection, grouped drag, group folding, per-column loading and progress filters, card menus and quick editors |
| Calendar | Date and scale navigation, sidebar filters, event popovers and confirmed deletion, Month date ranges and overflow, Year daily records, and timed creation, move and resize in Day or Week |
| Pivot and Graph | Measures, nested Pivot paths, axis controls, sorting, XLSX download, chart modes, legends, tooltip values and drill-down |
| Activity and Chatter | Activity grid, scheduling, rescheduling, completion, internal notes, message search, record attachments and self-subscription |
| Hierarchy | Visible nodes, expand and fold, reveal a parent and open a record |

## Share a Basic Design index

Use `oqa ws bd library NAME PATH --map D0036=sh.helpdesk.team` to register a shared index folder for a workspace. The folder contains `current.index.json` and `current.jsonl`. Repeat `--map DOC=MODEL` for other documents. `oqa ws bd status NAME` shows the indexed library and mappings. Analysis prompts and case briefs pull the relevant excerpts from the index.

## Develop

Run tests with the v2 environment.

- Windows PowerShell (plugin): `$env:PYTHONPATH='plugin'; & "$env:USERPROFILE\.odoo-test-v2\venv\Scripts\python.exe" -m pytest plugin/tests`
- Windows PowerShell (Studio backend): `$env:PYTHONPATH='plugin;studio\backend'; & "$env:USERPROFILE\.odoo-test-v2\venv\Scripts\python.exe" -m pytest studio/tests/backend`
- Windows PowerShell (Studio frontend): `Set-Location studio\web; npm test -- --run`
- WSL (plugin): `PYTHONPATH=plugin ~/.odoo-test-v2/venv/bin/python -m pytest plugin/tests`

Use `oqa script <file> --ws <ws>` for live Odoo checks.

## Package the skill

Run `python plugin/bin/package_skill.py`. Extract `temp/dist/odoo-test-skill.zip` into your CLI's skills directory. For Codex on Windows, the user-level file is `%USERPROFILE%\.agents\skills\odoo-test\SKILL.md`. Keep the entire folder with the launchers and runtime.

On Windows, use the AI CLI you work in (Claude, Codex or Copilot; oqa starts none itself) and make sure Python 3.10 or newer works from a new terminal. From the extracted skill folder run `.\bin\oqa.cmd doctor --fix`. The launcher creates oqa's own virtual environment and installs its Python packages and Chromium. Configure a workspace for an existing Odoo connection. Set `OQA_USE_SYSTEM_PYTHON=1` only when using a Python installation that already has the oqa dependencies.
