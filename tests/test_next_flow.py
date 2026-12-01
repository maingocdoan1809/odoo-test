"""oqa next: the whole Execute process as a script. A fake planner submits plans and fake executors close cases; the tests check what the coordinator is told at each step."""
from conftest import submit_reviewed
import json
import random

import pytest

from oqa import agents, claims, directives, events, flow, operation_plans, prompts, report, scheduler
from oqa.state import GateError
from test_evidence_replay import approved


def directive_of(answer, action=None):
    found = [d for d in answer["directives"] if action is None or d["action"] == action]
    assert found, [d["action"] for d in answer["directives"]]
    return found[0]


def submit_plan(session, case, hint=None):
    lease = operation_plans.lease_of(session)
    _, items = operation_plans.approved(session)
    plan = {"browser_steps": [step["action"] for step in items[case]["steps"]], "reason": "Browser evidence"}
    if hint:
        plan["group_hint"] = hint
    submit_reviewed(session, case, lease["token"], plan)


def close(session, case, status="PASS"):
    session.begin_attempt(case)
    session.finish_case(case, status, "" if status == "PASS" else "x", "" if status == "PASS" else "precondition")


def test_every_phase_answers_in_the_same_shape(session, ws, tmp_path):
    answer = flow.step(session)
    assert answer["phase"] == "ANALYZE" and answer["v"] == 1 and answer["contract"]
    first = directive_of(answer, "self")
    assert "analyze --template" in first["prompt"] and "planner" in first["prompt"] and first["coordinator_must"] and first["coordinator_must_not"]
    for key in ("directive_id", "action", "step", "why"):
        assert key in first
    approved(session, ws)
    answer = flow.step(session)
    assert answer["phase"] == "EXECUTE"
    assert directive_of(answer, "spawn_agent")["agents"][0]["role"] == "planner"


def test_connect_confirm_and_waiting_for_the_user(session, ws, tmp_path):
    from conftest import filled
    from oqa import analysis
    from oqa.store import write_json

    session.analysis_submitted(document=filled(session.cases(), ws))
    run = directive_of(flow.step(session), "run")
    assert run["run"].endswith(f"connect --ws {session.ws} --session {session.id}")
    session.connected({})
    assert directive_of(flow.step(session), "run")["run"].split()[-5] == "strategy"
    strategy, _ = analysis.strategy(filled(session.cases(), ws), session.cases(), ws)
    write_json(session.dir / "strategy.json", strategy)
    session.strategy_ready(strategy["sha"])
    ask = directive_of(flow.step(session), "ask_user")
    assert "Dashboard" in ask["say"] and ask["then"]["wait"].endswith(f"--session {session.id}")
    session.stop("test")
    assert "stopped" in directive_of(flow.step(session), "ask_user")["why"].lower()


def test_the_planner_is_a_sonnet_agent_with_a_finished_prompt(session, ws):
    approved(session, ws)
    answer = flow.step(session)
    entry = directive_of(answer, "spawn_agent")["agents"][0]
    assert entry["role"] == "planner" and entry["host"]["claude_code"] == {"subagent_type": "odoo-test:planner", "model": "sonnet", "run_in_background": True}
    assert entry["prompt"].startswith(f"[oqa:{answer['directives'][0]['directive_id']}/{entry['agent_id']}]")
    assert "{{" not in entry["prompt"] and operation_plans.lease_of(session)["token"] in entry["prompt"]
    assert entry["prompt_sha"] == directives.sha(entry["prompt"])
    assert all(stage == "planning" for stage in answer["pipeline"].values()) and answer["orphans"] == []
    again = flow.step(session)                                              # nothing changed: no second planner, no duplicate
    assert [d["action"] for d in again["directives"]] == ["wait"]


