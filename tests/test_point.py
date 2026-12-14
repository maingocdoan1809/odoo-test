from unittest.mock import MagicMock

import pytest

from oqa.ui.errors import ToolError
from oqa.ui.session import Odoo


def _odoo(tmp_path):
    page = MagicMock()
    page.screenshot.return_value = b"png"
    o = Odoo(page, MagicMock(), evidence_dir=tmp_path)
    o.compact_evidence = True
    return o


def test_a_point_records_the_checks_made_inside_it(tmp_path):
    o = _odoo(tmp_path)
    with o.step(1, "kpi"):
        with o.point(1, "Hiển thị 4 件"):
            o._check("text", "4 件 shown", screenshot=False)
        with o.point(2, "Số màu đỏ"):
            pass                                                    # a point nothing proves
        o._check("text", "outside any point", screenshot=False)
    points = o.log["steps"][0]["points"]
    assert [(p["k"], p["checks"]) for p in points] == [(1, ["4 件 shown"]), (2, [])]


def test_a_point_outside_a_step_is_refused(tmp_path):
    o = _odoo(tmp_path)
    with pytest.raises(ToolError, match="inside a step"):
        with o.point(1, "x"):
            pass
