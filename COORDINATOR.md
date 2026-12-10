# Test process (coordinator + sub-agents)

Steps to run a workbook: `skills/odoo-test/SKILL.md`. This file is the process: who does what, the gates, what to measure. Decision: PLAN.md §12 item 6 (07/12/2026).

## Roles

| Role | Does | Never does |
|---|---|---|
| Coordinator (the AI session you are in) | reads the workbook, analyses cases, answers questions, starts and wakes agents, reports | start `claude`/`codex`/`copilot` (`store.ask_agent` refuses it in a `mode: coordinator` session) |
| `oqa-case` sub-agent (agents/oqa-case.md), one per case, starts empty | `session next` → writes the script or a PROBE → `session reply`, until DONE | read files, call Odoo, edit the repo |
| `oqa-advisor` (read-only, stronger model) | one fix when a case repeated the same error twice (`advisor_needed`) | edit anything |
| `oqa-reviewer` (read-only, independent) | APPROVE/REJECT a PASS from its checks and screenshots | trust the case agent's own verdict |
| `oqa` (Python) | browser, checks, evidence, lint, preflight, error class (ENV/SCRIPT/UI/PRODUCT), replay, Excel | decide a verdict from RPC data |
| User | confirms the plan on the dashboard, picks BD vs testcase, approves knowledge, decides ENV blockers | |

## Stages and gates

| # | Stage | Gate to pass |
|---|---|---|
| 1 | Read (`session new`, `cases`) | every case has id, title, steps; doubts printed by `oqa` are resolved |
| 2 | Analyse (`session prompt` → `import-analysis`) | no missing/unknown ids; each step has a basis (BD > testcase); `under_test` and `setup` listed |
| 3 | Approve (dashboard) | `session env-check` shown to the user first; the user confirms; the plan hash must match. Never `--yes` on your own |
| 4 | Run (one sub-agent per case, `workers` at a time) | lint → preflight (fields/columns exist for this profile, no browser yet) → browser run |
| 5 | Verdict | PASS needs a UI check per approved expectation; ENV/SCRIPT/UI errors are never FAIL; ERROR is BLOCKED |
| 6 | Independent review | PASS flagged `uses_free` / `uses_debug_data` / `default_value_after_cron` goes to `oqa-reviewer`; REJECT → `reject-pass` |
| 7 | Replay | script passes a second time with new data, in the background; otherwise it is not kept |
| 8 | Close | `session summary`, `session digest`, draft knowledge → the user approves |

## How it stays generic (Odoo base and custom)

1. **Metadata first.** `oqa/odoo/` reads menus, actions (by XML ID), `fields_get`, `get_views` as the profile, evaluates invisible/readonly/required conditions and groups (`meta.py`, `access.py`). Nothing project-specific is in the core.
2. **One UI library.** Every Odoo-base quirk is solved once in `oqa/ui/` with a test. Scripts use only `o.*` calls, with names, never CSS or ids (`lint.py`).
3. **Project knowledge.** Facts about one install (custom fields, settings, widgets) are knowledge drafts the user approves; they enter a case brief by model/screen. They are not code.
4. **Unknown widget or view:** the agent looks (`o.observe()`, PROBE, `o.explore_click`) and the lesson goes to `oqa/ui/` if it is Odoo base, to knowledge if it is project-specific. Known gap: no per-workspace widget registry yet.

## What to measure per run (`oqa session summary`, `oqa status`)

PASS/FAIL/BLOCKED counts and why each BLOCKED (ENV = setting/module missing, TOOL = our bug); `agent_calls` and `fixes` per case; seconds per case (target 1–3 min simple, 4–5 min with files); command error rate (target < 5%); replay PASS rate; PASS that the reviewer rejects.

## Measured on 2026-12-10 (11 hardest cases of the 40-case Odoo 19 session, before → after the changes below)

Agent calls 118 → 73, script repairs 92 → 42, summed case time 5990s → 3945s. ENV cases (B02, B09, B16, B23) BLOCKED in 68–131s instead of 126–910s. Changes: API check in lint, always-hidden field preflight, `session env-check`, UI-made records count as run data, protocol stdout, paged first message, default budget 16 calls, search-by-default-suggestion, one new answer file per turn.
Process lessons seen in the run: the coordinator must re-wake a case agent when the runner sends another turn after the agent reported (`agent_stalled`); an agent that writes to a file it has not read is refused and resends the old script (fixed by one file per turn); a reviewer must read the screenshots, not only the packet.

## Questions to the user

A case agent that needs a decision runs `session ask` (optional `--options "A|B"`). The question is an `agent_question` event; the dashboard shows it in the case and in a banner, the user answers there (`/api/answer` stores a `user_answer`), and the waiting `ask` prints the answer. The coordinator does not answer it: it tells the user which case waits only when the user is not on the dashboard.

## Cost rules

The first message is paged (`session next --part N`, 24k chars a page) so a shell tool never cuts the approved steps; the case comes before the API reference. Each case has an agent-call budget of 16 (workspace `max_agent_calls`, 0 = no limit). Every command a case agent runs re-reads its whole conversation: start empty, pass only LAUNCHER, SID, CID, run only `oqa` commands, no `fork_turns=all`.
