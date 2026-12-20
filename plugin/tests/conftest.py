import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def oqa_home(tmp_path, monkeypatch):
    monkeypatch.setenv("OQA_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def _session(tmp_path):
    """A session with one case C1 read from a one-row workbook (shared by the session tests)."""
    import openpyxl

    from oqa import store, workspace
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Testcases"
    ws.append(["ID", "Title", "Steps", "Expected"])
    ws.append(["C1", "Open form", "1. Open", "Form opens"])
    wb.save(tmp_path / "w.xlsx")
    workspace.save("w", {"envs": {"main": {"url": "http://x", "db": "d"}}})
    sid = store.new_session("w", str(tmp_path / "w.xlsx"), {"profile": "admin"})
    store.add_cases(sid, [{"id": "C1", "sheet": "Testcases", "row": 2, "rows": [2], "title": "Open form", "steps": "1. Open", "expected": "Form opens"}])
    return sid


@pytest.fixture
def oqa_session(tmp_path):
    return _session(tmp_path)
