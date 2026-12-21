import copy
import json

import pytest

from make_workbook import sample
from oqa import home, workspace
from oqa.cli import main


@pytest.fixture
def started(ready_home, odoo, tmp_path, capsys):
    """A workspace, and a workbook already read: returns (analysis id, a valid analysis dict)."""
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    assert main(["--json", "analyze", "read", str(sample(tmp_path / "ban-hang.xlsx")), "--ws", "rtd"]) == 0
    read = json.loads(capsys.readouterr().out)
    analysis = {"format": "oqa.analysis/1", "id": read["id"], "workspace": "rtd",
                "source": {"file": "ban-hang.xlsx", "sha256": read["book"]["sha256"]},
                "cases": [{"id": "TC-SO-01", "title": "Xác nhận báo giá", "sheet": "TC", "verdict": "ready",
                           "role": "Nhân viên bán hàng", "steps": [
                               {"n": 1, "action": "Mở menu Bán hàng > Báo giá", "expected": "Danh sách báo giá hiển thị",
                                "action_source": {"ref": "TC!D5:D9", "quote": "1. Mở Bán hàng > Báo giá"},
                                "expected_source": {"ref": "TC!E6", "quote": "1. Danh sách báo giá hiện"}},
                               {"n": 3, "action": "Nhấn Xác nhận", "expected": "Trạng thái là Đã xác nhận",
                                "action_source": {"ref": "TC!D5", "quote": "3. Xác nhận"},
                                "expected_source": {"ref": "TC!E5:E9", "quote": "3. Trạng thái Đã xác nhận"}}]}]}
    return read["id"], analysis


def submit(tmp_path, analysis):
    target = tmp_path / "analysis.json"
    target.write_text(json.dumps(analysis, ensure_ascii=False), encoding="utf-8")
    return main(["analyze", "submit", str(target), "--ws", "rtd"])


def test_read_prints_cells_and_the_context(ready_home, odoo, tmp_path, capsys):
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    main(["analyze", "read", str(sample(tmp_path / "ban-hang.xlsx")), "--ws", "rtd"])
    out = capsys.readouterr().out
    assert "analysis id: a-" in out and "TC!D5:D9 [merged]" in out and "basic design: none registered" in out
    folder = next((ready_home / "workspaces" / "rtd" / "analyses").iterdir())
    assert (folder / "source.xlsx").is_file() and (folder / "cells.json").is_file()


def test_a_valid_analysis_is_stored_and_a_ref_inside_a_merged_block_resolves(started, ready_home, tmp_path, capsys):
    analysis_id, analysis = started
    assert submit(tmp_path, analysis) == 0
    assert "1 cases (1 ready" in capsys.readouterr().out
    assert main(["analyze", "show", analysis_id, "--ws", "rtd"]) == 0
    assert "TC-SO-01  [ready]" in capsys.readouterr().out


def problems(tmp_path, analysis, capsys):
    assert submit(tmp_path, analysis) == 2
    return capsys.readouterr().err


def test_a_quote_that_is_not_in_the_cell_is_rejected(started, tmp_path, capsys):
    _, analysis = started
    analysis["cases"][0]["steps"][0]["action_source"]["quote"] = "Mở menu Kho"
    assert "quote not found in TC!D5:D9" in problems(tmp_path, analysis, capsys)


def test_a_step_with_several_numbered_lines_is_rejected(started, tmp_path, capsys):
    _, analysis = started
    analysis["cases"][0]["steps"][0]["action"] = "1. Mở báo giá\n2. Tạo mới"
    assert "action holds 2 numbered lines" in problems(tmp_path, analysis, capsys)


def test_an_expected_result_needs_its_source(started, tmp_path, capsys):
    _, analysis = started
    analysis["cases"][0]["steps"][1]["expected_source"] = None
    assert "needs expected_source" in problems(tmp_path, analysis, capsys)


def test_all_problems_come_back_in_one_round(started, tmp_path, capsys):
    _, analysis = started
    analysis["cases"][0]["steps"][0]["action_source"]["ref"] = "TC!Z99"
    analysis["cases"][0]["steps"][1]["n"] = 1
    analysis["cases"].append(copy.deepcopy(analysis["cases"][0]))
    err = problems(tmp_path, analysis, capsys)
    assert "points at empty cells" in err and "ascending" in err and "duplicate id" in err


def test_unknown_keys_and_wrong_source_are_rejected(started, tmp_path, capsys):
    _, analysis = started
    bad = copy.deepcopy(analysis)
    bad["cases"][0]["colour"] = "red"
    assert "colour" in problems(tmp_path, bad, capsys)
    bad = copy.deepcopy(analysis)
    bad["source"]["sha256"] = "0" * 64
    assert "source does not match" in problems(tmp_path, bad, capsys)


def test_ready_needs_an_expected_result_and_needs_info_needs_a_question(started, tmp_path, capsys):
    _, analysis = started
    for step in analysis["cases"][0]["steps"]:
        step["expected"], step["expected_source"] = "", None
    assert "ready needs at least one step" in problems(tmp_path, analysis, capsys)
    analysis["cases"][0]["verdict"] = "needs_info"
    assert "needs at least one question" in problems(tmp_path, analysis, capsys)
    analysis["cases"][0]["questions"] = [{"ref": "TC!B5", "quote": "TC-SO-01", "text": "Dữ liệu mẫu là gì?"}]
    assert submit(tmp_path, analysis) == 0


def test_an_analysis_of_another_read_is_rejected(started, tmp_path, capsys):
    _, analysis = started
    analysis["id"] = "a-unknown"
    assert "does not exist" in problems(tmp_path, analysis, capsys)


def test_sitemap_and_bd_become_context(ready_home, odoo, tmp_path, capsys):
    odoo.answers = {("ir.ui.menu", "search_read"): [{"id": 1, "complete_name": "Bán hàng/Báo giá", "action": "ir.actions.act_window,7"}],
                    ("ir.actions.act_window", "read"): [{"id": 7, "name": "Báo giá", "res_model": "sale.order", "view_mode": "list,form"}],
                    ("ir.model.data", "search_read"): [{"module": "sale", "name": "action_quotations", "res_id": 7}]}
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    assert main(["workspace", "sitemap", "rtd"]) == 0
    sitemap = home.read_json(ready_home / "workspaces" / "rtd" / "sitemap.main.admin.json")
    assert sitemap["actions"] == [{"xmlid": "sale.action_quotations", "name": "Báo giá", "model": "sale.order",
                                   "menu": "Bán hàng/Báo giá", "view_mode": "list,form"}]
    assert all(method in ("search_read", "read") for _, method in odoo.calls)         # reads only
    (tmp_path / "bd").mkdir()
    assert main(["workspace", "bd", "add", "rtd", str(tmp_path / "bd")]) == 0
    capsys.readouterr()
    main(["analyze", "read", str(sample(tmp_path / "x.xlsx")), "--ws", "rtd"])
    out = capsys.readouterr().out
    assert "sitemap.main.admin.json" in out and f"basic design: {tmp_path / 'bd'}" in out
