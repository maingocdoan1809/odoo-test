from unittest.mock import MagicMock

import pytest

from oqa.ui.dialog import Dialog
from oqa.ui.errors import ExpectFailed, ToolError
from oqa.ui.expect import Expects
from oqa.ui.widgets import Form
from oqa.run.inspection import capture


def test_dialog_button_is_scoped_to_the_latest_visible_modal():
    o, old, active, button = (MagicMock() for _ in range(4))
    o.visible.side_effect = [[old, active], [button]]
    button.inner_text.return_value = "Cancel"
    Dialog(o).click("Cancel")
    assert o.visible.call_args.args[1] is active
    o._click_target.assert_called_once_with(button)


def test_attachments_match_exact_names_and_remove_only_the_selected_file():
    o, widget, note, other, remove = (MagicMock() for _ in range(5))
    o.form = Form(o)
    o.form.widget = MagicMock(return_value=widget)
    widget.get_attribute.return_value = "o_field_widget o_field_many2many_binary"
    note.get_attribute.return_value = "note.docx"
    other.get_attribute.return_value = "other-note.docx"
    o.visible.side_effect = [[note, other], [note, other], [remove], [other]]
    assert Expects.expect_attachments(o, "attachments", ["note.docx", "other-note.docx"]) == ["note.docx", "other-note.docx"]
    o.form.remove_attachment("attachments", "note.docx")
    assert o.visible.call_args.args[1] is note
    o._click_target.assert_called_once_with(remove)
    with pytest.raises(ExpectFailed):
        Expects.expect_attachments(o, "attachments", ["note.docx"])


def test_checkbox_collection_matches_visible_accessible_label():
    o, widget, hidden, box = (MagicMock() for _ in range(4))
    form = Form(o)
    form.widget = MagicMock(return_value=widget)
    hidden.is_visible.return_value = False
    widget.get_by_role.return_value.all.return_value = [hidden, box]
    form.check_options("categories", "Priority", checked=False)
    widget.get_by_role.assert_called_once_with("checkbox", name="Priority", exact=True)
    box.set_checked.assert_called_once_with(False, timeout=3000)
    hidden.set_checked.assert_not_called()


def test_card_edits_scope_fields_to_the_child_model_and_can_discard():
    o, widget, dialog, cancel = (MagicMock() for _ in range(4))
    o.model = "parent"
    o.rpc.fields.return_value = {"children": {"relation": "child"}}
    form = Form(o)
    form.lines._field = MagicMock(return_value=widget)
    form.lines._kind = MagicMock(return_value="kanban")
    form.lines._open_item = MagicMock(return_value=[dialog])
    o.visible.return_value = [cancel]

    def fill(**values):
        assert values == {"email": "new@example.invalid"}
        assert o.model == "child" and form.row is dialog

    form.set = MagicMock(side_effect=fill)
    form.lines.edit_card("children", "old@example.invalid", discard=True, email="new@example.invalid")
    o.visible.assert_called_once_with(".o_form_button_cancel", dialog, timeout=0)
    o._click_target.assert_called_once_with(cancel)
    assert o.model == "parent" and form.row is None


def test_link_uses_existing_record_selection_and_refuses_ambiguous_rows():
    o, widget, add, dialog, first, second = (MagicMock() for _ in range(6))
    o.rpc.fields.return_value = {"linked_ids": {"type": "many2many"}}
    form = Form(o)
    form.lines._field = MagicMock(return_value=widget)
    form.lines._kind = MagicMock(return_value="list")
    first.inner_text.return_value = second.inner_text.return_value = "Matching record"
    o.visible.side_effect = [[add], [dialog], [first, second]]

    with pytest.raises(ToolError, match="2 records matching"):
        form.lines.link("linked_ids", "Matching", search_label="Name")
    o.list._search.assert_called_once_with(dialog, "Name", "Matching")
    o.list._select.assert_not_called()
    o._click_target.assert_called_once_with(add)


def test_capture_renders_the_same_open_page_for_the_repair_agent(tmp_path):
    live = MagicMock(out=tmp_path, runs=2)
    live.o.diagnose.return_value = {"title": "Contacts"}
    wizard = live.o.scope.return_value
    wizard.aria_snapshot.return_value = 'dialog "Create Contact"'
    screenshot = tmp_path / "inspection-2.jpg"
    result = capture(live)
    wizard.aria_snapshot.assert_called_once_with(timeout=1000)
    live.page.screenshot.assert_called_once_with(path=str(screenshot), type="jpeg", quality=80, timeout=3500)
    assert result == {"page": {"title": "Contacts", "accessibility": 'dialog "Create Contact"'},
                      "image": str(screenshot)}


def test_select_menu_scopes_first_choice_to_the_field_owning_the_portalled_menu():
    o, widget, owner, option = (MagicMock() for _ in range(4))
    form = Form(o)
    form._confirm_choice = MagicMock()
    widget.locator.return_value = owner
    owner.count.return_value = 1
    owner.get_attribute.return_value = "42"
    o.visible.return_value = [option]
    option.inner_text.return_value = "Normal"
    assert form._select_menu_choice(widget, "priority") == "Normal"
    assert 'data-id="42"' in o.visible.call_args.args[0]
    form._confirm_choice.assert_called_once_with("priority", "Normal")


