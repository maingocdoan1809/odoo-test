import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from oqa import home, session
from oqa.browser import client, daemon
from oqa.browser.dispatch import envelope
from oqa.cli import main
from oqa.dashboard.live import LivePage
from oqa.run.executor import translate
from recipes import GOOD


class FakePage:
    def screenshot(self, path):
        open(path, "wb").write(b"\x89PNG fake")


class FakeDispatcher:
    """Answers each (verb, args) from `script`, or ok. Records what it received."""

    def __init__(self, script):
        self.script, self.received = script, []

    def execute(self, request):
        self.received.append(request)
        answer = self.script.get(request["command"], lambda r: envelope(0))
        return answer(request) if callable(answer) else answer


def ok(**payload):
    return lambda request: envelope(0, **payload)


@pytest.fixture
def fake_browser(monkeypatch, ready_home):
    """An in-process browser daemon (real HTTP, token, journal) with a scripted dispatcher. Yields start(name, out, script)."""
    threads = []

    def start(name, script):
        out = client.directory(name)
        out.mkdir(parents=True, exist_ok=True)
        live = type("Live", (), {"ws": "rtd", "env": "main", "profile": "admin", "page": FakePage(), "dispatcher": FakeDispatcher(script)})()
        thread = threading.Thread(target=daemon.serve, args=(live, out, name), name=name, daemon=True)
        thread.start()
        while not (out / "daemon.json").is_file():
            thread.join(0.02)
        threads.append(thread)
        return live

    monkeypatch.setattr(client, "start", lambda *a, **k: client.meta(a[0]))
    yield start
    for thread in threads:
        thread.join(5)


def approved_session(session_id):
    from tests.test_recipe import write_recipe as write
    write(session_id, GOOD)
    assert main(["recipe", "approve", session_id, "--offline"]) == 0
    return session.find(session_id)


SCRIPT = {"expect": ok(actual="Báo giá")}


