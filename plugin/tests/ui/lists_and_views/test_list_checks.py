"""Whole-list checks that used to be judged by eye."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from oqa.ui import downloads
from oqa.ui.downloads import FileChecks
from oqa.ui.errors import ExpectFailed, ToolError
from oqa.ui.list_checks import ListChecks, _in_order


@pytest.mark.parametrize("values, right", [(["9", "10", "1,000"], True), (["10", "9"], False), (["a", "B", "c"], True), (["b", "a"], False),
                                           (["AUTO_A", "AUTO-B", "AUTO C"], True)])
def test_order_is_numeric_when_the_values_are_numbers(values, right):
    assert _in_order(values) is right


def screen(columns, rows):
    o = ListChecks()
    o.scope, o._check, o.shot, o.settle, o.list = (MagicMock() for _ in range(5))
    o.diagnose = lambda: {}
    headers = [MagicMock(**{"inner_text.return_value": label, "get_attribute.return_value": name}) for name, label in columns]
    lines = []
    for values in rows:
        line = MagicMock()
        line.locator.side_effect = lambda selector, values=values: SimpleNamespace(
            first=MagicMock(**{"inner_text.return_value": values[[n for n, _ in columns].index(selector.split("'")[1])]}))
        lines.append(line)
    o.visible = lambda selector, *a, **k: headers if "thead" in selector else lines
    return o


COLUMNS = [("code", "Code"), ("sequence", "Order")]


def test_columns_must_match_in_name_and_order():
    o = screen(COLUMNS, [])
    assert o.expect_columns(["Code", "Order"]) == ["Code", "Order"]
    for wrong in (["Order", "Code"], ["Code"]):
        with pytest.raises(ExpectFailed):
            o.expect_columns(wrong)


def test_sorted_compares_the_values_and_refuses_a_column_that_proves_nothing():
    o = screen(COLUMNS, [["B", "9"], ["B", "10"], ["B", "200"]])
    o.expect_sorted("sequence")
    with pytest.raises(ExpectFailed):
        o.expect_sorted("sequence", "descending")
    with pytest.raises(ToolError, match="Prepare records that differ"):
        o.expect_sorted("code")
    with pytest.raises(ToolError, match="No visible column"):
        o.expect_sorted("name")


def test_choices_report_a_missing_and_a_repeated_label():
    o = screen(COLUMNS, [])
    o.list.group_fields.return_value = ["Code", "Name", "Name"]
    o.expect_choices("group", ["Code"], unique=False)
    with pytest.raises(ExpectFailed) as twice:
        o.expect_choices("group", ["Code"])
    assert twice.value.actual["twice"] == ["Name"]
    with pytest.raises(ExpectFailed):
        o.expect_choices("group", ["Category"], unique=False)


def test_a_file_is_checked_by_header_and_number_of_records(tmp_path, monkeypatch):
    monkeypatch.setattr(downloads, "file_shot", lambda *a, **k: None)
    path = tmp_path / "x.csv"
    path.write_text("Code,Name\n1,a\n2,b\n", encoding="utf-8")
    o = FileChecks()
    o._check, o.last_download = MagicMock(), SimpleNamespace(path=path, filename="x.csv")
    o.expect_file(header=["Code", "Name"], rows=2, filename="x.")
    for wrong in ({"filename": "y"}, {"header": ["Name", "Code"]}, {"rows": 3}):
        with pytest.raises(ExpectFailed):
            o.expect_file(**wrong)
