import json

import openpyxl
import pytest

from oqa import home, session, workspace
from oqa.cli import main
from oqa.errors import OqaError
from oqa.testcase import bd_store, store


def workbook(path, rule="Phải có khách hàng"):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Sales"
    sheet["A1"] = "Báo giá"
    sheet["B3"] = "Khách hàng"
    sheet.merge_cells("B3:B5")
    sheet["C3"] = rule
    sheet["C4"] = "Bấm xác nhận để chuyển từ Nháp sang Đã xác nhận"
    book.create_sheet("History").sheet_state = "hidden"
    book.save(path)
    return path


def draft(read):
    return f"""---
format: oqa.bd/1
source: {read['source']}
sha256: {read['book']['sha256']}
sheet: Sales
screen: Báo giá
model: sale.order
action: sale.action_quotations
menu: Bán hàng/Báo giá
---
# Báo giá
## Mục đích
Nhân viên tạo và xác nhận báo giá.
## Field
| Field | Nhãn | Kiểu | Bắt buộc | Điều kiện | Ghi chú | Ref |
|---|---|---|---|---|---|---|
| partner_id | Khách hàng | many2one | Có | - | - | Sales!B4, Sales!C3 |
## Nút và thao tác
| Nút | Nhãn | Điều kiện hiện | Kết quả | Ref |
|---|---|---|---|---|
| action_confirm | Xác nhận | Nháp | Đã xác nhận | Sales!C4 |
## Trạng thái và luồng
| Từ | Đến | Điều kiện | Ref |
|---|---|---|---|
| Nháp | Đã xác nhận | Xác nhận | Sales!C4 |
## Quy tắc nghiệp vụ
- Phải có khách hàng (Ref: Sales!C3)
## Câu hỏi còn mở
Không có.
"""


@pytest.fixture
def design(ready_home, tmp_path):
    home.write_json(workspace.path("bdtest"), workspace.DEFAULT)
    path = workbook(tmp_path / "Design.xlsx")
    assert main(["workspace", "bd", "add", "bdtest", str(path)]) == 0
    return path


def test_cli_from_workbook_to_a_searchable_design(design, tmp_path, capsys):
    capsys.readouterr()

    def cli(*args):
        assert main(["--json", "bd", *args, "--ws", "bdtest"]) == 0
        return json.loads(capsys.readouterr().out)

    assert cli("status")[0]["state"] == "new"
    read = cli("read", str(design), "--sheet", "Sales")
    assert read["source"] == design.name and len(read["book"]["sheets"]) == 1
    page = tmp_path / "draft.md"
    page.write_text(draft(read), encoding="utf-8-sig")
    stored = cli("submit", str(page), "--key", read["key"])
    assert stored["fields"] == ["partner_id"]
    assert cli("status")[0]["pending"] == ["History"]
    assert cli("status")[0]["state"] == "partial"
    cli("skip", read["key"], "--sheet", "History", "--reason", "Change log")
    assert cli("status")[0]["state"] == "parsed"
    assert cli("search", "khach", "hang", "--model", "sale.order")[0]["path"] == stored["path"]
    assert cli("search", "--action", "sale.action_quotations")[0]["title"] == "Báo giá"
    assert cli("search", "partner_id", "--model", "purchase.order") == []
    assert cli("show", stored["path"])["refs"]["Sales!B4"] == "Khách hàng"
    cli("submit", str(page))
    assert len(cli("search")) == 1
    workbook(design, "Thay đổi điều kiện")
    assert cli("status")[0]["state"] == "changed" and cli("search") == []
    assert main(["bd", "submit", str(page), "--ws", "bdtest"]) == 2
    assert main(["bd", "show", stored["path"], "--ws", "bdtest"]) == 2
    cli("read", str(design))
    assert cli("status")[0]["pending"] == ["Sales", "History"]


