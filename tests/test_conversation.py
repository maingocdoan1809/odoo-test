"""One kept AI conversation per case run, repairs that continue at the failed step, and Odoo map lookups from a probe."""
from types import SimpleNamespace

import pytest

from oqa import flow
from oqa.agents import host
from oqa.run import probe, prompts, repair
from oqa.run.script_units import can_resume, nothing_saved
from oqa.ui import rewind as rewind_module


@pytest.mark.parametrize(("name", "resume", "expected"), [
    ("claude", False, ["--session-id", "S"]),
    ("claude", True, ["--resume", "S"]),
    ("codex", False, ["exec", "-s", "read-only", "--json"]),
    ("codex", True, ["exec", "resume", "S", "--json"]),
    ("copilot", True, ["--session-id=S"]),
])
def test_session_commands_resume_the_same_cli_session(name, resume, expected, tmp_path):
    cmd, _ = host.session_command(name, "m", "S", resume=resume, out_file=tmp_path / "o")
    joined = " ".join(cmd)
    assert all(part in cmd for part in expected) and "m" in cmd
    assert ("Bash" in joined) if name == "claude" else True


def test_codex_thread_id_comes_from_the_json_events():
    events = '{"type":"turn.started"}\n{"type":"thread.started","thread_id":"019a-thread"}\nnot json'
    assert host.codex_thread(events) == "019a-thread"


def _proc(out="", code=0):
    return SimpleNamespace(returncode=code, stdout=out, stderr="")


def test_conversation_sends_the_brief_once_and_then_only_new_text(monkeypatch, tmp_path):
    sent = []

    def run(name, cmd, stdin, cwd, timeout, *, out_file=None):
        sent.append((cmd, stdin))
        return _proc(), f"answer {len(sent)}"

    monkeypatch.setattr(host, "run_cli", run)
    talk = host.Conversation(tmp_path, host="claude")
    assert talk.send("write", "BRIEF") == "answer 1"
    assert talk.send("fix", "RESULT") == "answer 2"
    assert sent[0][1] == "BRIEF" and "--session-id" in sent[0][0]
    assert sent[1][1] == "RESULT" and "--resume" in sent[1][0] and talk.session in sent[1][0]


def test_a_lost_session_starts_again_with_the_brief(monkeypatch, tmp_path):
    sent = []

    def run(name, cmd, stdin, cwd, timeout, *, out_file=None):
        sent.append(stdin)
        if "--resume" in cmd:
            return _proc(code=1), ""
        return _proc(), "ok"

    monkeypatch.setattr(host, "run_cli", run)
    talk = host.Conversation(tmp_path, host="claude")
    talk.send("write", "BRIEF")
    assert talk.send("fix", "RESULT") == "ok" and sent[-1] == "BRIEF\n\nRESULT"


def test_repair_review_in_a_conversation_sends_only_new_feedback():
    messages = []

    def ask(role, text, **kw):
        messages.append(text)
        return "not a usable answer" if len(messages) == 1 else "```python\ndef test(o, data):\n    with o.step(1):\n        o.expect_visible(view='list')\n```"

    ask.stateful = True
    code = "def test(o, data):\n    with o.step(1):\n        o.expect_visible(view='form')\n"
    result = {"verdict": "ERROR", "error": "ToolError: x", "steps": [{"n": 1, "status": "ERROR"}]}
    fixed, _ = repair.review(result, code, 1, "RUN RESULT", ask, lambda *a: None, can_repair=True)
    assert fixed and messages[0].startswith("RUN RESULT") and "RUN RESULT" not in messages[1]
    assert "Previous response rejected" in messages[1]


def test_repair_prompt_in_a_conversation_has_no_api_or_context():
    kept = prompts.repair(stateful=True, context="CONTEXT", code="CODE", failure="FAILURE", guidance="Error class UI: x",
                          observation="PAGE")
    full = prompts.repair(stateful=False, context="CONTEXT", code="CODE", failure="FAILURE")
    assert "FAILURE" in kept and "PAGE" in kept and "CONTEXT" not in kept and "oqa.ui API" not in kept
    assert "CONTEXT" in full and "oqa.ui API" in full and "CODE" in full
    brief = prompts.brief("WRITE", repair.PROBE_MENU)
    assert brief.startswith("WRITE") and "Repairs continue where the run stopped" in brief and "sitemap(text)" in brief


