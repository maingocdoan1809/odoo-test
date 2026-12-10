from oqa.run import repair, script_units

OLD = '''def test(o, data):
    with o.step(2, "Credit note"):
        o.click(name="action_view_account_move_reversal")
        o.expect_visible(view="form")
'''
RESULT = {"error": "ToolError: Button 'action_view_account_move_reversal' is not visible here. It is hidden when `x`."}


def test_a_repair_that_uses_another_control_is_accepted_without_observe():
    fixed = OLD.replace("action_view_account_move_reversal", "action_reverse")
    assert not script_units.repeats_hidden_control(fixed, 2, RESULT)
    assert repair._repair_problem(OLD, fixed, 2, RESULT)[0] != "browser_probe"


def test_a_repair_that_clicks_the_hidden_button_again_is_still_rejected():
    assert script_units.repeats_hidden_control(OLD, 2, RESULT)
    kind, message = repair._repair_problem(OLD, OLD + "# same", 2, RESULT)
    assert kind == "browser_probe" and "never repeat the hidden button" in message
