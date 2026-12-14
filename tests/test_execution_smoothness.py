"""Unit tests for UI stability, RPC resilience and parallel runner smoothness."""
import io
import json
from unittest.mock import MagicMock, patch

import pytest
from playwright.sync_api import TimeoutError as BrowserTimeout

from oqa import OqaError
from oqa.odoo.rpc import Odoo as Rpc, RpcError
from oqa.run import dispatch
from oqa.runner import LiveProc
from oqa.ui import js
from oqa.ui.controls import click_target
from oqa.ui.errors import ToolError
from oqa.ui.expect import Expects
from oqa.ui.widgets import Form


def test_screen_js_ignores_longpolling_and_tracks_idle_window():
    assert "longpolling|bus|websocket" in js.PENDING_HOOK
    assert "__oqaLastIdle" in js.PENDING_HOOK
    assert "__oqaLastIdle" in js.QUIET


def test_click_target_survives_sticky_tooltip_and_retries_toast():
    page, target = MagicMock(), MagicMock()
    tooltip = MagicMock()
    tooltip.count.return_value = 1
    tooltip.first.wait_for.side_effect = BrowserTimeout("still visible")

    close_btn = MagicMock()
    close_btn.count.return_value = 1

    def locator(sel):
        if "o-tooltip" in sel:
            return tooltip
        if "o_notification_close" in sel:
            return close_btn
        return MagicMock(count=MagicMock(return_value=0))

    page.locator.side_effect = locator
    target.click.side_effect = [
        BrowserTimeout("<div class='o_notification'> intercepts pointer events"),
        None,
    ]

    click_target(page, target)
    assert target.click.call_count == 2
    close_btn.first.click.assert_called_once()


def test_form_save_ignores_prior_notification_and_works_in_modal():
    o = MagicMock()
    modal = MagicMock()
    o.scope.return_value = modal
    o.page.url = "http://localhost:8069/odoo/action-1/new"
    save_btn = MagicMock()
    o.visible.return_value = [save_btn]
    o.page.evaluate.side_effect = [
        ["Old info toast"],
        {"n": ["Old info toast"], "d": [], "inv": [], "formSaveVisible": False},
    ]
    o.form_fixture.return_value = None

    assert Form(o).save() is None
    save_btn.click.assert_called_once()


@pytest.mark.parametrize("expect_error", [False, True])
def test_form_save_reports_the_only_active_dialog_as_a_save_error(expect_error):
    o = MagicMock()
    modal = o.scope.return_value
    o.form_fixture.return_value = None
    o.visible.return_value = [MagicMock()]
    message = "Validation Error: duplicate record"
    o.page.evaluate.side_effect = [
        [],
        {"n": [], "d": [message], "inv": [], "formSaveVisible": False},
    ]

    if expect_error:
        assert Form(o).save(expect_error=True) == message
    else:
        with pytest.raises(ToolError, match="Save was refused: Validation Error"):
            Form(o).save()

    assert o.page.evaluate.call_args.args[1] is modal.element_handle.return_value
    o.remember_saved_fixture.assert_not_called()


def test_date_picker_falls_back_to_escape_and_raises_tool_error():
    o = MagicMock()
    del o.data
    w = MagicMock()
    inp = MagicMock()
    inp.count.return_value = 1
    w.locator.return_value.first = inp
    picker = MagicMock()
    picker.wait_for.side_effect = [BrowserTimeout("enter kept open"), None]
    o.visible.side_effect = [[picker], [picker]]

    Form(o)._date(w, "2026-12-13", "date")
    inp.press.assert_any_call("Enter")
    inp.press.assert_any_call("Escape")

    picker2 = MagicMock()
    picker2.wait_for.side_effect = BrowserTimeout("stuck")
    o.visible.side_effect = [[picker2], [picker2]]
    with pytest.raises(ToolError, match="Date picker did not close"):
        Form(o)._date(w, "2026-12-13", "date")


def test_expect_field_retries_until_value_updates_and_expect_absent_uses_scope():
    exp = Expects()
    exp.log = {"observed": []}
    exp.form = MagicMock()
    widget = MagicMock()
    widget.get_attribute.return_value = ""
    exp.form.widget.return_value = widget
    exp.form.read.side_effect = ["Draft", "Posted"]
    exp._check = MagicMock()

    assert exp.expect_field("state", equals="Posted") == "Posted"
    assert exp.form.read.call_count == 2

    modal = MagicMock()
    exp.page = MagicMock()
    exp.scope = MagicMock(return_value=modal)
    exp.visible = MagicMock(side_effect=[[], []])
    exp.expect_absent(field="secret_field")
    assert exp.visible.call_args_list[0].args[1] is modal


def test_rpc_retries_transient_read_and_normalizes_json_error():
    rpc = Rpc("http://localhost:8069", "demo")

    class _Resp:
        def __init__(self, payload):
            self._payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self._payload

    rpc.opener = MagicMock()
    rpc.opener.open.side_effect = [
        ConnectionResetError("reset"),
        _Resp(json.dumps({"jsonrpc": "2.0", "result": [{"id": 1}]}).encode()),
    ]
    with patch("oqa.odoo.rpc.time.sleep"):
        assert rpc.call("res.partner", "search_read", [[]]) == [{"id": 1}]
    assert rpc.opener.open.call_count == 2

    rpc.opener.open.side_effect = [_Resp(b"<html>502 Bad Gateway</html>")]
    with pytest.raises(RpcError, match="non-JSON"):
        rpc.call("res.partner", "read", [[1]])


def test_dispatch_sleeps_when_waiting_for_review():
    calls = {"n": 0}

    def stop():
        calls["n"] += 1
        return calls["n"] > 2

    with (
        patch("oqa.run.dispatch.store.set_phase"),
        patch("oqa.run.dispatch.store.cases", return_value=[]),
        patch("oqa.run.dispatch.runlog.waiting_for_review", return_value=True),
        patch("oqa.run.dispatch.time.sleep") as sleep_mock,
    ):
        dispatch.run("sid", 2, lambda cid: None, stop, drain=lambda: None)
    assert sleep_mock.called


def test_live_proc_includes_stderr_tail_when_browser_stops(tmp_path):
    lp = object.__new__(LiveProc)
    lp.deadline = None
    lp._stderr_path = tmp_path / "browser.stderr.log"
    lp._stderr_path.write_text("Traceback\nRuntimeError: browser crashed\n", encoding="utf-8")
    lp._stderr_file = lp._stderr_path.open("a", encoding="utf-8")
    lp.proc = MagicMock()
    lp.proc.stdout = io.StringIO("")
    try:
        with pytest.raises(OqaError, match="RuntimeError: browser crashed"):
            lp._line()
    finally:
        lp._stderr_file.close()


def test_headless_launch_uses_low_cpu_flags_and_default_workers_is_two():
    from oqa import workspace
    from oqa.run.case import HEADLESS_ARGS, launch

    assert workspace.DEFAULT["workers"] == 2
    pw = MagicMock()
    launch(pw, headless=True)
    call_kwargs = pw.chromium.launch.call_args.kwargs
    assert call_kwargs["headless"] is True
    assert call_kwargs["args"] == HEADLESS_ARGS
    assert "--disable-gpu" in call_kwargs["args"]
