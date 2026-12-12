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

You are the coordinator. `oqa` starts no AI CLI of its own: you read the workbook, analyse the cases and answer the case agents; `oqa` runs the browser, the checks and the evidence. A session created by `oqa session new` refuses to call any other AI CLI. Design notes: `COORDINATOR.md`.

## Commands

`/odoo-test:init` (môi trường, workspace, sitemap), `/odoo-test:run` (cả luồng một workbook), `/odoo-test:dashboard` (mở dashboard bằng browser), `/odoo-test:status` (tiến độ, chỉ đọc), `/odoo-test:rerun` (chạy lại riêng vài case), `/odoo-test:review` (chấm lại độc lập case PASS), `/odoo-test:knowledge` (xem và duyệt bài học).

## Run a workbook

1. `oqa ws list`, use the workspace the user named (ask only when several match). New workspace: `oqa ws add NAME --url URL --db DB --login LOGIN`; check with `oqa ws check NAME`. Build the Odoo map once: `oqa sitemap build --ws NAME`.
2. **Read:** `oqa session new --file WORKBOOK --ws NAME [--cases ...] [--refs BD files...] [--files DIR]` prints the session id and the doubts about what it read. With no header table: `oqa session dump --session S` prints the cells and the layout format; describe the layout as JSON and run `oqa session read-layout --session S layout.json`, which copies the text from the cells (never retype it).
3. **Check what was read:** `oqa session cases --session S` lists every case (id, row, title, start of the steps) and the doubts: empty title, title equal to the number, ids missing from a series, cases merged into one, sheets not read. Where in doubt read the workbook and correct it yourself: `oqa session patch-cases --session S fixes.json` (titles and text), `oqa session import-cases` (cases the reader missed or merged), `oqa session drop-cases --session S --ids A,B`. A title says what the case checks.
4. **Analyse yourself:** `oqa session prompt --session S` prints the rules, the BD and the cases. Answer it as one JSON array, store it with `oqa session import-analysis --session S answer.json`. The output lists missing ids, unknown ids and dropped questions: fix those.
   Before the user confirms, run `oqa session env-check --session S`: it lists cases whose text names a field this profile cannot see (Settings option, group or app missing). Tell the user what to enable, or that those cases will be BLOCKED. Candidates, not verdicts.
5. **Review:** start standby workers as described in step 7 before giving the user the dashboard link. Start `oqa dashboard --session S` in the background (it opens the browser and picks a free port). Only the user confirms ("Xác nhận và chạy"); never pass `--yes` unless the user asked.
6. **Monitor (start it right after `session new`, before the dashboard; never stop while a session is open):** start the Monitor tool (`timeout_ms` 1800000, description `oqa events <S>`) on `oqa session watch --session S --stream --follow`. Every output line is one event: keep working and react to each line. When the monitor expires, start the same command again: it continues from its saved cursor, so nothing is lost. Say in one line that the monitor is running. Every click on the dashboard (select, review, confirm, stop, hint, answer, replay, resume, rerun, knowledge, workspace) arrives as `dashboard_action`; read it and react. Do not poll the phase. A CLI without a Monitor tool: run `oqa session watch --session S --follow` in the background (its exit wakes you) and re-arm it with the printed `--after` as the FIRST thing after every wake. The events:
   - `confirmed`: the run started. In standby mode, `agent_waiting <case>` is informational: the worker claims it directly. `agent_claimed <case>` identifies the worker that owns the attempt. If working single-case mode, start the case agent on `agent_waiting`.
   - `agent_turn_ready <case>`: the runner has published a later turn. If its agent is already in `session next` or `session reply`, it receives the turn directly. If the host reports that agent idle or exited, wake it or restart its worker immediately.
   - `agent_stalled <case>`: a turn is still unread after 60s. Use the latest `agent_claimed` for this attempt to wake its worker. If the worker has stopped, restart it with the same worker id and `session claim --recover` so it gets its outstanding turn and original case brief. If the attempt is unclaimed, make sure a standby worker is running the claim loop. Avoid dispatching the same case to a second agent. Also restart a worker with the same id if the host reports that it exited before the session finished. A read turn does not emit `agent_stalled`.
   - `agent_question <case>`: the case agent asked the USER on the dashboard and waits there; do not answer it (`oqa session hint` does not reach a waiting agent). If the user is not on the dashboard, tell them in one line which case waits and what it asks. If they give the answer in chat, ask them to enter it on the dashboard.
   - `advisor_needed <case>`: case repeated the same error twice — invoke read-only `oqa-advisor` (`session advise`) and send its 1-line fix via `oqa session hint --session S --case C "<advice>"`.
   - `reviewed` / `user_hint`: the user answered or changed a case on the dashboard (`oqa session cases`). `case_done`, `stopped`: tell the user.
   - **Independent PASS review (a gate):** `review_required <case>` means a PASS carries `uses_free`, `uses_debug_data` or `default_value_after_cron`. The session does not leave RUN until you settle it: run read-only `oqa-reviewer` (`session review-packet`). On `APPROVE:`, run `oqa session approve-pass --session S --case C --reason "<what the screenshots prove>"`. On `REJECT:`, run `oqa session reject-pass --session S --case C --reason "<reason>"`. `session summary` lists the reviews still owed as `pending_reviews`.
7. **Start standby workers before confirmation.** Read `workers` and the number of `cases` from `oqa session ready --session S`. Start up to the smaller of those counts with distinct worker ids `W1`, `W2`, etc. Start them in the background, then continue coordinating. Each worker immediately runs `oqa session claim --session S --worker W1` and repeats on a claim `WAIT`. It handles one case at a time and adds `--continue-as W1` to every `session next` and `session reply`. After a case ends, it claims again. For a run restarted after `DONE` or `STOPPED`, start the workers again with the same ids.
   - Claude: use `oqa-case` with `model="sonnet"` and give it `LAUNCHER`, `SID`, `WORKER`.
   - Codex: use `spawn_agent` with `fork_turns="none"` and `model="gpt-6-luna"`. Give each agent the standby protocol above, its launcher path, session id and worker id. Tell it to run only oqa commands, write only the mailbox reply file for the current turn, and follow the current case brief until the session ends.
   - A CLI without sub-agents: process one case at a time with `session next` and `session reply` on `agent_waiting`.
8. **Finish:** `oqa session summary --session S` (structured report from `runs.log`, counts, review flags and top errors) and `oqa session digest --session S`, then `oqa knowledge add "<lesson>" --session S --model MODEL` for each lasting lesson (review/approve with `oqa knowledge list --ws NAME` and `oqa knowledge approve --ws NAME --all`). The result workbook path is in `oqa status --ws NAME`.

Use the user's existing Odoo instance and credentials. Other commands: `oqa regress --ws NAME --env ENV`, `oqa script FILE --ws NAME`, `oqa stop --session ID`, `oqa sitemap find --ws NAME text`.

## Rules the tool enforces

- Basis: BD > testcase > app. The current app behaviour is never the basis.
- What a testcase checks is done and verified on the screen. RPC only prepares data the testcase does not check.
- Run database checks with PgAdmin evidence only when requested and configured for that workspace.
- Saved scripts must pass a second time with new data before they are kept.