def test_every_command_is_logged_with_its_input_and_output(fake_browser, ready_home):
    live = fake_browser("a", {"menu": ok(data="done")})
    reply = client.call("a", "do", {"command": "menu", "args": {"path": "Sales"}, "op": "menu", "meta": {"case": "C1", "command": "c1"}})
    assert reply["ok"] and reply["data"] == "done"
    events = [json.loads(line) for line in (client.directory("a") / "commands.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [e["event"] for e in events] == ["command", "output"]
    assert events[0]["input"] == {"path": "Sales"} and events[0]["case"] == "C1" and events[1]["data"] == "done"
    assert live.dispatcher.received == [{"command": "menu", "args": {"path": "Sales"}}]
    client.call("a", "close")


def test_the_daemon_refuses_a_request_without_the_token(fake_browser):
    fake_browser("b", {})
    info = client.meta("b")
    request = urllib.request.Request(f"http://127.0.0.1:{info['port']}/call", b"{}", {"X-OQA-Token": "wrong"})
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request, timeout=5)
    assert error.value.code == 403
    client.call("b", "close")


def test_a_failed_operation_does_not_kill_the_daemon(fake_browser):
    fake_browser("c", {})
    with pytest.raises(Exception, match="unknown method"):
        client.call("c", "nope")
    assert client.call("c", "ping")["pid"]
    client.call("c", "close")


def test_oqa_browser_do_prints_input_free_output_and_exits_by_result(fake_browser, capsys):
    fake_browser("default", {"expect": lambda r: envelope(1, "ASSERTION_FAILED", "FAIL", "state differs", expected="Done", actual="Draft")})
    assert main(["browser", "do", "expect.field", "--args", '{"name": "state", "equals": "Done"}']) == 10
    out = capsys.readouterr().out
    assert "FAILED  expect.field" in out and '"Draft"' in out
    assert main(["browser", "do", "teleport"]) == 2
    client.call("default", "close")


@pytest.mark.parametrize("op,reply,status", [
    ("menu", envelope(0, data="x", actual="Báo giá"), "ok"),
    ("expect.field", envelope(1, "ASSERTION_FAILED", "FAIL", "differs", actual="Draft"), "mismatch"),
    ("save", envelope(2, "TOOL_GAP", "TOOL", "save was refused by Odoo with the dialog 'Validation Error': Customer is required"), "refused"),
    ("click", envelope(2, "TOOL_GAP", "TOOL", "timeout after the click"), "unknown"),
    ("click", envelope(2, "WRITE_OUTCOME_UNKNOWN", "TOOL", "browser error"), "unknown"),
    ("set", envelope(2, "TOOL_GAP", "TOOL", "Field 'partner_id' has no unique editable text input."), "locator"),
    ("click", envelope(2, "TOOL_GAP", "TOOL", "Button 'action_confirm' is not visible here."), "locator"),
    ("set", envelope(2, "USAGE", "TOOL", "bad args"), "blocked"),
    ("menu", envelope(2, "BLOCKED", "TOOL", "module not installed"), "blocked"),
])
def test_dispatcher_answers_become_engine_statuses(op, reply, status):
    assert translate(op, reply)["status"] == status


def test_a_session_runs_to_pass_and_leaves_results_pictures_and_a_command_log(fake_browser, session_id, capsys):
    folder = approved_session(session_id)
    live = fake_browser(f"run-{session_id}", {"expect": ok(actual="Đã xác nhận"), "click": ok()})
    capsys.readouterr()
    assert main(["run", session_id, "--headless", "--no-live"]) == 0
    result = home.read_json(folder / "result.json")
    assert result["summary"]["PASS"] == 1
    case = home.read_json(folder / "results" / "TC-SO-01.json")
    assert [(s["n"], s["status"]) for s in case["steps"]] == [(1, "PASS"), (2, "PASS"), (3, "PASS")]
    assert case["steps"][2]["actual"] == "Đã xác nhận" and (folder / case["steps"][2]["shots"][0]).is_file()
    log = [json.loads(line) for line in (folder / "browser" / "commands.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [e["input"] for e in log if e["event"] == "command"][:1] == [{"path": "Bán hàng > Báo giá"}]
    assert {e["case"] for e in log} == {"TC-SO-01"} and [e["command"] for e in log if e["event"] == "command"][:2] == ["c1", "c2"]
    assert len(live.dispatcher.received) == 8


def test_a_changed_recipe_is_not_run(fake_browser, session_id, capsys):
    folder = approved_session(session_id)
    recipe = home.read_json(folder / "recipes" / "TC-SO-01.json")
    recipe["commands"][0]["args"]["path"] = "Kho"
    home.write_json(folder / "recipes" / "TC-SO-01.json", recipe)
    assert main(["run", session_id, "--headless", "--no-live"]) == 2
    assert "changed after it was approved" in capsys.readouterr().err


def test_a_missing_control_pauses_with_a_request_and_resumes_after_a_repair(fake_browser, session_id, capsys):
    folder = approved_session(session_id)
    missing = envelope(2, "TOOL_GAP", "TOOL", "Button 'action_confirm' is not visible here.")
    live = fake_browser(f"run-{session_id}", {"expect": ok(actual="Đã xác nhận"),
                                              "click": lambda r: ok()(r) if r["args"].get("label") else missing,
                                              "snapshot": ok(data={"controls": [{"ref": "@1", "label": "Confirm", "name": "action_confirm"}]})})
    capsys.readouterr()
    assert main(["run", session_id, "--headless", "--no-live"]) == 20
    out = capsys.readouterr().out
    assert "Paused at TC-SO-01 c3" in out and "--resume" in out
    request = home.read_json(folder / "repair" / "TC-SO-01.request.json")
    assert request["command"] == "c3" and request["controls"][0]["label"] == "Confirm"
    home.write_json(folder / "repair" / "TC-SO-01.patch.json", {"args": {"name": "action_confirm", "confirm": True}})
    assert main(["run", session_id, "--headless", "--no-live", "--resume"]) == 20           # refused: it changes what is done
    assert "only locating" in (folder / "repair" / "TC-SO-01.rejected.json").read_text()
    home.write_json(folder / "repair" / "TC-SO-01.patch.json", {"args": {"label": "Confirm"}})
    assert main(["run", session_id, "--headless", "--no-live", "--resume"]) == 0
    assert home.read_json(folder / "results" / "TC-SO-01.json")["status"] == "PASS"
    assert any(r["args"] == {"label": "Confirm"} for r in live.dispatcher.received)


@pytest.mark.parametrize("split_run,first_passes", [(False, True), (True, True), (False, False), (True, False)])
def test_only_passed_cases_share_button_corrections(fake_browser, two_cases, monkeypatch, split_run, first_passes):
    from copy import deepcopy
    from oqa.ui import controls
    folder = session.find(two_cases)
    missing = envelope(2, "TOOL_GAP", "TOOL", "Button 'Confrim order' is not visible here.")
    script = {**SCRIPT, "click": lambda r: envelope(0) if r["args"] == {"label": "Confirm"} else missing}
    if not first_passes:
        script["expect"] = lambda r: envelope(1, actual="Draft") if r["args"].get("equals") == "Confirmed" else envelope(0)
    live = fake_browser(f"run-{two_cases}", script)
    live.o = object()
    monkeypatch.setattr(controls, "button_context", lambda *args: {"model": "sale.order", "view": "form", "action": "sale.orders"})
    for i in (1, 2):
        recipe = deepcopy(GOOD)
        recipe["case"] = f"TC-SO-0{i}"
        if i == 1:
            next(c for c in recipe["commands"] if c["id"] == "c4")["args"]["equals"] = "Confirmed"
        button = next(c for c in recipe["commands"] if c["op"] == "click")
        button.update(id=f"button{i}", args={"label": "Confrim order" if i == 1 else "  CONFRIM   order "})
        home.write_json(folder / "recipes" / f"TC-SO-0{i}.json", recipe)
    assert main(["recipe", "approve", two_cases, "--offline"]) == 0
    frozen = (folder / "approval.json").read_bytes()
    run = ["run", two_cases, "--headless", "--no-live"]
    assert main(run + ["--case", "TC-SO-01"]) == 20
    home.write_json(folder / "repair/TC-SO-01.patch.json", {"args": {"label": "Confirm"}})
    code = main(run + ["--resume"] + (["--case", "TC-SO-01"] if split_run else []))
    if split_run:
        assert code == (0 if first_passes else 10)
        live = fake_browser(f"run-{two_cases}", script)
        live.o = object()
        code = main(run + ["--case", "TC-SO-02"])
    assert (folder / "approval.json").read_bytes() == frozen
    assert home.read_json(folder / "recipes/TC-SO-02.json") == recipe
    if not first_passes:
        assert code == 20 and home.read_json(folder / "results/TC-SO-01.json")["status"] == "FAIL"
        assert home.read_json(folder / "repair/TC-SO-02.request.json")["args"]["label"] == "  CONFRIM   order "
        client.call(f"run-{two_cases}", "close")
        return
    assert code == 0
    clicks = [r["args"] for r in live.dispatcher.received if r["command"] == "click"]
    assert clicks == ([{"label": "Confirm"}] if split_run else [{"label": "Confrim order"}] * 2 + [{"label": "Confirm"}] * 2)
    assert home.read_json(folder / "results/TC-SO-02.json")["status"] == "PASS"
    reuse = [event for event in home.Journal(folder / "journal.jsonl").events() if event["event"] == "patch-reused"]
    assert [(e["case"], e["source"], e["command"]) for e in reuse] == [("TC-SO-02", "TC-SO-01", "button2")]


def test_the_live_view_shows_cases_and_pairs_inputs_with_outputs(fake_browser, session_id, capsys):
    folder = approved_session(session_id)
    fake_browser(f"run-{session_id}", {"expect": ok(actual="Đã xác nhận")})
    main(["run", session_id, "--headless", "--no-live"])
    page = LivePage("t", folder)
    status, body, kind = page.get("/data", {"after": ["0"]})
    data = json.loads(body)
    assert status == 200 and kind == "application/json"
    assert [c["status"] for c in data["cases"]] == ["PASS"]
    pairs = {}
    for event in data["events"]:
        pairs.setdefault(event["key"], set()).add(event["event"])
    assert pairs and all(kinds == {"command", "output"} for kinds in pairs.values())
    later = json.loads(page.get("/data", {"after": [str(data["events"][-1]["seq"])]})[1])
    assert later["events"] == []


def test_the_live_view_serves_only_pictures_inside_the_session(fake_browser, session_id, tmp_path):
    folder = approved_session(session_id)
    (tmp_path / "secret.png").write_bytes(b"x")
    page = LivePage("t", folder)
    assert page.get("/file", {"path": ["../../../../../" + str(tmp_path / "secret.png")]})[0] == 404
    assert page.get("/file", {"path": ["recipes/TC-SO-01.json"]})[0] == 404


def test_the_report_has_a_summary_and_a_sheet_per_case_with_the_picture(fake_browser, session_id, capsys):
    import openpyxl
    from PIL import Image

    folder = approved_session(session_id)
    live = fake_browser(f"run-{session_id}", {"expect": ok(actual="Đã xác nhận")})
    live.page = type("Page", (), {"screenshot": lambda self, path: Image.new("RGB", (40, 20), "white").save(path)})()
    daemon_live = live
    assert main(["run", session_id, "--headless", "--no-live"]) == 0
    book = openpyxl.load_workbook(folder / "report.xlsx")
    assert book.sheetnames == ["Summary", "TC-SO-01"]
    sheet = book["TC-SO-01"]
    assert [c.value for c in sheet[2]] == ["Step", "Action", "Expected", "Actual", "Status", "Screenshot", "Checked by"]
    assert sheet["G5"].value.startswith("Tool\nok: expect.field") and book["Summary"]["E2"].value is None
    assert (sheet["A3"].value, sheet["E3"].value, sheet["D5"].value) == (1, "PASS", "Đã xác nhận") and len(sheet._images) == 3
    assert daemon_live
    capsys.readouterr()
    assert main(["session", "show", session_id]) == 0
    assert "TC-SO-01" in capsys.readouterr().out


def test_every_command_output_carries_how_long_it_took(fake_browser):
    fake_browser("t", {"menu": ok()})
    client.call("t", "do", {"command": "menu", "args": {"path": "Sales"}, "op": "menu", "meta": {"case": "", "command": "c1"}})
    output = [json.loads(line) for line in (client.directory("t") / "commands.jsonl").read_text(encoding="utf-8").splitlines()][-1]
    assert output["event"] == "output" and isinstance(output["ms"], int) and output["ms"] >= 0
    client.call("t", "close")


def test_rerun_forgets_cases_that_did_not_pass_and_keeps_the_passed_ones(fake_browser, session_id, capsys):
    folder = approved_session(session_id)
    fake_browser(f"run-{session_id}", {"expect": ok(actual="Đã xác nhận"), "click": ok()})
    assert main(["run", session_id, "--headless", "--no-live"]) == 0
    state = home.read_json(folder / "run-state" / "TC-SO-01.json")
    assert main(["run", session_id, "--headless", "--no-live", "--rerun"]) == 0
    assert "nothing to run again" in capsys.readouterr().out                                # a PASS is kept
    home.write_json(folder / "run-state" / "TC-SO-01.json", {**state, "status": "BLOCKED"})
    from oqa.run import session_run
    assert session_run.reset(folder) == ["TC-SO-01"] and not (folder / "results" / "TC-SO-01.json").exists()


def test_a_case_without_a_script_pauses_for_the_ai_and_finishes_once_it_hands_in_what_it_saw(fake_browser, two_cases, capsys, tmp_path):
    folder = session.find(two_cases)
    fake_browser(f"run-{two_cases}", {"expect": ok(actual="Đã xác nhận"), "click": ok(), "snapshot": ok(data={"controls": [{"ref": "@1", "label": "Save"}]})})
    assert main(["run", two_cases, "--headless", "--no-live"]) == 20                                  # TC-SO-01 passed, TC-SO-02 has no script
    out = capsys.readouterr().out
    assert "PASS: 1" in out and "Paused at TC-SO-02" in out and "--record" in out and "NOT TESTED" not in out
    request = home.read_json(folder / "repair" / "TC-SO-02.request.json")
    assert request["mode"] == "drive" and request["testcase"]["id"] == "TC-SO-02" and request["controls"][0]["label"] == "Save"
    shot = request["screenshot"]
    steps = home.read_json(folder / "analysis.json")["cases"][1]["steps"]
    bad = tmp_path / "bad.json"
    home.write_json(bad, {"steps": [{"n": s["n"], "status": "PASS", "actual": "", "shots": [shot]} for s in steps]})
    assert main(["run", two_cases, "--case", "TC-SO-02", "--record", str(bad)]) == 2                  # PASS needs what the screen showed
    capsys.readouterr()
    good = tmp_path / "good.json"
    home.write_json(good, {"steps": [{"n": s["n"], "status": "PASS", "actual": "Đã xác nhận", "shots": [shot]} for s in steps]})
    assert main(["run", two_cases, "--case", "TC-SO-02", "--record", str(good)]) == 0
    assert home.read_json(folder / "results" / "TC-SO-02.json")["status"] == "PASS" and not (folder / "repair" / "TC-SO-02.request.json").exists()
    assert main(["run", two_cases, "--headless", "--no-live"]) == 0                                    # nothing left to drive
    assert home.read_json(folder / "result.json")["summary"]["PASS"] == 2


def test_a_recorded_fail_is_a_fail_and_a_second_record_is_refused(fake_browser, two_cases, tmp_path):
    folder = session.find(two_cases)
    fake_browser(f"run-{two_cases}", {"expect": ok(actual="Đã xác nhận"), "click": ok(), "snapshot": ok(data={"controls": []})})
    assert main(["run", two_cases, "--case", "TC-SO-02", "--headless", "--no-live"]) == 20
    steps = home.read_json(folder / "analysis.json")["cases"][1]["steps"]
    record, shot = tmp_path / "record.json", home.read_json(folder / "repair" / "TC-SO-02.request.json")["screenshot"]
    home.write_json(record, {"steps": [{"n": s["n"], "status": "FAIL" if i == 0 else "PASS", "actual": "Nháp", "shots": [shot]} for i, s in enumerate(steps)]})
    assert main(["run", two_cases, "--case", "TC-SO-02", "--record", str(record)]) == 0
    assert home.read_json(folder / "results" / "TC-SO-02.json")["status"] == "FAIL"
    assert main(["run", two_cases, "--case", "TC-SO-02", "--record", str(record)]) == 2


def test_a_confirmed_recipe_that_was_never_approved_runs_as_a_script(fake_browser, session_id):
    folder = approved_session(session_id)
    (folder / "approval.json").unlink()
    session.confirm(folder, ["TC-SO-01"])
    live = fake_browser(f"run-{session_id}", {"expect": ok(actual="Đã xác nhận"), "click": ok()})
    assert main(["run", session_id, "--headless", "--no-live"]) == 0
    assert home.read_json(folder / "approval.json")["digests"].get("TC-SO-01") and len(live.dispatcher.received) == 8


def test_the_dashboard_calls_a_session_done_only_when_every_ready_case_has_a_result(two_cases):
    from oqa.dashboard import readmodel
    folder = session.find(two_cases)
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "PASS", "cursor": 4, "steps": {}, "paused": None})
    home.write_json(folder / "results" / "TC-SO-01.json", {"id": "TC-SO-01", "status": "PASS", "reason": "", "steps": [], "paused": None})
    detail = readmodel.session_detail(two_cases)
    assert detail["phase"] == "ready" and detail["approved"] is True and detail["unapproved"] == ["TC-SO-02"]
    assert detail["runnable"] == ["TC-SO-01", "TC-SO-02"]
    home.write_json(folder / "run-state" / "TC-SO-02.json", {"status": "PASS", "cursor": 4, "steps": {}, "paused": None})
    assert readmodel.session_detail(two_cases)["phase"] == "done"


def test_handoff_keeps_the_scripted_checks_and_never_repeats_input(fake_browser, session_id, tmp_path):
    folder = session.find(session_id)
    session.confirm(folder, ["TC-SO-01"])
    partial = {**GOOD, "handoff": True, "expected": GOOD["expected"][:1],
               "commands": GOOD["commands"][:2] + [{"id": "fill", "step": 2, "op": "set", "args": {"values": {"name": "AUTO_TEST_1"}}}]}
    home.write_json(folder / "recipes/TC-SO-01.json", partial)
    assert main(["recipe", "check", session_id, "--offline"]) == 0
    live = fake_browser(f"run-{session_id}", {"expect": ok(actual="Quotations"), "snapshot": ok(data={"controls": []})})
    run = ["run", session_id, "--headless", "--no-live"]
    assert main(run) == 20
    request = home.read_json(folder / "repair/TC-SO-01.request.json")
    assert request["mode"] == "drive" and request["remaining"] == [2, 3]
    assert request["executed"][-1]["id"] == "fill" and request["completed"][0]["actual"] == "Quotations"
    assert main([*run, "--resume"]) == 20
    record = tmp_path / "record.json"
    home.write_json(record, {"steps": [{"n": n, "actual": "overwrite", "status": "PASS"} for n in (1, 2, 3)]})
    assert main(["run", session_id, "--case", "TC-SO-01", "--record", str(record)]) == 2
    home.write_json(record, {"steps": [{"n": 2, "actual": "Draft", "status": "PASS", "shots": [request["screenshot"]]}, {"n": 3, "actual": "Draft", "status": "FAIL", "shots": [request["screenshot"]]}]})
    assert main(["run", session_id, "--case", "TC-SO-01", "--record", str(record)]) == 0
    assert main(run) == 10
    assert [r["command"] for r in live.dispatcher.received].count("set") == 1
    result = home.read_json(folder / "result.json")["cases"][0]
    assert [(s["status"], s["actual"]) for s in result["steps"]] == [("PASS", "Quotations"), ("PASS", "Draft"), ("FAIL", "Draft")]
    assert result["steps"][1]["commands"][0]["id"] == "fill"
    assert [s["judged_by"] for s in result["steps"]] == ["tool", "ai", "ai"] and result["ai_judged"] == [2, 3]


def test_a_driven_pass_is_backed_by_checks_the_tool_ran_and_refused_when_one_failed(fake_browser, two_cases, tmp_path, capsys):
    folder = session.find(two_cases)
    name = f"run-{two_cases}"
    live = fake_browser(name, {"expect": ok(actual="Nháp"), "snapshot": ok(data={"controls": []})})
    assert main(["run", two_cases, "--case", "TC-SO-02", "--headless", "--no-live"]) == 20
    shot = home.read_json(folder / "repair" / "TC-SO-02.request.json")["screenshot"]
    n1, n2, n3 = [s["n"] for s in home.read_json(folder / "analysis.json")["cases"][1]["steps"]]

    def check(step, value):
        return main(["browser", "do", "expect.field", "--args", json.dumps({"name": "state", "equals": value}), "--name", name, "--case", "TC-SO-02", "--step", str(step)])

    def hand_in(status):
        path = tmp_path / "record.json"
        home.write_json(path, {"steps": [{"n": n1, "status": "PASS", "shots": [shot]}, {"n": n2, "status": status, "shots": [shot]},
                                         {"n": n3, "status": "PASS", "actual": "seen", "shots": [str(folder / shot)]}]})
        return main(["run", two_cases, "--case", "TC-SO-02", "--record", str(path)])

    assert check(n1, "Nháp") == 0
    live.dispatcher.script["expect"] = envelope(1, "ASSERTION_FAILED", "FAIL", "mismatch", actual="Nháp")
    assert check(n2, "Đã xác nhận") == 10
    capsys.readouterr()
    assert hand_in("PASS") == 2 and "a check failed on screen" in capsys.readouterr().err
    assert hand_in("FAIL") == 0
    result = home.read_json(folder / "results" / "TC-SO-02.json")
    assert [s["judged_by"] for s in result["steps"]] == ["tool", "tool", "ai"] and result["ai_judged"] == [n3]
    assert result["steps"][0]["actual"] == "Nháp" and result["steps"][1]["checks"][0]["args"] == {"name": "state", "equals": "Đã xác nhận"}
    assert not Path(result["steps"][2]["shots"][0]).is_absolute()


def test_a_check_needs_both_case_and_step(two_cases, capsys):
    assert main(["browser", "do", "expect.text", "--args", '{"text": "x"}', "--case", "TC-SO-02"]) == 2
    assert "go together" in capsys.readouterr().err


def test_invalid_unapproved_script_goes_to_drive(fake_browser, session_id):
    from oqa.dashboard import readmodel
    folder = session.find(session_id)
    session.confirm(folder, ["TC-SO-01"])
    home.write_json(folder / "recipes/TC-SO-01.json", {"format": "oqa.recipe/1", "case": "TC-SO-01"})
    detail = readmodel.session_detail(session_id)
    assert detail["runnable"] == ["TC-SO-01"] and detail["cases"][0]["problems"]
    fake_browser(f"run-{session_id}", {"snapshot": ok(data={"controls": []})})
    assert main(["run", session_id, "--headless", "--no-live"]) == 20
    assert readmodel.session_detail(session_id)["run"]["paused"]["mode"] == "drive"
    client.call(f"run-{session_id}", "close")


def test_scripts_run_before_the_case_that_waits_for_the_ai(fake_browser, two_cases, tmp_path):
    folder, _, analysis = session.load(two_cases)
    analysis["cases"].reverse()                                                                      # the case without a script comes first
    home.write_json(folder / "analysis.json", analysis)
    fake_browser(f"run-{two_cases}", {"snapshot": ok(data={"controls": []}), "expect": ok(actual="OK")})
    run = ["run", two_cases, "--headless", "--no-live"]
    assert main(run) == 20
    assert home.read_json(folder / "results" / "TC-SO-01.json")["status"] == "PASS"
    record = tmp_path / "steps.json"
    shot = home.read_json(session.request_file(session.find(two_cases), "TC-SO-02"))["screenshot"]
    home.write_json(record, {"steps": [{"n": n, "actual": "OK", "status": "PASS", "shots": [shot]} for n in (1, 2, 3)]})
    assert main(["run", two_cases, "--case", "TC-SO-02", "--record", str(record)]) == 0
    assert main(run) == 0
    assert [c["id"] for c in home.read_json(folder / "result.json")["cases"]] == ["TC-SO-02", "TC-SO-01"]


def test_a_half_done_case_starts_over_when_its_browser_is_gone(fake_browser, session_id, monkeypatch):
    from oqa.run.engine import new_state
    folder = approved_session(session_id)
    home.write_json(folder / "run-state" / "TC-SO-01.json", {**new_state(), "run_key": "old", "cursor": 2})
    live = []
    monkeypatch.setattr(client, "start", lambda name, *a, **k: live.append(fake_browser(name, {"expect": ok(actual="Đã xác nhận")})))
    assert main(["run", session_id, "--headless", "--no-live"]) == 0
    assert len(live[0].dispatcher.received) >= len(GOOD["commands"])                                  # from the first command, not the third
    assert home.read_json(folder / "run-state" / "TC-SO-01.json")["run_key"] != "old"
    assert "restart" in [event["event"] for event in home.Journal(folder / "journal.jsonl").events()]


def keyed(case_id):
    """The sample recipe with a record named by the attempt: a case that may run beside others."""
    from copy import deepcopy
    recipe = deepcopy(GOOD)
    recipe["case"] = case_id
    next(c for c in recipe["commands"] if c["op"] == "set")["args"]["values"] = {"client_order_ref": "AUTO_TEST_{run}"}
    return recipe


def test_only_a_full_script_with_its_own_record_names_runs_beside_others():
    from oqa.run.pool import independent
    assert independent(keyed("TC-SO-01"))
    assert not independent(GOOD) and not independent(None)                                            # fixed names, no script
    assert not independent({**keyed("TC-SO-01"), "handoff": True})
    assert independent({"commands": [{"op": "open", "args": {}}, {"op": "expect.text", "args": {"text": "x"}}]})


@pytest.fixture
def side_by_side(fake_browser, two_cases, monkeypatch):
    """Two independent approved cases. start(script) prepares the browsers, which open when the run asks for them."""
    folder = session.find(two_cases)
    for case_id in ("TC-SO-01", "TC-SO-02"):
        home.write_json(folder / "recipes" / f"{case_id}.json", keyed(case_id))
    assert main(["recipe", "approve", two_cases, "--offline"]) == 0
    opened = {}

    def prepare(script):
        def start(name, ws, env, profile, headed):
            if not client.alive(client.meta(name)):
                opened[name] = (fake_browser(name, script), headed)
        monkeypatch.setattr(client, "start", start)
        return opened
    return two_cases, folder, prepare


def test_two_cases_run_at_the_same_time_with_different_names(side_by_side):
    sid, folder, prepare = side_by_side
    together = threading.Barrier(2, timeout=10)                                                       # breaks when the cases run one after the other

    def meet(request):
        together.wait()
        return envelope(0)
    opened = prepare({"expect": ok(actual="Đã xác nhận"), "new": meet})
    assert main(["run", sid, "--no-live", "--parallel", "3"]) == 0
    assert {name: headed for name, (_, headed) in opened.items()} == {f"run-{sid}": True, f"run-{sid}.2": False}
    states = [home.read_json(folder / "run-state" / f"TC-SO-0{i}.json") for i in (1, 2)]
    assert {s["status"] for s in states} == {"PASS"} and states[0]["run_key"] != states[1]["run_key"]
    rows = home.read_journal(folder / "journal.jsonl")
    assert [r["seq"] for r in rows] == list(range(1, len(rows) + 1))
    assert {e["case"] for e in session.command_events(folder)} == {"TC-SO-01", "TC-SO-02"}
    assert client.running_in(folder) == []


MISSING = envelope(2, "TOOL_GAP", "TOOL", "Button 'x' is not visible here.")


def test_stuck_cases_keep_their_screens_and_go_on_there_once_repaired(side_by_side):
    sid, folder, prepare = side_by_side
    prepare({"expect": ok(actual="Đã xác nhận"), "snapshot": ok(data={"controls": []}),
             "click": lambda r: envelope(0) if r["args"].get("label") == "Đúng" else MISSING})
    assert main(["run", sid, "--no-live", "--parallel", "1"]) == 20
    paused = {c: home.read_json(folder / "run-state" / f"{c}.json") for c in ("TC-SO-01", "TC-SO-02")}
    assert all(s["status"] == "PAUSED" and "aside" not in s and s["paused"]["screenshot"] for s in paused.values())
    assert [s["browser"] for s in paused.values()] == [1, 2] and len(client.running_in(folder)) == 2                    # each its own screen
    for case_id, code in (("TC-SO-01", 20), ("TC-SO-02", 0)):
        home.write_json(folder / "repair" / f"{case_id}.patch.json", {"args": {"label": "Đúng"}})
        assert main(["run", sid, "--no-live", "--parallel", "1", "--resume"]) == code
        state = home.read_json(folder / "run-state" / f"{case_id}.json")
        assert state["status"] == "PASS" and state["run_key"] == paused[case_id]["run_key"]                              # the same attempt goes on
    assert client.running_in(folder) == []


def test_a_case_with_fixed_names_keeps_its_browser_and_the_next_one_gets_another(side_by_side):
    sid, folder, prepare = side_by_side
    for case_id in ("TC-SO-01", "TC-SO-02"):
        home.write_json(folder / "recipes" / f"{case_id}.json", {**GOOD, "case": case_id})
    assert main(["recipe", "approve", sid, "--offline"]) == 0
    clicks = iter([MISSING, MISSING])                                                                # the first case, tried twice
    prepare({"expect": ok(actual="x"), "snapshot": ok(data={"controls": []}), "click": lambda r: next(clicks, None) or envelope(0)})
    assert main(["run", sid, "--no-live", "--parallel", "1"]) == 20
    states = {i: home.read_json(folder / "run-state" / f"TC-SO-0{i}.json") for i in (1, 2)}
    assert (states[1]["status"], states[1]["browser"]) == ("PAUSED", 1) and (states[2]["status"], states[2]["browser"]) == ("PASS", 2)
    assert client.running_in(folder) == [f"run-{sid}"]                                               # only the screen the AI needs stays open
    client.call(f"run-{sid}", "close")


@pytest.mark.parametrize("ends,code", [("PASS", 0), ("FAIL", 10), ("never answers", 20)])
def test_shared_data_is_put_back_however_the_case_ends(side_by_side, ends, code):
    sid, folder, prepare = side_by_side
    back = {"op": "row.open", "args": {"text": "AUTO_TEST_{run} max"}}
    recipe = {**keyed("TC-SO-01"), "cleanup": [[{"op": "row.click", "args": {"text": "never made", "label": "x"}}, {"op": "discard", "args": {}}], [back]]}
    home.write_json(folder / "recipes" / "TC-SO-01.json", recipe)
    assert main(["recipe", "approve", sid, "--offline"]) == 0
    got = []
    wrong = {"FAIL": lambda r: envelope(1, actual="x", message="no"), "never answers": lambda r: SLOW}.get(ends, ok(actual="x"))
    prepare({"expect": ok(actual="x"), "snapshot": ok(data={"controls": []}), "click": wrong if ends == "never answers" else ok(),
             **({"expect": wrong} if ends == "FAIL" else {}),
             "row": lambda r: MISSING if "never" in r["args"]["text"] else got.append(r["args"]["text"]) or envelope(0),
             "discard": lambda r: got.append("must not run") or envelope(0)})
    assert main(["run", sid, "--no-live", "--case", "TC-SO-01"]) == code
    attempts = 3 if ends == "never answers" else 1                                                    # every attempt puts back its own records
    assert len(set(got)) == len(got) == attempts and all(name.startswith("AUTO_TEST_1") for name in got)
    assert [e["group"] for e in home.Journal(folder / "journal.jsonl").events() if e["event"] == "cleanup-left"] == [1] * attempts


SLOW = envelope(2, "WRITE_OUTCOME_UNKNOWN", "TOOL", "Page.goto: Timeout 30000ms exceeded.")


def test_a_case_odoo_did_not_answer_goes_to_the_end_of_the_queue_by_itself(side_by_side):
    sid, folder, prepare = side_by_side
    slow = iter([SLOW, SLOW])                                                                        # a menu is tried twice on the spot
    prepare({"expect": ok(actual="x"), "snapshot": ok(data={"controls": []}), "menu": lambda r: next(slow, None) or envelope(0)})
    assert main(["run", sid, "--no-live", "--parallel", "1"]) == 0
    ends = [e["case"] for e in home.Journal(folder / "journal.jsonl").events() if e["event"] == "case-end"]
    assert ends == ["TC-SO-02", "TC-SO-01"]


@pytest.mark.parametrize("parallel", ["1", "3"])
def test_a_case_odoo_never_answers_costs_no_browser_and_no_other_case(side_by_side, parallel):
    sid, folder, prepare = side_by_side
    recipe = keyed("TC-SO-01")
    recipe["commands"][0]["args"]["path"] = "Slow"
    home.write_json(folder / "recipes" / "TC-SO-01.json", recipe)
    assert main(["recipe", "approve", sid, "--offline"]) == 0
    prepare({"expect": ok(actual="x"), "snapshot": ok(data={"controls": []}), "menu": lambda r: SLOW if r["args"]["path"] == "Slow" else envelope(0)})
    run = ["run", sid, "--no-live", "--parallel", parallel]
    assert main(run) == 20
    state = home.read_json(folder / "run-state" / "TC-SO-01.json")
    assert state["aside"] and state["again"] == 2 and state["paused"]["screenshot"] and "mode" not in state["paused"]
    assert home.read_json(folder / "results" / "TC-SO-02.json")["status"] == "PASS"
    assert [e["event"] for e in home.Journal(folder / "journal.jsonl").events()].count("restart") == 2
    prepare({"expect": ok(actual="x")})
    for name in client.running_in(folder):
        client.call(name, "close")
    home.write_json(folder / "repair" / "TC-SO-01.patch.json", {"restart": True})                   # Odoo is back: the agent lets it start again
    assert main([*run, "--resume"]) == 0


def looking(case_id, step=2):
    recipe = keyed(case_id)
    at = next(i for i, c in enumerate(recipe["commands"]) if c["step"] == step + 1)
    recipe["commands"].insert(at, {"id": "eye", "step": step, "op": "look", "args": {"ask": "Is the layout intact?"}})
    recipe["expected"].append({"step": step, "check": "eye"})
    return recipe


def test_pictures_do_not_hold_the_browser_and_are_judged_after_the_run(side_by_side, tmp_path, capsys):
    from oqa.dashboard import app, inbox
    sid, folder, prepare = side_by_side
    for case_id in ("TC-SO-01", "TC-SO-02"):
        home.write_json(folder / "recipes" / f"{case_id}.json", looking(case_id))
    assert main(["recipe", "approve", sid, "--offline"]) == 0
    prepare({"expect": ok(actual="Đã xác nhận")})
    assert main(["run", sid, "--no-live", "--parallel", "1"]) == 20
    app.on_job_exit({"argv": ["run", sid], "exit": 20, "session": sid})
    task = inbox.take_next()
    assert (task["type"], task["params"]["steps"], task["params"]["cases"]) == ("look", 2, 2)                              # both cases ran, one request
    assert main(["dashboard", "done", task["id"]]) == 2
    capsys.readouterr()
    assert main(["--json", "run", sid, "--looks"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [(r["case"], r["step"]) for r in rows] == [("TC-SO-01", 2), ("TC-SO-02", 2)] and Path(rows[0]["looks"][0]["picture"]).is_file()
    answers = tmp_path / "answers.json"
    home.write_json(answers, [{"case": "TC-SO-01", "step": 2, "status": "PASS", "actual": ""}, {"case": "TC-SO-01", "step": 1, "status": "PASS", "actual": "x"}])
    assert main(["run", sid, "--judge", str(answers)]) == 2                                                                 # nothing seen, and a step nobody asked about
    home.write_json(answers, [{"case": "TC-SO-01", "step": 2, "status": "PASS", "actual": "intact"},
                              {"case": "TC-SO-02", "step": 2, "status": "FAIL", "actual": "the button covers the title"}])
    assert main(["run", sid, "--judge", str(answers)]) == 0
    results = {c: home.read_json(folder / "results" / f"{c}.json") for c in ("TC-SO-01", "TC-SO-02")}
    assert [(r["status"], r["ai_judged"]) for r in results.values()] == [("PASS", [2]), ("FAIL", [2])]
    assert "covers the title" in results["TC-SO-02"]["reason"]
    assert main(["run", sid, "--no-live"]) == 10                                                                            # nothing left to run: the report is written
    client.call(f"run-{sid}", "close") if client.running_in(folder) else None


def test_a_case_that_must_run_alone_waits_for_the_others(side_by_side):
    sid, folder, prepare = side_by_side
    home.write_json(folder / "recipes" / "TC-SO-01.json", {**keyed("TC-SO-01"), "alone": "it changes the language"})
    assert main(["recipe", "approve", sid, "--offline"]) == 0
    prepare({"expect": ok(actual="Đã xác nhận")})
    assert main(["run", sid, "--no-live", "--parallel", "3"]) == 0
    order = [(e["event"], e["case"]) for e in home.read_journal(folder / "journal.jsonl")]
    assert order.index(("case-end", "TC-SO-02")) < order.index(("intent", "TC-SO-01"))


def test_a_script_is_tried_on_its_own_browser_before_the_analysis_is_handed_in(fake_browser, started, tmp_path, monkeypatch, capsys):
    from oqa.recipe import prepare
    analysis_id, analysis = started
    draft = tmp_path / "draft.json"
    home.write_json(draft, analysis)
    where = prepare.drafts("rtd", analysis_id) / "TC-SO-01.json"
    home.write_json(where, GOOD)
    attempt = ["analyze", "try", str(draft), "--ws", "rtd", "--case", "TC-SO-01", "--name", "write-1"]
    assert main(["analyze", "submit", str(draft), "--ws", "rtd"]) == 0 and "TC-SO-01 (not tried)" in capsys.readouterr().out
    live = fake_browser("write-1", {"expect": ok(actual="Đã xác nhận"), "click": lambda r: MISSING, "snapshot": ok(data={"controls": []})})
    assert main(attempt) == 10 and "TC-SO-01: STUCK" in capsys.readouterr().out
    live.dispatcher.script.pop("click")
    assert main(attempt) == 0
    assert main(["analyze", "submit", str(draft), "--ws", "rtd"]) == 0 and "Not tried yet" not in capsys.readouterr().out
    client.call("write-1", "close")


def test_a_stuck_script_can_be_corrected_with_a_missing_step(side_by_side):
    sid, folder, prepare = side_by_side
    prepare({"expect": ok(actual="Đã xác nhận"), "snapshot": ok(data={"controls": []}), "click": lambda r: envelope(0) if r["args"].get("label") == "Đúng" else MISSING})
    (folder / "recipes" / "TC-SO-02.json").unlink()
    session.confirm(folder, ["TC-SO-01"])
    assert main(["run", sid, "--no-live", "--parallel", "1"]) == 20
    fixed = keyed("TC-SO-01")
    at = next(i for i, c in enumerate(fixed["commands"]) if c["op"] == "click")
    fixed["commands"][at:at + 1] = [{"id": "close", "step": 3, "op": "reload", "args": {}}, {"id": "again", "step": 3, "op": "click", "args": {"label": "Đúng"}}]
    home.write_json(folder / "recipes" / "TC-SO-01.json", fixed)
    assert main(["recipe", "approve", sid, "--case", "TC-SO-01", "--offline"]) == 0
    home.write_json(session.patch_file(folder, "TC-SO-01"), {"restart": True})
    assert main(["run", sid, "--no-live", "--parallel", "1", "--resume"]) == 0
