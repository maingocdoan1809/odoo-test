"""run_case end to end with a fake agent and a fake runner: what the testcase requires decides between FAIL, repair and BLOCKED."""
import pytest

from oqa import flow, store
from tests.test_verdict_guards import DISCOUNT_SCRIPT, SCREEN, FakeRpc, _case


def _require(sid, **step):
    store.update_case(sid, "C1", analysis={"steps": [{"n": 1, **step}], "under_test": [], "setup": []})


def _fail_with_proof(*a, **kw):
    proof = {"kind": "invisible", "control": "discount", "step": "1", "profile": "admin",
             "reason": "Field 'discount', which the approved testcase requires, is hidden on this screen (profile admin): `state != 'draft'` is true (state='sale')"}
    return {"verdict": "FAIL", "error": f"ProductDefect: {proof['reason']}", "error_class": "PRODUCT", "product_proof": proof,
            "steps": [{"n": 1, "status": "FAIL", "error": proof["reason"], "checks": [], "evidence": []}],
            "run_keys": [], "observed": [], "rpc_writes": []}


def test_a_column_the_testcase_requires_is_not_blocked_before_the_run_and_its_failure_needs_no_agent(tmp_path, monkeypatch):
    sid = _case(tmp_path)
    _require(sid, inputs=["discount"], expected="A 10% discount can be entered on the line")
    monkeypatch.setattr(flow.sitemap, "screen", lambda rpc, ws, profile, xmlid: SCREEN)
    asked, runs = [], []

    def ask(role, prompt, **kw):
        asked.append(role)
        return DISCOUNT_SCRIPT

    def runner(*a, **kw):
        runs.append(1)
        return _fail_with_proof()

    result = flow.run_case(sid, "C1", ask=ask, runner=runner, rpc=FakeRpc())
    assert runs == [1] and asked == ["write"]                           # one script, one run, and nobody asked to repair it
    assert result["verdict"] == "FAIL" and result["verdict_source"] == "view_proof" and result["error_class"] == "PRODUCT"
    assert "discount" in result["agent_judgement"] and "state != 'draft'" in result["agent_judgement"]


def test_the_same_column_stays_a_blocker_when_the_testcase_does_not_ask_for_it(tmp_path, monkeypatch):
    sid = _case(tmp_path)
    _require(sid, inputs=["partner_id"])
    monkeypatch.setattr(flow.sitemap, "screen", lambda rpc, ws, profile, xmlid: SCREEN)
    result = flow.run_case(sid, "C1", ask=lambda role, prompt, **kw: DISCOUNT_SCRIPT,
                           runner=lambda *a, **kw: pytest.fail("ran a blocked case"), rpc=FakeRpc())
    assert result["verdict"] == "BLOCKED" and result["error_class"] == "ENV" and "Discounts" in result["error"]


def test_the_plan_the_runner_receives_carries_the_intent(tmp_path, monkeypatch):
    sid = _case(tmp_path)
    _require(sid, inputs=["discount"], buttons=["action_confirm"], hidden=["note"], when={"state": "draft"})
    plan = flow.plan_of(store.case(sid, "C1"))
    assert plan["input_fields"] == {1: ["discount"]} and plan["required_buttons"] == {1: ["action_confirm"]}
    assert plan["hidden_fields"] == {1: ["note"]} and plan["when"] == {1: {"state": "draft"}}


def test_the_report_carries_the_tool_warnings_and_the_view_proof_in_the_workbook(tmp_path):
    import openpyxl
    from oqa import report
    from tests.test_host_flow import _session
    sid = _session(tmp_path)
    store.update_case(sid, "C1", status="DONE", verdict="FAIL", selected=1, result={
        "error": "ProductDefect: Field 'discount' is hidden", "agent_judgement": "VERDICT FAIL: Field 'discount' is hidden",
        "steps": [{"n": 1, "status": "FAIL", "checks": [], "evidence": []}],
        "findings": [{"step": 1, "code": "set_hidden", "field": "discount", "message": "'discount' is hidden when the script sets it."}]})
    out = report.write(sid, tmp_path / "out.xlsx")
    wb = openpyxl.load_workbook(out or tmp_path / "out.xlsx")
    ws = wb["Testcases"]
    headers = [c.value for c in ws[1]]
    assert ws.cell(2, headers.index("Result (oqa)") + 1).value == "FAIL"
    assert "step 1 set_hidden (discount)" in ws.cell(2, headers.index("Tool warnings (oqa)") + 1).value
    assert "Field 'discount' is hidden" in ws.cell(2, headers.index("Note (oqa)") + 1).value
