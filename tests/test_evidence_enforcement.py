"""Code-level enforcement against field substitution and sparse evidence on long forms."""
from types import SimpleNamespace

from oqa.run import lint, verdict_evidence


def test_dropdown_and_list_cell_checks_count_as_field_evidence():
    code = """def test(o, data):
    with o.step(1):
        o.expect_options("carrier_id", equals=["First", "Second"])
    with o.step(2):
        o.expect_list_row("Dispatch 001", name="Dispatch 001", carrier_id="First")
"""
    assert not lint.check(code, expected_fields={1: ["carrier_id"], 2: ["name", "carrier_id"]})
    assert any("service_id" in p for p in lint.check(code, expected_fields={1: ["service_id"]}))


def test_session_literals_are_rejected_before_creating_unreplayable_records():
    code = """def test(o, data):
    with o.step(1):
        o.form.set(name="Contact 20261212-052930-9120")
        o.expect_field("name", equals="Contact T-12 052930")
"""
    problems = lint.check(code, session_id="20261212-052930-9120", case_id="T-12")
    assert len(problems) == 2 and all("data.key" in problem for problem in problems)
    approved = 'Use "Contact 20261212-052930-9120" as the reference.'
    assert len(lint.check(code, session_id="20261212-052930-9120", case_id="T-12", case_text=approved)) == 1
from oqa.runner import plan_of
from oqa.ui.evidence_context import capture_form_header


def test_lint_recognizes_checks_on_an_embedded_column():
    script = """def test(o, data):
    with o.step(1, "Check the line discount"):
        o.expect_line("line_ids", row=0, discount=25)
"""
    assert lint.check(script, expected_fields={1: ["discount"]}) == []
    assert lint.check(script, expected_fields={1: ["discount_pct"]})


def test_plan_of_extracts_expected_fields_per_step():
    case = {"analysis": {"steps": [
        {"n": 1, "action": "Open", "expected": "Form opens"},
        {"n": 6, "action": "Run cron", "expected": "waiting time is 0", "fields": ["customer_response_waiting_time"]},
    ], "screens": ["nev_helpdesk.sh_helpdesk_ticket_action"]}}
    plan = plan_of(case)
    assert plan["expected_fields"] == {6: ["customer_response_waiting_time"]}


def test_lint_rejects_substituting_another_field_for_expected_field():
    wrong = '''
def test(o, data):
    with o.step(6, "Verify waiting time"):
        o.expect_field("pending_time_in_minutes", equals=0)
'''
    right_screen = '''
def test(o, data):
    with o.step(6, "Verify waiting time"):
        o.expect_field("customer_response_waiting_time", equals=0)
'''
    right_raw = '''
def test(o, data):
    with o.step(6, "Verify waiting time"):
        o.expect_record_data("customer_response_waiting_time", equals=0)
'''
    want = {6: ["customer_response_waiting_time"]}
    problems = lint.check(wrong, expected_fields=want)
    assert any("customer_response_waiting_time" in p for p in problems)
    assert lint.check(right_screen, expected_fields=want) == []
    assert lint.check(right_raw, expected_fields=want) == []


def test_verdict_evidence_blocks_pass_when_required_field_not_cited():
    expectations = {6: "customer_response_waiting_time = 0"}
    want = {6: ["customer_response_waiting_time"]}
    wrong_checks = {6: [("S6.C1", "pending_time_in_minutes = 0 ✓ (0.00)")]}
    right_checks = {6: [("S6.C1", "Raw data customer_response_waiting_time: expected equal to 0, got 0")]}
    answer = "VERDICT: PASS\nCHECK 6 [S6.C1]: waiting time is 0"

    claims, problem = verdict_evidence.validate(answer, "PASS", expectations, wrong_checks, expected_fields=want)
    assert not claims and "customer_response_waiting_time" in problem

    claims2, problem2 = verdict_evidence.validate(answer, "PASS", expectations, right_checks, expected_fields=want)
    assert problem2 == "" and claims2[6]["checks"] == ["S6.C1"]


def test_capture_form_header_scrolls_to_top_once_per_step_and_restores_scroll():
    scrolls = []
    shots = []

    class FakePage:
        url = "http://odoo.test/odoo/action-213/1054427"

        def evaluate(self, script, arg=None):
            if arg is None:
                return 640
            scrolls.append(arg)
            return None

    o = SimpleNamespace(
        current={"n": 6, "evidence": []},
        page=FakePage(),
        where=lambda: {"model": "sh.helpdesk.ticket", "record_id": 1054427, "view": "form", "title": "INC00055803"},
        shot=lambda caption: shots.append(caption) or {"caption": caption},
    )
    res = capture_form_header(o)
    assert res and res["caption"].startswith("Form header:") and "sh.helpdesk.ticket" in res["caption"]
    assert scrolls == [0, 640]
    assert len(shots) == 1
    # Second call in the same (step, url) is a no-op
    assert capture_form_header(o) is None
    assert len(shots) == 1


