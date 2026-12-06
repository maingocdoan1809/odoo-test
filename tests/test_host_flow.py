"""Host adapters (command lines verified on 03/12/2026) and the orchestrator with a fake agent and a fake runner."""
import json
from queue import Queue
from types import SimpleNamespace

import openpyxl
import pytest

from oqa import analyze, flow, store, workspace
from oqa.agents import host
from oqa.runner import plan_of


def test_commands_have_no_tools_and_the_right_flags(tmp_path):
    cmd, mode = host.command("claude", "sonnet", tmp_path / "p", tmp_path / "o")
    assert cmd[:2] == ["claude", "-p"] and "--disallowedTools" in cmd and mode == "stdin"
    cmd, _ = host.command("codex", None, tmp_path / "p", tmp_path / "o")
    assert cmd[:3] == ["codex", "exec", "-s"] and "read-only" in cmd and "-o" in cmd
    assert "shell_tool" in cmd and 'web_search="disabled"' in cmd
    cmd, mode = host.command("copilot", "gpt-5", tmp_path / "p", tmp_path / "o")
    assert "--deny-tool" in cmd and mode == "arg" and cmd[-2:] == ["-p", "@PROMPT@"]


@pytest.mark.parametrize("active", host.HOSTS)
def test_current_cli_takes_precedence_over_stale_host_configuration(monkeypatch, active):
    monkeypatch.setattr(host, "_parent_host", lambda: active)
    monkeypatch.setattr(host, "available", lambda: list(host.HOSTS))
    monkeypatch.setenv("OQA_HOST", "claude" if active != "claude" else "codex")
    assert host.pick_host() == active


def test_windows_shim_detection_uses_nearest_cli(monkeypatch):
    host._parent_host.cache_clear()
    monkeypatch.setattr(host.os, "getppid", lambda: 4)
    monkeypatch.setattr(host.subprocess, "check_output",
                        lambda *a, **kw: "4 3 powershell.exe\n3 2 copilot-shim.exe\n2 1 codex.exe")
    try:
        assert host._parent_host() == "copilot"
    finally:
        host._parent_host.cache_clear()


def test_extract_json_and_code():
    assert host.extract_json('Here:\n```json\n[{"a": 1}]\n```') == [{"a": 1}]
    assert host.extract_json('ok {"a": "}"} tail') == {"a": "}"}
    assert "def test(o, data)" in host.extract_code("x\n```python\ndef test(o, data):\n    pass\n```")
    with pytest.raises(host.HostError):
        host.extract_code("no code")


def test_host_reports_quota_instead_of_cli_warnings(monkeypatch):
    def refused(*args, **kwargs):
        return SimpleNamespace(returncode=1, stdout="You've hit your weekly limit · resets 9pm",
                               stderr="Warning: CLI has an experimental mode.\nWarning: run claude auth login later.")

    monkeypatch.setattr(host.subprocess, "run", refused)
    with pytest.raises(host.HostError, match="refused the request: .*weekly limit"):
        host.ask("analyze", "describe the test", host="claude")


def test_codex_reports_real_credit_error_after_echoing_a_quotation_prompt(monkeypatch):
    prompt = "## Screen Quotations\nAssume app quota is available."
    stderr = f"user\n{prompt}\nERROR: Your workspace is out of credits. Add credits to continue."
    monkeypatch.setattr(host.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1, stdout="", stderr=stderr))
    with pytest.raises(host.HostError, match="refused the request: ERROR: Your workspace is out of credits"):
        host.ask("write", prompt, host="codex")


def test_codex_retries_when_only_the_echoed_prompt_mentions_quota(monkeypatch):
    prompt = "Previous result\nError: weekly limit in the sample record"
    attempts = iter([
        SimpleNamespace(returncode=1, stdout="", stderr=f"user\n{prompt}\nERROR: connection closed"),
        SimpleNamespace(returncode=0, stdout="ready", stderr=""),
    ])
    monkeypatch.setattr(host.subprocess, "run", lambda *a, **kw: next(attempts))
    assert host.ask("write", prompt, host="codex") == "ready"


SCRIPT = '''
def test(o, data):
    with o.step(1, "Open"):
        o.open("m.action")
        o.expect_field("name", empty=True)
'''

BAD = SCRIPT.replace('o.open("m.action")', 'o.page.goto("/odoo/action-12")')


