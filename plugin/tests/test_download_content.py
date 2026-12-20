import pytest

from oqa.ui import downloads
from oqa.ui.errors import ToolError


def _xlsx(path, rows):
    from openpyxl import Workbook
    book = Workbook()
    for row in rows:
        book.active.append(row)
    book.save(path)


def test_content_of_a_workbook_is_checked_header_rows_and_contains(tmp_path):
    f = tmp_path / "x.xlsx"
    _xlsx(f, [["Name", "Country"], ["A", "Vietnam"], ["B", "Japan"], [None, None]])
    assert downloads.check_table(f, header=["Name", "Country"], rows=[["B", "Japan"], ["A", "Vietnam"]], contains=[["A", "Vietnam"]]) is None
    wanted, actual = downloads.check_table(f, rows=[["A", "Vietnam"]])
    assert actual["rows"] == [["A", "Vietnam"], ["B", "Japan"]] and wanted["rows"] == [["A", "Vietnam"]]
    assert downloads.check_table(f, contains=[["C", "Laos"]])[0] == {"contains": [["C", "Laos"]]}
    assert downloads.check_table(f, header=["Name"])[0] == {"header": ["Name"]}


def test_csv_with_bom_and_integers_and_unreadable_format(tmp_path):
    f = tmp_path / "x.csv"
    f.write_text("Name,Qty\nA,3\n", encoding="utf-8-sig")
    assert downloads.check_table(f, header=["Name", "Qty"], rows=[["A", 3]]) is None
    with pytest.raises(ToolError, match="only .xlsx and .csv"):
        downloads.read_table(tmp_path / "x.pdf")
