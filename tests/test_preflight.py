"""Preflight: which cases need something from the user before a worker is sent."""
from oqa import preflight, refs, workspace

CASES = [
    {"id": "A-1", "title": "Create a contact", "pre": "", "steps": ["Create a company"], "expected": "The company is saved", "note": ""},
    {"id": "A-2", "title": "Import contacts", "pre": "A test CSV with three people", "steps": ["Import the file"], "expected": "Three contacts", "note": ""},
    {"id": "A-3", "title": "Who may edit", "pre": "", "steps": ["Phân quyền: an internal user opens the record"], "expected": "Access is refused", "note": ""},
    {"id": "A-4", "title": "Needs a file but has refs", "pre": "A CSV file", "steps": ["Import"], "expected": "ok", "note": "", "refs": ["x.csv"]},
]


class Stub:
    ws = "w"

    def __init__(self, tmp_path):
        self.dir = tmp_path

    def cases(self):
        return {"cases": CASES}


def _check(tmp_path, monkeypatch, profiles=("Admin",), registered=()):
    monkeypatch.setattr(workspace, "load", lambda name: {"profiles": [{"name": p} for p in profiles]})
    monkeypatch.setattr(refs, "items", lambda session: [{"case": case} for case in registered])
    return {row["case"]: row for row in preflight.check(Stub(tmp_path))}


def test_a_case_that_needs_nothing_is_ready(tmp_path, monkeypatch):
    assert _check(tmp_path, monkeypatch)["A-1"]["ready"]


def test_a_file_case_without_a_registered_file_waits_and_says_how_to_fix_it(tmp_path, monkeypatch):
    row = _check(tmp_path, monkeypatch)["A-2"]
    assert not row["ready"] and row["needs"][0]["kind"] == "file" and row["needs"][0]["sure"]
    assert "oqa ref add <path> --case A-2" in row["needs"][0]["ask"]


def test_a_registered_file_or_a_workbook_reference_makes_the_case_ready(tmp_path, monkeypatch):
    rows = _check(tmp_path, monkeypatch, registered=("A-2",))
    assert rows["A-2"]["ready"] and rows["A-4"]["ready"]


def test_a_permission_case_needs_a_second_profile(tmp_path, monkeypatch):
    assert _check(tmp_path, monkeypatch)["A-3"]["needs"][0]["kind"] == "role"
    assert _check(tmp_path, monkeypatch, profiles=("Admin", "Operator"))["A-3"]["ready"]
