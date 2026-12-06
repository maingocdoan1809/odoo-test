from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from oqa.run import probe, repair
from oqa.run.case import can_resume
from oqa.run.inspection import text_for_agent


def test_inspection_prioritizes_active_dialog_over_background_form():
    snapshot = {"page": {
        "location": "account.move form 'Invoice', dialog 'Register Payment' open",
        "dialogs": ["Older wizard", "Register Payment"],
        "fields": ["amount=80.00", "journal_id="],
        "invalid": ["journal_id"],
        "buttons": ['action_create_payments "Create Payment"'],
        "accessibility": 'button "Create Payment"',
    }}

    lines = text_for_agent(snapshot, "").splitlines()

    assert lines[0].endswith("Register Payment")
    assert lines[1] == 'invalid: ["journal_id"]'
    assert "amount=80.00" in lines[2]
    assert "action_create_payments" in lines[3]
    assert lines[4].startswith("accessibility: ")
    assert "the form model may be behind the dialog" in lines[-1]
    assert all("Older wizard" not in line for line in lines)


def test_inspection_without_dialog_keeps_page_context():
    snapshot = {"page": {"title": "Contacts", "dialogs": [], "breadcrumb": ["Contacts"]}}

    assert text_for_agent(snapshot, "") == 'title: "Contacts"\ndialogs: []\nbreadcrumb: ["Contacts"]'


def test_verdict_uses_current_run_evidence_instead_of_quote_matching():
    result = {"verdict": "PASS", "steps": [{"n": n, "status": "PASS", "checks": [{"detail": "checked"}]} for n in range(1, 4)]}
    answer = "OBSERVED: `multi-line\nparaphrased UI description`\n\nVERDICT PASS [RUN]: three approved checks passed."
    ask = Mock(return_value=answer)
    assert repair.review(result, "", 0, "", ask, Mock(), approved=[1, 2, 3], can_repair=True) == (None, "")
    assert result["verified_evidence"] == "RUN"
    assert ask.call_count == 1


def test_manual_probe_returns_current_browser_to_agent_before_repair():
    result = {"verdict": "ERROR", "error": "ambiguous row", "inspection": {"page": {"title": "Contacts"}}}
    ask = Mock(side_effect=[
        'I need to inspect Companies.\n\nPROBE {"action":"filter","label":"Companies"}',
        "def test(o, data):\n    o.list.filter('Companies')\n",
    ])
    explore = Mock(return_value={"changed": True, "inspection": {
        "page": {"title": "Companies"}, "image": "current-page.jpg"}})
    event = Mock()
    fixed, reason = repair.review(result, "", 2, "", ask, event, can_repair=True, probe=explore)
    assert "o.list.filter('Companies')" in fixed
    assert not reason and result["probe_navigation"]
    explore.assert_called_once_with({"action": "filter", "label": "Companies"}, 1)
    assert 'title: "Companies"' in ask.call_args.args[1]
    assert ask.call_args.kwargs["image"] == "current-page.jpg"


def test_probe_operates_on_current_page_and_blocks_navigation_from_dirty_form(tmp_path):
    o = Mock()
    o.scope.return_value = o.page
    live = SimpleNamespace(o=o, page=o.page, out=Path(tmp_path), runs=1)
    o.diagnose.return_value = {"title": "Contacts"}
    o.visible.side_effect = lambda selector, *_args, **_kwargs: [] if selector == ".o_form_dirty" else [object()]
    action = {"action": "filter", "label": "Companies"}
    outcome = probe.apply(live, action, 1)
    assert outcome["changed"] and not outcome["error"]
    assert outcome["inspection"]["page"]["title"] == "Contacts"
    o.list.filter.assert_called_once_with("Companies")
    o.visible.side_effect = None
    o.visible.return_value = [object()]
    refused = probe.apply(live, action, 2)
    assert refused["error"] and not refused["changed"]
    o.list.filter.assert_called_once()


