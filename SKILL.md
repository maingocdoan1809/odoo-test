---
name: odoo-test
description: Run Odoo testcase workbooks - AI review of the testcases, user approval on a dashboard, parallel UI runs with evidence, replayable Python scripts and Excel results. Use for Odoo testcase requests or /odoo-test.
---

# odoo-test v2

`oqa` = `<folder of this file>/bin/oqa` (Linux, macOS, WSL, Git Bash) or `<folder>\bin\oqa.cmd` (Windows cmd, PowerShell).
The first call prepares its own Python environment (1-3 min). If something is missing: `oqa doctor --fix`.

You do not drive the browser or write scripts yourself: `oqa` runs the whole process and calls the AI it needs.

## Run a workbook

1. Workspace (once per Odoo project): `oqa ws list`. A new one: `oqa ws add NAME --url URL --db DB --login LOGIN` (asks the password),
   or the Workspace tab of the dashboard. Check: `oqa ws check NAME`.
2. Start, in the background (it keeps running until the run ends):
   `oqa run start --file WORKBOOK --ws NAME [--cases AL01,AL03 | --cases 'Sheet!A5:R9'] [--refs BD files...] [--files folder of import files]`
   It prints the dashboard link. Give the link to the user.
3. The user reviews the AI analysis on the dashboard (quality of each testcase, steps with their basis, conflicts BD/testcase, what is
   prepared over RPC) and clicks "Xác nhận và chạy". Only the user confirms. Never pass `--yes` unless the user asked for it.
4. Cases run in parallel. `oqa status --ws NAME` shows the verdicts. At the end the result workbook path is in the status.

Other commands: `oqa regress --ws NAME --env ENV` (saved scripts on another environment), `oqa script FILE --ws NAME` (one script),
`oqa dashboard --ws NAME`, `oqa stop --session ID`, `oqa sitemap find --ws NAME text`.

## Rules the tool enforces

- Basis: BD > testcase > app. The current app behaviour is never the basis.
- What a testcase checks is done and verified on the screen. RPC only prepares data the testcase does not check.
- Database checks are PgAdmin pictures.
- Saved scripts must pass a second time with new data before they are kept.
