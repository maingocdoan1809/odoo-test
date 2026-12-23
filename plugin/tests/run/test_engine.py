import pytest

from oqa.run import engine
from oqa.home import Journal

CASE = {"id": "TC-1", "title": "Confirm", "steps": [
    {"n": 1, "action": "Open quotations", "expected": "List shows"},
    {"n": 2, "action": "Confirm", "expected": "State is confirmed"}]}
RECIPE = {"commands": [
    {"id": "c1", "step": 1, "op": "menu", "args": {"path": "Sales > Quotations"}},
    {"id": "c2", "step": 1, "op": "expect.text", "args": {"text": "Quotations"}},
    {"id": "c3", "step": 2, "op": "click", "args": {"name": "action_confirm"}},
    {"id": "c4", "step": 2, "op": "expect.field", "args": {"name": "state", "equals": "Confirmed"}}],
    "expected": [{"step": 1, "check": "c2"}, {"step": 2, "check": "c4"}]}


class FakeExecutor:
    """Answers each command by its id from `script`; the default is ok. Records what it was asked."""
    name = "run-s-1"


    def __init__(self, script=None):
        self.script, self.asked, self.shots = script or {}, [], []

    def perform(self, command):
        self.asked.append((command["id"], command["args"]))
        answer = self.script.get(command["id"], {"status": "ok"})
        if isinstance(answer, list):                                  # one answer per attempt
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        return answer

    def snapshot(self, name, full=False):
        self.shots.append(name)
        return f"evidence/{name}.png"

    def controls(self):
        return [{"name": "action_confirm", "label": "Confirm"}]

    def button_context(self, op, before, after):
        return {"action": "sale.action_quotations", "model": "sale.order", "view": "form"}


@pytest.fixture
def make(tmp_path):
    saved = []

    def build(script=None, state=None, stopped=lambda: False, recipe=RECIPE):
        state = state if state is not None else engine.new_state()
        run = engine.CaseRun(CASE, recipe, FakeExecutor(script), Journal(tmp_path / "j.jsonl"), state,
                             lambda: saved.append(1), stopped)
        return run, state
    build.saved = saved
    return build


def test_all_commands_ok_is_pass_with_a_picture_per_step(make):
    run, _ = make({"c2": {"status": "ok", "actual": "Quotations"}, "c4": {"status": "ok", "actual": "Confirmed"}})
    result = run.run()
    assert result["status"] == "PASS"
    assert [(s["n"], s["status"], s["actual"], len(s["shots"])) for s in result["steps"]] == [(1, "PASS", "Quotations", 1), (2, "PASS", "Confirmed", 1)]


def test_a_mismatch_is_a_fail_with_the_actual_value_and_stops_the_case(make):
    run, _ = make({"c4": {"status": "mismatch", "actual": "Draft", "message": "state is Draft, expected Confirmed"}})
    result = run.run()
    assert result["status"] == "FAIL" and result["steps"][1]["actual"] == "Draft" and result["steps"][1]["status"] == "FAIL"
    assert result["steps"][1]["shots"]                                 # the failing screen is kept


def test_an_odoo_refusal_is_a_fail_with_odoos_message(make):
    run, _ = make({"c3": {"status": "refused", "message": "Customer is required"}})
    result = run.run()
    assert result["status"] == "FAIL" and result["steps"][1]["actual"] == "Customer is required"


def test_a_missing_control_is_retried_once_then_paused_with_a_request(make):
    run, state = make({"c3": {"status": "locator", "message": "no button action_confirm"}})
    result = run.run()
    assert result["status"] == "PAUSED" and state["cursor"] == 2
    assert [c for c, _ in run.executor.asked].count("c3") == 2
    assert result["paused"]["command"] == "c3" and result["paused"]["controls"][0]["name"] == "action_confirm"


