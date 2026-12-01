"""The whole host-agent flow through the real command line: what the coordinator and a sub-agent of Claude Code or Copilot CLI run, in the order they run it.
oqa next issues the planner and the executor, the executor works the case (a fake playwright-cli stands in for the browser), oqa next --done settles it (replays the script), a
generic script is written by an agent and submitted with --candidate, the dashboard's requests reach the coordinator through oqa wait. No model and no CLI is started by oqa."""
from conftest import submit_reviewed
import json

import pytest

from odoofake import approve, fake, live  # noqa: F401  (fixtures and helpers)
from oqa import cli, events, fixtures, live as livemod, operation_plans
from test_live import SCRIPT, pw  # noqa: F401


def oqa(session, *argv, capsys):
    code = cli.main([*argv, "--ws", session.ws, "--session", session.id])
    out = capsys.readouterr()
    return code, out.out, out.err


def next_(session, capsys, *argv):
    code, text, err = oqa(session, "next", *argv, capsys=capsys)
    assert code == 0, err
    return json.loads(text)


def test_a_case_goes_through_plan_agent_settle_and_a_generic_rewrite(live, pw, tmp_path, capsys, monkeypatch):
    session, ws, store = live
    approve(session, ws, store)
    import shutil
    which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: pytest.fail("oqa looked for the Claude CLI") if name == "claude" else which(name, *a, **k))

    answer = next_(session, capsys)                                                                  # the planner, a Sonnet agent, runs ahead
    planner = answer["directives"][0]["agents"][0]
    assert planner["role"] == "planner" and planner["host"]["claude_code"]["model"] == "sonnet"
    lease = operation_plans.lease_of(session)
    _, items = operation_plans.approved(session)
    for case in lease["cases"]:
        submit_reviewed(session, case, lease["token"], {"browser_steps": [s["action"] for s in items[case]["steps"]], "reason": "Browser evidence"})

    answer = next_(session, capsys)                                                                  # the plan is ready: an executor takes the case now
    spawned = {d["agents"][0]["case"]: d["agents"][0] for d in answer["directives"] if d["action"] == "spawn_agent" and d["agents"][0]["role"] == "executor"}
    agent = spawned["T-1"]["agent_id"]
    assert spawned["T-1"]["host"]["claude_code"]["model"] == "haiku" and f"live start T-1 --agent {agent} --ws live" in spawned["T-1"]["prompt"] and "tool T-1 NAME --args" in spawned["T-1"]["prompt"] and f"--agent {agent} --ws live" in spawned["T-1"]["prompt"]
    assert "T-2" not in spawned                                                                      # it depends on T-1

    code, _, err = oqa(session, "tool", "T-1", "capture_id", "--agent", "someone-else", capsys=capsys)
    assert code == 2 and "not a live executor" in err
    code, _, err = oqa(session, "tool", "T-1", "context", "--agent", agent, capsys=capsys)           # the route and the rules are the planner's, not the executor's
    assert code == 2 and "planner's" in err
    code, _, err = oqa(session, "live", "start", "T-1", capsys=capsys)                                # the coordinator never works a case
    assert code == 2 and "--agent" in err

    livemod.start(session, "T-1")                                                                    # the agent works the case
    for n in (1, 2, 3, 4):
        livemod.step(session, "T-1", n, "PASS", f"step {n} showed what was expected", target=".o_form_view")
    mine = tmp_path / "case.js"
    mine.write_text(SCRIPT, encoding="utf-8")
    livemod.end(session, "T-1", "PASS", "", script=str(mine))

    report = tmp_path / "report.txt"
    report.write_text("Dữ liệu còn lại: không. Control Save hành xử bình thường.", encoding="utf-8")
    answer = next_(session, capsys, "--done", agent, "--report-file", str(report))
    assert answer["settled"][0]["kind"] == "ok" and "PASS and its saved script replays" in answer["settled"][0]["text"]
    message = [d for d in answer["directives"] if d["action"] == "message_agent"]
    assert message and message[0]["agents"][0]["to"] == agent and message[0]["agents"][0]["case"] == "T-2"      # the same agent takes the dependent case
    code, text, _ = oqa(session, "notes", capsys=capsys)
    assert "Dữ liệu còn lại" in text                                                                 # the agent's report was kept for the knowledge summary

    code, text, _ = oqa(session, "live", "regenerate", "T-1", "--brief", capsys=capsys)
    candidate = tmp_path / "generic.js"
    assert code == 0 and "oqa live regenerate T-1 --candidate" in text and "never write the id of a record" in text.lower()
    candidate.write_text(SCRIPT.replace("ZZ_AUTOTEST_order", fixtures.run_key(session, "T-1", "order")), encoding="utf-8")  # what the sub-agent wrote: a name that is this run's own
    code, text, _ = oqa(session, "live", "regenerate", "T-1", "--candidate", str(candidate), capsys=capsys)
    assert code == 0 and "generic script PASS" in text
    assert [e["status"] for e in events.read(session.dir) if e["kind"] == "script_generalized"] == ["RUNNING", "PASS"]

    with pytest.raises(SystemExit):                                                                 # the old commands are gone: oqa next is the one way
        cli.build_parser().parse_args(["dispatch", "--plan"])


def test_a_rewrite_the_agent_gets_wrong_comes_back_as_a_retry_with_the_reason(live, pw, tmp_path, capsys):
    session, ws, store = live
    approve(session, ws, store)
    livemod.start(session, "T-1")
    for n in (1, 2, 3, 4):
        livemod.step(session, "T-1", n, "PASS", f"step {n} showed what was expected", target=".o_form_view")
    mine = tmp_path / "case.js"
    mine.write_text(SCRIPT, encoding="utf-8")
    livemod.end(session, "T-1", "PASS", "", script=str(mine))
    oqa(session, "live", "regenerate", "T-1", "--brief", capsys=capsys)
    candidate = tmp_path / "bad.js"
    candidate.write_text(SCRIPT.replace("await page.goto('http://x/web');", "await page.waitForTimeout(3000);", 1), encoding="utf-8")
    code, text, _ = oqa(session, "live", "regenerate", "T-1", "--candidate", str(candidate), capsys=capsys)
    assert code == 0 and text.startswith("RETRY T-1") and "fixed delay" in text and "oqa live regenerate T-1 --candidate" in text
    assert livemod.script_file(session, "T-1").read_text(encoding="utf-8") == SCRIPT              # the saved script is untouched until a candidate passes
    code, text, _ = oqa(session, "live", "regenerate", "T-1", "--cancel", capsys=capsys)
    assert code == 0 and "original" in text


def test_what_the_user_presses_on_the_dashboard_reaches_the_coordinator_through_wait_and_next(live, pw, capsys):
    session, ws, store = live
    approve(session, ws, store)
    events.append(session.dir, "dispatch_requested", case="T-1", request="dispatch", by="dashboard")
    events.append(session.dir, "regenerate_requested", case="all", by="dashboard")
    code, text, _ = oqa(session, "wait", "--timeout", "3", capsys=capsys)
    assert code == 0 and "oqa next" in text and "generic script" in text
