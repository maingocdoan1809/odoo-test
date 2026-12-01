# Agents and models

oqa starts no model and no agent. The host's own agents (Claude Code, Codex, Copilot CLI) do all the work; `oqa next` tells the coordinator exactly which one to start or message, with the model, the agent type and the finished prompt. This page says why, and how each host names the models.

## Roles

| role | model | job |
|---|---|---|
| coordinator (the main session) | whatever the user runs | does `oqa next` and carries out its directives; analyses the cases roughly at the start; never works a case |
| planner | Sonnet class | ONE agent, running in the background ahead of the executors: for the cases not yet at their turn it prepares the resources (route, knowledge, data files, fixtures, per-step plan, how the case groups with others) so that an executor starts at once |
| executor | lowest-cost model (Haiku / Luna) | runs a case in the browser from the planner's bundle, records evidence, fixes basic errors itself (3 tries), and keeps going with the next related case it is sent |
| digest | Sonnet class | drafts the knowledge summary at the end |

An executor that finishes a case is sent the next related case by message (`message_agent`), not replaced: what it learned about the screens saves tokens. The scheduler (`oqa/scheduler.py`) picks the worker by affinity (same screen, same module, same role, its prerequisite ran there, similar difficulty), and retires a worker after `OQA_AGENT_CASES` cases because its context grows. A rerun for suspected leftover data goes to a different worker, so the verdict is independent.

## Models by host

- Claude Code: `Agent` with `subagent_type` and `model` exactly as the directive says (plugin agents `odoo-test:planner` pin Sonnet, `odoo-test:worker` pins Haiku). The PreToolUse hook refuses a spawn or a message that differs from the directive. `/tasks` shows the resolved model.
- Codex: the spawn tool's `model` is the lowest Luna ID in its schema for executors and the mid-tier model for planner and digest; `fork_turns: "none"` when the tool needs a fresh context for a model override. Codex has no hook: oqa refuses worker commands of an agent it did not issue, but cannot check the model.
- Copilot CLI: an available Haiku ID for executors, a Sonnet ID for planner and digest; `model-policy: required` when selected through a custom agent. Same limit as Codex.

If a host cannot use the model or reports another family, stop and tell the user. Never substitute one.

## Capacity

Each executor is a browser on this computer: `oqa workers N` (or `OQA_MAX_WORKERS`, 1 to 32, default 5) sets how many run at once; on a laptop with 4 cores keep it near 3 to 5, because a starved browser times out and reports a failure the application does not have. The planner works at most twice that many cases ahead.

## What each role may run (oqa enforces it)

- planner: `oqa case context`, `oqa ref list`, `oqa planned --catalog|--submit`. Never a browser.
- executor: `oqa live start|act|shot|step|end`, `oqa fixture key|ui|ref`, `oqa pgadmin shot`, `oqa tool` (except the planner's sitemap and knowledge tools), and for its own case `oqa live script|replay` to repair its script. Never `oqa note`, knowledge, `oqa live diagnose` or the plan.
- coordinator: everything else, but none of the executor's commands.

Database verification goes through the browser executor. The planner includes the approved columns and fixture key in the browser plan. The executor runs `oqa pgadmin shot` and records its verdict with `oqa live step`. [Database evidence](evidence.md#database-evidence-pgadmin)

An agent that is stuck (a control that is not there, data or a file missing, a result it cannot judge) sends the coordinator ONE message (`SendMessage` to `main`) and waits; the coordinator decides (fixes the plan or the data, runs `oqa live diagnose CASE --category automation|precondition ...`, or gives the words to close BLOCKED/PENDING). A pending question to the user stops every worker, so the coordinator asks once and only for what a person must decide.

## Knowledge summary

Agents do not write notes. The coordinator keeps each agent's final report (`oqa next --done AGENT --directive ID --report-file FILE` stores it in the shared notes); `oqa report` writes the workbook and keeps the session in REPORT while a summary is owed; `oqa next` then issues ONE digest agent, which drafts it with `oqa knowledge draft --file`, and the user edits, scopes and saves or skips it on the dashboard.