def test_a_valid_repair_resumes_in_a_new_run_from_the_saved_state(make):
    run, state = make({"c3": {"status": "locator", "message": "no button"}})
    run.run()
    again, _ = make({}, state=state)                                   # a new process: only the state survives
    again.resume({"args": {"label": "Confirm"}})                       # name -> label: a locating change only
    assert again.run()["status"] == "PASS"
    assert again.executor.asked[0] == ("c3", {"label": "Confirm"})


def test_a_repair_that_changes_what_is_done_or_expected_is_refused(make):
    run, _ = make({"c3": {"status": "locator", "message": "x"}})
    run.run()
    with pytest.raises(ValueError, match="only locating"):
        run.resume({"args": {"name": "action_confirm", "confirm": True}})
    with pytest.raises(ValueError, match="changes nothing"):
        run.resume({"args": {"name": "action_confirm"}})


def test_only_the_same_screen_and_button_arguments_can_reuse_a_correction(make):
    from oqa.run import repair
    run, _ = make()
    command = {"op": "click", "args": {"label": "Confrim"}}
    fix = repair.button_fix(run.executor, command, {"name": "action_confirm"}, "C1")
    assert repair.reusable_button(run.executor, command, [fix]) == fix
    for args in ({"label": "Confirm and pay"}, {"label": "Confrim", "confirm": True}):
        assert repair.reusable_button(run.executor, {**command, "args": args}, [fix]) is None
    assert repair.reusable_button(run.executor, {"op": "expect.text", "args": {"text": "Confrim"}}, [fix]) is None
    assert repair.button_fix(run.executor, {"op": "dialog.click", "args": {"label": "Confrim", "section": "body"}},
                             {"label": "Confirm", "section": "footer"}, "C1") is None
    for change in ({"action": "sale.other"}, {"view": "list"}, {"model": "purchase.order"}, {"dialog": "Invoice"}):
        other = {**fix, "context": {**fix["context"], **change}}
        assert repair.reusable_button(run.executor, command, [other]) is None


def test_an_assertion_cannot_be_repaired_and_blocks(make):
    run, _ = make({"c2": {"status": "locator", "message": "no text"}})
    result = run.run()
    assert result["status"] == "BLOCKED" and not result["paused"]


def test_after_two_repairs_a_third_failure_blocks_the_case(make):
    run, _ = make({"c3": {"status": "locator", "message": "x"}})
    run.run()
    run.resume({"args": {"label": "Confirm"}})
    assert run.run()["status"] == "PAUSED"
    run.resume({"args": {"label": "Confirm order"}})
    assert run.run()["status"] == "BLOCKED"


def test_an_unknown_effect_pauses_for_the_ai_and_never_sends_the_command_again(make):
    run, state = make({"c3": {"status": "unknown", "message": "timeout"}})
    result = run.run()
    assert result["status"] == "PAUSED" and "effect unknown" in result["reason"] and state["writes_locked"]
    assert result["paused"]["mode"] == "drive" and result["paused"]["testcase"]["id"] == run.case["id"]
    assert [c for c, _ in run.executor.asked].count("c3") == 1


def test_a_value_read_earlier_feeds_a_later_command(make):
    recipe = {"commands": [
        {"id": "r1", "step": 1, "op": "read", "args": {"field": "name"}},
        {"id": "c2", "step": 1, "op": "search", "args": {"field": "name", "value": {"ref": "r1"}}},
        {"id": "c3", "step": 1, "op": "expect.text", "args": {"text": "x"}}],
        "expected": [{"step": 1, "check": "c3"}]}
    run, state = make({"r1": {"status": "ok", "value": "SO001"}}, recipe=recipe)
    run.case = {**CASE, "steps": CASE["steps"][:1]}
    run.analysis_steps = {1: run.case["steps"][0]}
    assert run.run()["status"] == "PASS" and state["outputs"] == {"r1": "SO001"}
    assert ("c2", {"field": "name", "value": "SO001"}) in run.executor.asked


def test_stop_ends_the_case_before_the_next_command(make):
    run, _ = make(stopped=lambda: len(run.executor.asked) >= 1)
    result = run.run()
    assert result["status"] == "STOPPED" and len(run.executor.asked) == 1