def test_a_submitted_plan_goes_to_an_executor_at_once(session, ws):
    approved(session, ws)
    flow.step(session)
    case = operation_plans.lease_of(session)["cases"][0]
    submit_plan(session, case)
    answer = flow.step(session)
    spawn = directive_of(answer, "spawn_agent")["agents"][0]
    assert spawn["role"] == "executor" and spawn["case"] == case and spawn["host"]["claude_code"]["model"] == "haiku"
    assert spawn["host"]["claude_code"]["subagent_type"] == "odoo-test:worker"
    assert f"oqa live start {case} --agent {spawn['agent_id']}" in spawn["prompt"] or f"live start {case} --agent {spawn['agent_id']}" in spawn["prompt"]
    assert claims.table(session)[case]["agent"] == spawn["agent_id"] and agents.get(session, spawn["agent_id"])["cur"] == case
    assert answer["pipeline"][case] == "executing" and answer["orphans"] == []


def test_the_executor_that_finished_gets_the_next_case_by_message_not_by_a_new_agent(session, ws, monkeypatch):
    monkeypatch.setenv("OQA_MAX_WORKERS", "1")
    approved(session, ws)
    flow.step(session)
    cases = operation_plans.lease_of(session)["cases"]
    submit_plan(session, cases[0])
    submit_plan(session, cases[1])
    first = directive_of(flow.step(session), "spawn_agent")["agents"][0]
    agent = first["agent_id"]
    close(session, first["case"])
    agents.touch(session, agent)
    answer = flow.step(session, done=agent)
    message = [d for d in answer["directives"] if d["action"] == "message_agent"]
    spawned = [d for d in answer["directives"] if d["action"] == "spawn_agent" and d["agents"][0]["role"] == "executor"]
    assert message and message[0]["agents"][0]["to"] == agent and message[0]["agents"][0]["tool"] == "SendMessage"
    assert "Your next case is" in message[0]["agents"][0]["message"] and not [s for s in spawned if s["agents"][0]["case"] == message[0]["agents"][0]["case"]]
    assert agents.get(session, agent)["done"] == [first["case"]] and agents.get(session, agent)["cur"] == message[0]["agents"][0]["case"]


def test_the_cap_limits_the_executors(session, ws, monkeypatch):
    monkeypatch.setenv("OQA_MAX_WORKERS", "1")
    approved(session, ws)
    flow.step(session)
    cases = operation_plans.lease_of(session)["cases"]
    for case in cases:
        submit_plan(session, case)
    answer = flow.step(session)
    assert len([d for d in answer["directives"] if d["action"] == "spawn_agent"]) == 1
    waiting = [c for c, why in answer["waiting_on"].items() if "slots" in why or "PASS first" in why]
    assert waiting and answer["orphans"] == []


def test_an_agent_that_stopped_without_closing_its_case_is_told_once_then_replaced(session, ws):
    approved(session, ws)
    flow.step(session)
    case = operation_plans.lease_of(session)["cases"][0]
    submit_plan(session, case)
    agent = directive_of(flow.step(session), "spawn_agent")["agents"][0]["agent_id"]
    agents.touch(session, agent)
    again = flow.step(session, done=agent)
    assert directive_of(again, "message_agent")["agents"][0]["to"] == agent
    agents.touch(session, agent)
    second = flow.step(session, done=agent)
    assert not agents.get(session, agent)["alive"] and claims.table(session)[case]["agent"] != agent
    replacement = [d for d in second["directives"] if d["action"] == "spawn_agent" and d["agents"][0].get("case") == case]
    assert replacement and replacement[0]["agents"][0]["agent_id"] != agent


def test_an_agent_that_never_started_is_replaced(session, ws, monkeypatch):
    approved(session, ws)
    flow.step(session)
    case = operation_plans.lease_of(session)["cases"][0]
    submit_plan(session, case)
    agent = directive_of(flow.step(session), "spawn_agent")["agents"][0]["agent_id"]
    assert flow.actionable(session) == [] or all("not carried out" not in r for r in flow.actionable(session))
    agents.update(session, agent, awaiting={"directive": "d-0002", "at": flow.time.time() - flow.STALE_S - 5})
    answer = flow.step(session)
    assert not agents.get(session, agent)["alive"] and [e for e in events.read(session.dir) if e["kind"] == "agent_lost"]
    assert any(d["action"] == "spawn_agent" and d["agents"][0].get("case") == case and d["agents"][0]["agent_id"] != agent for d in answer["directives"])


