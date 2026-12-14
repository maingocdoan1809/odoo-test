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
| `oqa/run/batch.py` | run many cases in one browser, step events for the dashboard, evidence check, report |
| `oqa/analyze.py`, `oqa/flow.py`, `oqa/report.py` | analysis, orchestration, Excel |
| `oqa/web/` | dashboard |

## Standard Odoo views

The [script API](oqa/prompts/api.md) documents the helpers and checks used by generated scripts. Available controls follow the loaded view and the signed-in profile.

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

- Windows PowerShell: `& "$env:USERPROFILE\.odoo-test-v2\venv\Scripts\python.exe" -m pytest`
- WSL: `PYTHONPATH=. ~/.odoo-test-v2/venv/bin/python -m pytest`

Use `oqa script <file> --ws <ws>` for live Odoo checks.

## Package the skill

Run `python bin/package_skill.py`. Extract `temp/dist/odoo-test-skill.zip` into your CLI's skills directory. For Codex on Windows, the user-level file is `%USERPROFILE%\.agents\skills\odoo-test\SKILL.md`. Keep the entire folder with the launchers and runtime.

On Windows, use the AI CLI you work in (Claude, Codex or Copilot; oqa starts none itself) and make sure Python 3.10 or newer works from a new terminal. From the extracted skill folder run `.\bin\oqa.cmd doctor --fix`. The launcher creates oqa's own virtual environment and installs its Python packages and Chromium. Configure a workspace for an existing Odoo connection. Set `OQA_USE_SYSTEM_PYTHON=1` only when using a Python installation that already has the oqa dependencies.
