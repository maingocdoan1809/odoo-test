"""Host adapters (command lines verified on 03/12/2026) and the orchestrator with a fake agent and a fake runner."""
import json

import openpyxl
import pytest

from oqa import analyze, flow, store, workspace
from oqa.agents import host


def test_commands_have_no_tools_and_the_right_flags(tmp_path):
    cmd, mode = host.command("claude", "sonnet", tmp_path / "p", tmp_path / "o")
    assert cmd[:2] == ["claude", "-p"] and "--disallowedTools" in cmd and mode == "stdin"
    cmd, _ = host.command("codex", None, tmp_path / "p", tmp_path / "o")
    assert cmd[:3] == ["codex", "exec", "-s"] and "read-only" in cmd and "-o" in cmd
    cmd, mode = host.command("copilot", "gpt-5", tmp_path / "p", tmp_path / "o")
    assert "--deny-tool" in cmd and mode == "arg" and cmd[-2:] == ["-p", "@PROMPT@"]


def test_extract_json_and_code():
    assert host.extract_json('Here:\n```json\n[{"a": 1}]\n```') == [{"a": 1}]
    assert host.extract_json('ok {"a": "}"} tail') == {"a": "}"}
    assert "def test(o, data)" in host.extract_code("x\n```python\ndef test(o, data):\n    pass\n```")
    with pytest.raises(host.HostError):
        host.extract_code("no code")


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


def test_bd_quote_must_exist_and_conflicts_block_confirm(tmp_path):
    sid = _session(tmp_path)
    item = {"id": "C1", "steps": [{"n": 1, "oracle": {"source": "bd", "quote": "never written"}}], "conflicts": [{"step": 1}],
            "under_test": [["m", "create"]], "setup": [{"model": "m", "op": "create", "via": "rpc"}]}
    problems = analyze.check(item, {"steps": "x"}, [{"name": "bd", "text": "the real sentence"}], [])
    assert any("BD quote not found" in p for p in problems) and any("must be done on screen" in p for p in problems)
    store.update_case(sid, "C1", analysis=item)
    assert analyze.ready_to_confirm(sid) == ["C1: 1 BD/testcase conflict(s) need a choice"]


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


def test_fail_judgement_and_stop_after_fix_budget(tmp_path):
    sid = _session(tmp_path)
    store.update_case(sid, "C1", analysis={"steps": [{"n": 1}], "under_test": [], "setup": []}, status="QUEUED")
    answers = {"write": ["```python\n" + SCRIPT + "```"], "fix": ["VERDICT FAIL: the form shows an error the BD forbids"]}

    def fake_runner(*a, **kw):
        return {"verdict": "FAIL", "error": "ExpectFailed: x", "steps": [{"n": 1, "status": "FAIL", "checks": []}]}

    res = flow.run_case(sid, "C1", ask=lambda role, p, **kw: answers[role].pop(0), runner=fake_runner)
    assert res["verdict"] == "FAIL" and res["agent_judgement"].startswith("VERDICT FAIL")
