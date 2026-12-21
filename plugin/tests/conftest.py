import json

import pytest

from make_workbook import sample
from oqa import home, workspace
from oqa.cli import main

from fake_odoo import FakeOdoo


@pytest.fixture(autouse=True)
def sandbox_home(tmp_path, monkeypatch):
    """Every test works in a temporary home: never the real ~/.odoo-test, ~/.profile or registry."""
    user = tmp_path / "user"
    user.mkdir()
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("USERPROFILE", str(user))
    monkeypatch.setenv("ODOO_TEST_HOME", str(user / ".odoo-test"))
    monkeypatch.setattr("oqa.commands.init.ensure_on_path", lambda bin_dir: False)
    return user


@pytest.fixture
def ready_home(sandbox_home):
    """A home that `oqa init` already made."""
    home.write_json(home.root() / "config.json", {"version": "test"})
    return home.root()


@pytest.fixture
def odoo():
    server = FakeOdoo()
    yield server
    server.close()


@pytest.fixture
def started(ready_home, odoo, tmp_path, capsys):
    """A workspace, and a workbook already read: returns (analysis id, a valid analysis dict)."""
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    assert main(["--json", "analyze", "read", str(sample(tmp_path / "ban-hang.xlsx")), "--ws", "rtd"]) == 0
    read = json.loads(capsys.readouterr().out)
    analysis = {"format": "oqa.analysis/1", "id": read["id"], "workspace": "rtd",
                "source": {"file": "ban-hang.xlsx", "sha256": read["book"]["sha256"]},
                "cases": [{"id": "TC-SO-01", "title": "Xác nhận báo giá", "sheet": "TC", "verdict": "ready",
                           "role": "Nhân viên bán hàng", "steps": [
                               {"n": 1, "action": "Mở menu Bán hàng > Báo giá", "expected": "Danh sách báo giá hiển thị",
                                "action_source": {"ref": "TC!D5:D9", "quote": "1. Mở Bán hàng > Báo giá"},
                                "expected_source": {"ref": "TC!E6", "quote": "1. Danh sách báo giá hiện"}},
                               {"n": 3, "action": "Nhấn Xác nhận", "expected": "Trạng thái là Đã xác nhận",
                                "action_source": {"ref": "TC!D5", "quote": "3. Xác nhận"},
                                "expected_source": {"ref": "TC!E5:E9", "quote": "3. Trạng thái Đã xác nhận"}}]}]}
    return read["id"], analysis