def test_a_case_that_needs_the_user_waits_while_the_others_run_and_is_asked_once_at_the_end(session, ws):
    approved(session, ws)
    flow.step(session)
    lease = operation_plans.lease_of(session)
    _, items = operation_plans.approved(session)
    held = "ORD-002"
    for case in lease["cases"]:
        plan = {"browser_steps": [s["action"] for s in items[case]["steps"]], "reason": "r"}
        if case == held:
            plan["needs_user"] = [f"which file for {case}?"]
        submit_reviewed(session, case, lease["token"], plan)
    answer = flow.step(session)
    assert not session.state()["waiting"] and not [d for d in answer["directives"] if d["action"] == "ask_user"]     # others still have work: nobody is stopped
    assert answer["pipeline"][held] == "asking" and "answer" in answer["waiting_on"][held]
    assert all(d["agents"][0]["case"] != held for d in answer["directives"] if d["action"] == "spawn_agent")
    asked = None
    for _ in range(6):
        busy = [(n, r) for n, r in agents.load(session).items() if not n.startswith("_") and r["role"] == "executor" and r["alive"] and r["cur"]]
        for name, rec in busy:
            agents.touch(session, name)
            close(session, rec["cur"])
            answer = flow.step(session, done=name)
        answer = flow.step(session)
        asked = [d for d in answer["directives"] if d["action"] == "ask_user"]
        if asked:
            break
    assert asked and f"which file for {held}" in asked[0]["say"] and session.state()["waiting"]
    assert flow.step(session)["directives"][0]["action"] == "ask_user"          # still waiting: the same question, not a new one


def test_a_bad_group_hint_is_refused(session, ws):
    approved(session, ws)
    flow.step(session)
    case = operation_plans.lease_of(session)["cases"][0]
    with pytest.raises(GateError, match="group_hint"):
        submit_plan(session, case, {"screens": "Báo giá", "difficulty": 9})
    submit_plan(session, case, {"screens": ["Báo giá"], "module": "sale", "profile": "Admin", "difficulty": 2})


def test_report_phase_writes_the_report_then_the_digest_then_closes(session, ws, monkeypatch):
    approved(session, ws)
    flow.step(session)
    for case in session.state()["results"] or []:
        pass
    order = json.loads((session.dir / "strategy.json").read_text(encoding="utf-8"))["order"]
    for case in order:
        close(session, case, "PASS")
    assert session.state()["phase"] == "REPORT"
    run = directive_of(flow.step(session), "run")
    assert run["run"].split()[-5] == "report"
    monkeypatch.setattr(flow.knowledge_flow, "pending", lambda s: "The user has not saved or skipped the knowledge summary on the dashboard: run oqa wait.")
    assert directive_of(flow.step(session), "ask_user")
    monkeypatch.setattr(flow.knowledge_flow, "pending", lambda s: "The knowledge summary was not made: x")
    monkeypatch.setattr(flow.knowledge_flow, "digest", lambda s: "LESSONS")
    digest = directive_of(flow.step(session), "spawn_agent")["agents"][0]
    assert digest["role"] == "digest" and digest["host"]["claude_code"]["model"] == "sonnet" and "LESSONS" in digest["prompt"]


