from unittest.mock import Mock

import openpyxl
import pytest

from oqa import OqaError, analyze, store, workspace
from oqa.odoo import sitemap
from oqa.run import batch, gates
from oqa_studio.oqa_gateway import OqaGateway
from oqa_studio.runner_process import monitor_stop


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    monkeypatch.setenv("OQA_HOME", str(tmp_path / "oqa-home"))
    workspace.save("rtd", {"envs": {"main": {"url": "http://localhost:8069", "db": "fixture"}},
                           "profiles": {"sales": {"login": "qa"}}})
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    return OqaGateway(artifacts)


def make_workbook(path):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Cases"
    sheet.append(["Case ID", "Title", "Steps", "Expected"])
    sheet.append(["TC-01", "Kiểm tra đơn bán", "Open order", "Order is visible"])
    book.save(path)


def make_case(gateway):
    path = gateway.artifact_root / "test.xlsx"
    make_workbook(path)
    sid = store.new_session("rtd", path, {"env": "main", "profile": "sales"})
    gateway.add_cases(sid, [{"id": "TC-01", "title": "Order", "steps": "Open order", "expected": "Order is visible"}])
    return sid


def test_workspace_profile_crud_reuses_oqa_and_never_returns_password(gateway):
    gateway.update_workspace("rtd", workers=3)
    value = gateway.save_profile("rtd", "warehouse", login="qa2", passwords={"main": "internal-secret"}, create=True)
    assert value == {"name": "warehouse", "login": "qa2", "language": None, "credential_envs": ["main"]}
    assert workspace.credentials(workspace.load("rtd"), "main", "warehouse") == ("qa2", "internal-secret")
    assert gateway.list_workspaces()[0]["workers"] == 3
    assert "internal-secret" not in repr(gateway.get_workspace("rtd"))
    with pytest.raises(OqaError, match="unknown environment"):
        gateway.save_profile("rtd", "warehouse", passwords={"other": "pw"})


def test_workbook_intake_and_event_cursor_use_existing_oqa_apis(gateway, monkeypatch):
    monkeypatch.setattr(sitemap, "load", lambda *_: {"actions": []})
    file = gateway.artifact_root / "input.xlsx"
    make_workbook(file)
    result = gateway.new_session("rtd", file, profile="sales")
    sid = result["session"]
    assert result["read_by"] == "header"
    assert store.session(sid)["data"]["judge_mode"] == "selective"
    assert gateway.cases(sid)[0]["raw"]["title"] == "Kiểm tra đơn bán"
    event_ids = [event["rowid"] for event in gateway.events_after(sid)]
    assert len(event_ids) >= 2
    assert gateway.events_after(sid, event_ids[-1]) == []
    assert gateway.patch_cases(sid, [{"id": "TC-01", "title": "Updated"}])["patched"] == ["TC-01"]
    assert gateway.events_after(sid, event_ids[-1])[-1]["kind"] == "intake_fixed"
    assert gateway.drop_cases(sid, ["TC-01"])["dropped"] == ["TC-01"]


def test_intake_rejects_files_outside_studio(gateway, tmp_path):
    path = tmp_path / "outside.xlsx"
    make_workbook(path)
    with pytest.raises(OqaError, match="outside"):
        gateway.new_session("rtd", path, profile="sales")


def test_import_uses_oqa_validation_and_rejects_unknown_or_missing_ids_before_write(gateway, monkeypatch):
    monkeypatch.setattr(sitemap, "load", lambda *_: {"actions": []})
    sid = make_case(gateway)
    item = {"id": "TC-01", "verdict": "ready", "profile": "sales", "lang": "vi_VN", "screens": [],
            "steps": [{"n": 1, "action": "Open order", "expected": "Order is visible",
                       "oracle": {"source": "testcase", "ref": "Cases!D2", "quote": "Order is visible"}}]}
    with pytest.raises(OqaError, match="requested"):
        gateway.import_analysis(sid, [{**item, "id": "missing"}])
    with pytest.raises(OqaError, match="requested"):
        gateway.import_analysis(sid, [item], ids=["TC-01", "missing"])
    assert gateway.cases(sid)[0]["analysis"] is None
    outcome = gateway.import_analysis(sid, [item])
    assert outcome["stored"] == ["TC-01"]
    assert gateway.cases(sid)[0]["analysis"]["problems"] == []
    assert gateway.session(sid)["phase"] == "REVIEW"
    gateway.patch_cases(sid, [{"id": "TC-01", "expected": "Order is confirmed"}])
    assert not gateway.cases(sid)[0]["analysis"]
    assert gateway.cases(sid)[0]["status"] == "NEW"


