"""The picture of a step shows what the step is about: the value compared or the control used, outlined, taken at that moment."""
import openpyxl
import pytest
from PIL import Image, ImageColor

from oqa import home, session
from oqa.browser.dispatch import Dispatcher
from oqa.home import Journal
from oqa.run import engine, report
from oqa.ui import legend
from oqa.ui.downloads import file_shot
from oqa.ui.script import Script
from oqa.ui.session import PASSED, USED, WRONG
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


def acts(*ops):
    return {"expected": [], "commands": [{"id": f"c{i}", "step": 1, "op": op, "args": {}} for i, op in enumerate(ops, 1)]}


def test_a_step_shows_every_button_it_used_and_of_the_fields_it_filled_the_last(tmp_path):
    script = {f"c{i}": {"status": "ok", "shot": f"{i}.png"} for i in range(1, 7)}
    after = "evidence/TC-1/step-1-{}.png"
    assert shots(tmp_path, script, acts("new", "set", "set", "set", "save")) == [["1.png", "4.png", "5.png", after.format(4)]]
    assert shots(tmp_path, {"c1": script["c1"]}, acts("save", "open")) == [["1.png", after.format(2)]]            # an action without a picture adds none
    assert shots(tmp_path, {"c1": script["c1"]}, acts("set", "set")) == [[after.format(1)]]                      # nor does it borrow the one before


def test_a_case_that_waited_for_the_ai_keeps_the_pictures_of_before(tmp_path):
    state = engine.new_state()
    script = {"c1": {"status": "ok", "shot": "new.png"}, "c2": {"status": "locator", "message": "gone"}}
    executor, journal = FakeExecutor(script), Journal(tmp_path / "j.jsonl")
    assert engine.CaseRun(CASE, acts("new", "save"), executor, journal, state, lambda: None).run()["status"] == "PAUSED"
    executor.script["c2"] = {"status": "ok", "shot": "saved.png"}
    again = engine.CaseRun(CASE, acts("new", "save"), executor, journal, state, lambda: None)
    again.resume({"retry": True})
    assert again.run()["steps"][0]["shots"][:2] == ["new.png", "saved.png"]


def test_a_step_that_was_done_before_the_ai_came_is_not_pictured_again(tmp_path):
    state = engine.new_state()
    recipe = {"expected": [], "commands": [{"id": "c1", "step": 1, "op": "open", "args": {}}, {"id": "c2", "step": 2, "op": "click", "args": {"label": "x"}}]}
    executor, journal = FakeExecutor({"c2": {"status": "locator", "message": "gone"}}), Journal(tmp_path / "j.jsonl")
    engine.CaseRun(CASE, recipe, executor, journal, state, lambda: None).run()
    executor.script.clear()
    again = engine.CaseRun(CASE, recipe, executor, journal, state, lambda: None)
    again.resume({"retry": True})
    assert again.run()["steps"][0]["shots"] == ["evidence/TC-1/step-1-1.png"]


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


def outlined(path, colour):
    """How many pixels of the picture have the outline colour."""
    want = ImageColor.getrgb(colour)
    return sum(1 for pixel in Image.open(path).convert("RGB").get_flattened_data() if all(abs(a - b) < 12 for a, b in zip(pixel, want)))


def test_the_browser_answers_with_the_outlined_picture_of_each_command(page, tmp_path):  # noqa: F811
    page.set_content('<div class="o_form_view"><button class="btn" name="go">Go</button><p>Confirmed</p></div>')
    dispatcher = Dispatcher(odoo(page, tmp_path, {}))
    clicked = dispatcher.execute({"command": "click", "args": {"name": "go"}})
    checked = dispatcher.execute({"command": "expect", "args": {"op": "text", "text": "Confirmed"}})
    again = dispatcher.execute({"command": "expect", "args": {"op": "text", "text": "Confirmed"}})
    assert outlined(clicked["picture"], USED) and outlined(checked["picture"], PASSED)
    assert again["picture"] == checked["picture"]                                     # the same picture is stored once, and still belongs to both
    missing = dispatcher.execute({"command": "expect", "args": {"op": "text", "text": "Missing"}})
    assert missing["actual"] == "absent" and outlined(missing["picture"], WRONG)        # nothing to outline: the strip under the screen says it
    height = lambda path: Image.open(path).height
    assert height(checked["picture"]) > height(clicked["picture"]) == page.viewport_size["height"]   # only a check is explained