# --- the invariant: no case is ever left on its own ---------------------------------------------
@pytest.mark.parametrize("seed", range(12))
def test_no_case_is_ever_an_orphan(session, ws, monkeypatch, seed):
    rng = random.Random(seed)
    monkeypatch.setenv("OQA_MAX_WORKERS", str(rng.choice([1, 2, 3])))
    monkeypatch.setenv("OQA_AGENT_CASES", str(rng.choice([1, 2, 6])))
    approved(session, ws)
    for _ in range(60):
        answer = flow.step(session)
        assert answer.get("orphans", []) == [], answer
        state = session.state()
        if state["phase"] != "EXECUTE":
            break
        lease = operation_plans.lease_of(session)
        busy = [(name, rec) for name, rec in agents.load(session).items() if not name.startswith("_") and rec["role"] == "executor" and rec["alive"] and rec["cur"]]
        assert len(busy) <= claims.max_workers()
        moves = []
        if lease:
            _, items = operation_plans.approved(session)
            ready = operation_plans.current(session, items)
            todo = [c for c in lease["cases"] if c not in ready and c not in state["results"]]
            if todo:
                moves.append(("plan", todo[0]))
        for name, rec in busy:
            moves.append(("close", name, rec["cur"]))
        if not moves:
            continue
        move = rng.choice(moves)
        if move[0] == "plan":
            submit_plan(session, move[1])
        else:
            _, name, case = move
            agents.touch(session, name)
            close(session, case, rng.choice(["PASS", "PASS", "PASS", "BLOCKED"]))
            flow.step(session, done=name)
    assert session.state()["phase"] in ("EXECUTE", "REPORT")


def test_every_command_in_an_agent_prompt_is_written_out_in_full(session, ws):
    import re
    import sys

    approved(session, ws)
    flow.step(session)
    case = operation_plans.lease_of(session)["cases"][0]
    submit_plan(session, case)
    entry = directive_of(flow.step(session), "spawn_agent")["agents"][0]
    prompt, agent = entry["prompt"], entry["agent_id"]
    commands = re.findall(r"`([^`]*oqa[^`]*)`", prompt)
    assert commands and all(not c.startswith("oqa ") for c in commands if " live " in c or " fixture " in c)
    assert all(f"--ws {session.ws} --session {session.id}" in c for c in commands if " live " in c or " fixture " in c or " pgadmin " in c)
    assert all(f"--agent {agent}" in c for c in commands if re.search(r" (live (start|act|step|end|shot)|fixture|pgadmin|tool) ", c))
    assert sys.executable in prompt and "`oqa live" not in prompt


def test_a_slot_stays_taken_until_the_agent_has_reported(session, ws, monkeypatch):
    monkeypatch.setenv("OQA_MAX_WORKERS", "1")
    approved(session, ws)
    flow.step(session)
    cases = operation_plans.lease_of(session)["cases"]
    submit_plan(session, cases[0])
    submit_plan(session, cases[1])
    first = directive_of(flow.step(session), "spawn_agent")["agents"][0]
    close(session, first["case"])                                             # the case has its result; its agent has not reported yet
    answer = flow.step(session)
    assert not [d for d in answer["directives"] if d["action"] in ("spawn_agent", "message_agent") and d["agents"][0]["role"] == "executor"]
    assert flow.busy_count(session) == 1
    agents.touch(session, first["agent_id"])
    answer = flow.step(session, done=first["agent_id"])
    assert directive_of(answer, "message_agent")["agents"][0]["to"] == first["agent_id"]       # the same agent, not a new one


def test_the_case_of_a_lost_agent_is_free_again_at_once(session, ws):
    approved(session, ws)
    flow.step(session)
    case = operation_plans.lease_of(session)["cases"][0]
    submit_plan(session, case)
    agent = directive_of(flow.step(session), "spawn_agent")["agents"][0]["agent_id"]
    agents.touch(session, agent)
    session.begin_attempt(case)
    events.append(session.dir, "case_started", case=case, attempt=1)               # the agent got as far as starting it
    for _ in range(2):
        answer = flow.step(session, done=agent)
        agents.touch(session, agent) if agents.get(session, agent)["alive"] else None
    assert not agents.get(session, agent)["alive"]
    replacement = [d for d in answer["directives"] if d["action"] == "spawn_agent" and d["agents"][0].get("case") == case]
    assert replacement and replacement[0]["agents"][0]["agent_id"] != agent