def test_debug_data_expect_highlights_key_and_takes_single_shot():
    from oqa.ui.debug_data import DebugData

    shots, checks, evaluated = [], [], []

    class Pre:
        def inner_text(self):
            return '{\n  "id": 1,\n  "customer_response_waiting_time": 0\n}'

        def evaluate(self, script, key):
            evaluated.append(key)
            return True

    class Dialog:
        def locator(self, sel):
            return SimpleNamespace(first=Pre())

    o = SimpleNamespace(
        page=SimpleNamespace(wait_for_timeout=lambda ms: None),
        shot=lambda caption, targets=(), ok=True: shots.append((caption, targets, ok)),
        _check=lambda kind, detail, targets=(), screenshot=True: checks.append((kind, detail, screenshot)),
        visible=lambda *a, **kw: [],
        settle=lambda: None,
    )
    dd = DebugData(o)
    dd._open = lambda which: Dialog()
    dd._close = lambda dialog: None

    assert dd.expect("customer_response_waiting_time", equals=0) == 0
    assert evaluated == ["customer_response_waiting_time"]
    assert len(shots) == 1 and shots[0][0] == "Raw data customer_response_waiting_time" and shots[0][1] == ()
    assert len(checks) == 1 and checks[0][2] is False


def test_non_default_before_blocks_zero_to_zero_tautology():
    case = {"analysis": {"steps": [
        {"n": 5, "action": "Save", "expected": "waiting time > 0"},
        {"n": 6, "action": "Run cron", "expected": "waiting time = 0",
         "fields": ["customer_response_waiting_time"], "non_default_before": ["customer_response_waiting_time"]},
    ]}}
    plan = plan_of(case)
    assert plan["non_default_before"] == {6: ["customer_response_waiting_time"]}

    expectations = {5: "waiting time > 0", 6: "waiting time = 0"}
    answer = "VERDICT: PASS\nCHECK 5 [S5.C1]: before\nCHECK 6 [S6.C1]: after"
    zero_before = {
        5: [("S5.C1", "Raw data customer_response_waiting_time: expected equal to 0, got 0")],
        6: [("S6.C1", "Raw data customer_response_waiting_time: expected equal to 0, got 0")],
    }
    nonzero_before = {
        5: [("S5.C1", "Raw data customer_response_waiting_time: expected equal to 15, got 15")],
        6: [("S6.C1", "Raw data customer_response_waiting_time: expected equal to 0, got 0")],
    }
    claims, prob = verdict_evidence.validate(answer, "PASS", expectations, zero_before,
                                             expected_fields=plan["expected_fields"],
                                             non_default_before=plan["non_default_before"])
    assert not claims and "tautology" in prob
    claims2, prob2 = verdict_evidence.validate(answer, "PASS", expectations, nonzero_before,
                                               expected_fields=plan["expected_fields"],
                                               non_default_before=plan["non_default_before"])
    assert prob2 == "" and claims2[6]["checks"] == ["S6.C1"]


def test_code_mode_parse_and_run_snippet():
    from oqa.run.code_mode import parse_exec, run_snippet

    assert parse_exec("EXEC\n```python\nprint(1 + 2)\n3 + 4\n```") == "print(1 + 2)\n3 + 4"
    assert parse_exec("EXEC: o.control.options('stage_id')") == "o.control.options('stage_id')"
    assert parse_exec("```python\ndef test(o, data):\n    pass\n```") is None

    live = SimpleNamespace(
        ns={"x": 10},
        o=SimpleNamespace(where=lambda: {"model": "sale.order", "view": "form", "title": "SO01"}),
    )
    out = run_snippet(live, "print('hi', x)\nx * 2")
    assert out["ok"] is True and out["stdout"].strip() == "hi 10" and out["value"] == "20"
    err = run_snippet(live, "1 / 0")
    assert err["ok"] is False and "ZeroDivisionError" in err["error"]


def test_prune_stale_evidence_deletes_old_retry_pngs_and_keeps_final(tmp_path=None):
    import tempfile
    from pathlib import Path
    from oqa.run.case import prune_stale_evidence
    from oqa.run.code_mode import MAX_EXEC_TURNS

    assert MAX_EXEC_TURNS == 3
    base = Path(tmp_path) if tmp_path else Path(tempfile.mkdtemp())
    old_png = base / "retry2" / "live1" / "evidence" / "s01_001.png"
    keep_png = base / "retry3" / "live2" / "evidence" / "s01_001.png"
    old_png.parent.mkdir(parents=True, exist_ok=True)
    keep_png.parent.mkdir(parents=True, exist_ok=True)
    old_png.write_bytes(b"old")
    keep_png.write_bytes(b"new")

    removed = prune_stale_evidence(base, {"steps": [{"n": 1, "evidence": [{"path": str(keep_png)}]}]})
    assert removed == 1 and not old_png.exists() and keep_png.exists()

