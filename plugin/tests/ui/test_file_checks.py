"""What a downloaded file holds, checked by the tool."""
import zipfile
from types import SimpleNamespace

import openpyxl
import pytest

from oqa.ui import downloads
from oqa.ui.errors import ExpectFailed, ToolError


def workbook(path, *texts):
    book = openpyxl.Workbook()
    for row, text in enumerate(texts, 1):
        book.active.cell(row, 1).value = text
    book.save(path)
    return path


@pytest.fixture
def check(monkeypatch):
    monkeypatch.setattr(downloads, "file_shot", lambda *a, **k: None)

    def build(path):
        checks = downloads.FileChecks()
        checks._check = lambda *a, **k: None
        checks.last_download = path and SimpleNamespace(path=path, filename=path.name)
        return checks.expect_file
    return build


def test_a_workbook_is_searched_for_texts_that_must_and_must_not_be_there(tmp_path, check):
    expect = check(workbook(tmp_path / "a.xlsx", "NOI DUNG A", "Lan"))
    assert "NOI DUNG A" in expect(contains=["Lan"], absent=["NOI DUNG B"])
    with pytest.raises(ExpectFailed, match="unexpected 'Lan'"):
        expect(absent=["Lan"])
    with pytest.raises(ExpectFailed, match="missing 'Mai'"):
        expect(contains=["Mai"])


def test_a_zip_is_split_into_one_file_per_record(tmp_path, check):
    target = tmp_path / "all.zip"
    with zipfile.ZipFile(target, "w") as archive:
        archive.write(workbook(tmp_path / "1.xlsx", "Lan"), "lan.xlsx")
        archive.write(workbook(tmp_path / "2.xlsx", "Mai"), "mai.xlsx")
    expect = check(target)
    expect(count=2, split=["Lan", "Mai"])
    with pytest.raises(ExpectFailed, match="2 files, expected 3"):
        expect(count=3)
    with pytest.raises(ExpectFailed, match="exactly one"):
        expect(split=["Lan", "Lan2"])


def test_checking_before_downloading_is_a_tool_error(check):
    with pytest.raises(ToolError, match="Download a file first"):
        check(None)(contains=["x"])