def test_reject_bad_refs_and_malformed_pages(design):
    text = draft(bd_store.read("bdtest", design))
    for old, new in [("Sales!B4", "Sales!X99"), ("Sales!C4", "Other!A1"), ("Sales!C3", "Sales!A:A"),
                     ("partner_id", "Khách hàng"), ("## Field", "## Unknown"), ("(Ref: Sales!C3)", ""),
                     ("|---|---|---|---|", "|a|b|c|d|"), ("oqa.bd/1", "oqa.bd/2")]:
        with pytest.raises(OqaError):
            bd_store.submit("bdtest", text.replace(old, new))
    assert not bd_store.load_index("bdtest")


def test_identical_names_from_two_roots_do_not_overwrite(design, tmp_path):
    duplicate = tmp_path / "nested" / design.name
    duplicate.parent.mkdir()
    duplicate.write_bytes(design.read_bytes())
    bd_store.register("bdtest", duplicate.parent)
    one, two = [bd_store.read("bdtest", f) for f in (design, duplicate)]
    assert one["key"] != two["key"]
    with pytest.raises(OqaError, match="--key"):
        bd_store.submit("bdtest", draft(one))
    for read in (one, two):
        bd_store.submit("bdtest", draft(read), read["key"])
    assert len({p["path"] for p in bd_store.search("bdtest", [])}) == 2
    duplicate.unlink()
    assert len(bd_store.search("bdtest", [])) == 1


def test_missing_root_and_absent_sheet_are_reported(design):
    read = bd_store.read("bdtest", design)
    with pytest.raises(OqaError, match="existing sheet"):
        bd_store.skip("bdtest", read["key"], "Other", "not in this file")
    design.unlink()
    assert bd_store.status("bdtest")[0]["state"] == "missing"


def test_analysis_binds_original_design_text_and_detects_unresolved_conflict(started, tmp_path, capsys):
    aid, data = started
    file = workbook(tmp_path / "BD.xlsx")
    bd_store.register("rtd", file)
    page = bd_store.submit("rtd", draft(bd_store.read("rtd", file)))
    case = data["cases"][0]
    case["entry_action"] = page["action"]
    target = tmp_path / "analysis.json"

    def submit():
        home.write_json(target, data)
        return main(["analyze", "submit", "--without-scripts", str(target), "--ws", "rtd"])

    assert submit() == 2
    assert "bd_refs" in capsys.readouterr().err
    ref = {"step": 2, "page": page["path"], "ref": "Sales!C3", "quote": "invented"}
    case["bd_refs"] = [ref]
    assert submit() == 2
    assert "original cell" in capsys.readouterr().err
    ref.update(ref="Sales!A1", quote="Báo giá")
    assert submit() == 2  # exists, but the design page did not cite it
    ref.update(ref="Sales!C3", quote="Phải có khách hàng", conflict="Khác với testcase")
    assert submit() == 2
    assert "unresolved BD conflict" in capsys.readouterr().err
    case.update(verdict="needs_info", questions=[dict(ref="TC!B5", quote="TC-SO-01", text="Chọn khách hàng nào?")])
    assert submit() == 0
    ref["resolution"] = "Đã xác nhận chọn Azure Interior"
    case.update(verdict="ready", questions=[])
    assert submit() == 0
    frozen = session.create("rtd", aid)
    saved = store.load("rtd", aid)["cases"][0]
    assert saved["bd_refs"][0]["sha256"] == page["sha256"]
    assert saved["steps"][1]["expected_source"]["ref"] == "TC!E6"
    assert main(["analyze", "show", aid, "--ws", "rtd"]) == 0
    assert "BD.xlsx / Sales!C3" in capsys.readouterr().out
    assert main(["--json", "analyze", "read", str(file), "--ws", "rtd"]) == 0
    assert json.loads(capsys.readouterr().out)["bd"]["pages"][0]["path"] == page["path"]
    workbook(file, "new rule")
    assert submit() == 2
    assert home.read_json(frozen / "analysis.json")["cases"][0] == saved
