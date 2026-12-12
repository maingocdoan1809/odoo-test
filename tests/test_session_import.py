import json

from oqa import analyze, cli, store

from test_host_flow import _session


ANALYSIS = [{"id": "C1", "verdict": "ready", "screens": [], "profile": "admin",
             "steps": [{"n": 1, "action": "Open", "expected": "Form opens", "oracle": {"source": "testcase", "ref": "C1", "quote": "Form opens"}}],
             "under_test": [["x.model", "create"]], "setup": [], "conflicts": []}]


def test_import_analysis_stores_checked_result_without_an_agent(tmp_path):
    sid = _session(tmp_path)
    out = analyze.import_answer(sid, ANALYSIS)
    assert out == {"stored": ["C1"], "missing": [], "dropped_questions": {}, "unknown_ids": [], "without_analysis": []}
    c = store.case(sid, "C1")
    assert c["status"] == "REVIEW" and c["analysis"]["problems"] == []
    assert store.session(sid)["phase"] == "REVIEW"


def test_import_analysis_reports_missing_and_unknown(tmp_path):
    sid = _session(tmp_path)
    out = analyze.import_answer(sid, [{"id": "ZZ"}])
    assert out["missing"] == [] and out["unknown_ids"] == ["ZZ"] and out["without_analysis"] == ["C1"]
    assert store.session(sid)["phase"] != "REVIEW"
    out = analyze.import_answer(sid, [{"id": "ZZ"}], ids=["C1"])
    assert out["missing"] == ["C1"] and store.case(sid, "C1")["status"] == "ANALYSIS_MISSING"


def test_session_commands(tmp_path, capsys):
    sid = _session(tmp_path)
    path = tmp_path / "a.json"
    path.write_text(json.dumps(ANALYSIS), encoding="utf-8")
    assert cli.main(["session", "prompt", "--session", sid]) == 0
    assert "### C1" in capsys.readouterr().out
    assert cli.main(["session", "import-analysis", "--session", sid, str(path)]) == 0
    cases = tmp_path / "c.json"
    cases.write_text(json.dumps([{"id": "C2", "title": "t", "steps": "1. x", "expected": "y"}]), encoding="utf-8")
    assert cli.main(["session", "import-cases", "--session", sid, str(cases)]) == 0
    assert store.case(sid, "C2")["raw"]["key"] == "C2"


def test_brief_files_and_the_first_message_carry_the_whole_api(tmp_path):
    from oqa.run import briefs, prompts
    sid = _session(tmp_path)
    analyze.import_answer(sid, ANALYSIS)
    common = briefs.write_common(sid)
    assert (common / "api.md").read_text(encoding="utf-8") == prompts.api() and (common / "common.md").is_file()
    context = "# Case C1\n\n## Approved steps\n1. Open"
    body = briefs.write_brief(sid, "C1", context=context).read_text(encoding="utf-8")
    assert "## Approved steps" in body and str(common / "api.md") in body
    first = briefs.bundle(context)
    assert prompts.api() in first and context in first and "Write the Python test script" in first
    assert first.index(context) < first.index(prompts.api())          # the case comes before the long reference


def test_numbered_workbook_steps_keep_intent_from_the_matching_analysis():
    raw = {"id": "C1", "steps": "1. Click Confirm\n2. Check the status",
           "expected": "1. Confirm is available\n2. State is Confirmed"}
    item = {"steps": [
        {"n": 1, "action": "Click Confirm", "expected": "Confirm is available", "buttons": ["action_confirm"]},
        {"n": 2, "action": "Check the status", "expected": "State is Draft", "fields": ["unused"]},
    ]}
    assert analyze.check(item, raw, [], [], generated=True) == []
    assert item["steps"][0]["buttons"] == ["action_confirm"]
    assert item["steps"][1]["expected"] == "State is Confirmed"
    assert "fields" not in item["steps"][1]


