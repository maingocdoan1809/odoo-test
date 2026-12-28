"""A `keep_going` script lists everything that is wrong on a screen, and never ends as PASS after a failed check."""
from oqa.home import Journal
from oqa.recipe import check
from oqa.run import engine, report
from tests.run.test_engine import CASE, RECIPE, FakeExecutor

LABELS = {"keep_going": True, "expected": [{"step": 1, "check": "c2"}, {"step": 1, "check": "c3"}, {"step": 2, "check": "c4"}],
          "commands": [{"id": "c1", "step": 1, "op": "menu", "args": {"path": "Sales > Quotations"}},
                       {"id": "c2", "step": 1, "op": "expect.text", "args": {"text": "Customer"}},
                       {"id": "c3", "step": 1, "op": "expect.text", "args": {"text": "Total"}},
                       {"id": "c4", "step": 2, "op": "expect.text", "args": {"text": "Salesperson"}}]}


def wrong(name):
    return {"status": "mismatch", "actual": "absent", "message": f"{name} is missing", "shot": f"{name}.png"}


def run(tmp_path, script, recipe=LABELS):
    state = engine.new_state()
    executor = FakeExecutor(script)
    result = engine.CaseRun(CASE, recipe, executor, Journal(tmp_path / "j.jsonl"), state, lambda: None).run()
    return result, state, [asked[0] for asked in executor.asked]


def test_every_failed_check_is_listed_and_the_case_fails(tmp_path):
    result, _, asked = run(tmp_path, {"c2": wrong("Customer"), "c4": wrong("Salesperson")})
    assert asked == ["c1", "c2", "c3", "c4"] and result["status"] == "FAIL"
    assert result["reason"] == "2 check(s) failed: step 1: Customer is missing; step 2: Salesperson is missing"
    first, second = result["steps"]
    assert (first["status"], first["actual"], second["status"]) == ("FAIL", "Customer is missing", "FAIL")    # c3 passed after c2 failed
    assert first["failed_shots"] == ["Customer.png"] and [c["ok"] for c in first["checks"]] == [False, True]


def test_without_keep_going_the_first_failed_check_ends_the_case(tmp_path):
    plain = {k: v for k, v in LABELS.items() if k != "keep_going"}
    result, _, asked = run(tmp_path, {"c2": wrong("Customer")}, plain)
    assert asked == ["c1", "c2"] and result["status"] == "FAIL"


def test_a_control_that_is_not_found_blocks_unless_something_was_wrong(tmp_path):
    lost = {"status": "locator", "message": "no field x"}
    result, _, asked = run(tmp_path, {"c2": lost})
    assert asked[-1] == "c4" and result["status"] == "BLOCKED" and result["steps"][0]["status"] == "BLOCKED"
    result, _, _ = run(tmp_path, {"c2": lost, "c4": wrong("Salesperson")})
    assert result["status"] == "FAIL" and [s["status"] for s in result["steps"]] == ["BLOCKED", "FAIL"]


def test_an_action_that_fails_still_ends_the_case_which_keeps_what_it_found(tmp_path):
    recipe = {**RECIPE, "keep_going": True}
    result, _, asked = run(tmp_path, {"c2": wrong("Quotations"), "c3": {"status": "refused", "message": "Odoo said no"}}, recipe)
    assert asked == ["c1", "c2", "c3"] and result["status"] == "FAIL"
    assert result["reason"] == "1 check(s) failed: step 1: Quotations is missing. Then: Odoo said no"


def test_a_later_answer_never_turns_it_into_a_pass(tmp_path):
    _, state, _ = run(tmp_path, {"c2": wrong("Customer")})
    state.update(status="PASS", reason="")
    state["steps"]["1"]["status"] = "PASS"                               # as an AI that judged a picture of this step would
    result = engine.result_of(CASE, state)
    assert result["status"] == "FAIL" and result["steps"][0]["status"] == "FAIL"


def test_the_report_keeps_the_picture_of_every_failed_check():
    step = {"shots": ["a", "b", "c", "d", "e", "f"], "failed_shots": ["b", "c"]}
    assert report.pictures(step) == ["a", "b", "c", "e", "f"]
    assert report.pictures({"shots": ["a", "b", "c", "d"]}) == ["a", "c", "d"]


def test_keep_going_is_refused_with_handoff():
    case = {**CASE, "verdict": "ready"}
    recipe = {"format": check.FORMAT, "case": "TC-1", **LABELS}
    assert check.problems(recipe, case) == []
    assert "handoff" in check.problems({**recipe, "handoff": True}, case)[0]
    assert "keep_going" in check.problems({**recipe, "keep_going": "yes"}, case)[0]
