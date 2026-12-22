"""What the runner learns from a write that went wrong, on a real DOM: refused by Odoo, never started, or nobody knows."""
import pytest

from oqa.browser.dispatch import Dispatcher
from oqa.home import Journal
from oqa.recipe import ops
from oqa.run import engine
from oqa.run.executor import CHANGES_DATA, translate
from tests.ui.forms.test_form_browser import odoo, page  # noqa: F401 - fixture

DIALOG = '<div class="modal d-block"><div class="modal-content {css}"><header class="modal-title">{title}</header><div class="modal-body">{body}</div></div></div>'
FORM = """<div class="o_form_view"><div class="o_form_dirty"></div><button class="o_form_button_save" onclick="saves=(window.saves||0)+1;after()">Save</button>
<div class="o_field_widget" name="partner_id"><input></div></div><div id="out"></div><script>function after(){ %s }</script>"""


def run(page, tmp_path, html, op, args):
    """(engine status, message) of one operation, through the dispatcher the browser process uses."""
    page.set_content(html)
    o = odoo(page, tmp_path, {})
    verb, _, leaf = op.partition(".")
    reply = Dispatcher(o).execute({"command": verb, "args": {**args, "op": leaf} if leaf else args})
    answer = translate(op, reply)
    return answer["status"], answer.get("message") or ""


def shows(html):
    return FORM % ("document.getElementById('out').innerHTML=" + repr(html).replace("</script>", ""))


@pytest.mark.parametrize("title,body", [("Validation Error", "Customer is required"), ("無効な操作", "この操作はできません"),
                                        ("Thao tác không hợp lệ", "Rate not found for USD"), ("Oops!", "Something went wrong")])
def test_a_save_odoo_refuses_with_its_error_dialog_is_a_refusal_in_every_language(page, tmp_path, title, body):
    status, message = run(page, tmp_path, shows(DIALOG.format(css="o_error_dialog", title=title, body=body)), "save", {})
    assert status == "refused" and body in message


def test_missing_fields_and_red_messages_are_a_refusal(page, tmp_path):
    invalid = FORM % "document.querySelector('[name=partner_id]').classList.add('o_field_invalid')"
    assert run(page, tmp_path, invalid, "save", {}) == ("refused", "Save was refused by Odoo: Invalid fields: partner_id")
    for toast in ('<div class="o_notification border border-danger">Not allowed</div>',                       # Odoo 17
                  '<div class="o_notification"><span class="o_notification_bar bg-danger"></span>Not allowed</div>'):      # Odoo 19
        assert run(page, tmp_path, shows(toast), "save", {})[0] == "refused"


@pytest.mark.parametrize("html", [DIALOG.format(css="", title="Confirmation", body="Send an email to the customer?"),
                                  DIALOG.format(css="o_error_dialog", title="Request timeout", body="taking too much time"),
                                  '<div class="o_notification border border-warning">Price not found, please check</div>'])
def test_a_question_a_timeout_or_a_warning_is_not_a_refusal(page, tmp_path, html):
    assert run(page, tmp_path, shows(html), "save", {})[0] == "unknown"                                    # and never a second click


@pytest.mark.parametrize("css,title,status", [("o_error_dialog", "無効な操作", "refused"), ("o_error_dialog", "Oops!", "refused"),
                                              ("o_error_dialog", "Request timeout", "unknown"), ("", "Send by email", "ok")])
def test_an_action_menu_item_that_opens_a_dialog(page, tmp_path, css, title, status):
    dialog = DIALOG.format(css=css, title=title, body="text")
    html = f"""<div class="o_control_panel"><div class="o_cp_action_menus"><button aria-expanded="true"><i class="fa-cog"></i>Actions</button></div></div>
    <div class="o-dropdown--menu"><span class="dropdown-item" onclick='document.getElementById("out").innerHTML=`{dialog}`'>Archive</span></div>
    <div class="o_form_view"></div><div id="out"></div>"""
    assert run(page, tmp_path, html, "action-menu", {"label": "Archive"})[0] == status


LINES = """<div class="o_form_view"><div class="o_field_widget o_field_x2many_list" name="order_line"><div class="o_list_view o_field_x2many"><table>
<thead><tr><th data-name="product_id">Product</th></tr></thead><tbody id="rows">
<tr><td class="o_field_x2many_list_row_add"><a href="#" onclick="add();return false">Add a line</a></td></tr></tbody></table></div></div></div>
<script>function add(){ const r=document.createElement('tr'); r.className='o_data_row o_selected_row'; r.dataset.id=String(Date.now()+Math.random());
r.innerHTML='<td name="product_id" class="o_data_cell"><div class="o_field_widget o_field_many2one" name="product_id"><input></div></td>'; document.getElementById('rows').prepend(r); }</script>"""


def test_a_line_that_could_not_be_filled_is_not_added_a_second_time(page, tmp_path):
    page.set_content(LINES)
    o = odoo(page, tmp_path, {})
    dispatcher = Dispatcher(o)

    class Executor:
        name = "b"
        controls, snapshot = staticmethod(lambda: []), staticmethod(lambda name: name)

        def perform(self, command):
            return translate("line.add", dispatcher.execute({"command": "line", "args": {**command["args"], "op": "add"}}))
    case = {"id": "TC-1", "title": "t", "steps": [{"n": 1, "action": "Add a line", "expected": ""}]}
    recipe = {"commands": [{"id": "c1", "step": 1, "op": "line.add", "args": {"field": "order_line", "values": {"no_such_column": "x"}}}], "expected": []}
    result = engine.CaseRun(case, recipe, Executor(), Journal(tmp_path / "j.jsonl"), engine.new_state(), lambda: None).run()
    assert result["status"] == "PAUSED" and result["paused"]["mode"] == "drive"
    assert page.locator(".o_data_row").count() == 1


def test_a_line_whose_link_is_missing_was_never_started(page, tmp_path):
    assert run(page, tmp_path, LINES.replace("o_field_x2many_list_row_add", "none"), "line.add", {"field": "order_line", "values": {"product_id": "x"}})[0] == "locator"


def test_a_button_whose_confirmation_cannot_be_answered_is_not_pressed_again(page, tmp_path):
    two = DIALOG.format(css="", title="Sure?", body='<footer class="modal-footer"><button class="btn-primary">A</button><button class="btn-primary">B</button></footer>')
    html = f"""<div class="o_form_view"><button name="action_done" onclick='document.getElementById("out").innerHTML=`{two}`'>Done</button></div><div id="out"></div>"""
    assert run(page, tmp_path, html, "click", {"name": "action_done", "confirm": True})[0] == "unknown"
    assert run(page, tmp_path, html, "click", {"name": "action_gone", "confirm": True})[0] == "locator"


def test_the_next_operation_does_not_inherit_the_click_of_the_last(page, tmp_path):
    page.set_content(LINES)
    dispatcher = Dispatcher(odoo(page, tmp_path, {}))
    add = {"command": "line", "args": {"op": "add", "field": "order_line", "values": {"no_such_column": "x"}}}
    assert dispatcher.execute(add)["code"] == "WRITE_OUTCOME_UNKNOWN"
    assert dispatcher.execute({"command": "click", "args": {"name": "gone"}})["code"] == "TOOL_GAP"


def test_every_operation_done_once_is_a_known_write():
    assert CHANGES_DATA <= ops.ONCE <= ops.OPS.keys()
    assert all(ops.may_write(op, {}) for op in ops.ONCE)