SOURCE = '''
def test(o, data):
    with o.step(1, "Quote"):
        o.open("sale.action_quotations_with_onboarding")
        o.new()
        o.form.set(partner_id="x")
        o.form.save()
        o.expect_form()
    with o.step(2, "Confirm"):
        o.form.set(note="n")
        o.click(name="action_confirm")
        o.expect_field("state", equals="Sales Order")
'''


def test_a_failed_step_that_saved_nothing_resumes_on_the_same_records():
    fixed = SOURCE.replace('o.click(name="action_confirm")', 'o.click(name="action_confirm", confirm=True)')
    unsaved = {"error": "ToolError: Field 'note' is not visible on this screen.",
               "commands": [{"step": 2, "name": "o.form.set", "status": "error"}]}
    assert can_resume(SOURCE, fixed, 2, unsaved)
    clicked = {"error": "ExpectFailed: Field state", "commands": [{"step": 2, "name": "o.form.set", "status": "ok"},
                                                                   {"step": 2, "name": "o.click", "status": "ok"},
                                                                   {"step": 2, "name": "o.expect_field", "status": "expectation_failed"}]}
    assert not can_resume(SOURCE, fixed, 2, clicked)                          # the confirmation may be saved already
    assert not can_resume(SOURCE, fixed.replace('partner_id="x"', 'partner_id="y"'), 2, unsaved)   # step 1 changed


def test_nothing_saved_accepts_a_click_that_never_happened():
    assert nothing_saved([{"name": "o.click", "status": "error"}], "ToolError: Found 0 enabled button controls")
    assert not nothing_saved([{"name": "o.click", "status": "error"}], "TimeoutError: page closed")
    assert not nothing_saved([], "")


def test_rewind_closes_dialogs_discards_and_returns_to_the_step_start():
    calls = []
    closes = [[SimpleNamespace(click=lambda: calls.append("close"))], []]
    o = SimpleNamespace(page=SimpleNamespace(url="http://x/odoo/sales/9/action-1", goto=lambda url, **kw: calls.append(url)),
                        visible=lambda *a, **kw: closes.pop(0), settle=lambda: None, _wait_view=lambda: calls.append("wait"),
                        form=SimpleNamespace(discard=lambda: calls.append("discard"), row=1, row_table="x"),
                        where=lambda: {"model": "sale.order"})
    assert rewind_module.rewind(o, "http://x/odoo/sales/9") == {"model": "sale.order"}
    assert calls == ["close", "discard", "http://x/odoo/sales/9", "wait"] and o.form.row is None


def test_rewind_can_return_to_odoo_home_before_rerunning_the_first_step():
    from unittest.mock import Mock

    o = Mock()
    o.page.url = "http://x/odoo/action-1"
    o.visible.return_value = []

    rewind_module.rewind(o, "http://x/odoo")

    o.page.goto.assert_called_once_with("http://x/odoo", wait_until="domcontentloaded")
    o._wait_view.assert_called_once_with(".o_main_navbar, .o_home_menu")
    assert o.model is o.action_xmlid is None


def test_probe_reads_the_odoo_map(monkeypatch):
    from oqa.odoo import meta, sitemap
    monkeypatch.setattr(sitemap, "load", lambda ws, profile: {"actions": [
        {"xmlid": "account.action_move_out_invoice_type", "name": "Invoices", "model": "account.move", "menu": "Invoicing/Customers/Invoices"}]})
    monkeypatch.setattr(sitemap, "screen", lambda rpc, ws, profile, xmlid: {"xmlid": xmlid})
    monkeypatch.setattr(meta, "describe", lambda scr, *a: f"## Screen {scr['xmlid']}")
    o = SimpleNamespace(ws="rtd", profile="admin", rpc=None)
    assert probe._operation(o, "sitemap", ("invoice",))[0]() == [
        "account.action_move_out_invoice_type | Invoicing/Customers/Invoices | account.move"]
    assert probe._operation(o, "screen", ("sale.action_orders",))[0]() == "## Screen sale.action_orders"


def test_run_case_keeps_one_conversation(tmp_path, monkeypatch):
    from tests.test_verdict_guards import _case
    sid = _case(tmp_path)
    turns = []
    script = 'def test(o, data):\n    with o.step(1, "Open"):\n        o.expect_visible(view="form")\n'

    class Talk:
        stateful = True

        def __init__(self, *a, **kw):
            pass

        def send(self, role, text, **kw):
            turns.append((role, text))
            return script + f'        o.expect_text("x{len(turns)}")\n'

    runs = iter([{"verdict": "ERROR", "error": "ToolError: x", "steps": [{"n": 1, "status": "ERROR"}]},
                 {"verdict": "PASS", "steps": [{"n": 1, "status": "PASS", "checks": [{"kind": "v", "detail": "ok"}]}]}])
    monkeypatch.setattr(host, "Conversation", Talk)
    flow.run_case(sid, "C1", ask=host.ask, runner=lambda *a, **kw: next(runs))
    assert turns[0][0] == "write" and "Repairs continue where the run stopped" in turns[0][1]
    assert turns[1][0] == "fix" and "oqa.ui API" not in turns[1][1] and "Result of the last run" in turns[1][1]


