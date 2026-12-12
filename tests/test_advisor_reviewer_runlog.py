"""Tests for session patterns (Memory/Pattern), structured runs.log/summary, Advisor, and Reviewer packets."""
import json
from pathlib import Path

from oqa import analyze, cli, store, workspace
from oqa.run import patterns, runlog


def _make_session(tmp_path):
    workspace.save("w_adv", {"envs": {"main": {"url": "http://x", "db": "d"}}, "profiles": {"admin": {"login": "a"}}})
    sid = store.new_session("w_adv", str(tmp_path / "wb.xlsx"), {"profile": "admin", "mode": "coordinator"})
    store.add_cases(sid, [
        {"id": "C1", "sheet": "S", "row": 2, "rows": [2], "title": "First", "steps": "1. Open", "expected": "ok"},
        {"id": "C2", "sheet": "S", "row": 3, "rows": [3], "title": "Second", "steps": "1. Open", "expected": "ok"},
    ])
    analyze.import_answer(sid, [
        {"id": "C1", "verdict": "ready", "screens": ["nev.ticket_action"], "profile": "admin",
         "steps": [{"n": 1, "action": "Run cron", "expected": "waiting time = 0", "fields": ["customer_response_waiting_time"],
                    "oracle": {"source": "testcase", "ref": "C1", "quote": "ok"}}],
         "under_test": [["sh.helpdesk.ticket", "write"]], "setup": [], "conflicts": []},
        {"id": "C2", "verdict": "ready", "screens": ["nev.ticket_action"], "profile": "admin",
         "steps": [{"n": 1, "action": "Open", "expected": "ok",
                    "oracle": {"source": "testcase", "ref": "C2", "quote": "ok"}}],
         "under_test": [["sh.helpdesk.ticket", "write"]], "setup": [], "conflicts": []},
    ])
    return sid


def test_session_patterns_shares_verified_actions_and_fields(tmp_path):
    sid = _make_session(tmp_path)
    script = tmp_path / "c1.py"
    script.write_text(
        'def test(o, data):\n'
        '    with o.step(1, "Check"):\n'
        '        o.open("nev.ticket_action")\n'
        '        o.expect_record_data("customer_response_waiting_time", equals=0)\n',
        encoding="utf-8",
    )
    store.update_case(sid, "C1", status="DONE", verdict="PASS", script=str(script))
    store.add_knowledge("w_adv", "Use CR0016 for abandon cron", model="sh.helpdesk.ticket", evidence=f"{sid} C1", status="draft")

    text = patterns.session_patterns(sid, screens=["nev.ticket_action"], models={"sh.helpdesk.ticket"}, exclude_case="C2")
    assert "C1" in text and "nev.ticket_action" in text and "customer_response_waiting_time" in text and "CR0016" in text