def test_a_browser_opened_again_leaves_the_pictures_of_finished_cases_alone(page, tmp_path):  # noqa: F811
    taken = {}
    for label in ("First", "Second"):                                                 # two browsers, one after the other, in the same folder
        page.set_content(f'<div class="o_form_view"><button class="btn" name="go">{label}</button><p>{label} done</p></div>')
        dispatcher = Dispatcher(odoo(page, tmp_path, {}))
        for request in ({"command": "click", "args": {"name": "go"}}, {"command": "expect", "args": {"op": "text", "text": f"{label} done"}}):
            reply = dispatcher.execute(request)
            for path in {reply["picture"], *reply["evidence"]}:
                assert path not in taken
                taken[path] = open(path, "rb").read()
    assert all(open(path, "rb").read() == picture for path, picture in taken.items())


def test_the_content_of_a_file_is_the_picture_of_a_check_on_it(page, tmp_path):  # noqa: F811
    (tmp_path / "a.csv").write_text("Code,Name\n1,A\n", encoding="utf-8")
    o = odoo(page.context.browser.new_context().new_page(), tmp_path, {})
    for _ in range(2):
        o.picture = None
        file_shot(o, tmp_path / "a.csv", "file")
        assert o.picture["path"].endswith("_file.png")


def test_the_report_can_be_made_while_the_session_runs_and_with_any_actual_value(two_cases):
    folder, _, analysis = session.load(two_cases)
    for name, size in (("a.png", (1600, 900)), ("b.png", (1600, 900)), ("c.png", (1600, 900)), ("tall.png", (400, 4000))):
        Image.new("RGB", size, "white").save(folder / name)
    step = {"n": 1, "action": "a", "expected": "e", "status": "PASS", "commands": [], "shots": ["a.png", "b.png", "c.png", "tall.png"]}
    state = {"status": "PASS", "reason": "", "paused": None, "steps": {"1": {**step, "actual": {"visible": True, "enabled": True}}}}
    home.write_json(session.state_file(folder, "TC-SO-01"), state)
    home.write_json(session.state_file(folder, "TC-SO-02"), {**state, "status": "RUNNING"})
    book = openpyxl.load_workbook(report.write(folder))
    assert book.sheetnames == ["Summary", "TC-SO-01"]
    sheet = book["TC-SO-01"]
    assert sheet["D3"].value == "visible: True\nenabled: True"
    assert len(sheet._images) == 3 and sheet.row_dimensions[3].height <= 409                                    # where it began and how it ended, within Excel's limit


@pytest.mark.parametrize("value,text", [(None, None), (3, 3), (["a", 1], "a\n1"), ("a\x0bb", "ab"), ("x" * 40000, "x" * 32000)])
def test_what_a_cell_shows(value, text):
    assert report.cell_text(value) == text


def test_a_devtools_session_that_ended_does_not_cost_the_browser(page, tmp_path):  # noqa: F811
    script = Script(odoo(page, tmp_path, {}))
    assert script.expect_playwright("cdp.send('Page.getNavigationHistory')['currentIndex'] >= 0", "The session answers") is not None
    script._cdp.detach()                                                              # Chromium does this by itself now and then
    script.restore()
    script.expect_playwright("cdp.send('Page.getNavigationHistory')['currentIndex'] >= 0", "A new session answers")
    script._cdp.detach()
    script.expect_playwright("cdp.send('Page.getNavigationHistory')['currentIndex'] >= 0", "Also without a reset in between")


def test_the_strip_under_a_picture_names_the_outlines_and_the_verdict():
    assert legend.words("state = 'Draft' ✓", True, 2) == "1, 2  ✓ OK — state = 'Draft'"
    assert legend.words("FAIL: expected 'A', got 'B'", False, 1) == "1  ✗ FAIL — expected 'A', got 'B'"
    assert legend.words("ERROR: no such button", False, 0) == "✗ ERROR — no such button"
