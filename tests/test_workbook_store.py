import openpyxl
import pytest

from oqa import store, workbook
from oqa import OqaError


def _wb(path, rows, title="Testcases"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


def test_header_synonyms_vietnamese_and_multirow(tmp_path):
    p = _wb(tmp_path / "a.xlsx", [["Tiêu đề tài liệu"], [], ["STT", "Tên testcase", "Các bước", "Kết quả mong đợi"],
                                  ["TC1", "Tạo đơn", "1. Mở", "Lưu được"], [None, None, "2. Lưu", None], ["TC2", "Sửa", "1. Sửa", "OK"]])
    cases = workbook.read(p)
    assert [c["id"] for c in cases] == ["TC1", "TC2"]
    assert cases[0]["steps"] == "1. Mở\n2. Lưu" and cases[0]["rows"] == [4, 5]


def test_japanese_headers_and_selection(tmp_path):
    p = _wb(tmp_path / "j.xlsx", [["項番", "テスト項目", "手順", "期待結果"], ["1", "登録", "開く", "保存"], ["2", "編集", "開く", "更新"]])
    assert [c["id"] for c in workbook.read(p, "2")] == ["2"]
    assert [c["id"] for c in workbook.read(p, "Testcases!A3:D3")] == ["2"]


def test_vietnamese_action_header_selects_by_id_and_keeps_the_result_column(tmp_path):
    p = _wb(tmp_path / "steps.xlsx",
            [["Mã testcase", "Chức năng", "Tên testcase", "Hành động", "Kết quả mong đợi", "Kết quả"],
             ["TC1", "Danh mục", "Mở hồ sơ", "Mở", "Thấy hồ sơ", None],
             ["TC2", "Danh mục", "Tìm hồ sơ", "Tìm", "Có kết quả", None]])
    cases, how = workbook.read_any(p, "TC2", ask=lambda *a, **kw: pytest.fail("unnecessary agent call"))
    case, = cases
    assert how == "header" and case["title"] == "Tìm hồ sơ"
    assert case["steps"] == "Tìm" and case["result_cell"] == "Testcases!F3"


def test_layout_mapped_by_agent_copies_text_from_cells(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "TC-01"
    ws["A1"], ws["B1"] = "Case", "TC-01"
    ws["A3"], ws["B3"] = "Steps", "Open the form"
    ws["B4"] = "Save it"
    ws["A6"], ws["B6"] = "Expected", "Saved with a number"
    ws["A8"] = "Result"
    wb.save(tmp_path / "v.xlsx")
    layout = [{"id": "TC-01", "sheet": "TC-01", "title": [], "steps": ["TC-01!B3:B4"], "expected": ["TC-01!B6"], "result_cell": "TC-01!B8"}]

    def fake_ask(role, prompt, **kw):
        assert "TC-01!B3: Open the form" in prompt
        import json
        return json.dumps(layout)

    cases, how = workbook.read_any(tmp_path / "v.xlsx", ask=fake_ask)
    assert how == "agent" and cases[0]["steps"] == "Open the form\nSave it" and cases[0]["expected"] == "Saved with a number"
    out = workbook.write_results(tmp_path / "v.xlsx", None, {"TC-01": {"sheet": "TC-01", "row": 3, "result_cell": "TC-01!B8", "verdict": "PASS"}})
    assert out["TC-01"]["B8"].value == "PASS"
    with pytest.raises(OqaError, match="INVALID"):
        workbook.read_any(tmp_path / "v.xlsx", "INVALID", ask=fake_ask)


def test_write_results_in_case_rows(tmp_path):
    p = _wb(tmp_path / "r.xlsx", [["ID", "Title", "Steps", "Expected"], ["A1", "x", "s", "e"]])
    wb = workbook.write_results(p, None, {"A1": {"sheet": "Testcases", "row": 2, "verdict": "FAIL", "note": "n", "rpc": "create res.partner"}})
    ws = wb["Testcases"]
    headers = [c.value for c in ws[1]]
    assert ws.cell(2, headers.index("Result (oqa)") + 1).value == "FAIL"
    assert ws.cell(2, headers.index("RPC setup (oqa)") + 1).value == "create res.partner"


def test_store_session_cases_events():
    sid = store.new_session("ws1", "/x.xlsx", {"profile": "admin"})
    store.add_cases(sid, [{"id": "A"}, {"id": "B"}])
    store.update_case(sid, "A", status="DONE", verdict="PASS", result={"steps": []})
    assert store.case(sid, "A")["result"] == {"steps": []}
    assert [c["id"] for c in store.cases(sid)] == ["A", "B"]
    store.update_session_data(sid, x=1)
    assert store.session(sid)["data"] == {"profile": "admin", "x": 1}
    assert store.events(sid)[0]["kind"] == "session_created"


def test_case_ids_that_look_like_cells_are_ids(tmp_path):
    p = _wb(tmp_path / "c.xlsx", [["ID", "Title", "Steps", "Expected"]] + [[f"AL0{i}", "t", "s", "e"] for i in range(1, 9)])
    assert [c["id"] for c in workbook.read(p, "AL01,AL02,AL08")] == ["AL01", "AL02", "AL08"]
