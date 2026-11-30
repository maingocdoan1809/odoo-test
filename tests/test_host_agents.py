"""The host's own agents do the cases: oqa hands out the work and checks what comes back, and spawns no CLI."""
import pytest

from oqa import claims, dispatch, events, live, operation_plans
from oqa.state import GateError
from test_evidence_replay import approved


def queue_first(session):
    initial = dispatch.plan(session)
    planner = initial["planner"]
    case = planner["cases"][0]
    _, items = operation_plans.approved(session)
    plan = {"browser_steps": [step["action"] for step in items[case]["steps"]], "reason": "Browser evidence"}
    operation_plans.submit(session, case, planner["token"], plan)
    return planner


def test_plan_claims_the_free_cases_and_writes_one_brief_each(session, ws, monkeypatch):
    approved(session, ws)
    planner = queue_first(session)
    result = dispatch.plan(session)
    assert result["planner"] is None and result["workers"][0]["case"] == planner["cases"][0]
    assert result["workers"] and len({w["case"] for w in result["workers"]}) == len(result["workers"])
    first = result["workers"][0]
    assert first["agent"].startswith("host-") and first["case"] in claims.table(session)
    brief = first["brief"]
    assert f"{dispatch.sys.executable} {dispatch.ENTRY}" in brief and f"--ws {session.ws} --session {session.id}" in brief and f"oqa live start {first['case']}" in brief
    assert "oqa pgadmin shot" in brief and "oqa fixture key" in brief and "Vietnamese" in brief
    again = dispatch.plan(session)                                         # what is held is not handed out twice
    assert not {w["case"] for w in again["workers"]} & {w["case"] for w in result["workers"]}


def test_plan_respects_the_limit(session, ws):
    approved(session, ws)
    queue_first(session)
    assert len(dispatch.plan(session, limit=1)["workers"]) == 1


def test_dispatch_reassigns_a_stale_worker_and_resumes_its_attempt(session, ws, monkeypatch):
    from oqa import cli, dispatch_requests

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

    queue_first(session)
    worker = dispatch.plan(session, limit=1)["workers"][0]
    assert worker["case"] == "ORD-001"
    assert dispatch_requests.of_case(session, "ORD-001")["worker"] == worker["agent"]
    with pytest.raises(GateError, match="does not hold"):
        cli.cmd_live(cli.build_parser().parse_args(["live", "start", "ORD-001", "--agent", "previous",
                                                    "--ws", session.ws, "--session", session.id]))
    resumed, _ = live.start(session, "ORD-001")
    assert resumed["resumed"] and resumed["attempt"] == first["attempt"]
    assert session.state()["attempts"]["ORD-001"] == 1


def test_plan_needs_the_execute_phase(session, ws):
    with pytest.raises(GateError):
        dispatch.plan(session)


def test_settle_says_when_there_is_no_result(session, ws):
    approved(session, ws)
    assert "no result yet" in dispatch.settle(session, "ORD-001")


def test_settle_reopens_a_conclusion_that_blames_leftover_data(session, ws, monkeypatch):
    approved(session, ws)
    recovered = []
    monkeypatch.setattr(live, "recover", lambda s, case, reason: recovered.append((case, reason)))
    with session.update() as state:
        state["results"]["ORD-001"] = {"status": "BLOCKED", "reason": "A record from an earlier run already exists", "category": "precondition"}
    text = dispatch.settle(session, "ORD-001")
    assert "looks environmental" in text and recovered and recovered[0][0] == "ORD-001"


def test_settle_keeps_a_real_failure_and_leaves_the_judgement_to_the_coordinator(session, ws, monkeypatch):
    approved(session, ws)
    monkeypatch.setattr(live, "recover", lambda *a: pytest.fail("a real failure must not be reopened"))
    with session.update() as state:
        state["results"]["ORD-001"] = {"status": "FAIL", "reason": "Quantity -1 was accepted", "category": "application"}
    assert "Judge it yourself" in dispatch.settle(session, "ORD-001")


def test_the_brief_tells_an_agent_the_exact_commands(session, ws):
    approved(session, ws)
    queue_first(session)
    brief = dispatch.plan(session, limit=1)["workers"][0]["brief"]
    assert "oqa fixture key --case" in brief and "oqa pgadmin shot" in brief and "--verified-code" in brief
    assert brief.index("oqa pgadmin shot") < brief.index("oqa live step ", brief.index("oqa pgadmin shot"))      # the picture comes before the step it belongs to


def test_settle_reopens_a_pass_whose_script_does_not_replay_even_after_the_session_reached_report(session, ws, monkeypatch):
    approved(session, ws)
    with session.update() as state:
        state["results"]["ORD-001"] = {"status": "PASS", "reason": "ok", "category": ""}
        state["runs"] = {"ORD-001": 1}
        state["attempts"] = {"ORD-001": 1}
        session._enter(state, "REPORT", "every case has a result")
    live.script_file(session, "ORD-001").parent.mkdir(parents=True, exist_ok=True)
    live.script_file(session, "ORD-001").write_text("// step 1\n", encoding="utf-8")
    monkeypatch.setattr(dispatch, "replay_check", lambda *a: "Step 3 timed out")
    text = dispatch.settle(session, "ORD-001", reopen=True)
    assert "does not replay" in text and "reopened once" in text
    state = session.state()
    assert state["phase"] == "EXECUTE" and "ORD-001" not in state["results"]


def _passed_with_a_script(session, ws):
    approved(session, ws)
    with session.update() as state:
        state["results"]["ORD-001"] = {"status": "PASS", "reason": "ok", "category": ""}
        state["runs"] = {"ORD-001": 1}
        state["attempts"] = {"ORD-001": 1}
        session._enter(state, "REPORT", "every case has a result")
    live.script_file(session, "ORD-001").parent.mkdir(parents=True, exist_ok=True)
    live.script_file(session, "ORD-001").write_text("// step 1\n", encoding="utf-8")


def test_a_script_that_does_not_replay_is_repaired_without_running_the_case_again(session, ws, monkeypatch):
    _passed_with_a_script(session, ws)
    monkeypatch.setattr(dispatch, "replay_check", lambda *a: "Step 1 in ORD-001.spec.js: waitForFunction Timeout 8000ms exceeded")
    text = dispatch.settle(session, "ORD-001")                              # default: the live result is kept
    assert "oqa dispatch --repair ORD-001" in text and "stay as they are" in text
    state = session.state()
    assert state["phase"] == "REPORT" and state["results"]["ORD-001"]["status"] == "PASS"
    brief = dispatch.repair_brief(session, "ORD-001", "Step 1 timed out")
    assert "do NOT run the case again" in brief and "oqa live script ORD-001 --script" in brief and "oqa live replay ORD-001" in brief
    assert f"--ws {session.ws} --session {session.id}" in brief and "Step 1 timed out" in brief


def test_a_workbook_is_written_even_when_a_text_has_terminal_colour_codes(tmp_path):
    from openpyxl import Workbook

    from oqa import report

    record = {"reason": "waiting for locator('article')\x1b[2m call log \x07 done", "steps": [{"actual": "ok\x1b[22m"}]}
    clean = report.scrub(record)
    book = Workbook()
    book.active["A1"], book.active["A2"] = clean["reason"], clean["steps"][0]["actual"]
    book.save(tmp_path / "x.xlsx")
    assert clean["reason"] == "waiting for locator('article') call log  done" and clean["steps"][0]["actual"] == "ok"
