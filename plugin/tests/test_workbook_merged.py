import openpyxl

from oqa import workbook


def _book(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "T"
    ws["A1"], ws["B1"], ws["C1"] = "Precondition", "Step", "Expected"
    ws["A2"], ws["B2"], ws["C2"] = "Logged in as sales", "Open order", "Order form opens"
    ws["C3"] = "Status is Draft"
    ws["C4"] = "Total is 0"
    ws.merge_cells("A2:A4")
    ws.merge_cells("B2:B4")
    path = tmp_path / "t.xlsx"
    wb.save(path)
    return path


def test_dump_marks_merged_blocks_once(tmp_path):
    lines = workbook.dump(_book(tmp_path)).splitlines()
    assert "T!A2:A4 [merged]: Logged in as sales" in lines
    assert "T!B2:B4 [merged]: Open order" in lines
    assert "T!C3: Status is Draft" in lines
    assert not any(line.startswith(("T!A3", "T!A4")) for line in lines)


def test_layout_reads_text_of_a_merged_block_from_any_row(tmp_path):
    cases = workbook.read_by_layout(_book(tmp_path), [
        {"id": "TC1", "sheet": "T", "precondition": ["T!A3"], "steps": ["T!B4"], "expected": ["T!C2:C4"]}])
    assert cases[0]["precondition"] == "Logged in as sales"
    assert cases[0]["steps"] == "Open order"
    assert cases[0]["expected"].splitlines() == ["Order form opens", "Status is Draft", "Total is 0"]