def test_the_journal_writes_intent_before_result(make, tmp_path):
    run, _ = make()
    run.run()
    events = [e["event"] for e in Journal(tmp_path / "j.jsonl").events()]
    assert events[:2] == ["intent", "result"] and events[-1] == "case-end"


def test_state_is_saved_after_every_command(make):
    run, _ = make()
    run.run()
    assert len(make.saved) >= len(RECIPE["commands"])


def test_a_torn_last_journal_line_is_ignored(tmp_path):
    journal = Journal(tmp_path / "j.jsonl")
    journal.add("intent")
    with journal.path.open("a") as stream:
        stream.write('{"seq": 2, "event": "res')
    assert [e["event"] for e in Journal(journal.path).events()] == ["intent"]


def test_the_run_key_makes_names_unique_and_is_the_same_for_the_whole_attempt(make):
    recipe = {"commands": [
        {"id": "c1", "step": 1, "op": "set", "args": {"values": {"name": "AUTO_TEST_A_{run}"}}},
        {"id": "c2", "step": 1, "op": "expect.rows", "args": {"contains": ["AUTO_TEST_A_{run}"]}}],
        "expected": [{"step": 1, "check": "c2"}]}
    run, state = make(recipe=recipe)
    run.case = {**CASE, "steps": CASE["steps"][:1]}
    run.analysis_steps = {1: run.case["steps"][0]}
    state["run_key"] = "K1"
    assert run.run()["status"] == "PASS"
    assert run.executor.asked == [("c1", {"values": {"name": "AUTO_TEST_A_K1"}}), ("c2", {"contains": ["AUTO_TEST_A_K1"]})]


def test_a_screen_that_opens_too_slowly_is_asked_once_more_and_then_handed_to_the_ai(make):
    recipe = {**RECIPE, "commands": [{"id": "c1", "step": 1, "op": "open", "args": {"action": "sale.action_quotations"}}, *RECIPE["commands"][1:]]}
    slow = {"status": "unknown", "message": "Timeout 30000ms exceeded"}
    run, state = make({"c1": [slow, {"status": "ok"}]}, recipe=recipe)
    run.run()
    assert [c for c, _ in run.executor.asked][:3] == ["c1", "c1", "c2"] and not state["writes_locked"]
    run, state = make({"c1": slow}, recipe=recipe)
    assert run.run()["paused"]["mode"] == "drive"
    assert [c for c, _ in run.executor.asked] == ["c1", "c1"]


def test_prepared_data_starts_the_script_again_unless_it_already_wrote(make):
    missing = {"status": "locator", "message": "no pager"}
    run, state = make({"c2": {"status": "ok"}, "c3": missing})
    key = state["run_key"]
    run.run()
    with pytest.raises(ValueError, match="exactly"):
        run.resume({"restart": True, "args": {}})
    run.executor.script.clear()
    run.resume({"restart": True})
    assert (state["cursor"], state["steps"], state["run_key"]) == (0, {}, key)
    assert run.run()["status"] == "PASS" and [c for c, _ in run.executor.asked][-4:] == ["c1", "c2", "c3", "c4"]
    recipe = {**RECIPE, "commands": [{"id": "c0", "step": 1, "op": "save", "args": {}}, *RECIPE["commands"]]}
    run, state = make({"c3": missing}, recipe=recipe)
    run.run()
    with pytest.raises(ValueError, match="already wrote"):
        run.resume({"restart": True})


def test_a_number_of_the_attempt_differs_by_browser_and_leaves_room_for_neighbours():
    one, two = engine.new_state(1), engine.new_state(2)
    assert engine.resolve({"values": {"sequence": "{num+7}", "name": "A {run} {num}"}}, one) == {
        "values": {"sequence": str(one["num"] + 7), "name": f"A {one['run_key']} {one['num']}"}}
    assert abs(one["num"] - two["num"]) >= 10 and max(one["num"], two["num"]) < 2_000_000_000
    assert engine.resolve("{num-2}", one) == str(one["num"] - 2) and engine.resolve(5, one) == 5