def test_runlog_summary_advise_review_and_reject_pass(tmp_path, capsys):
    sid = _make_session(tmp_path)
    res = {
        "verdict": "PASS", "fixes": 1, "seconds": 35.0,
        "free": [{"action": "http", "why": "check endpoint", "step": 1}],
        "steps": [{"n": 1, "status": "PASS", "title": "Run cron",
                   "checks": [{"kind": "raw customer_response_waiting_time",
                               "detail": "Raw data customer_response_waiting_time: expected equal to 0, got 0"}],
                   "evidence": [{"caption": "Click method_direct_trigger", "path": "/tmp/a.png", "at": "ir.cron"}]}],
    }
    store.update_case(sid, "C1", status="DONE", verdict="PASS", result=res)
    runlog.append(sid, "C1", res, seconds=120.5, agent_calls=4, code_execs=2)

    entries = runlog.read_log(sid)
    assert len(entries) == 1 and entries[0]["case"] == "C1" and entries[0]["code_execs"] == 2

    summ = runlog.summary(sid)
    assert summ["counts"]["PASS"] == 1 and summ["efficiency"]["runs_logged"] == 1
    assert "uses_free(1)" in summ["review_flags"]["C1"]
    assert "uses_debug_data" in summ["review_flags"]["C1"]
    assert "default_value_after_cron" in summ["review_flags"]["C1"]

    pkt = runlog.review_packet(sid, "C1")
    assert pkt["verdict"] == "PASS" and pkt["executed_steps"][0]["images"][0]["path"] == "/tmp/a.png"

    adv = runlog.advise_packet(sid, "C1")
    assert adv["case"] == "C1" and adv["screens"] == ["nev.ticket_action"] and "knowledge" in adv

    assert cli.main(["session", "reject-pass", "--session", sid, "--case", "C1", "--reason", "0 -> 0 tautology"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "QUEUED" and store.case(sid, "C1")["verdict"] is None
    assert any("Reviewer rejected PASS" in (e.get("data") or {}).get("text", "") for e in store.events(sid, 0, "C1"))


def test_mailbox_stall_emits_wakeup_and_enriches_turn_with_knowledge(tmp_path):
    import threading
    import time
    from oqa.run import mailbox

    sid = _make_session(tmp_path)
    store.add_knowledge("w_adv", "Use field state_id instead of stage", model="sh.helpdesk.ticket", status="approved")
    box = mailbox.Mailbox(sid, "C2", timeout=5, stall_after=0.05, poll=0.01)
    reply_box = []

    def run_turn():
        reply_box.append(box("write", "Write script for C2"))

    t = threading.Thread(target=run_turn)
    t.start()
    deadline = time.time() + 3
    stalled = []
    while time.time() < deadline and not stalled:
        stalled = [e for e in store.events(sid, 0, "C2") if e["kind"] == "agent_stalled"]
        time.sleep(0.02)
    assert len(stalled) == 1
    assert stalled[0]["data"]["turn"] == 1 and stalled[0]["data"]["knowledge_added"] is True
    turn_text = mailbox.next_turn(sid, "C2", wait=1)
    assert "Additional Knowledge & Patterns" in turn_text and "Use field state_id instead of stage" in turn_text
    mailbox.reply(sid, "C2", "VERDICT PASS [RUN]: ok")
    t.join(timeout=2)
    assert reply_box == ["VERDICT PASS [RUN]: ok"]
    assert "agent_stalled" in __import__("oqa.session_cmds", fromlist=["WATCHED"]).WATCHED


def test_case_knowledge_update_filters_by_model_and_screen(tmp_path):
    sid = _make_session(tmp_path)
    store.add_knowledge("w_adv", "match model only", model="sh.helpdesk.ticket", status="approved")
    store.add_knowledge("w_adv", "match screen only", screen="nev.ticket_action", status="approved")
    store.add_knowledge("w_adv", "other model, no screen", model="res.partner", status="approved")
    store.add_knowledge("w_adv", "other screen, no model", screen="other.screen", status="approved")
    store.add_knowledge("w_adv", "model matches, screen differs", model="sh.helpdesk.ticket", screen="other.screen", status="approved")
    store.add_knowledge("w_adv", "generic approved", status="approved")
    text = patterns.case_knowledge_update(sid, "C2")
    assert "match model only" in text and "match screen only" in text
    assert "model matches, screen differs" in text and "generic approved" in text
    assert "other model, no screen" not in text and "other screen, no model" not in text


def test_mailbox_no_stall_when_agent_already_read_the_turn(tmp_path):
    import threading
    import time
    from oqa.run import mailbox

    sid = _make_session(tmp_path)
    box = mailbox.Mailbox(sid, "C2", timeout=5, stall_after=0.1, poll=0.01)
    out = []
    t = threading.Thread(target=lambda: out.append(box("write", "Write script for C2")))
    t.start()
    assert mailbox.next_turn(sid, "C2", wait=2)           # the agent picks the turn up: it is working, not stalled
    time.sleep(0.4)
    assert not [e for e in store.events(sid, 0, "C2") if e["kind"] == "agent_stalled"]
    mailbox.reply(sid, "C2", "VERDICT PASS [RUN]: ok")
    t.join(timeout=2)
    assert out == ["VERDICT PASS [RUN]: ok"]


def test_mailbox_retries_transient_windows_permission_errors(tmp_path, monkeypatch):
    from pathlib import Path
    from oqa.run import mailbox

    p = tmp_path / "answer-01.txt"
    replace_calls = {"n": 0}
    real_replace = mailbox.os.replace

    def flaky_replace(src, dst):
        replace_calls["n"] += 1
        if replace_calls["n"] < 3:
            raise PermissionError("locked by reader")
        return real_replace(src, dst)

    monkeypatch.setattr(mailbox.os, "replace", flaky_replace)
    mailbox._write(p, "VERDICT PASS [RUN]: ok")
    assert replace_calls["n"] == 3

    read_calls = {"n": 0}
    real_read_text = Path.read_text

    def flaky_read_text(self, *args, **kwargs):
        if self == p:
            read_calls["n"] += 1
            if read_calls["n"] < 3:
                raise PermissionError("locked by writer")
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", flaky_read_text)
    assert mailbox._read(p, "utf-8-sig") == "VERDICT PASS [RUN]: ok"
    assert read_calls["n"] == 3