def test_pass_without_verified_approved_steps_is_rejected():
    result = {"verdict": "PASS", "steps": [{"n": 1, "status": "PASS", "checks": [{"detail": "checked"}]}]}
    ask = Mock(return_value="VERDICT PASS [RUN]: every step passed")
    fixed, reason = repair.review(result, "", 0, "", ask, Mock(), approved=[1, 2], can_repair=True)
    assert fixed is None and reason
    assert "agent_judgement" not in result


def test_lookup_repair_reuses_saved_setup_only_when_it_reopens_the_view():
    previous = '''
def test(o, data):
    with o.step(1):
        o.form.save()
        o.expect_visible(view="form")
    with o.step(2):
        o.open("contacts.action_contacts")
        o.list.search("name", "Example", open_unique=True)
        o.expect_field("name", equals="Example")
'''
    fixed = previous.replace('        o.list.search', '        o.list.filter("Companies")\n        o.list.search')
    result = {"probe_navigation": True, "commands": [
        {"step": 2, "name": "o.open", "status": "ok"},
        {"step": 2, "name": "o.list.search", "status": "error"},
    ]}
    assert can_resume(previous, fixed, 2, result)
    # The runner rewinds to where step 2 started, so a repair that no longer reopens the list still runs from that page.
    assert can_resume(previous, fixed.replace('        o.open("contacts.action_contacts")\n', ''), 2, result)
    saved = {**result, "commands": [result["commands"][0], {"step": 2, "name": "o.form.save", "status": "ok"},
                                    result["commands"][1]]}
    assert not can_resume(previous.replace('        o.list.search', '        o.form.save()\n        o.list.search'), fixed, 2, saved)


def test_probe_runs_an_ordered_batch_and_stops_after_first_error(tmp_path):
    from oqa.ui.errors import ToolError

    o = Mock()
    o.scope.return_value = o.page
    live = SimpleNamespace(o=o, page=o.page, out=tmp_path, runs=1)
    o.diagnose.return_value = {"title": "Contacts"}
    o.visible.side_effect = lambda selector, *_args, **_kwargs: [] if selector == ".o_form_dirty" else [object()]
    o.list.page_range.return_value = (1, 80, 81)
    o.list.page.side_effect = ToolError("No next page")
    outcome = probe.apply(live, [{"action": "page_range"}, {"action": "page", "direction": "next"},
                                 {"action": "read_field", "field": "name"}], 1)
    assert outcome["actions"] == [{"action": "page_range", "value": (1, 80, 81)}]
    assert outcome["changed"] and "Operation 2" in outcome["error"]
    o.form.value.assert_not_called()


def test_probe_forwards_widget_choices_and_tracks_an_edit(tmp_path):
    o = Mock()
    live = SimpleNamespace(o=o, page=o.page, out=tmp_path, runs=1)
    o.diagnose.return_value = {"title": "Issue"}
    o.control.options.return_value = ["Normal", "High"]
    batch = [{"action": "options", "field": "impact"}, {"action": "choose", "field": "impact", "label": "Normal"}]
    outcome = probe.apply(live, batch, 1)
    assert outcome["actions"][0]["value"] == ["Normal", "High"]
    assert outcome["changed"] and outcome["edited"] and not outcome["error"]
    o.control.choose.assert_called_once_with("impact", "Normal")


def test_probe_reads_field_state_without_marking_the_form_edited(tmp_path):
    o = Mock()
    live = SimpleNamespace(o=o, page=o.page, out=Path(tmp_path), runs=1)
    o.diagnose.return_value = {"title": "Report Template"}
    o.form.field_state.return_value = {"visible": False, "widgets": []}

    outcome = probe.apply(live, {"action": "field_state", "field": "file_format"}, 1)

    assert not outcome["error"] and not outcome["changed"] and not outcome["edited"]
    assert outcome["actions"][0]["value"] == {"visible": False, "widgets": []}
    o.form.field_state.assert_called_once_with("file_format")