# --- the pure scheduler ----------------------------------------------------------------------
def prof(case, screens=(), module="", d=2, parents=()):
    return {"id": case, "screens": set(screens), "module": module, "profile": "", "difficulty": d, "parents": set(parents)}


def test_a_related_case_goes_to_the_worker_that_knows_the_screen():
    workers = [("exec-1", [prof("A", ["báo giá"], "sale")]), ("exec-2", [prof("B", ["hóa đơn"], "account")])]
    out = scheduler.choose([("C", prof("C", ["báo giá"], "sale"))], workers, busy=0, cap=5, limit=6)
    assert out[0][:2] == ("C", "exec-1")


def test_a_child_goes_to_the_worker_of_its_parent():
    workers = [("exec-1", [prof("A", ["x"], "m", 2)]), ("exec-2", [prof("P", ["y"], "n", 2)])]
    assert scheduler.choose([("C", prof("C", [], "", 2, parents=["P"]))], workers, 0, 5, 6)[0][1] == "exec-2"


def test_a_full_or_avoided_worker_is_skipped_and_the_cap_holds():
    workers = [("exec-1", [prof("A")] * 3), ("exec-2", [prof("B")])]
    assert scheduler.choose([("C", prof("C"))], workers, 0, 5, limit=3)[0][1] == "exec-2"
    assert scheduler.choose([("C", prof("C"))], workers, 0, 5, limit=3, avoid={"C": {"exec-2"}})[0][1] is None
    assert len(scheduler.choose([(c, prof(c)) for c in "CDE"], [], busy=3, cap=4, limit=6)) == 1
    assert scheduler.choose([("C", prof("C"))], [], busy=4, cap=4, limit=6) == []


def test_retire_when_full_or_nothing_is_left():
    workers = [("a", [prof("1")] * 6), ("b", [prof("2")])]
    assert scheduler.retire(workers, 6, True) == ["a"]
    assert scheduler.retire(workers, 6, False) == ["a", "b"]


def test_the_limit_of_cases_per_agent_is_configurable(monkeypatch):
    assert scheduler.life() == scheduler.DEFAULT_LIFE
    monkeypatch.setenv("OQA_AGENT_CASES", "3")
    assert scheduler.life() == 3
    monkeypatch.setenv("OQA_AGENT_CASES", "999")
    assert scheduler.life() == 50


# --- the registry and the roles ------------------------------------------------------------------
def test_a_worker_command_needs_an_agent_the_session_issued(session, ws):
    approved(session, ws)
    with pytest.raises(GateError, match="--agent"):
        agents.require(session, None, "executor", "ORD-001")
    with pytest.raises(GateError, match="not a live executor"):
        agents.require(session, "exec-9", "executor", "ORD-001")
    name = agents.next_id(session, "planner")
    agents.register(session, "planner", name)
    with pytest.raises(GateError, match="not a live executor"):
        agents.require(session, name, "executor", "ORD-001")


def test_the_coordinator_cannot_run_the_executors_commands(session, ws, capsys):
    from oqa import cli

    approved(session, ws)
    for argv in (["live", "start", "ORD-001"], ["fixture", "key", "--case", "ORD-001", "--label", "x"], ["tool", "ORD-001", "capture_id"]):
        assert cli.main([*argv, "--ws", session.ws, "--session", session.id]) == 2
        assert "--agent" in capsys.readouterr().err
    name = agents.next_id(session, "executor")
    agents.register(session, "executor", name)
    assert cli.main(["note", "my lesson", "--agent", name, "--ws", session.ws, "--session", session.id]) == 2
    assert "coordinator's" in capsys.readouterr().err
    assert cli.main(["tool", "ORD-001", "context", "--agent", name, "--ws", session.ws, "--session", session.id]) == 2        # the planner's lookup
    from oqa import cli as _cli
    assert "search" not in _cli.PLANNER_TOOLS                                                                              # the Odoo search box is the executor's own action