def test_select_menu_translates_selection_key_to_the_visible_label():
    o, widget, owner, option = (MagicMock() for _ in range(4))
    o.model = "case.model"
    o.rpc.fields.return_value = {"impact": {"selection": [("low", "Low impact")]}}
    form = Form(o)
    form._confirm_choice = MagicMock()
    widget.locator.return_value = owner
    owner.count.return_value = 1
    owner.get_attribute.return_value = "10"
    o.visible.return_value = [option]
    option.inner_text.return_value = "Low impact"

    assert form._select_menu_choice(widget, "impact", "low") == "Low impact"
    owner.locator.return_value.fill.assert_not_called()
    form._confirm_choice.assert_called_once_with("impact", "Low impact")


def test_primitive_controls_click_the_title_in_the_active_dialog_and_reject_ambiguity():
    from oqa.ui.controls import Controls

    o, dialog, button, other = (MagicMock() for _ in range(4))
    o.scope.return_value = dialog
    button.get_attribute.side_effect = {"aria-label": None, "title": "Save manually", "aria-disabled": None}.get
    button.inner_text.return_value = ""
    o.visible.return_value = [button]
    Controls(o).click("Save manually", scope="dialog")
    assert o.visible.call_args.args[1] is dialog
    o._click_target.assert_called_once_with(button)
    other.get_attribute.side_effect = button.get_attribute.side_effect
    other.inner_text.return_value = ""
    o.visible.return_value = [button, other]
    with pytest.raises(ToolError, match="2 enabled"):
        Controls(o).click("Save manually", scope="dialog")
    o._click_target.assert_called_once()


def test_options_read_the_open_select_menu_without_toggling_it_closed():
    from oqa.ui.controls import Controls

    o, widget, menu, toggle, option = (MagicMock() for _ in range(5))
    o.form = Form(o)
    o.visible.side_effect = [[widget], [option]]
    widget.locator.return_value = menu
    menu.count.return_value = 1
    menu.get_attribute.return_value = "42"
    menu.locator.return_value = toggle
    toggle.get_attribute.return_value = "true"
    option.inner_text.return_value = "Normal"
    assert Controls(o).options("impact_level") == ["Normal"]
    o._click_target.assert_not_called()
    o.page.keyboard.press.assert_called_once_with("Escape")


def test_open_embedded_record_checks_its_actual_position_before_clicking():
    o, widget, first, second = (MagicMock() for _ in range(4))
    lines = Form(o).lines
    lines._field = MagicMock(return_value=widget)
    lines._kind = MagicMock(return_value="list")
    first.inner_text.return_value = "Measure B"
    second.inner_text.return_value = "Measure A"
    o.visible.return_value = [first, second]
    with pytest.raises(ExpectFailed, match="row 1, expected row 2"):
        lines.open("measures", "Measure B", row=1)
    o._click_target.assert_not_called()
    assert o.shot.call_args.args[1] == [first]


def test_notebook_requires_disambiguation_then_activates_tab_in_the_selected_notebook():
    from oqa.ui.notebook import Notebook

    o, first, second, target = (MagicMock() for _ in range(4))
    o.visible.return_value = [first, second]
    first.get_attribute.return_value = "left"
    second.get_attribute.return_value = "right"
    first.evaluate.return_value = [
        {"index": 0, "name": "left_details", "label": "Details", "active": True, "disabled": False}]
    second.evaluate.return_value = [
        {"index": 0, "name": "right_intro", "label": "Intro", "active": True, "disabled": False},
        {"index": 1, "name": "right_details", "label": "Details", "active": False, "disabled": False}]
    second.locator.return_value.nth.return_value = target
    target.evaluate.return_value = True
    notebooks = Notebook(o)
    assert notebooks.tabs()[1]["tabs"][0]["name"] == "right_intro"
    with pytest.raises(ToolError, match="2 enabled notebook tabs"):
        notebooks.open(label="Details")
    assert notebooks.open(label="Details", notebook="right_intro")["notebook"] == 2
    second.locator.return_value.nth.assert_called_once_with(1)
    o._click_target.assert_called_once_with(target)


def test_duplicate_close_buttons_can_be_scoped_to_the_active_dialog_footer():
    from oqa.ui.controls import Controls

    o, dialog, header_close, footer, footer_close = (MagicMock() for _ in range(5))
    o.scope.return_value = dialog
    header_close.get_attribute.side_effect = {"aria-label": "Close"}.get
    footer_close.get_attribute.return_value = None
    footer_close.inner_text.return_value = "Close"

    def visible(selector, root, **kwargs):
        if selector == ".modal-footer button" and root is dialog:
            return [footer_close]
        if selector == ".modal-footer" and root is dialog:
            return [footer]
        if root is footer:
            return [footer_close]
        return [header_close, footer_close]

    o.visible.side_effect = visible
    with pytest.raises(ToolError, match="dialog_footer"):
        Controls(o).click("Close", scope="dialog")
    Controls(o).click("Close", scope="dialog_footer")
    o._click_target.assert_called_once_with(footer_close)
    o._click_target.reset_mock()
    dialog_tool = Dialog(o)
    dialog_tool._root = MagicMock(return_value=dialog)
    dialog_tool.click("Close", section="footer")
    o._click_target.assert_called_once_with(footer_close)
