---
name: odoo-test
description: Run Odoo testcase workbooks - AI review of the testcases, user approval on a dashboard, parallel UI runs with evidence, replayable Python scripts and Excel results. Use for Odoo testcase requests or /odoo-test.
---

# odoo-test v2

Run the bundled `bin\oqa.cmd` on Windows or `bin/oqa` on Linux and macOS. Resolve the launcher relative to this `SKILL.md` and keep the user's project as the working directory. The examples below call this launcher `oqa`.

## First run

Run `oqa doctor --fix` before setting up the workspace. The launcher needs working Python 3.10 or newer. If the Windows launcher reports that Python is missing, guide the user to install Python from python.org or Microsoft Store, then open a new terminal and retry. Use an OS package manager only when the user authorizes installing system software. If the existing CLI is unavailable or signed out, ask the user to install or sign in to that CLI.

Once Python works, the launcher creates oqa's own virtual environment and installs its Python packages and Chromium. If Chromium cannot download, oqa can use an existing Edge or Chrome installation. Run `oqa doctor --ws NAME` after saving the workspace to verify the existing Odoo connection. Use the supplied Odoo URL, database and credentials. Ask for missing details and leave the Odoo installation and database lifecycle to the user.

To use an existing Python with all oqa dependencies, set `OQA_USE_SYSTEM_PYTHON=1` before invoking the launcher.

You do not drive the browser or write scripts yourself: `oqa` runs the whole process and calls the AI it needs.

## Run a workbook

1. Run `oqa ws list` and use the workspace the user named. If the user has not named one and there is exactly one configured workspace, use it. Ask which workspace to use only when several match. For a new workspace, use `oqa ws add NAME --url URL --db DB --login LOGIN` (asks the password) or the Workspace tab of the dashboard. Check the connection with `oqa ws check NAME`.
2. Start, in the background (it keeps running until the run ends):
   `oqa run start --file WORKBOOK --ws NAME [--cases AL01,AL03 | --cases 'Sheet!A5:R9'] [--refs BD files...] [--files folder of import files]`
   It prints the dashboard link. Give the link to the user.
3. The user reviews the AI analysis on the dashboard (quality of each testcase, steps with their basis, conflicts BD/testcase, what is
   prepared over RPC) and clicks "Xác nhận và chạy". Only the user confirms. Never pass `--yes` unless the user asked for it.
4. Cases run in parallel. `oqa status --ws NAME` shows the verdicts. At the end the result workbook path is in the status.

Use the CLI currently coordinating the work to analyze, write and repair cases. Use the user's existing Odoo instance and credentials. A workspace records connection settings for that instance.

Other commands: `oqa regress --ws NAME --env ENV` (saved scripts on another environment), `oqa script FILE --ws NAME` (one script),
`oqa dashboard --ws NAME`, `oqa stop --session ID`, `oqa sitemap find --ws NAME text`.

## Rules the tool enforces

- Basis: BD > testcase > app. The current app behaviour is never the basis.
- What a testcase checks is done and verified on the screen. RPC only prepares data the testcase does not check.
- Run database checks with PgAdmin evidence only when requested and configured for that workspace.
- Saved scripts must pass a second time with new data before they are kept.
