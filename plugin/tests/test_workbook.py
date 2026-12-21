from make_workbook import sample
from oqa.testcase import reader


def test_a_merged_block_is_one_entry_that_covers_its_rows(tmp_path):
    book = reader.read(sample(tmp_path / "ban-hang.xlsx"))
    tc = next(s for s in book["sheets"] if s["name"] == "TC")
    by_ref = {c["ref"]: c for c in tc["cells"]}
    assert by_ref["D5:D9"]["merged"] is True and by_ref["D5:D9"]["text"].startswith("1. Mở Bán hàng")
    assert not any(ref in by_ref for ref in ("D6", "D7", "E8"))      # no empty-looking cell inside the block
    assert by_ref["B5"]["text"] == "TC-SO-01"


def test_hidden_sheets_are_read_and_marked(tmp_path):
    book = reader.read(sample(tmp_path / "x.xlsx"))
    assert {s["name"]: s["hidden"] for s in book["sheets"]} == {"TC": False, "Notes": True}


def test_render_keeps_multiline_text_under_its_reference(tmp_path):
    lines = reader.render(reader.read(sample(tmp_path / "x.xlsx")))
    assert "TC!D5:D9 [merged]  1. Mở Bán hàng > Báo giá" in lines
    assert "    2. Tạo báo giá mới, chọn KH" in lines
    assert "== sheet Notes (hidden)" in lines


def test_other_formats_say_what_to_do(tmp_path):
    import pytest
    from oqa.errors import OqaError
    (tmp_path / "old.xls").write_bytes(b"x")
    with pytest.raises(OqaError, match="xlsx"):
        reader.read(tmp_path / "old.xls")
    with pytest.raises(OqaError, match="not found"):
        reader.read(tmp_path / "none.xlsx")
