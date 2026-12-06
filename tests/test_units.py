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


def test_resume_requires_a_read_only_failed_step_and_unchanged_preceding_code():
    source = '''
def test(o, data):
    with o.step(1, "Open"):
        o.open("m.a")
        o.expect_form()
    with o.step(2, "Check"):
        o.expect_field("name", equals="old")
'''
    fixed = source.replace('equals="old"', 'equals="new"')
    assert case.can_resume(source, fixed, 2)
    assert not case.can_resume(source, fixed.replace("m.a", "m.other"), 2)
    assert not case.can_resume(source, fixed, 1)
    mutated = source.replace('        o.expect_field', '        o.form.lines.add("line_ids")\n        o.expect_field')
    assert not case.can_resume(mutated, fixed, 2)
    indirect = source.replace('equals="old"', 'equals=o.form.save()')
    assert not case.can_resume(indirect, fixed, 2)


def test_hidden_button_noop_can_resume_only_after_live_observation_is_added():
    source = '''
def test(o, data):
    with o.step(1, "Create invoice"):
        o.click(name="action_view_invoice")
        o.expect_visible(view="form")
'''
    fixed = source.replace('        o.click(name="action_view_invoice")',
                          '        page = o.observe()\n        o.click(label="Create Draft Invoice")')
    result = {"error": "ToolError: Button 'action_view_invoice' is not visible here.",
              "inspection": {"page": {"controls": [{"label": "Create Draft Invoice"}]}},
              "commands": [{"name": "o.click", "status": "error", "step": 1}]}
    assert case.can_resume(source, fixed, 1, result)
    assert not case.can_resume(source, source.replace("action_view_invoice", "action_confirm"), 1, result)
    assert not case.can_resume(source, fixed.replace('label="Create Draft Invoice"', '"action_view_invoice"'), 1, result)
    assert not case.can_resume(source, fixed.replace("Create Draft Invoice", "Missing control"), 1, result)


def test_missing_fixture_must_be_generated_before_the_first_step():
    preparation = '    path = data.file("products.xlsx", rows=[["Name"], ["Example"]])\n'
    step = '    with o.step(1, "Upload"):\n        o.list.import_file(path)\n'
    header = "def test(o, data):\n"
    assert case._generates_file(header + preparation + step, "products.xlsx")
    assert not case._generates_file(header + preparation + step, "other.xlsx")
    assert not case._generates_file(header + step + "    " + preparation, "products.xlsx")
    assert not case._generates_file(header + preparation.replace(', rows=[["Name"], ["Example"]]', "") + step, "products.xlsx")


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


def test_retry_quality_uses_failed_setup_prefix_and_ignores_observation_only_changes():
    from oqa.run.retry_quality import RetryHistory

    source = """def test(o, data):
    with o.setup():
        data.create("x.model", name=data.key("first"))
        data.create("x.model", name=data.key("second"))
    with o.step(1, "Check"):
        o.expect_visible(view="form")
"""
    history = RetryHistory()
    history.record(source, {"verdict": "ERROR", "commands": [
        {"line": 3, "name": "data.create", "status": "error", "step": None}]})

    assert history.unchanged_failure(source.replace('"second"', '"different"')) == (None, "data.create")
    observed = source.replace('        data.create(', '        o.observe()\n        data.create(', 1)
    assert history.unchanged_failure(observed) == (None, "data.create")
    assert history.unchanged_failure(source.replace('"first"', '"different"')) is None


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
    import time
    from unittest.mock import MagicMock, Mock

    from playwright.sync_api import Error

    from oqa.run import repair
    from oqa.runner import plan_of
    from oqa.ui.pgadmin import PgAdminStep

    script = tmp_path / "case.py"
    script.write_text("def test(o, data):\n    with o.step(1):\n        o.open('x.action')\n", encoding="utf-8")
    o = MagicMock()
    o.pgadmin_config = {"url": "http://localhost:5050"}
    o.page.context.request.get.side_effect = Error("APIRequestContext.get: connect ECONNREFUSED 127.0.0.1:5050")
    o.log = {"steps": [], "rpc_writes": [], "observed": []}
    o.pgadmin = PgAdminStep(o)
    live = case.Live.__new__(case.Live)
    live.case, live.env_name, live.profile, live.runs = "C1", "main", "admin", 0
    live.plan = plan_of({"analysis": {"steps": [{"n": 1}, {"n": 2, "action": "Open PgAdmin Query Tool"}]}})
    live.o, live.data, live.ns, live.started, live.out = o, MagicMock(run_id="run"), {"o": o}, time.time(), tmp_path
    result = live.run(script)
    assert result["verdict"] == "BLOCKED" and result["dependency"] == "pgadmin" and result["blocked_step"] == 2
    assert "ECONNREFUSED" in result["error"]
    o.open.assert_not_called()
    ask = Mock(side_effect=AssertionError("An unavailable dependency cannot be fixed by rewriting the script"))
    assert repair.review(result, "", 2, "", ask, Mock(), approved=[1, 2], can_repair=True) == (None, "")
    assert result["verdict_source"] == "dependency_check"
