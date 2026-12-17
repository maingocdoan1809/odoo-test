# Test process (coordinator + batch runner)

Steps to run a workbook: `skills/odoo-test/SKILL.md`. This file is the process: who does what, the gates, what to measure. The design follows the D0067 run (104 cases, 277 steps): one script per case, many cases in one browser, evidence per step.

## Roles

| Role | Does | Never does |
|---|---|---|
| Coordinator (the AI session you are in) | reads the workbook, analyses cases, writes one script per case, runs `oqa batch`, reports | start another AI CLI or a sub-agent per case |
| `oqa` (Python) | browser, checks, evidence (picture before and after every step, red outline on the checked target), lint, error class, replay, Excel, dashboard | decide a verdict from RPC data |
| User | confirms the plan on the dashboard, picks BD vs testcase, approves knowledge, decides ENV blockers | |

## Stages and gates

| # | Stage | Gate to pass |
|---|---|---|
| 1 | Read (`session new`, `cases`) | every case has id, title, steps; doubts printed by `oqa` are resolved |
| 2 | Analyse (`session prompt` -> `import-analysis`) | no missing or unknown ids; each step has a basis (BD > testcase); `under_test`, `setup` and target UI `lang` listed |
| 2a | Environment (`session env-gate`) | hard gate enforced by `oqa batch`: every analysis profile exists in the workspace with a saved password, PgAdmin answers when a case reads the DB, and no case needs a clock the tool cannot set. Only the user waives a requirement (`--waive ID --user-said`) |
| 2b | Lang & Full Sitemap (`session env-check`, `session sitemap`) | hard gate enforced by `oqa batch`: profile Odoo language matches testcase UI language (`--sync-lang` or `--accept-lang`), and every chunk (`1..N`) of every screen in `analysis.screens` has been read in full in that language |
| 3 | Approve (dashboard) | `session env-check` shown to the user; the user confirms; the plan hash must match |
| 4 | Scripts | `oqa lint` passes; steps match the approved ones; no CSS, ids, sleeps or values of one run |
| 5 | Run (`oqa batch`) | one browser per profile group; per case: its own steps, evidence, verdict; a browser error retries that case once |
| 5b | Repair | a BLOCKED/ERROR case (class UI, SCRIPT, SETUP, TOOL_GAP) is never final on the first try: `oqa session repair` lists the error, the `o.free('ui', ...)` calls the tool suggests and the guidance; the coordinator edits the script, `oqa session repair --run` reruns only edited scripts. At most 2 repairs per case, then `repair_exhausted`. ENV and PRODUCT are not repaired by editing. The session does not close while a case still has repairs left; `oqa session repair --giveup [--ids ...]` keeps those cases BLOCKED and lets it close |
| 5c | Judge FAIL (`session triage`) | every FAIL gets a class (product, script, env, bd) and a note before anything is reported; product needs a BD reference; the session does not close with a FAIL unjudged |
| 6 | Evidence | every approved step has a before and an after picture, or a BLOCKED reason; `evidence_gaps` lists the rest |
| 7 | Report | the workbook is exported from the stored results; a failure keeps the results and `oqa report` retries it |

## When no o.* method fits (TOOL_GAP)

Every failure of an `o.*` command carries the controls visible on screen and ready `o.free('ui', why=..., op=..., name=|field=, within=, nth=)` calls. `o.free('ui')` acts by role, label, text or field name (no CSS), picks the editable match when a field is shown twice, takes before/after pictures, and lists candidates when it cannot decide. Prove the result with an `o.expect_*`. A tool gap seen in two cases belongs in `oqa/ui/` with a test (CLAUDE.md), after the batch.

## Grouping

- By profile and session: cases with the same workspace, environment, profile and locale share a browser.
- By data and load: cases that change global settings run alone and in sequence; a very large data set runs alone with `--parallel 1`.
- By screen: only for finding evidence on the dashboard.

## What to measure per run (`oqa session summary`)

PASS/FAIL/BLOCKED counts and why each BLOCKED (ENV = setting/module missing, TOOL = our bug); steps without a before/after picture; seconds per case; browser retries (`batch_retry` events).

## Hidden, locked or missing controls and form warnings

- A control the approved testcase requires that the view hides, locks or lacks ends the step as FAIL with the expression and values that cause it (`ProductDefect`, class PRODUCT, `verdict_source=view_proof`). If it is hidden only because a condition in the step's `when` is not set on screen, it is a script problem. Details: PLAN.md section 4e.
- `result.json` has `findings` (also per step): the form simulation's warnings. They never change a verdict. `oqa form plan XMLID --ws W --set a=v` shows the same answers without a browser.
