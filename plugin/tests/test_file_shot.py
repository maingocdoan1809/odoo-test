from types import SimpleNamespace
from unittest.mock import MagicMock

from oqa.ui import downloads


def _o(tmp_path):
    page = MagicMock()
    page.screenshot.return_value = b"png-bytes"
    return SimpleNamespace(page=SimpleNamespace(context=SimpleNamespace(new_page=lambda: page)), _shot_hashes=set(),
                           current={"n": 3, "evidence": []}, evidence_dir=tmp_path), page


def test_file_content_becomes_step_evidence_with_escaped_cells(tmp_path):
    from openpyxl import Workbook
    book = Workbook()
    book.active.append(["Name", "Qty"])
    book.active.append(["<b>A</b>", 2])
    f = tmp_path / "x.xlsx"
    book.save(f)
    o, page = _o(tmp_path)
    item = downloads.file_shot(o, f, "Content of x")
    assert item["caption"] == "Content of x" and o.current["evidence"] == [item] and item["path"].endswith("_file.png")
    html = page.set_content.call_args[0][0]
    assert "&lt;b&gt;A&lt;/b&gt;" in html and "1 data rows" in html and page.close.called
    assert downloads.file_shot(o, f, "again") is None             # the same picture is kept once


def test_unreadable_formats_give_no_picture(tmp_path):
    f = tmp_path / "x.pdf"
    f.write_bytes(b"%PDF")
    o, _ = _o(tmp_path)
    assert downloads.file_shot(o, f, "pdf") is None and o.current["evidence"] == []