def test_mailbox_turns_reach_a_sub_agent_through_the_cli(tmp_path, capsys):
    import os
    import threading
    from oqa.run import mailbox
    sid = _session(tmp_path)
    box = mailbox.Mailbox(sid, "C1", timeout=20, poll=0.05)
    got = {}
    worker = threading.Thread(target=lambda: got.update(answer=box("write", "write the script", image=None)))
    worker.start()
    assert cli.main(["session", "next", "--session", sid, "--case", "C1", "--wait", "5"]) == 0
    assert "write the script" in capsys.readouterr().out
    marker = box.dir / "read-01.flag"
    os.utime(marker, (100, 100))
    assert "write the script" in mailbox.next_turn(sid, "C1", wait=0)
    assert marker.stat().st_mtime == 100
    reply = tmp_path / "r.txt"
    reply.write_text("```python\npass\n```", encoding="utf-8")
    assert cli.main(["session", "reply", "--session", sid, "--case", "C1", "--wait", "0", str(reply)]) == 0
    worker.join(5)
    assert got["answer"].startswith("```python")
    box.finish({"verdict": "PASS"})
    cli.main(["session", "next", "--session", sid, "--case", "C1", "--wait", "1"])
    assert "DONE" in capsys.readouterr().out


def test_coordinator_question_is_recorded(tmp_path):
    sid = _session(tmp_path)
    assert cli.main(["session", "ask", "--session", sid, "--case", "C1", "--wait", "0", "Which customer?"]) == 0
    assert any(e["kind"] == "agent_question" for e in store.events(sid))


def test_intake_audit_and_fixes(tmp_path):
    from oqa import intake
    sid = _session(tmp_path)
    store.add_cases(sid, [{"id": "C2", "sheet": "Testcases", "row": 3, "rows": [3], "title": "2", "steps": "1. a\n1. b", "expected": ""},
                          {"id": "R9", "sheet": "Testcases", "row": 9, "rows": [9], "title": "", "steps": "", "expected": "x"}])
    issues = intake.audit(sid)["case_issues"]
    assert "C1" not in issues and any("only a number" in i for i in issues["C2"]) and any("several cases" in i for i in issues["C2"])
    assert "no title" in issues["R9"] and any("row number" in i for i in issues["R9"])
    assert intake.patch(sid, [{"id": "C2", "title": "Create a note"}, {"id": "ZZ", "title": "x"}]) == {"patched": ["C2"], "unknown_ids": ["ZZ"]}
    assert store.case(sid, "C2")["raw"]["title"] == "Create a note" and store.case(sid, "C2")["raw"]["steps"].startswith("1. a")
    assert intake.drop(sid, ["R9", "QQ"]) == {"dropped": ["R9"], "unknown_ids": ["QQ"]}


def test_mailbox_quotes_paths_with_spaces(tmp_path, monkeypatch):
    from oqa.run import mailbox
    sid = _session(tmp_path)
    monkeypatch.setenv("OQA_LAUNCHER", r"C:\Users\My Name\oqa\bin\oqa.cmd")
    box = mailbox.Mailbox(sid, "C1")
    from oqa.run import briefs
    context = "## Approved steps\n1. Open the only approved action.\n" + "x" * mailbox.PAGE_CHARS
    text = box.first_turn(briefs.bundle(context, "SESSION"))
    assert '"C:\\Users\\My Name\\oqa\\bin\\oqa.cmd" session reply' in text
    assert str(box.dir / "reply-NN.txt") in text and "<that file>" in text
    assert box.answer_file(3).name == "reply-03.txt"           # every turn has its own new file (Write refuses to overwrite an unread one)
    assert "Open the only approved action." in mailbox.page(text, 1)


def test_watch_reports_error_detail_and_exits_when_done(tmp_path, capsys):
    sid = _session(tmp_path)
    store.event(sid, "error", data={"error": "boom"})
    assert cli.main(["session", "watch", "--session", sid, "--after", "0", "--timeout", "1"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert any("boom" in line for line in out["events"])
    store.set_phase(sid, "DONE")
    assert cli.main(["session", "watch", "--session", sid, "--after", str(out["after"]), "--timeout", "1"]) == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["phase"] == "DONE" and "session digest" in out2["then"]


def test_import_analysis_on_empty_session_stays_in_analyze(tmp_path):
    from oqa import workspace
    workspace.save("w_empty", {"envs": {"main": {"url": "http://x", "db": "d"}}, "profiles": {"admin": {"login": "a"}}})
    sid = store.new_session("w_empty", str(tmp_path / "x.xlsx"), {"profile": "admin", "mode": "coordinator"})
    analyze.import_answer(sid, [])
    assert store.session(sid)["phase"] != "REVIEW"
