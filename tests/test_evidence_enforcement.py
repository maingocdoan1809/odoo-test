"""Code-level enforcement against field substitution and sparse evidence on long forms."""
from types import SimpleNamespace

from oqa.run import lint, verdict_evidence
from oqa.runner import plan_of
from oqa.ui.evidence_context import capture_form_header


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
