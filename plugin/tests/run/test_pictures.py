"""The picture of a step shows what the step is about: the value compared or the control used, outlined, taken at that moment."""
import openpyxl
import pytest
from PIL import Image

from oqa import home, session
from oqa.browser.dispatch import Dispatcher
from oqa.home import Journal
from oqa.run import engine, report
from oqa.ui.downloads import file_shot
from tests.run.test_engine import CASE, RECIPE, FakeExecutor
from tests.ui.forms.test_form_browser import odoo, page  # noqa: F401 - fixture


def shots(tmp_path, script, recipe=RECIPE):
    run = engine.CaseRun(CASE, recipe, FakeExecutor(script), Journal(tmp_path / "j.jsonl"), engine.new_state(), lambda: None)
    return [step["shots"] for step in run.run()["steps"]]


def test_a_check_keeps_the_picture_it_outlined_and_an_action_the_control_and_the_result(tmp_path):
    actions = {**RECIPE, "expected": [{"step": 1, "check": "c2"}], "commands": RECIPE["commands"][:3]}
    script = {"c1": {"status": "ok", "shot": "menu.png"}, "c2": {"status": "ok", "actual": "Quotations", "shot": "outlined.png"},
              "c3": {"status": "ok", "shot": "clicked.png"}}
    assert shots(tmp_path, script, actions) == [["outlined.png"], ["clicked.png", "evidence/TC-1/step-2-2.png"]]


def test_a_step_never_shows_the_control_of_an_action_before_its_last_one(tmp_path):
    recipe = {"expected": [], "commands": [{"id": "c1", "step": 1, "op": "save", "args": {}}, {"id": "c2", "step": 1, "op": "open", "args": {}}]}
    assert shots(tmp_path, {"c1": {"status": "ok", "shot": "saved.png"}}, recipe) == [["evidence/TC-1/step-1-1.png"]]


def test_a_check_without_an_outline_is_pictured_before_the_next_command_of_its_step(tmp_path):
    after = {**RECIPE, "commands": [*RECIPE["commands"], {"id": "c5", "step": 2, "op": "discard", "args": {}}]}
    run = engine.CaseRun(CASE, after, FakeExecutor(), Journal(tmp_path / "j.jsonl"), engine.new_state(), lambda: None)
    order, take, perform = [], run.executor.snapshot, run.executor.perform
    run.executor.snapshot = lambda name: order.append("picture") or take(name)
    run.executor.perform = lambda command: order.append(command["id"]) or perform(command)
    assert run.run()["status"] == "PASS" and order == ["c1", "c2", "picture", "c3", "c4", "picture", "c5"]


@pytest.mark.parametrize("script,last", [({"c4": {"status": "mismatch", "actual": "Draft", "shot": "wrong.png"}}, "wrong.png"),
                                         ({"c3": {"status": "refused", "message": "no", "shot": "dialog.png"}}, "evidence/TC-1/step-2-2.png"),
                                         ({"c4": {"status": "blocked", "message": "gone"}}, "evidence/TC-1/step-2-1.png")])
def test_a_case_that_stops_keeps_the_screen_it_stopped_on(tmp_path, script, last):
    assert shots(tmp_path, script)[1][-1] == last


def red(path):
    return sum(1 for r, g, b in Image.open(path).convert("RGB").resize((640, 360)).get_flattened_data() if r > 180 and g < 110 and b < 110)


def test_the_browser_answers_with_the_outlined_picture_of_each_command(page, tmp_path):  # noqa: F811
    page.set_content('<div class="o_form_view"><button class="btn" name="go">Go</button><p>Confirmed</p></div>')
    dispatcher = Dispatcher(odoo(page, tmp_path, {}))
    clicked = dispatcher.execute({"command": "click", "args": {"name": "go"}})
    checked = dispatcher.execute({"command": "expect", "args": {"op": "text", "text": "Confirmed"}})
    again = dispatcher.execute({"command": "expect", "args": {"op": "text", "text": "Confirmed"}})
    assert red(clicked["picture"]) and red(checked["picture"])
    assert again["picture"] == checked["picture"]                                     # the same picture is stored once, and still belongs to both
    missing = dispatcher.execute({"command": "expect", "args": {"op": "text", "text": "Missing"}})
    assert missing["picture"] is None and missing["actual"] == "absent"                 # words for the report, not the whole screen


def test_the_content_of_a_file_is_the_picture_of_a_check_on_it(page, tmp_path):  # noqa: F811
    (tmp_path / "a.csv").write_text("Code,Name\n1,A\n", encoding="utf-8")
    o = odoo(page.context.browser.new_context().new_page(), tmp_path, {})
    for _ in range(2):
        o.picture = None
        file_shot(o, tmp_path / "a.csv", "file")
        assert o.picture["path"].endswith("_file.png")


def test_the_report_can_be_made_while_the_session_runs_and_with_any_actual_value(two_cases):
    folder, _, analysis = session.load(two_cases)
    for name, size in (("a.png", (1600, 900)), ("tall.png", (400, 4000))):
        Image.new("RGB", size, "white").save(folder / name)
    step = {"n": 1, "action": "a", "expected": "e", "status": "PASS", "commands": [], "shots": ["a.png", "tall.png"]}
    state = {"status": "PASS", "reason": "", "paused": None, "steps": {"1": {**step, "actual": {"visible": True, "enabled": True}}}}
    home.write_json(session.state_file(folder, "TC-SO-01"), state)
    home.write_json(session.state_file(folder, "TC-SO-02"), {**state, "status": "RUNNING"})
    book = openpyxl.load_workbook(report.write(folder))
    assert book.sheetnames == ["Summary", "TC-SO-01"]
    sheet = book["TC-SO-01"]
    assert sheet["D3"].value == "visible: True\nenabled: True"
    assert len(sheet._images) == 2 and sheet.row_dimensions[3].height <= 409                                    # Excel's limit


@pytest.mark.parametrize("value,text", [(None, None), (3, 3), (["a", 1], "a\n1"), ("a\x0bb", "ab"), ("x" * 40000, "x" * 32000)])
def test_what_a_cell_shows(value, text):
    assert report.cell_text(value) == text