def test_probe_selects_a_labeled_input_and_records_the_edit(tmp_path):
    o = Mock()
    live = SimpleNamespace(o=o, page=o.page, out=Path(tmp_path), runs=1)
    o.diagnose.return_value = {"title": "Preview"}
    o.control.label_options.return_value = ["Sample Record"]

    outcome = probe.apply(live, [
        {"action": "label_options", "label": "Record", "scope": "active"},
        {"action": "label_choose", "label": "Record", "option": "Sample Record", "scope": "active"},
    ], 1)

    assert not outcome["error"] and outcome["changed"] and outcome["edited"]
    assert outcome["actions"][0]["value"] == ["Sample Record"]
    o.control.label_choose.assert_called_once_with("Record", "Sample Record", scope="active")


def test_same_step_can_have_independent_repair_budgets_and_reject_case_only_choice_changes():
    script_error = {"verdict": "ERROR", "error": "AttributeError: data.form is missing"}
    choice_error = {"verdict": "ERROR", "error": "ToolError: impact_level: no unique SelectMenu choice for 'Low'."}
    assert repair.failure_key(1, script_error) != repair.failure_key(1, choice_error)
    assert repair.failure_key(1, choice_error) == repair.failure_key(
        1, {**choice_error, "error": choice_error["error"].replace("Low", "high")})
    previous = "def test(o, data):\n    o.form.set(impact_level='Low')"
    case_change = previous.replace("Low", "low")
    assert repair._repair_problem(previous, case_change, 1, choice_error)[0] == "strategy"
    assert repair._repair_problem(previous, previous.replace("'Low'", "o.form.first_choice('impact_level')"),
                                  1, choice_error) == ("", "")


def test_verdict_checks_cite_each_expectation_and_cannot_borrow_another_steps_evidence():
    result = {"verdict": "PASS", "steps": [
        {"n": 1, "status": "PASS", "checks": [{"detail": "two Measure identifiers"}]},
        {"n": 2, "status": "PASS", "checks": [{"detail": "embedded row 2 has the chosen Measure identifier"}],
         "embedded_opens": [{"field": "measures", "kind": "row", "position": 2, "record": "Measure B"}]},
    ]}
    expectations = {1: "Two Measure numbers", 2: "Open the record from the second row"}
    reply = Mock(side_effect=[
        "VERDICT PASS [RUN]: executed the steps\nCHECK 2 [S1.C1]: two identifiers",
        "VERDICT PASS [RUN]: expected evidence present\nCHECK 1 [S1.C1]: two distinct numbers\n"
        "CHECK 2 [S2.C1,S2.A1]: row 2 matches the opened Measure",
    ])
    assert repair.review(result, "", 0, "", reply, Mock(), approved=[1, 2], expectations=expectations,
                         can_repair=True) == (None, "")
    assert result["verified_expectations"][2]["checks"] == ["S2.C1", "S2.A1"]


def test_fail_requires_a_citation_to_the_actual_failed_check():
    result = {"verdict": "FAIL", "steps": [
        {"n": 1, "status": "FAIL", "checks": [{"detail": "Issue saved"}], "error": "History table has zero rows"},
    ]}
    reply = Mock(side_effect=[
        "VERDICT FAIL [FAILED_STEP]: missing history\nCHECK 1 [S1.C1]: Issue saved",
        "VERDICT FAIL [FAILED_STEP]: missing history\nCHECK 1 [S1.FAIL]: the History table has zero rows",
    ])
    assert repair.review(result, "", 1, "", reply, Mock(), approved=[1], expectations={1: "History includes changes"},
                         can_repair=False) == (None, "")
    assert result["verified_expectations"][1]["checks"] == ["S1.FAIL"]


