import ast
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from oqa import cli, cli_commands
from oqa.cli_compiler import Recording, compile_events
from oqa.ui import vocab
from oqa.ui.data import Data
from oqa.ui.errors import ToolError
from oqa.ui.session import Odoo
from oqa.ui.snapshot import Snapshot, StaleRef
from tests.forms.test_form_browser import page  # noqa: F401


def _request(command, **args):
    return {"session": "test", "command": command, "args": args}


def _event(name, args, *, step=1, point=None, setup=False, bind=None):
    return {"schema_version": 1, "case": "C1", "profile": "admin", "step": step, "point": point,
            "setup": setup, "assert": name.startswith("expect."), "command": name, "args": args, "bind": bind}


def _browser(page, tmp_path):
    o = Odoo(page, Mock(), evidence_dir=tmp_path / "images", case="C1")
    o.profile = "admin"
    data = Data(o, run_id="fixture", case="C1", work_dir=tmp_path)
    return o, cli_commands.Dispatcher(o, data)


def test_legacy_cli_dispatch_unchanged_and_stdin_keeps_json_types(monkeypatch, capsys):
    called = []

    def execute(request):
        called.append(request)
        return cli_commands.envelope(0)

    monkeypatch.setattr("oqa.daemon.client.execute", execute)
    json_value = {"values": {"active": False, "amount": 12.5, "parent_id": None, "team_id": [8, "Sales"]}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(json_value)))
    assert cli.main(["-s", "QA", "set", "--json", "-"]) == 0
    assert called[0] == {"session": "QA", "command": "set", "args": json_value, "write": True, "timeout_s": 30}
    assert json.loads(capsys.readouterr().out)["exit_code"] == 0
    with pytest.raises(SystemExit) as info:
        cli.main(["--version"])
    assert info.value.code == 0 and "oqa" in capsys.readouterr().out


def test_cli_refuses_dynamic_command_method_and_wrong_field_identifier():
    with pytest.raises(ValueError, match="Unknown command"):
        cli_commands.call_for("o.rpc.call", {})
    with pytest.raises(ValueError, match="technical field"):
        cli_commands.call_for("set", {"values": {"__class__": "unsafe"}})


@pytest.mark.skipif(os.name != "nt", reason="Windows launcher")
def test_windows_cmd_accepts_json_from_stdin_and_compiles_without_daemon(tmp_path):
    recording = tmp_path / "recording with spaces.jsonl"
    recording.write_text(json.dumps(_event("expect.count", {"n": 0})) + "\n", encoding="utf-8")
    launcher = Path(__file__).resolve().parents[2] / "bin" / "oqa.cmd"
    env = {**os.environ, "OQA_PYTHON_EXE": sys.executable, "OQA_USE_SYSTEM_PYTHON": "1"}
    response = subprocess.run(["cmd.exe", "/d", "/c", str(launcher), "compile", "--json", "-"],
                              input=json.dumps({"file": str(recording)}), encoding="utf-8",
                              env=env, capture_output=True, timeout=15, check=True)
    assert "o.expect_count(0)" in json.loads(response.stdout)["data"]["scripts"]["C1"]


def test_compiler_deterministic_and_uses_only_semantic_targets_and_scoped_variables():
    events = [
        _event("data.key", {"label": "name"}, step=None, setup=True, bind="customer"),
        _event("open", {"action": "contacts.action_contacts"}, step=2),
        _event("set", {"values": {"name": {"$var": "customer"}, "active": False, "comment": None}}, step=2),
        _event("expect.field", {"name": "name", "equals": {"$var": "customer"}}, step=2, point={"n": 1, "title": "Value"}),
    ]
    first = compile_events(events)["C1"]
    assert first == compile_events([json.loads(json.dumps(x, sort_keys=True)) for x in events])["C1"]
    assert "with o.setup(strict=True):" in first and "with o.step(2," in first and "with o.point(1," in first
    assert "'name': customer" in first and "'active': False" in first and "'comment': None" in first
    assert ast.parse(first).body[0].name == "test"
    with pytest.raises(ValueError, match="semantic"):
        compile_events([_event("click", {"ref": "@123"})])
    with pytest.raises(ValueError, match="UI assertion"):
        compile_events([_event("open", {"action": "contacts.action_contacts"})])
    with pytest.raises(ValueError, match="Undefined replay variable"):
        compile_events([_event("expect.field", {"name": "name", "equals": {"$var": "wrong"}})])


