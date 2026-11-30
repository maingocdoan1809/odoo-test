"""What oqa checks by itself when a host agent is done with a case, and how a case is leased to the agent that works it. (Who gets which case is in test_next_flow.py.)"""
import pytest

from oqa import claims, dispatch_requests, live, prompts, settle
from oqa.state import GateError
from test_evidence_replay import approved


def test_the_lease_resumes_the_open_attempt_of_a_stale_worker(session, ws, monkeypatch):
    from oqa import cli

    with session.update() as state:
        state["channel"] = "path"
    approved(session, ws)
    assert claims.claim(session, "previous", "ORD-001")[0] == "ORD-001"
    monkeypatch.setattr(live, "open_browser", lambda *args: "Admin")
    monkeypatch.setattr(live, "_run", lambda *args: "")
    first, _ = live.start(session, "ORD-001")
    now = claims._now()
    monkeypatch.setattr(claims, "_now", lambda: now + claims.LEASE_S + 1)
    assert dispatch_requests.submit(session, "ORD-001")[0]["kind"] == "reassign"

    assert settle.lease(session, "ORD-001", "exec-2")
    assert dispatch_requests.of_case(session, "ORD-001")["worker"] == "exec-2"
    with pytest.raises(GateError, match="does not hold|not a live executor"):
        cli.cmd_live(cli.build_parser().parse_args(["live", "start", "ORD-001", "--agent", "previous", "--ws", session.ws, "--session", session.id]))
    resumed, _ = live.start(session, "ORD-001")
    assert resumed["resumed"] and resumed["attempt"] == first["attempt"]
    assert session.state()["attempts"]["ORD-001"] == 1


def test_a_case_without_a_result_is_reported_as_such(session, ws):
    approved(session, ws)
    assert settle.outcome(session, "ORD-001", "exec-1", 0, 0)["kind"] == "no_verdict"


def test_a_conclusion_that_blames_leftover_data_is_reopened_once(session, ws, monkeypatch):
    approved(session, ws)
    recovered = []
    monkeypatch.setattr(live, "recover", lambda s, case, reason: recovered.append((case, reason)))
    with session.update() as state:
        state["results"]["ORD-001"] = {"status": "BLOCKED", "reason": "A record from an earlier run already exists", "category": "precondition"}
    result = settle.outcome(session, "ORD-001", "exec-1", 0, 0)
    assert result["kind"] == "reopened" and "environmental" in result["text"] and recovered and recovered[0][0] == "ORD-001"
    assert settle.outcome(session, "ORD-001", "exec-1", 0, 1)["kind"] == "ok"                 # not a second time


def test_a_real_failure_is_kept(session, ws, monkeypatch):
    approved(session, ws)
    monkeypatch.setattr(live, "recover", lambda *a: pytest.fail("a real failure must not be reopened"))
    with session.update() as state:
        state["results"]["ORD-001"] = {"status": "FAIL", "reason": "Quantity -1 was accepted", "category": "application"}
    assert settle.outcome(session, "ORD-001", "exec-1", 0, 0)["kind"] == "ok"


def _passed_with_a_script(session, ws):
    approved(session, ws)
    with session.update() as state:
        state["results"]["ORD-001"] = {"status": "PASS", "reason": "ok", "category": ""}
        state["runs"] = {"ORD-001": 1}
        state["attempts"] = {"ORD-001": 1}
        session._enter(state, "REPORT", "every case has a result")
    live.script_file(session, "ORD-001").parent.mkdir(parents=True, exist_ok=True)
    live.script_file(session, "ORD-001").write_text("// step 1\n", encoding="utf-8")


def test_a_script_that_does_not_replay_is_repaired_by_the_same_agent_without_running_the_case_again(session, ws, monkeypatch):
    _passed_with_a_script(session, ws)
    monkeypatch.setattr(settle, "replay_check", lambda *a: "Step 1 in ORD-001.spec.js: waitForFunction Timeout 8000ms exceeded")
    result = settle.outcome(session, "ORD-001", "exec-1", 0, 0)
    assert result["kind"] == "repair" and "Timeout 8000ms" in result["problem"]
    state = session.state()
    assert state["phase"] == "REPORT" and state["results"]["ORD-001"]["status"] == "PASS"            # the live result stays
    brief = prompts.render("repair", marker="[oqa:d-0001/exec-1]", agent="exec-1", session=session.id, workspace=session.ws, oqa_preamble="x", case="ORD-001",
                           problem="Step 1 timed out", script=live.script_file(session, "ORD-001"), scratch="/tmp/oqa-x")
    assert "The live run of ORD-001 PASSED" in brief and "oqa live script ORD-001 --script" in brief and "oqa live replay ORD-001" in brief and "Step 1 timed out" in brief


def test_a_script_that_still_does_not_replay_after_repairs_keeps_the_verdict_and_does_not_rerun_the_case(session, ws, monkeypatch):
    _passed_with_a_script(session, ws)
    monkeypatch.setattr(settle, "replay_check", lambda *a: "Step 3 timed out")
    monkeypatch.setattr(live, "recover", lambda *a: pytest.fail("a script problem must not rerun the whole case"))
    assert settle.outcome(session, "ORD-001", "exec-1", 1, 0)["kind"] == "repair"                 # a second attempt at the script
    result = settle.outcome(session, "ORD-001", "exec-1", settle.MAX_SCRIPT_REPAIRS, 0)
    assert result["kind"] == "kept" and "Replay shows FAIL" in result["text"]
    state = session.state()
    assert state["phase"] == "REPORT" and state["results"]["ORD-001"]["status"] == "PASS"
    assert "record id in a URL" in settle.REPLAY_HINT


def test_the_verdict_stands_when_the_script_cannot_be_fixed(session, ws, monkeypatch):
    _passed_with_a_script(session, ws)
    monkeypatch.setattr(settle, "replay_check", lambda *a: "Step 3 timed out")
    assert settle.outcome(session, "ORD-001", "exec-1", settle.MAX_SCRIPT_REPAIRS, 1)["kind"] == "kept"
    assert session.state()["results"]["ORD-001"]["status"] == "PASS"