def test_fail_audit_can_replace_a_wrong_fixture_verdict_with_a_repair():
    source = 'def test(o, data):\n    o.expect_field("amount_residual", equals=120)\n'
    fixed = source.replace('    o.expect_field', '    o.expect_field("amount_total", equals=200)\n    o.expect_field')
    result = {"verdict": "FAIL", "steps": [
        {"n": 1, "status": "FAIL", "error": "Expected 120, found 150"}],
        "commands": [{"name": "o.expect_field", "status": "expectation_failed", "step": 1}]}
    reply = Mock(side_effect=[
        "VERDICT FAIL [FAILED_STEP]: unexpected residual\nCHECK 1 [S1.FAIL]: expected 120, found 150",
        fixed,
    ])
    event = Mock()

    assert repair.review(result, source, 1, "Snapshot shows invoice total 230", reply, event, approved=[1],
                         expectations={1: "Residual 120 after payment of 80"}, can_repair=True,
                         audit_context="Use an invoice with total 200") == (fixed, "")
    assert reply.call_args.args[0] == "verify"
    assert "Use an invoice with total 200" in reply.call_args.args[1]
    assert "o.expect_field [expectation_failed]" in reply.call_args.args[1]
    event.assert_any_call("fail_audit_requested", {"step": 1})
    assert "agent_judgement" not in result


def test_fail_requires_completed_audit_when_approved_context_is_available():
    result = {"verdict": "FAIL", "steps": [{"n": 1, "status": "FAIL", "error": "History is empty"}]}
    verdict = "VERDICT FAIL [FAILED_STEP]: history is empty\nCHECK 1 [S1.FAIL]: history has zero entries"
    audit = "\nAUDIT SETUP: test issue exists\nAUDIT ACTION: edited this issue\nAUDIT CHECK: no history entry"
    reply = Mock(side_effect=[verdict, verdict, verdict + audit])

    assert repair.review(result, "", 1, "", reply, Mock(), approved=[1], expectations={1: "History includes edit"},
                         can_repair=True, audit_context="Edit an existing issue") == (None, "")
    assert len(result["fail_audit"]) == 3
    assert "Complete all three AUDIT lines" in reply.call_args.args[1]


def test_repair_replans_after_agent_tries_to_end_with_unverified_blocker():
    result = {"verdict": "BLOCKED", "error": "Could not find a control"}
    source = 'def test(o, data):\n    o.click(label="Save")'
    fixed = source.replace('o.click(label="Save")', 'o.control.click("Save", scope="dialog_footer")')
    blocked = "VERDICT BLOCKED [BLOCKER]: cannot find Save"
    reply = Mock(side_effect=[blocked, blocked, fixed])
    event = Mock()

    assert repair.review(result, source, 1, "", reply, event, can_repair=True,
                         audit_context="Save the approved form") == (fixed + "\n", "")
    assert any(call.args[0] == "alternate_strategy_requested" for call in event.call_args_list)
    assert "Replan the failed step" in reply.call_args.args[1]


def test_probe_edit_requires_replaying_the_fix_before_accepting_fail():
    result = {"verdict": "FAIL", "steps": [{"n": 1, "status": "FAIL", "error": "Field remains empty"}]}
    source = 'def test(o, data):\n    o.expect_field("name", equals="Example")\n'
    fixed = source.replace("    o.expect_field", '    o.form.set(name="Example")\n    o.expect_field')
    reply = Mock(side_effect=[
        'PROBE {"action":"fill","field":"name","value":"Example"}',
        "VERDICT FAIL [FAILED_STEP]: value missing\nCHECK 1 [S1.FAIL]: field remains empty",
        fixed,
    ])
    probe = Mock(return_value={"edited": True, "actions": [{"action": "fill", "value": "Example"}]})

    assert repair.review(result, source, 1, "", reply, Mock(), approved=[1], expectations={1: "Saved name is Example"},
                         can_repair=True, audit_context="Set the name", probe=probe) == (fixed, "")
    assert "agent_judgement" not in result


def test_repeat_rejects_edits_after_failure_then_accepts_a_different_ui_operation():
    code = '''def test(o, data):
    with o.step(1):
        o.click(label="Save manually")
        o.expect_text("Saved")
    with o.step(2):
        o.expect_text("Example")
'''
    result = {"verdict": "ERROR", "error": "ToolError: control lookup did not find a unique target",
              "commands": [{"name": "o.click", "status": "error", "step": 1}]}
    fixed = code.replace('o.click(label="Save manually")', 'o.control.click("Save manually", scope="toolbar")')
    replies = Mock(side_effect=[code.replace('"Example"', '"Other"'), fixed])
    event = Mock()
    assert repair.review(result, code, 1, "", replies, event, can_repair=True, repeated=True) == (fixed, "")
    assert "UI operations up to the failed step are unchanged" in replies.call_args.args[1]