def test_recording_replaces_runtime_generated_label_and_keeps_literal_ref_field(tmp_path):
    rec = Recording(tmp_path, {"case": "C1", "profile": "admin"})
    key = rec.prepare("data.key", {"label": "customer"}, {"bind": "customer"})
    rec.append(key, "AUTO_TEST_123")
    change = rec.prepare("set", {"values": {"ref": "AUTO_TEST_123"}}, {"step": 1})
    rec.append(change)
    rec.append(rec.prepare("expect.field", {"name": "ref", "equals": "AUTO_TEST_123"}, None))
    rows = [json.loads(line) for line in (tmp_path / "steps.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[1]["args"]["values"] == {"ref": {"$var": "customer"}}
    assert "AUTO_TEST_123" not in compile_events(rows)["C1"]


def test_cli_setup_guard_stops_rpc_before_sending(tmp_path, page):
    page.set_content("<main></main>")
    o, driver = _browser(page, tmp_path)
    o.setup_allowed = {("res.partner", "create")}
    o.under_test = {("res.partner", "create")}
    reply = driver.execute(_request("data", op="create", model="res.partner", values={"name": "Name"}))
    assert reply["exit_code"] == 2 and "on_tested_model" in reply["message"]
    o.rpc.call.assert_not_called()
    with pytest.raises(ToolError, match="outside_setup"):
        o.data.create("res.partner", name="Name")
    o.rpc.call.assert_not_called()


def test_nested_vocab_isolation_keeps_workspace_settings_separate():
    with vocab.using({"save_labels": ["First"]}):
        assert vocab.get("save_labels")[0] == "First"
        with vocab.using({"save_labels": ["Second"]}):
            assert vocab.get("save_labels")[0] == "Second"
        assert vocab.get("save_labels")[0] == "First"
    assert "First" not in vocab.get("save_labels") and "Second" not in vocab.get("save_labels")


def test_snapshot_ref_checks_original_node_and_active_dialog(page, tmp_path):
    page.set_content('<body><button id="a" onclick="window.clicks=(window.clicks||0)+1">Do</button></body>')
    o, _ = _browser(page, tmp_path)
    snaps = Snapshot(o)
    ref = snaps.take()["controls"][0]["ref"]
    page.evaluate("document.querySelector('#a').replaceWith(document.querySelector('#a').cloneNode(true))")
    with pytest.raises(StaleRef):
        snaps.click(ref)
    assert page.evaluate("window.clicks || 0") == 0

    ref = snaps.take()["controls"][0]["ref"]
    page.evaluate("document.body.insertAdjacentHTML('beforeend', '<div class=modal><div class=modal-content><button>Do</button></div></div>')")
    with pytest.raises(StaleRef):
        snaps.click(ref)
    assert page.evaluate("window.clicks || 0") == 0
    page.locator(".modal").evaluate("node => node.remove()")

    ref = snaps.take()["controls"][0]["ref"]
    reopened = Snapshot(o)
    reopened.take()
    with pytest.raises(StaleRef):
        reopened.click(ref)
    snaps.click(ref)
    assert page.evaluate("window.clicks") == 1


def test_standalone_assertion_reports_png_for_pass_and_expected_actual_for_fail(page, tmp_path):
    page.set_content('<main class="o_list_view"><div class="o_data_row">one record</div></main>')
    _, driver = _browser(page, tmp_path)
    passed = driver.execute(_request("expect", op="count", n=1))
    assert passed["exit_code"] == 0 and passed["actual"] == 1
    assert any(Path(path).is_file() and Path(path).suffix == ".png" for path in passed["evidence"])
    failed = driver.execute(_request("expect", op="count", n=2))
    assert failed["exit_code"] == 1 and failed["expected"] == 2 and failed["actual"] == 1


def test_expected_save_refusal_is_ok_and_unexpected_save_is_assertion(page, tmp_path, monkeypatch):
    page.set_content("<main></main>")
    o, driver = _browser(page, tmp_path)
    monkeypatch.setattr(o.form, "save", Mock(return_value="Required field"))
    refusal = driver.execute(_request("save", expect_error=True))
    assert refusal["exit_code"] == 0 and refusal["actual"] == "Required field"
    monkeypatch.setattr(o.form, "save", Mock(side_effect=ToolError("Save succeeded but the step expects it to be refused.")))
    result = driver.execute(_request("save", expect_error=True))
    assert (result["exit_code"], result["actual"]) == (1, "save succeeded")


def test_null_clears_text_and_false_remains_a_boolean(page, tmp_path, monkeypatch):
    page.set_content('<div class="o_form_view">'
                     '<div class="o_field_widget" name="title"><input value="old"></div>'
                     '<div class="o_field_widget" name="active"><input type="checkbox" checked></div></div>')
    o, driver = _browser(page, tmp_path)
    o.form._type = lambda field: "boolean" if field == "active" else "char"
    monkeypatch.setattr(o.form, "_shadow", Mock())
    response = driver.execute(_request("set", values={"title": None, "active": False}))
    assert response["exit_code"] == 0
    assert page.locator('[name="title"] input').input_value() == ""
    assert not page.locator('[name="active"] input').is_checked()


def test_save_connection_loss_has_unknown_outcome_without_replay():
    from playwright.sync_api import Error
    from oqa.ui.widgets import Form

    o, submit = Mock(), Mock()
    submit.click.side_effect = Error("connection closed")
    o.scope.return_value = o.page
    o.visible.return_value = [submit]
    o.page.evaluate.return_value = []
    with pytest.raises(Error):
        Form(o).save(retry_obscured=False)
    submit.click.assert_called_once()


def test_save_without_confirmation_reports_unknown_outcome(monkeypatch):
    from oqa.ui import widgets

    o, submit = Mock(), Mock()
    o.scope.return_value = o.page
    o.visible.return_value = [submit]
    o.page.evaluate.return_value = []
    o.diagnose.return_value = {}
    with monkeypatch.context() as context:
        context.setattr(widgets.time, "time", Mock(side_effect=[0, 5]))
        with pytest.raises(ToolError) as error:
            widgets.Form(o).save(retry_obscured=False)
    assert error.value.diagnosis["code"] == "WRITE_OUTCOME_UNKNOWN"
    submit.click.assert_called_once()


def test_search_stability_waits_for_delayed_result_after_facet(page, tmp_path):
    from oqa.ui.search_stability import fingerprint, wait

    page.set_content('<div class="o_searchview_facet">Before</div><div class="o_data_row">old result</div>')
    o, _ = _browser(page, tmp_path)
    before = fingerprint(o)
    page.evaluate("""() => {
        window.__oqaPending = 1;
        setTimeout(() => document.querySelector('.o_searchview_facet').innerText = 'After', 35);
        setTimeout(() => {
            document.querySelector('.o_data_row').innerText = 'new result';
            window.__oqaPending = 0;
        }, 240);
    }""")
    wait(o, before)
    assert page.locator(".o_data_row").inner_text() == "new result"