# --- prompts --------------------------------------------------------------------------------------
def test_every_agent_prompt_has_its_sections_and_no_loose_placeholder():
    agent_prompts = [n for n in prompts.names() if not n.startswith("self_")]
    assert {"planner", "executor", "executor_catalog", "executor_next", "repair", "digest", "regenerate"} <= set(agent_prompts)
    for name in agent_prompts:
        text = prompts.template(name)
        assert text.lstrip().startswith("{{marker}}"), name
        for section in prompts.SECTIONS:
            assert any(line.strip().startswith(section) for line in text.splitlines()), (name, section)
    assert "DO NOT" in prompts.template("self_analyze")


def test_a_prompt_with_a_missing_value_is_refused():
    with pytest.raises(ValueError, match="needs"):
        prompts.render("planner", marker="x")


def test_a_read_that_meets_a_file_being_swapped_in_tries_again(tmp_path, monkeypatch):
    from pathlib import Path

    from oqa.store import read_json, write_json

    target = tmp_path / "agents.json"
    write_json(target, {"a": 1})
    real, calls = Path.read_text, []

    def flaky(self, *args, **kwargs):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError(13, "Permission denied")        # Windows, while another process replaces the file
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", flaky)
    assert read_json(target) == {"a": 1} and len(calls) == 3


def test_a_case_that_keeps_losing_its_agents_is_not_given_to_a_fourth(session, ws):
    approved(session, ws)
    flow.step(session)
    case = operation_plans.lease_of(session)["cases"][0]
    submit_plan(session, case)
    seen = []

    def step(**kw):
        answer = flow.step(session, **kw)
        seen.extend(d["agents"][0]["agent_id"] for d in answer["directives"]
                    if d["action"] == "spawn_agent" and d["agents"][0]["role"] == "executor" and d["agents"][0].get("case") == case)

    step()
    for _ in range(12):
        alive = [n for n, r in agents.load(session).items() if not n.startswith("_") and r["role"] == "executor" and r["alive"] and r.get("cur") == case]
        if not alive:
            break
        agents.touch(session, alive[0])
        step(done=alive[0])                                                  # it stops without closing the case: told once, then lost
    assert len(seen) == flow.MAX_LOST_PER_CASE, seen
    assert flow.view(session)["pipeline"][case] != "executing"


def test_a_planner_that_keeps_coming_back_without_a_plan_is_not_sent_more_windows(session, ws):
    approved(session, ws)
    flow.step(session)
    planner = [n for n, r in agents.load(session).items() if not n.startswith("_") and r["role"] == "planner"][0]
    messages, asked = 0, False
    for _ in range(8):
        agents.touch(session, planner)
        answer = flow.step(session, done=planner)                           # it ends without submitting anything
        messages += sum(1 for d in answer["directives"] if d["action"] == "message_agent" and d["agents"][0]["role"] == "planner")
        asked = asked or any(d["action"] == "ask_user" for d in answer["directives"])
    assert messages <= flow.MAX_EMPTY_WINDOWS and asked
    assert session.state()["waiting"]
    session.answer("Planner configuration fixed")
    assert directive_of(flow.step(session), "message_agent")["agents"][0]["role"] == "planner"


def test_executor_limit_waits_for_other_cases_then_user_can_retry(session, ws):
    approved(session, ws)
    flow.step(session)
    lease = operation_plans.lease_of(session)
    for case in lease["cases"]:
        submit_plan(session, case)
    case = lease["cases"][0]
    flow.step(session, done="plan-1")
    for _ in range(12):
        active = [(name, rec["cur"]) for name, rec in agents.load(session).items()
                  if not name.startswith("_") and rec["role"] == "executor" and rec["alive"] and rec["cur"]]
        if not active:
            break
        for name, current in active:
            agents.touch(session, name)
            if current != case:
                close(session, current)
            flow.step(session, done=name)
    assert session.state()["waiting"]["recovery"]["cases"] == [case]
    assert flow.view(session)["orphans"] == []
    session.answer("Browser configuration fixed")
    retry = flow.step(session)
    assert any(a["case"] == case for d in retry["directives"] for a in d.get("agents", []))


