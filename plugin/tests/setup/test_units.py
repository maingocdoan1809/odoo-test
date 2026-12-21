import ast
from types import SimpleNamespace

import pytest

from oqa.run import case
from oqa.run.commands import command_counts, compile_unit, record_commands, summarize_commands
from oqa.ui.errors import ExpectFailed, ToolError

SRC = '''
def test(o, data):
    name = data.key("x")
    with o.setup():
        data.create("m", key="k")
    with o.step(1, "a"):
        o.open("m.a")
    no = o.form.value("no")
    with o.step(2, "b"):
        o.expect_field("no", equals=no)
'''


def test_units_split_prelude_steps_and_in_between_statements():
    parts = case.units(SRC)
    assert [n for n, _ in parts] == [None, 1, 2]
    assert len(parts[0][1]) == 2 and ast.unparse(parts[0][1][1]).startswith("with o.setup():")
    assert len(parts[2][1]) == 2                                   # `no = ...` belongs to step 2


def test_units_loads_aliases_from_top_level_imports():
    parts = case.units("from datetime import timedelta as duration\ndef test(o, data):\n    days = duration(days=7)")
    namespace = {}
    exec(compile_unit(parts[0][1], "testcase.py"), namespace)
    assert namespace["days"].days == 7


def test_units_loads_shared_helpers_before_test_steps():
    parts = case.units("def helper(x):\n    return x + 1\ndef test(o, data):\n    value = helper(2)")
    namespace = {}
    exec(compile_unit(parts[0][1], "testcase.py"), namespace)
    assert namespace["value"] == 3


def test_command_records_the_enclosing_ui_step():
    class Screen:
        current = {"n": 7}

        def inspect(self):
            return "ok"

    commands = []
    assert record_commands(commands)("o.observe", Screen().inspect) == "ok"
    assert commands[0]["step"] == 7


@pytest.mark.parametrize(("error", "expected_status"), [(ToolError, "error"), (ExpectFailed, "expectation_failed")])
def test_command_metric_records_the_invocation_result_without_counting_helpers(error, expected_status):
    def check(**fields):
        assert fields == {"quantity": 2}
        raise error("unexpected")

    commands = []
    ns = {"_oqa_command": record_commands(commands),
          "o": SimpleNamespace(expect_line=check),
          "data": SimpleNamespace(pick=lambda model: 2)}
    unit = ast.parse('o.expect_line(quantity=data.pick("x"))')
    with pytest.raises(error):
        exec(compile_unit(unit.body, "testcase.py"), ns)
    assert [command["name"] for command in commands] == ["data.pick", "o.expect_line"]
    assert [command["line"] for command in commands] == [1, 1]
    assert command_counts({"commands": commands}) == {"ok": 1, expected_status: 1}


def test_p2_counts_live_retries_separately_from_replay_and_unmeasured_failures():
    result = summarize_commands([
        {"kind": "run", "data": {"verdict": "ERROR", "commands": {"ok": 4, "error": 1}}},
        {"kind": "run", "data": {"verdict": "ERROR", "commands": {"ok": 5}}},
        {"kind": "run", "data": {"verdict": "PASS", "commands": {"ok": 15}}},
        {"kind": "run", "data": {"verdict": "PASS"}},
        {"kind": "replay", "data": {"status": "FAIL", "commands": {"ok": 4, "expectation_failed": 1}}},
    ])
    assert result["run"] == {"ok": 24, "error": 1, "execution_errors": 1, "unmeasured_attempts": 1,
                             "total": 25, "error_pct": 4.0}
    assert result["replay"] == {"ok": 4, "expectation_failed": 1, "total": 5, "error_pct": 0.0}


def test_unreachable_pgadmin_blocks_the_approved_step_before_running_ui_setup(tmp_path):
    from unittest.mock import MagicMock, Mock

    from playwright.sync_api import Error

    from oqa.runner import plan_of
    from oqa.ui.data import Data
    from oqa.ui.pgadmin import PgAdminStep
    from oqa.ui.session import Odoo

    script = tmp_path / "case.py"
    script.write_text("def test(o, data):\n    with o.step(1):\n        o.open('x.action')\n", encoding="utf-8")
    o = Odoo.__new__(Odoo)
    o.page, o.open, o.ui_vocab = MagicMock(), Mock(), None
    o.pgadmin_config = {"url": "http://localhost:5050"}
    o.page.context.request.get.side_effect = Error("APIRequestContext.get: connect ECONNREFUSED 127.0.0.1:5050")
    o.log = {"steps": [], "rpc_writes": [], "observed": []}
    o._pg = PgAdminStep(o)
    live = case.Live.__new__(case.Live)
    live.case, live.env_name, live.profile, live.runs = "C1", "main", "admin", 0
    live.plan = plan_of({"analysis": {"steps": [{"n": 1}, {"n": 2, "action": "Open PgAdmin Query Tool"}]}})
    live.o, live.data, live.ns, live.started, live.out = o, Data(o, run_id="run"), {"o": o}, 0, tmp_path
    result = live.run(script)
    assert result["verdict"] == "BLOCKED" and result["dependency"] == "pgadmin" and result["blocked_step"] == 2
    assert "ECONNREFUSED" in result["error"]
    o.open.assert_not_called()