def _session(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Testcases"
    ws.append(["ID", "Title", "Steps", "Expected"])
    ws.append(["C1", "Open form", "1. Open", "Form opens"])
    wb.save(tmp_path / "w.xlsx")
    workspace.save("w", {"envs": {"main": {"url": "http://x", "db": "d"}}})
    sid = store.new_session("w", str(tmp_path / "w.xlsx"), {"profile": "admin"})
    store.add_cases(sid, [{"id": "C1", "sheet": "Testcases", "row": 2, "rows": [2], "title": "Open form", "steps": "1. Open", "expected": "Form opens"}])
    return sid


def test_analysis_review_confirm_run_with_fix(tmp_path):
    sid = _session(tmp_path)
    analysis = [{"id": "C1", "verdict": "ready", "screens": [], "profile": "admin",
                 "steps": [{"n": 1, "action": "Open", "expected": "Form opens", "oracle": {"source": "testcase", "ref": "C1", "quote": "Form opens"}}],
                 "under_test": [["x.model", "create"]], "setup": [], "conflicts": []}]
    answers = {"analyze": [json.dumps(analysis)], "write": ["```python\n" + BAD + "```"], "fix": ["```python\n" + SCRIPT + "```"], "digest": ["[]"]}
    asked = []

    def fake_ask(role, prompt, **kw):
        asked.append(role)
        return answers[role].pop(0)

    analyze.run(sid, ask=fake_ask)
    c = store.case(sid, "C1")
    assert c["status"] == "REVIEW" and c["analysis"]["problems"] == []
    analyze.confirm(sid, analyze.strategy_hash(sid))
    runs = []

    def fake_runner(sess, case, script, out, run_id, **kw):
        runs.append(script.read_text())
        return {"verdict": "PASS", "steps": [{"n": 1, "status": "PASS", "checks": [{"detail": "ok"}], "evidence": []}],
                "run_keys": [], "observed": [], "rpc_writes": []}

    res = flow.run_case(sid, "C1", ask=fake_ask, runner=fake_runner)
    assert res["verdict"] == "PASS" and res["fixes"] == 1                    # the lint refusal went back to the agent
    assert asked == ["analyze", "write", "fix"] and len(runs) == 1 and "o.page" not in runs[0]
    assert (flow.case_dir(sid, "C1") / "context.md").read_text().startswith("# Case C1")
    timed = [e for e in store.events(sid) if e["kind"] == "agent_call"]
    assert [(e["data"]["role"], e["case_id"]) for e in timed] == [
        ("analyze", None), ("write", "C1"), ("fix", "C1"),
    ]
    assert timed[0]["data"]["batch"] == ["C1"]
    assert all(e["data"]["outcome"] == "returned" and e["data"]["seconds"] >= 0 for e in timed)


def test_bd_quote_must_exist_and_conflicts_block_confirm(tmp_path):
    sid = _session(tmp_path)
    item = {"id": "C1", "steps": [{"n": 1, "oracle": {"source": "bd", "quote": "never written"}}], "conflicts": [{"step": 1}],
            "under_test": [["m", "create"]], "setup": [{"model": "m", "op": "create", "via": "rpc"}]}
    problems = analyze.check(item, {"steps": "x"}, [{"name": "bd", "text": "the real sentence"}], [])
    assert any("BD quote not found" in p for p in problems) and any("must be done on screen" in p for p in problems)
    store.update_case(sid, "C1", analysis=item)
    reasons = analyze.ready_to_confirm(sid)
    assert any("must be done on screen" in reason for reason in reasons)
    assert "C1: 1 BD/testcase conflict(s) need a choice" in reasons


def test_generated_review_uses_ui_for_overlapping_setup_and_filters_technical_questions():
    raw = {"precondition": "A report fixture with two revisions"}
    item = {"verdict": "needs_info", "under_test": [["report.template", "*"]],
            "setup": [{"model": "report.template", "op": "create", "via": "rpc"}],
            "questions": ["Which RPC should create the fixture?", "Which text should be in each revision?",
                          {"question": "Which model?", "source": "bd", "quote": "missing from the supplied reference"}]}
    assert analyze.check(item, raw, [], [], generated=True) == []
    assert item["setup"][0]["via"] == "ui"
    assert item["verdict"] == "ready" and not item["questions"]


def test_generated_review_keeps_a_question_grounded_in_the_bd():
    question = "Does the discount apply before or after tax?"
    quote = "The tax order still needs a business decision."
    item = {"verdict": "needs_info", "questions": [{"question": question, "source": "bd", "quote": quote}]}
    assert analyze.check(item, {}, [{"text": quote}], [], generated=True) == []
    assert item["verdict"] == "needs_info" and item["questions"] == [question]


def test_matched_numbered_workbook_checkpoints_keep_their_original_expectations():
    raw = {"id": "QA-13", "steps": "1. Open the invoice.\n2. Read the sales link.",
           "expected": "1. The invoice form opens.\n2. The invoice shows one linked sale order."}
    item = {"steps": [{"n": 1, "expected": "The Name widget is visible.", "oracle": {"source": "testcase", "quote": "invented"}}]}
    assert analyze.check(item, raw, [], [], generated=True) == []
    assert [step["expected"] for step in item["steps"]] == [
        "The invoice form opens.", "The invoice shows one linked sale order.",
    ]


def test_confirmed_precondition_approves_creation_and_confirmation_separately(tmp_path):
    sid = _session(tmp_path)
    raw = store.case(sid, "C1")["raw"]
    store.update_case(sid, "C1", raw={**raw, "precondition": "An already confirmed order"})
    analysis = {
        "id": "C1", "verdict": "ready",
        "steps": [{"n": 1, "action": "Cancel", "oracle": {"source": "testcase", "quote": "Form opens"}}],
        "under_test": [["sale.order", "action_cancel"], ["account.move", "create"]],
        "setup": [{"model": "sale.order", "op": op, "via": "rpc", "why": "An already confirmed order"}
                  for op in ("create", "action_confirm")],
    }

    def fake_ask(role, prompt, **kwargs):
        assert "Precondition: An already confirmed order" in prompt
        return json.dumps([analysis])

    analyze.run(sid, ask=fake_ask)
    analyze.confirm(sid, analyze.strategy_hash(sid), by="assistant")
    case = store.case(sid, "C1")
    assert case["status"] == "QUEUED"
    assert plan_of(case)["setup_allowed"] == [["sale.order", "create"], ["sale.order", "action_confirm"]]
    context = flow.build_context(sid, case)
    assert "sale.order.create:" in context and "sale.order.action_confirm:" in context


def test_needs_info_answers_are_required_and_reach_the_runner(tmp_path):
    sid = _session(tmp_path)
    first, second = "Which ticket type?", "Which date?"
    analysis = {"verdict": "needs_info", "questions": [first, second], "steps": [{"n": 1}]}
    store.update_case(sid, "C1", analysis=analysis)
    store.set_phase(sid, "REVIEW")
    initial_hash = analyze.strategy_hash(sid)
    store.update_review_case(sid, "C1", answers={first: "  Incident  ", second: "  "})
    assert analyze.ready_to_confirm(sid) == ["C1: còn 1 câu hỏi chưa trả lời"]
    with pytest.raises(analyze.OqaError, match="chưa trả lời"):
        analyze.confirm(sid, analyze.strategy_hash(sid))
    store.update_review_case(sid, "C1", analysis={**analysis, "questions": [second, first]})
    store.update_review_case(sid, "C1", answers={second: "Today"})
    assert not analyze.ready_to_confirm(sid)
    with pytest.raises(analyze.OqaError, match="changed"):
        analyze.confirm(sid, initial_hash)
    analyze.confirm(sid, analyze.strategy_hash(sid))
    case = store.case(sid, "C1")
    assert case["status"] == "QUEUED"
    context = flow.build_context(sid, case)
    assert f"Question: {first}\n  Answer: Incident" in context
    assert f"Question: {second}\n  Answer: Today" in context
    with pytest.raises(analyze.OqaError, match="không ở bước duyệt"):
        store.update_review_case(sid, "C1", answers={first: "Service request"})


@pytest.mark.parametrize(("run_verdict", "expected"), [("FAIL", "FAIL"), ("ERROR", "BLOCKED")])
def test_fail_judgement_requires_a_failed_screen_check(tmp_path, run_verdict, expected):
    sid = _session(tmp_path)
    store.update_case(sid, "C1", analysis={"steps": [{"n": 1}], "under_test": [], "setup": []}, status="QUEUED")
    judgement = "VERDICT FAIL: the form shows an error the BD forbids"
    answers = {"write": ["```python\n" + SCRIPT + "```"], "fix": [judgement, judgement]}

    def fake_runner(*a, **kw):
        return {"verdict": run_verdict, "error": "UI did not reach expected state",
                "steps": [{"n": 1, "status": run_verdict, "error": "Wrong UI state", "checks": []}]}

    res = flow.run_case(sid, "C1", ask=lambda role, p, **kw: answers[role].pop(0), runner=fake_runner)
    assert res["verdict"] == expected
    assert res.get("agent_judgement") == (judgement if expected == "FAIL" else None)


@pytest.mark.parametrize("repair_succeeds", [True, False])
def test_runner_rejects_a_fixture_gap_as_a_terminal_verdict(tmp_path, repair_succeeds):
    sid = _session(tmp_path)
    setup = [{"model": "x.fixture", "op": "create", "via": "rpc"}]
    store.update_case(sid, "C1", analysis={"steps": [{"n": 1}], "setup": setup}, status="QUEUED")
    fixed = SCRIPT.replace("    with o.step", '    with o.setup():\n        data.create("x.fixture", name=data.key("fixture"))\n    with o.step')
    premature = "VERDICT BLOCKED: no test records"
    responses = iter([SCRIPT, premature, fixed if repair_succeeds else premature])
    runs = []

    def ask(role, prompt, **kw):
        if role == "fix":
            assert "x.fixture" in prompt and "NEEDS_SETUP" in prompt
        return next(responses)

    def run(sess, case, script, out, run_id):
        runs.append(script.read_text())
        if len(runs) == 1:
            return {"verdict": "NEEDS_SETUP", "error": "No fixture", "diagnosis": {"model": "x.fixture"}, "steps": []}
        return {"verdict": "PASS", "steps": []}

    result = flow.run_case(sid, "C1", ask=ask, runner=run)
    assert result["verdict"] == ("PASS" if repair_succeeds else "BLOCKED")
    assert result["fixes"] == 2
    assert len(runs) == (2 if repair_succeeds else 1)
    assert any(e["kind"] == "verdict_rejected" for e in store.events(sid))


def test_execution_requires_approval_of_the_current_plan(tmp_path):
    sid = _session(tmp_path)
    plan = {"verdict": "ready", "steps": [{"n": 1}]}
    store.update_case(sid, "C1", analysis=plan, status="QUEUED")
    store.set_phase(sid, "REVIEW")
    with pytest.raises(analyze.OqaError, match="Confirm"):
        flow.run_session(sid)
    analyze.confirm(sid, analyze.strategy_hash(sid))
    assert analyze.require_confirmed(sid)["phase"] == "RUN"
    store.update_case(sid, "C1", analysis={**plan, "setup": [{"model": "x", "op": "create", "via": "rpc"}]})
    with pytest.raises(analyze.OqaError, match="Confirm"):
        flow.run_session(sid)


def test_resume_only_replays_a_passed_case_whose_replay_was_interrupted(tmp_path, monkeypatch):
    sid = _session(tmp_path)
    plan = {"verdict": "ready", "steps": [{"n": 1}]}
    store.update_case(sid, "C1", analysis=plan)
    store.set_phase(sid, "REVIEW")
    analyze.confirm(sid, analyze.strategy_hash(sid))
    script = tmp_path / "approved.py"
    script.write_text(SCRIPT, encoding="utf-8")
    store.update_case(sid, "C1", status="DONE", verdict="PASS", script=str(script), replay={"status": "ERROR"})
    store.set_phase(sid, "STOPPED")
    monkeypatch.setattr(flow, "_replay_queue", Queue())
    replays = []

    def replay(sess, case, source, out, run_id):
        assert out.parent.name == "replay" and out.name == run_id
        replays.append((sess["id"], case["id"], source))
        return {"verdict": "PASS", "commands": []}

    def unexpected_agent_call(*_args, **_kwargs):
        pytest.fail("An approved passed case does not need to be regenerated")

    monkeypatch.setattr(flow, "_run_subprocess", replay)
    flow.run_session(sid, ask=unexpected_agent_call)
    assert replays == [(sid, "C1", script)]
    assert store.case(sid, "C1")["replay"]["status"] == "PASS"
    assert store.session(sid)["phase"] == "DONE"


def test_analysis_retries_truncated_json_once(tmp_path):
    sid = _session(tmp_path)
    responses = iter(['[{"id":"C1"', '[{"id":"C1","verdict":"skip"}]'])

    analyze.run(sid, ask=lambda *_a, **_kw: next(responses))

    assert store.case(sid, "C1")["status"] == "REVIEW"
    assert [e["kind"] for e in store.events(sid) if e["case_id"] == "C1"] == ["analysis_retry", "analyzed"]


def test_repair_restarts_browser_when_failed_step_may_have_changed_form(tmp_path, monkeypatch):
    sid = _session(tmp_path)
    store.update_case(sid, "C1", analysis={"steps": [{"n": 1}]}, status="QUEUED")
    seen, closed = [], []

    class FakeBrowser:
        def __init__(self, session, case, out, run_id):
            self.name = out.name

        def run(self, _script, start):
            seen.append((self.name, start))
            if self.name == "live1":
                return {"verdict": "ERROR", "error": "field not found", "steps": [{"n": 1, "status": "ERROR"}]}
            return {"verdict": "BLOCKED", "error": "fixture unavailable", "steps": []}

        def inspect(self):
            return {"page": {"title": "Live records"}}

        def close(self, trace=False):
            closed.append((self.name, trace))

    monkeypatch.setattr(flow, "LiveProc", FakeBrowser)
    corrected = SCRIPT.replace('o.open("m.action")', 'o.open("m.other_action")')
    assert corrected != SCRIPT
    answers = iter([SCRIPT, corrected, "VERDICT BLOCKED [BLOCKER]: fixture unavailable"])
    flow.run_case(sid, "C1", ask=lambda *_a, **_kw: next(answers))
    assert seen == [("live1", None), ("live2", None)]
    assert closed[0] == ("live1", True)
    executions = [e["data"] for e in store.events(sid) if e["kind"] == "run"]
    assert [e["verdict"] for e in executions] == ["ERROR", "BLOCKED"]


def test_hidden_button_repair_must_observe_and_reuses_the_same_browser(tmp_path, monkeypatch):
    sid = _session(tmp_path)
    store.update_case(sid, "C1", analysis={"steps": [{"n": 1}]}, status="QUEUED")
    script = '''
def test(o, data):
    with o.step(1, "Open invoice"):
        o.click(name="action_view_invoice")
        o.expect_visible(view="form")
'''
    repaired = script.replace('        o.click(name="action_view_invoice")',
                              '        page = o.observe()\n        o.click(label="Create Draft Invoice")')
    seen = []
    image = str(tmp_path / "current-browser.jpg")

    class FakeBrowser:
        def __init__(self, _session, _case, out, _run_id):
            self.name = out.name

        def run(self, _script, start):
            seen.append((self.name, start))
            if len(seen) == 1:
                return {"verdict": "ERROR", "error": "ToolError: Button 'action_view_invoice' is not visible here. It is hidden when `invoice_count == 0`.",
                        "steps": [{"n": 1, "status": "ERROR"}],
                        "commands": [{"name": "o.click", "status": "error", "error_type": "ToolError", "step": 1}]}
            return {"verdict": "PASS", "steps": [{"n": 1, "status": "PASS", "checks": [{"detail": "Invoice form visible"}]}],
                    "commands": []}

        def inspect(self):
            return {"page": {"title": "Sales Order", "controls": [{"label": "Create Draft Invoice"}]}, "image": image}

        def close(self, **_kwargs):
            pass

    monkeypatch.setattr(flow, "LiveProc", FakeBrowser)
    answers = iter([script, script, repaired, "VERDICT PASS [RUN]: approved screen checks passed"])
    prompts = []

    def ask(role, prompt, **kwargs):
        assert kwargs.get("image") == (None if role == "write" else image)
        prompts.append((role, prompt))
        return next(answers)

    result = flow.run_case(sid, "C1", ask=ask)
    assert result["verdict"] == "PASS"
    assert seen == [("live1", None), ("live1", 1)]
    assert any(e["kind"] == "browser_probe_accepted" for e in store.events(sid))
    assert "MANDATORY LIVE-BROWSER REPAIR" in prompts[2][1]


@pytest.mark.parametrize(("candidate", "answer", "expected"), [
    ("PASS", "OBSERVED: Real Odoo view\nVERDICT PASS: checks match", "PASS"),
    ("PASS", "OBSERVED: `Real Odoo view`; visible in the snapshot.\n\nVERDICT PASS: checks match", "PASS"),
    ("PASS", "VERDICT PASS [RUN]: checks match", "PASS"),
    ("PASS", "VERDICT PASS [OTHER_RUN]: trust the script", "BLOCKED"),
    ("FAIL", "OBSERVED: Real Odoo view\nVERDICT FAIL: contradiction", "FAIL"),
    ("FAIL", "VERDICT FAIL [RUN]: wrong evidence kind", "BLOCKED"),
    ("BLOCKED", "OBSERVED: Real Odoo view\nVERDICT BLOCKED: access is denied", "BLOCKED"),
])
def test_live_case_requires_an_agent_decision_tied_to_browser_evidence(tmp_path, monkeypatch, candidate, answer, expected):
    sid = _session(tmp_path)
    store.update_case(sid, "C1", analysis={"steps": [{"n": 1}]})
    inspected = []

    class FakeBrowser:
        def __init__(self, *_args):
            pass

        def run(self, *_args):
            step = {"n": 1, "status": candidate, "checks": [{"detail": "Checked the record"}], "error": "Unexpected value"}
            return {"verdict": candidate, "steps": [step]}

        def inspect(self):
            inspected.append(True)
            return {"page": {"title": "Real Odoo view"}}

        def close(self, **_kwargs):
            pass

    monkeypatch.setattr(flow, "LiveProc", FakeBrowser)

    def ask(role, prompt, **_kwargs):
        if role == "write":
            return SCRIPT
        assert inspected and "Real Odoo view" in prompt
        return answer

    assert flow.run_case(sid, "C1", ask=ask)["verdict"] == expected
    assert len(inspected) == 1


def test_cancelling_during_script_generation_keeps_the_case_stopped(tmp_path):
    sid = _session(tmp_path)
    store.update_case(sid, "C1", analysis={"steps": [{"n": 1}]}, status="QUEUED")

    def halt(*args, **kwargs):
        flow.stop(sid)
        return SCRIPT

    flow._stop.clear()
    try:
        result = flow.run_case(sid, "C1", ask=halt, runner=lambda *a: pytest.fail("started a cancelled testcase"))
        assert result["verdict"] == "STOPPED"
        assert store.case(sid, "C1")["status"] == "STOPPED"
    finally:
        flow._stop.clear()


def test_failed_step_is_repaired_at_most_twice(tmp_path):
    sid = _session(tmp_path)
    store.update_case(sid, "C1", analysis={"steps": [{"n": 1}]}, status="QUEUED")
    calls = []

    def ask(role, *args, **kwargs):
        calls.append(role)
        return SCRIPT

    def run(*args, **kwargs):
        return {"verdict": "ERROR", "error": "cannot open", "steps": [{"n": 1, "status": "ERROR"}]}

    assert flow.run_case(sid, "C1", ask=ask, runner=run)["verdict"] == "BLOCKED"
    assert calls == ["write", "fix", "fix"]


def test_operator_hint_changes_the_live_repair_instead_of_accepting_a_false_fail(tmp_path, monkeypatch):
    sid = _session(tmp_path)
    store.set_phase(sid, "RUN")
    script = 'def test(o, data):\n    with o.step(1):\n        o.expect_visible(view="form")\n'
    fixed = script.replace("form", "records")
    calls = []
    executions = []

    class Browser:
        def __init__(self, *_args):
            pass

        def run(self, path, start):
            executions.append((path.read_text().strip(), start))
            if len(executions) == 1:
                return {"verdict": "ERROR", "error": "ToolError: wrong view control", "steps": [{"n": 1, "status": "ERROR"}]}
            return {"verdict": "PASS", "steps": [{"n": 1, "status": "PASS", "checks": [{"detail": "Records visible"}]}]}

        def inspect(self):
            return {"page": {"title": "List of records"}}

        def close(self, **_kwargs):
            pass

    def ask(role, prompt, **_kwargs):
        calls.append(role)
        if role == "write":
            return script
        if len(calls) == 2:
            store.submit_case_hint(sid, "C1", "Check the list records view")
            return "VERDICT FAIL: the tool could not find the form"
        assert "Check the list records view" in prompt
        if role == "fix":
            return fixed
        return "VERDICT PASS [RUN]: records are visible"

    monkeypatch.setattr(flow, "LiveProc", Browser)
    monkeypatch.setattr(flow, "_replay_queue", Queue())
    result = flow.run_case(sid, "C1", ask=ask)
    assert result["verdict"] == "PASS"
    assert executions == [(script.strip(), None), (fixed.strip(), 1)]
    events = store.events(sid, case_id="C1")
    assert any(e["kind"] == "hint_read_by_agent" and e["data"]["role"] == "fix" for e in events)