def test_a_field_on_a_closed_tab_opens_that_tab():
    from oqa.ui.notebook import Notebook
    opened = []
    view = {"notebooks": [{"name": "", "label": "", "invisible": False, "pages": [
        {"name": "order_lines", "label": "Order Lines", "fields": [{"name": "order_line"}], "notebooks": []},
        {"name": "other_information", "label": "Other Info", "fields": [{"name": "client_order_ref"}], "notebooks": []}]}]}
    book = Notebook(SimpleNamespace(_form_meta=lambda: view))
    book.open = lambda **kw: opened.append(kw)
    assert book.reveal("client_order_ref") and opened == [{"name": "other_information"}]
    assert not book.reveal("missing")


def test_map_lookups_answer_before_a_browser_is_open(monkeypatch):
    from oqa.odoo import sitemap
    monkeypatch.setattr(sitemap, "load", lambda ws, profile: {"actions": [
        {"xmlid": "sale.action_orders", "name": "Orders", "model": "sale.order", "menu": "Sales/Orders"}]})
    out = probe.map_lookup([{"action": "sitemap", "text": "orders"}, {"action": "inspect"}], None, "rtd", "admin")
    assert out[0]["value"] == ["sale.action_orders | Sales/Orders | sale.order"] and "only sitemap and screen" in out[1]["error"]


def test_check_lines_may_continue_as_bullets():
    from oqa.run import verdict_evidence
    answer = ("VERDICT PASS [RUN]: ok\n\nCHECK 1 [S1.C1]:\n- the copy is Draft\n- it holds both lines\n"
              "CHECK 2 [S2.C1]: total changed")
    checks = {1: [("S1.C1", "state = Quotation")], 2: [("S2.C1", "total 368")]}
    claims, problem = verdict_evidence.validate(answer, "PASS", {1: "copy", 2: "total"}, checks)
    assert problem == "" and claims[1]["reason"] == "the copy is Draft it holds both lines"


def test_setup_records_are_renewed_after_a_run_wrote_on_screen(tmp_path, monkeypatch):
    from queue import Queue

    from oqa.run.script_units import wrote_on_screen
    from tests.test_verdict_guards import _case
    assert wrote_on_screen({"commands": [{"name": "o.form.save", "status": "ok"}]})
    assert not wrote_on_screen({"commands": [{"name": "o.form.set", "status": "ok"}, {"name": "o.click", "status": "error"}]})
    sid = _case(tmp_path)
    script = 'def test(o, data):\n    with o.step(1, "Open"):\n        o.expect_visible(view="form")\n'
    runs, seen = [], []
    results = iter([
        {"verdict": "ERROR", "error": "ToolError: early", "steps": [], "commands": [{"name": "o.form.set", "status": "error", "step": 0}]},
        {"verdict": "ERROR", "error": "ToolError: later", "steps": [], "commands": [{"name": "o.form.save", "status": "ok", "step": 0}]},
        {"verdict": "PASS", "steps": [{"n": 1, "status": "PASS", "checks": [{"kind": "v", "detail": "ok"}]}]}])

    class Browser:
        def __init__(self, sess, case, out, run_id):
            seen.append(case["fixture_run"])

        def run(self, path, start):
            runs.append(start)
            return next(results)

        def inspect(self):
            return {}

        def close(self, **kw):
            pass

    answers = iter([script, script.replace('"Open"', '"Open again"'), script.replace('"Open"', '"Open twice"'),
                    "VERDICT PASS [RUN]: ok\nCHECK 1 [S1.C1]: form visible"])
    monkeypatch.setattr(flow, "LiveProc", Browser)
    monkeypatch.setattr(flow, "_replay_queue", Queue())
    flow.run_case(sid, "C1", ask=lambda role, prompt, **kw: next(answers))
    assert len(seen) == 3 and seen[0] == seen[1] != seen[2]          # renewed only after the run that saved
    done = next(event for event in flow.store.events(sid) if event["kind"] == "case_done")
    saved = flow.store.case(sid, "C1")
    assert done["data"]["seconds"] == round(saved["finished"] - saved["started"], 1)
