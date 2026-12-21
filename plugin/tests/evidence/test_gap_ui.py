"""o.free('ui'): act by meaning on a screen no dedicated method handles; any failure names the next step."""
from types import SimpleNamespace

import pytest

from oqa.ui import gap
from oqa.ui.errors import ToolError
from tests.forms.test_form_browser import playwright  # noqa: F401  (skips without a browser)
from tests.forms.test_form_browser import page  # noqa: F401

HTML = """<body>
<div class="o_form_view">
  <div name="status_id" class="o_field_widget o_readonly_modifier"><input value="Open" readonly aria-label="Status"></div>
  <div class="o_notebook"><div name="status_id" class="o_field_widget"><input value="" aria-label="Status"></div></div>
  <div class="o_cp_action_menus"><button type="button" aria-label="アクションメニュー" onclick="document.title='menu'">⚙</button></div>
</div>
<div class="modal"><div class="modal-content"><h4 class="modal-title">Create Tasks</h4>
  <button type="button" onclick="document.title='added'">Add a line</button><button type="button" onclick="document.title='cancel'">Discard</button></div></div>
</body>"""


def make(page):
    page.set_content(HTML)
    shots = []
    o = SimpleNamespace(page=page, settle=lambda: None, diagnose=lambda: {}, shot=lambda caption, targets=None: shots.append(caption))
    return o, shots


def test_ui_clicks_inside_the_dialog_by_text(page):
    o, shots = make(page)
    gap.Ui(o)("click", name="Add a line")
    assert page.title() == "added" and len(shots) == 2


def test_ui_picks_the_editable_one_when_a_field_is_shown_twice(page):
    o, _ = make(page)
    page.evaluate("document.querySelector('.modal').remove()")
    gap.Ui(o)("fill", field="status_id", value="Closed")
    values = page.eval_on_selector_all("input", "els => els.map(e => e.value)")
    assert values == ["Open", "Closed"]


def test_ui_reaches_a_custom_menu_button_by_its_label(page):
    o, _ = make(page)
    page.evaluate("document.querySelector('.modal').remove()")
    gap.Ui(o)("click", name="アクションメニュー")
    assert page.title() == "menu"


def test_ui_ambiguous_match_lists_candidates(page):
    o, _ = make(page)
    page.evaluate("document.querySelector('.modal').remove()")
    with pytest.raises(ToolError, match="nth="):
        gap.Ui(o)("click", name="Status")


def test_any_failure_gets_controls_and_a_ready_call(page):
    o, _ = make(page)
    exc = ToolError("No row opened for editing in table 'task_ids'.", {})
    gap.enrich(o, exc, "o.form.lines.add", ("task_ids", "Add a line"))
    text = str(exc)
    assert "Add a line" in text and "o.free('ui'" in text and exc.diagnosis["fallback"]["suggest"]