def test_probe_edit_prevents_reusing_an_earlier_saved_prefix():
    previous = '''
def test(o, data):
    with o.step(1):
        o.form.save()
        o.expect_visible(view="form")
    with o.step(2):
        o.open("contacts.action_contacts")
        o.list.search("name", "Example", open_unique=True)
        o.expect_field("name", equals="Example")
'''
    result = {"probe_navigation": True, "probe_edit": True, "commands": [
        {"step": 2, "name": "o.open", "status": "ok"},
        {"step": 2, "name": "o.list.search", "status": "error"},
    ]}
    assert not can_resume(previous, previous, 2, result)


def test_pass_rejects_a_correct_record_opened_from_the_wrong_approved_row():
    result = {"verdict": "PASS", "steps": [{
        "n": 2, "status": "PASS", "checks": [{"detail": "Measure B name matches"}],
        "embedded_opens": [{"field": "measures", "kind": "row", "position": 1, "record": "Measure B"}],
    }]}
    expected = {2: "Bản ghi mở từ dòng thứ hai có đúng tên của Measure đó."}
    reply = Mock(side_effect=[
        "VERDICT PASS [RUN]: everything matches\nCHECK 2 [S2.C1]: Measure B opened from row two",
        "VERDICT PASS [RUN]: everything matches\nCHECK 2 [S2.C1,S2.A1]: Measure B opened from row two",
    ])
    fixed, error = repair.review(result, "", 0, "", reply, Mock(), approved=[2], expectations=expected, can_repair=True)
    assert fixed is None and "no cited open action for approved row position(s) 2" in error
    assert "agent_judgement" not in result


def test_explicit_validation_message_mismatch_is_fail_even_with_later_steps_unexecuted():
    result = {
        "verdict": "FAIL", "steps": [{
            "n": 3, "status": "FAIL", "error": "Text 'You cannot create hierarchical tickets for grandchildren or later.' is not visible",
            "evidence": [{"caption": "Save refused: Validation Error", "ok": True, "framed": True}],
        }],
        "commands": [
            {"name": "o.form.save", "status": "ok", "step": 3},
            {"name": "o.expect_text", "status": "expectation_failed", "step": 3},
        ],
        "inspection": {"page": {"dialogs": ["Validation Error You cannot create a hierarchical ticket that is a grandchild or later."]}},
    }
    approved = {3: "Odoo chặn lưu với nội dung “You cannot create hierarchical tickets for grandchildren or later.”", 4: "Không sinh bản ghi mới"}
    ask = Mock(return_value="VERDICT BLOCKED [BLOCKER]: Step 4 has no evidence")
    assert repair.review(result, "", 3, "", ask, Mock(), approved=[3, 4], expectations=approved,
                         can_repair=True) == (None, "")
    ask.assert_not_called()
    assert result["verdict"] == "FAIL"
    assert result["verified_expectations"][3]["checks"] == ["S3.FAIL"]
    assert "a hierarchical ticket that is a grandchild" in result["agent_judgement"]

    result["inspection"] = {"page": {"dialogs": ["Validation Error You cannot create hierarchical tickets for grandchildren or later."]}}
    assert repair.verdict_evidence.quoted_message_failure(result, approved) is None
    result["inspection"] = {"page": {"dialogs": ["Validation Error You cannot create a hierarchical ticket that is a grandchild or later."]}}
    assert repair.verdict_evidence.quoted_message_failure(result, {3: "Odoo chặn lưu"}) is None
    result["inspection"] = {"page": {"dialogs": ["Validation Error The Customer field is required."]}}
    assert repair.verdict_evidence.quoted_message_failure(result, approved) is None
