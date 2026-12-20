"""Tests for plugin manifests and lightweight PreToolUse / PostToolUse / SessionStart hooks."""
import json
import sqlite3
from pathlib import Path

from oqa.hooks import post_tool, pre_tool, session_start

ROOT = Path(__file__).resolve().parents[1]


def test_plugin_manifests_and_hooks_json_are_valid():
    for rel in ("plugin.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "hooks.json"):
        data = json.loads((ROOT / rel).read_text(encoding="utf-8"))
        assert isinstance(data, dict)
    assert not (ROOT / "agents").exists()
    assert (ROOT / "skills" / "odoo-test" / "SKILL.md").is_file()
    for hook in ("pre_tool.py", "post_tool.py", "session_start.py"):
        assert (ROOT / "oqa" / "hooks" / hook).is_file()


def test_post_tool_logs_only_oqa_commands(tmp_path):
    assert post_tool.record_event({"tool_name": "Bash", "tool_input": {"command": "ls -la"}}, home=tmp_path) is None
    rec = post_tool.record_event({"tool_name": "run_command", "agent_type": "worker",
                                  "tool_input": {"CommandLine": "/bin/oqa batch --session S"},
                                  "tool_response": {"exit_code": 0}}, home=tmp_path)
    assert rec and rec["agent"] == "worker" and rec["exit_code"] == 0
    lines = (tmp_path / "hook_audit.log").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and "oqa batch" in lines[0]


def test_session_start_reports_unfinished_session_missing_sitemap_and_drafts(tmp_path):
    assert session_start.active_summary(tmp_path) == ""
    ws_dir = tmp_path / "workspaces" / "ws1"
    ws_dir.mkdir(parents=True)
    (ws_dir / "workspace.json").write_text("{}", encoding="utf-8")
    db = tmp_path / "oqa.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE sessions(id TEXT, ws TEXT, workbook TEXT, phase TEXT, created REAL, data TEXT)")
    con.execute("CREATE TABLE cases(session TEXT, id TEXT, selected INT, verdict TEXT)")
    con.execute("CREATE TABLE knowledge(id TEXT, ws TEXT, scope TEXT, model TEXT, screen TEXT, kind TEXT, text TEXT, evidence TEXT, status TEXT, created REAL)")
    con.execute("INSERT INTO sessions VALUES('S1','ws1','wb.xlsx','STOPPED',100,'{}')")
    con.execute("INSERT INTO cases VALUES('S1','1',1,'PASS'),('S1','2',1,'BLOCKED')")
    con.execute("INSERT INTO knowledge VALUES('k1','ws1','workspace','m','s','quirk','note','ev','draft',100)")
    con.commit()
    con.close()
    msg = session_start.active_summary(tmp_path)
    assert "S1" in msg and "1/2 PASS" in msg
    assert "Missing sitemap" in msg and "ws1" in msg
    assert "Draft knowledge waiting approval: ws1 (1)" in msg


def test_knowledge_list_and_approve_cli(tmp_path, capsys):
    import os
    from oqa import cli, store
    old = os.environ.get("OQA_HOME")
    os.environ["OQA_HOME"] = str(tmp_path)
    try:
        kid = store.add_knowledge("ws_k", "CR0016 is Update Abandon Ticket", model="ir.cron", status="draft")
        assert cli.main(["knowledge", "list", "--ws", "ws_k", "--status", "draft"]) == 0
        listed = json.loads(capsys.readouterr().out)
        assert len(listed) == 1 and listed[0]["id"] == kid
        assert cli.main(["knowledge", "approve", "--ws", "ws_k", "--all"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out == {"approved": [kid], "count": 1}
        assert store.knowledge("ws_k", "approved")[0]["id"] == kid
    finally:
        if old is None:
            os.environ.pop("OQA_HOME", None)
        else:
            os.environ["OQA_HOME"] = old


def test_pre_tool_blocks_only_database_lifecycle_commands():
    assert pre_tool.check_event({"tool_name": "Bash", "tool_input": {"command": "dro" + "pdb mydb"}})
    assert pre_tool.check_event({"tool_name": "run_command", "tool_input": {"CommandLine": "curl http://x/web/database/" + "drop"}})
    assert pre_tool.check_event({"tool_name": "Bash", "tool_input": {"command": "oqa batch --session S"}}) is None
    assert pre_tool.check_event({"tool_name": "Edit", "tool_input": {"file_path": "oqa/run/batch.py"}}) is None
