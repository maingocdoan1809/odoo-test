---
name: odoo-test
description: Run Odoo testcase workbooks - AI review of the testcases, user approval on a dashboard, parallel UI runs with evidence, replayable Python scripts and Excel results. Use for Odoo testcase requests or /odoo-test.
---

# odoo-test v2

Run the bundled `bin\oqa.cmd` on Windows or `bin/oqa` on Linux and macOS from the plugin/skill root (next to `bootstrap.py` — `../../bin/oqa` from `skills/odoo-test/SKILL.md`, or `bin/oqa` when installed as a standalone skill). Keep the user's project as the working directory. The examples below call this launcher `oqa`.

## First run

Run `oqa doctor --fix` before setting up the workspace. The launcher needs working Python 3.10 or newer. If the Windows launcher reports that Python is missing, guide the user to install Python from python.org or Microsoft Store, then open a new terminal and retry. Use an OS package manager only when the user authorizes installing system software.

Once Python works, the launcher creates oqa's own virtual environment and installs its Python packages and Chromium. If Chromium cannot download, oqa can use an existing Edge or Chrome installation. Run `oqa doctor --ws NAME` after saving the workspace to verify the existing Odoo connection. Use the supplied Odoo URL, database and credentials. Ask for missing details and leave the Odoo installation and database lifecycle to the user.

To use an existing Python with all oqa dependencies, set `OQA_USE_SYSTEM_PYTHON=1` before invoking the launcher.

You are the coordinator. `oqa` starts no AI CLI and no sub-agent: you read the workbook, analyse the cases and write the scripts; `oqa batch` runs them in one browser per group, writes the evidence of every step and shows it on the dashboard as it happens. Process and gates: `COORDINATOR.md`.

## Commands

`/odoo-test:init` (môi trường, workspace, sitemap), `/odoo-test:run` (cả luồng một workbook), `/odoo-test:dashboard` (mở dashboard bằng browser), `/odoo-test:status` (tiến độ, chỉ đọc), `/odoo-test:rerun` (chạy lại riêng vài case), `/odoo-test:knowledge` (xem và duyệt bài học).

## Run a workbook

1. `oqa ws list`, use the workspace the user named (ask only when several match). New workspace: `oqa ws add NAME --url URL --db DB --login LOGIN`; check with `oqa ws check NAME`. Build the Odoo map once: `oqa sitemap build --ws NAME`.
2. **Read:** `oqa session new --file WORKBOOK --ws NAME [--cases ...] [--refs BD files...] [--files DIR]` prints the session id and the doubts about what it read. With no header table: `oqa session dump --session S` prints the cells and the layout format; describe the layout as JSON and run `oqa session read-layout --session S layout.json`, which copies the text from the cells (never retype it).
3. **Check what was read:** `oqa session cases --session S` lists every case and the doubts. Fix with `oqa session patch-cases`, `oqa session import-cases`, `oqa session drop-cases --ids A,B`.
4a. **Environment gate (before analysing further and before any run):** `oqa session env-gate --session S` lists what the selected cases need from the environment: a workspace profile with a saved password for each `analysis.profile`, PgAdmin (configured and answering) when a case reads the database, and the clock when a case sets today's date or time. While one is missing `oqa batch` and `oqa session run` stop with `Gate blocked (environment)`. Fix it, run only the ready cases with `--cases`, or ask the user. Only the user waives a requirement: `oqa session env-gate --session S --waive ID --user-said "<their words>"`. Never waive on your own and never reassign a case's profile to get past the gate.
4. **Analyse yourself:** `oqa session prompt --session S` prints the rules, the BD and the cases. Answer it as one JSON array (including `"lang"` for the UI language the testcase checks) and store it with `oqa session import-analysis --session S answer.json`. Fix the missing ids, unknown ids and dropped questions it lists. Run `oqa session env-check --session S`: it compares the testcase UI language with the live Odoo profile and checks hidden fields. When languages differ, switch the profile with `oqa session env-check --session S --sync-lang` (or keep it with `--accept-lang`). Then read the **full** sitemap of every screen in `analysis.screens` with `oqa session sitemap --session S` (repeat until `ALL SITEMAP SCREENS COMPLETE`; each part is bounded so nothing is truncated). `oqa batch` refuses to start until `env-check` (language aligned) and every sitemap part are complete.
5. **Review:** start `oqa dashboard --session S` in the background. Only the user confirms ("Xác nhận và chạy"); never pass `--yes` unless asked. Start the Monitor tool on `oqa session watch --session S --stream --follow` and react to each line (`confirmed`, `case_done`, `evidence_gaps`, `report_failed`, `dashboard_action`, `stopped`). Step events go to the dashboard, not to you.
6. **Write the scripts** (after `confirmed`, or earlier for cases that need no decision): for complex forms with dynamic required/readonly rules, dry-run `oqa form plan XMLID --ws NAME --set field=value` before writing. Write one `def test(o, data):` per case in a folder, named `<case id>.py`. The API is `oqa session reference --session S [--find a|b]`. Rules: only `o.*` calls, no CSS, ids, action numbers, sleeps or values of one run; each step is `with o.step(n, title):` with at least one `o.expect_*`; `o.menu(path, ready=selector)` waits for a custom OWL screen that has no standard view. Check each file with `oqa lint FILE`; try one on the live Odoo with `oqa script FILE --ws NAME`. `oqa session ready --session S --scripts DIR` lists the cases that still have no script.
7. **Run:** `oqa batch --session S --scripts DIR [--cases A,B] [--parallel N]`. Cases are grouped by profile, each group opens one browser and logs in once. Each case keeps its own steps, evidence and verdict. A browser error retries only that case once. Run cases that change global settings alone, and big-data cases alone with `--parallel 1`. The dashboard also starts the cases that already have a script when the user confirms or reruns.
7a. **Judge every FAIL at once:** a FAIL is not a result until it is judged. `oqa batch` prints `FAIL ... judge it now` and emits `fail_needs_triage`. For each FAIL read the result, the evidence and the script, compare with the approved text (BD > testcase > app), then `oqa session triage --session S --case ID --class product|script|env|bd --note "<what the screen showed, what the text says, why>" [--bd-ref "<sheet/row or testcase cell>"]`. `product` needs `--bd-ref` and stays FAIL. `script` becomes BLOCKED (SCRIPT) and goes to repair. `env` and `bd` become BLOCKED with the reason. Do not report a FAIL, count it or edit an expected value before it is judged; the session does not close while one is pending (`session summary` shows `pending_triage`). Never loosen a check to turn a FAIL into a PASS.
8. **Finish:** `oqa session summary --session S` (counts, failures, steps missing a before/after picture) and `oqa session digest --session S`. If the report failed the results are kept: `oqa report --session S` exports again without running the UI. Add each lasting lesson with `oqa knowledge add "<lesson>" --session S --model MODEL`.

Other commands: `oqa regress --ws NAME --env ENV`, `oqa script FILE --ws NAME`, `oqa stop --session ID`, `oqa sitemap find --ws NAME text`.

## Rules the tool enforces

- Basis: BD > testcase > app. The current app behaviour is never the basis.
- What a testcase checks is done and verified on the screen. RPC only prepares data the testcase does not check.
- Every step has a picture before and after; a check on a target outlines it in red.
- A BLOCKED step says why; the verdict comes from the checks, never from the exit code of the runner.
