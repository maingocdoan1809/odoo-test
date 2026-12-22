import json
import os
import sys
from pathlib import Path

import pytest

from make_workbook import sample
from oqa import home, workspace
from oqa.cli import main

from fake_odoo import FakeOdoo


def _browsers():
    """Where Playwright keeps its browsers, found before the tests move HOME."""
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "ms-playwright"
    return Path.home() / ("Library/Caches" if sys.platform == "darwin" else ".cache") / "ms-playwright"


os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(_browsers()))


@pytest.fixture(autouse=True)
def sandbox_home(tmp_path, monkeypatch):
    """Every test works in a temporary home: never the real ~/.odoo-test, ~/.profile or registry."""
    user = tmp_path / "user"
    user.mkdir()
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("USERPROFILE", str(user))
    monkeypatch.setenv("ODOO_TEST_HOME", str(user / ".odoo-test"))
    monkeypatch.setenv("ODOO_TEST_PARALLEL", "1")                                                     # one fake browser, unless a test asks for more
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
                               {"n": 2, "action": "Tạo báo giá mới, chọn khách hàng", "expected": "Form mở ở Nháp",
                                "action_source": {"ref": "TC!D6", "quote": "2. Tạo báo giá mới, chọn KH"},
                                "expected_source": {"ref": "TC!E6", "quote": "2. Form mở ở Nháp"}},
                               {"n": 3, "action": "Nhấn Xác nhận", "expected": "Trạng thái là Đã xác nhận",
                                "action_source": {"ref": "TC!D5", "quote": "3. Xác nhận"},
                                "expected_source": {"ref": "TC!E5:E9", "quote": "3. Trạng thái Đã xác nhận"}}]}]}
    return read["id"], analysis


@pytest.fixture
def session_id(started, tmp_path, capsys):
    """A session on the stored sample analysis."""
    analysis_id, analysis = started
    target = tmp_path / "analysis.json"
    target.write_text(json.dumps(analysis, ensure_ascii=False), encoding="utf-8")
    assert main(["analyze", "submit", "--without-scripts", str(target), "--ws", "rtd"]) == 0
    capsys.readouterr()
    assert main(["--json", "start", "rtd", "--analysis", analysis_id]) == 0
    return json.loads(capsys.readouterr().out)["session"]


@pytest.fixture
def two_cases(started, ready_home, tmp_path, capsys):
    """A session whose analysis has two ready cases; only TC-SO-01 gets an approved recipe."""
    import copy
    analysis_id, analysis = started
    second = copy.deepcopy(analysis["cases"][0])
    second.update(id="TC-SO-02", title="Hủy báo giá")
    analysis["cases"].append(second)
    draft = tmp_path / "two.json"
    draft.write_text(json.dumps(analysis, ensure_ascii=False), encoding="utf-8")
    assert main(["analyze", "submit", "--without-scripts", str(draft), "--ws", "rtd"]) == 0
    capsys.readouterr()
    assert main(["--json", "start", "rtd", "--analysis", analysis_id]) == 0
    sid = json.loads(capsys.readouterr().out)["session"]
    from recipes import GOOD
    from tests.test_recipe import write_recipe as write
    write(sid, GOOD)
    assert main(["recipe", "approve", sid, "--case", "TC-SO-01", "--offline"]) == 0
    capsys.readouterr()
    return sid