def test_mutation_guard_preserves_approved_cases(gateway):
    sid = make_case(gateway)
    store.set_phase(sid, "RUN")
    with pytest.raises(OqaError, match="draft"):
        gateway.drop_cases(sid, ["TC-01"])
    assert len(gateway.cases(sid)) == 1


def test_sitemap_diff_uses_profile_snapshot(gateway, monkeypatch):
    monkeypatch.setattr(sitemap, "load", lambda *_: {"actions": [{"xmlid": "gone"}, {"xmlid": "changed", "name": "before"}]})
    monkeypatch.setattr(batch, "rpc_for", lambda *_: "rpc")
    monkeypatch.setattr(sitemap, "build", lambda *_: {"actions": [{"xmlid": "new"}, {"xmlid": "changed", "name": "after"}]})
    assert gateway.refresh_sitemap("rtd", profile="sales")["diff"] == {"added": ["new"], "removed": ["gone"], "changed": ["changed"]}


def test_gateway_checks_approval_and_gate_before_launching_runner(gateway, monkeypatch):
    sid = make_case(gateway)
    scripts = gateway.artifact_root / "scripts"
    scripts.mkdir()
    log = gateway.artifact_root / "runner.log"
    spawn = Mock(return_value="runner")
    monkeypatch.setattr(gateway, "_spawn", spawn)
    with pytest.raises(OqaError, match="Confirm"):
        gateway.start_batch(sid, scripts, log)
    spawn.assert_not_called()
    monkeypatch.setattr(analyze, "require_confirmed", lambda _: gateway.session(sid))
    monkeypatch.setattr(gateway, "_rpc_for_session", lambda _: "rpc")
    monkeypatch.setattr(gates, "require_ready", Mock(side_effect=OqaError("Gate blocked")))
    with pytest.raises(OqaError, match="Gate blocked"):
        gateway.start_batch(sid, scripts, log)
    spawn.assert_not_called()
    ready = Mock()
    monkeypatch.setattr(gates, "require_ready", ready)
    with pytest.raises(OqaError, match="selection"):
        gateway.start_batch(sid, scripts, log, ids=[])
    assert gateway.start_batch(sid, scripts, log, ids=["TC-01"], headed=True) == "runner"
    ready.assert_called_once_with(sid, rpc="rpc", ids={"TC-01"})
    args, output = spawn.call_args.args
    assert "oqa_studio.runner_process" in args and "--headed" in args
    assert args[args.index("--cases") + 1] == "TC-01"
    assert output == log


def test_runner_stop_is_delivered_in_batch_process_after_run_phase(gateway, monkeypatch):
    sid = make_case(gateway)
    marker = gateway._control_path(sid)
    marker.parent.mkdir()
    marker.touch()
    gateway.stop(sid)
    assert marker.with_suffix(".stop").is_file()
    old_event = gateway.events_after(sid)[-1]["rowid"]
    store.set_phase(sid, "RUN")
    received = Mock()
    monkeypatch.setattr(batch, "stop", received)
    finished = Mock(wait=Mock(side_effect=[False, True]), is_set=Mock(return_value=False))
    monitor_stop(sid, marker.with_suffix(".stop"), old_event, finished)
    received.assert_called_once_with(sid, reason="user")


def test_report_uses_native_writer_and_keeps_oqa_database(gateway):
    sid = make_case(gateway)
    store.set_phase(sid, "REPORT")
    output = gateway.artifact_root / "report.xlsx"
    assert gateway.write_report(sid, output) == output
    assert output.is_file()
    assert store.session(sid)["phase"] == "DONE"
