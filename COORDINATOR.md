# Coordinated mode (design notes)

The steps to run a workbook are in `SKILL.md`. This file explains how the pieces fit; PLAN.md §6 holds the decision.

- The AI session you are in is the coordinator. `oqa` starts no `claude`, `codex` or `copilot` process: `store.ask_agent` refuses it for a session
  created by `oqa session new` (`mode: coordinator`), and `run_session` skips the digest.
- `oqa/run/mailbox.py` replaces the agent call in `flow.run_case`. Each message to the agent is a file `turn-NN.md`; the answer is `answer-NN.txt`
  (`oqa session next` / `reply`). The first message holds the rules, the whole API (`prompts.api()`) and the case (`briefs.bundle`), so the agent reads
  no file. `common/` and `brief.md` are written for the owner to read.
- Events for the coordinator are rows of the session's `events`: `oqa session watch` returns on `confirmed`, `agent_waiting`, `agent_stalled`, `agent_question`,
  `advisor_needed`, `user_hint`, `reviewed`, `case_done`, `stopped`, `error`.
- Quality & memory layers:
  - `oqa-advisor` (`.claude/agents/oqa-advisor.md`, `session advise` + `session hint`): read-only strong model consulted only when a case repeats the same failure twice (`advisor_needed`).
  - `oqa-reviewer` (`.claude/agents/oqa-reviewer.md`, `session review-packet` + `session reject-pass`): independent final AI verdict check on PASS screenshots/checks.
  - `oqa/run/patterns.py`: injects verified `o.open` actions, technical fields, and draft notes from earlier PASS cases on the same screen into later cases' briefs.
  - `oqa/run/runlog.py`: appends structured JSONL to `<session_dir>/runs.log` and prints `oqa session summary`.
- Cost: every command a case agent runs re-reads its whole conversation. Keep agents empty at the start, give them everything in one message, and keep
  them to oqa commands. There is no call limit unless the workspace sets `max_agent_calls`.