def test_last_case_report_waits_for_executor_and_script_repair(session, ws, tmp_path, monkeypatch):
    approved(session, ws)
    order = operation_plans.approved(session)[0]["order"]
    for case in order:
        close(session, case)
    agents.register(session, "executor", "exec-1", directive="d-0000", cur=order[-1])
    script = tmp_path / "saved.py"
    script.touch()
    monkeypatch.setattr(flow.live, "script_file", lambda *_: script)
    monkeypatch.setattr(flow.settle, "replay_check", lambda *_: "script did not replay")
    assert [d["action"] for d in flow.step(session)["directives"]] == ["wait"]
    with pytest.raises(GateError, match="still being settled"):
        report.finish(session, ws)
    answer = flow.step(session, done="exec-1", directive="d-0000")
    repair = directive_of(answer, "message_agent")
    assert len(answer["directives"]) == 1
    assert [d["action"] for d in flow.step(session)["directives"]] == ["wait"]
    monkeypatch.setattr(flow.settle, "replay_check", lambda *_: None)
    answer = flow.step(session, done="exec-1", directive=repair["directive_id"])
    assert directive_of(answer, "run")["run"].split()[-5] == "report"


def test_digest_that_leaves_no_draft_is_retried_with_a_limit(session, ws):
    approved(session, ws)
    for case in operation_plans.approved(session)[0]["order"]:
        close(session, case)
    claims.add_note(session, "main", "A workspace observation")
    directive_of(flow.step(session), "run")
    answer = flow.step(session)
    for _ in range(flow.MAX_DIGEST_FAILURES):
        agent = directive_of(answer, "spawn_agent")["agents"][0]
        assert agent["role"] == "digest"
        answer = flow.step(session, done=agent["agent_id"])
    assert directive_of(answer, "ask_user") and session.state()["waiting"]
    session.answer("Digest configuration fixed")
    assert directive_of(flow.step(session), "spawn_agent")["agents"][0]["role"] == "digest"


def test_last_executor_without_a_notification_is_settled_after_the_deadline(session, ws, monkeypatch):
    approved(session, ws)
    order = operation_plans.approved(session)[0]["order"]
    for case in order:
        close(session, case)
    agents.register(session, "executor", "exec-1", directive="d-0000", cur=order[-1])
    assert [d["action"] for d in flow.step(session)["directives"]] == ["wait"]
    now = flow.time.time()
    monkeypatch.setattr(flow.time, "time", lambda: now + flow.STALE_S + 1)
    answer = flow.step(session)
    assert answer["settled"][0]["case"] == order[-1]
    assert directive_of(answer, "run")["run"].split()[-5] == "report"


def test_idle_events_are_matched_to_turns_even_with_the_same_timestamp(session, ws):
    approved(session, ws)
    first = directive_of(flow.step(session), "spawn_agent")
    agent = first["agents"][0]["agent_id"]
    stamp = "2026-12-01 10:00:00"
    events.append(session.dir, "agent_idle", agent=agent, directive=first["directive_id"], ts=stamp)
    second = directive_of(flow.step(session), "message_agent")
    delayed = flow.step(session, done=agent, directive=first["directive_id"])
    assert [d["action"] for d in delayed["directives"]] == ["wait"]
    events.append(session.dir, "agent_idle", agent=agent, directive=first["directive_id"], ts=stamp)
    events.append(session.dir, "agent_idle", agent=agent, directive=second["directive_id"], ts=stamp)
    third = directive_of(flow.step(session), "message_agent")
    assert third["directive_id"] != second["directive_id"]


def test_an_executor_cannot_recover_diagnose_or_hand_over_a_case(session, ws, capsys):
    from oqa import cli

    approved(session, ws)
    name = agents.next_id(session, "executor")
    agents.register(session, "executor", name)
    for action in ("recover", "diagnose", "handover"):
        assert cli.main(["live", action, "ORD-001", "--agent", name, "--ws", session.ws, "--session", session.id]) == 2
        assert "coordinator's" in capsys.readouterr().err
