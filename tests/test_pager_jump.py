from unittest.mock import MagicMock, call

import pytest

from oqa.run.probe import _operation, _validate
from oqa.ui.dialog import Dialog
from oqa.ui.errors import ToolError
from oqa.ui.listview import ListView
from oqa.ui.widgets import Form


def test_jump_resolves_lazy_total_and_submits_the_inclusive_range_in_the_chosen_pager():
    o, pager, counter, editor, lazy, value, total = (MagicMock() for _ in range(7))
    view = ListView(o)
    pager.locator.side_effect = {".o_pager_value": value, ".o_pager_limit": total}.get
    value.inner_text.side_effect = ["1-80", "99-101"]
    total.inner_text.return_value = "120"
    o.visible.side_effect = [[lazy], [counter], [editor], []]

    assert view._jump_page(pager, 99, 101) == (99, 101, 120)

    assert o.visible.call_args_list == [
        call(".o_pager_limit_fetch", pager, timeout=0),
        call("span.o_pager_value", pager, timeout=0),
        call("input.o_pager_value", pager, timeout=1),
        call(".o_pager_limit_fetch", pager, timeout=0),
    ]
    assert o._click_target.call_args_list == [call(lazy), call(counter)]
    editor.fill.assert_called_once_with("99-101", timeout=3000)
    editor.press.assert_called_once_with("Enter", timeout=3000)


def test_jump_rejects_a_range_beyond_total_before_opening_the_editor():
    o, pager = MagicMock(), MagicMock()
    o.diagnose.return_value = {}
    view = ListView(o)
    view._read_page = MagicMock(return_value=(1, 80, 120))

    with pytest.raises(ToolError, match="exceeds the displayed total 120"):
        view._jump_page(pager, 119, 121)

    o._click_target.assert_not_called()


def test_embedded_pager_probe_uses_the_named_field_and_integer_range():
    o = MagicMock()
    action, args = _validate({"action": "page_to", "scope": "embedded", "field": "line_ids", "first": 41, "last": 45})
    run, changes = _operation(o, action, args)

    assert changes
    run()
    o.form.lines.page_to.assert_called_once_with("line_ids", 41, 45)
    with pytest.raises(ToolError, match="positive integer"):
        _validate({"action": "page_to", "first": True})


def test_record_picker_waits_for_select_to_enable_in_the_same_dialog():
    o, dialog, button = (MagicMock() for _ in range(3))
    o.visible.return_value = [button]

    Dialog(o)._confirm_records(dialog)

    o.visible.assert_called_once_with(".o_select_button:enabled", dialog, timeout=2)
    o._click_target.assert_called_once_with(button)
    dialog.element_handle.return_value.wait_for_element_state.assert_called_once_with("hidden", timeout=3000)


def test_form_page_jump_does_not_navigate_with_unsaved_changes():
    o = MagicMock()
    o.visible.return_value = [object()]
    o.diagnose.return_value = {}

    with pytest.raises(ToolError, match="Save or discard the form"):
        Form(o).page_to(2)

    o.list._jump_page.assert_not_called()
