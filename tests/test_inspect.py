"""o.inspect and oqa inspect: structured live DOM, rendered as compact text."""
from unittest.mock import MagicMock

import pytest

from oqa.ui import inspect as dom
from oqa.ui.errors import ToolError


def _o(data):
    o = MagicMock()
    o.page.evaluate.return_value = dict(data)
    o.page.url = "http://x/odoo/action-1/2"
    o.page.locator.return_value.count.return_value = 0
    return o


def test_snapshot_reads_the_page_when_no_dialog_is_open_and_renders_widget_kind_and_state():
    o = _o({"fields": [{"name": "status_id", "kind": "selection", "editable": True, "required": True, "invalid": False, "value": "新規", "control": "input"},
                       {"name": "status_id", "kind": "many2one", "editable": False, "required": False, "invalid": False, "value": "新規", "control": ""}],
            "buttons": [{"tag": "button", "label": "保存", "name": "", "enabled": True, "cls": "o_form_button_save"}],
            "tabs": [], "columns": [], "dialogs": [], "notifications": ["項目が無効です"]})
    data = dom.snapshot(o)
    assert o.page.evaluate.call_args.args[1][0] is None              # no dialog: the whole page
    text = dom.render(data)
    assert "field status_id kind=selection editable required control=input" in text
    assert "field status_id kind=many2one readonly" in text and "notification '項目が無効です'" in text and "button '保存'" in text


def test_unknown_within_names_what_is_missing():
    o = _o({})
    o.page.locator.return_value.filter.return_value.count.return_value = 0
    o.page.get_by_role.return_value.count.return_value = 0
    with pytest.raises(ToolError, match="no dialog, tab or block"):
        dom.snapshot(o, within="Nowhere")


def test_failure_enrichment_attaches_the_dom():
    from oqa.ui import gap
    o = MagicMock()
    o.page.evaluate.side_effect = lambda js, arg=None: [] if arg is None else {"fields": [], "buttons": [], "tabs": [], "columns": [], "dialogs": [], "notifications": []}
    o.page.locator.return_value.count.return_value = 0
    exc = ToolError("boom")
    exc.diagnosis = {}
    gap.enrich(o, exc, "o.form.set", ("x",))
    assert "dom" in exc.diagnosis["fallback"]
