"""The tool calls of the listening agent show on the page by themselves."""
import io
import json
from pathlib import Path

import pytest

from oqa.cli import main
from oqa.dashboard import activity, inbox


@pytest.mark.parametrize("tool,given,said", [
    ("Bash", {"command": "psql -c secret", "description": "Đếm bản ghi"}, "Đếm bản ghi"),
    ("Bash", {"command": "ls"}, None),
    ("Bash", {"command": 'oqa dashboard note r-1 --message "a; b"', "description": "Ghi chú"}, None),
    ("Bash", {"command": "oqa dashboard next; oqa run s-1", "description": "Nhận việc rồi chạy"}, "Nhận việc rồi chạy"),
    ("Read", {"file_path": "C:\\work\\recipes\\TC-1.json"}, "Đọc TC-1.json"),
    ("Edit", {"file_path": "/x/run.tsx", "new_string": "secret"}, "Sửa run.tsx"),
    ("Skill", {"skill": "odoo-test:run"}, "Dùng skill odoo-test:run"),
    ("WebSearch", {"query": "x"}, None)])
def test_a_tool_call_is_told_in_words_without_its_content(tool, given, said):
    found = activity.describe({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": given})
    assert found == (("step", said) if said else None)


def hook(monkeypatch, **event):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
    return main(["dashboard", "hook"])


def test_only_the_agent_that_listens_is_shown(ready_home, monkeypatch):
    call = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "x", "description": "Xem ảnh"}}
    assert hook(monkeypatch, session_id="me", **call) in (0, None) and inbox.notes() == []                # nobody listens
    monkeypatch.setenv("OQA_AGENT", "me")
    inbox.beat()
    hook(monkeypatch, session_id="another", **call)
    hook(monkeypatch, session_id="me", **call)
    hook(monkeypatch, session_id="me", hook_event_name="Stop", last_assistant_message="**Xong** case 3")
    assert [(n["kind"], n["text"]) for n in inbox.notes()] == [("step", "Xem ảnh"), ("answer", "Xong case 3")]


def test_a_broken_event_never_disturbs_the_session(ready_home, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("not json"))
    assert main(["dashboard", "hook"]) in (0, None) and capsys.readouterr() == ("", "")


def test_the_file_of_notes_is_cut_back(ready_home, monkeypatch):
    monkeypatch.setattr(inbox, "NOTES_BYTES", 300)
    monkeypatch.setattr(inbox, "KEPT_NOTES", 3)
    for i in range(40):
        inbox.keep_note(f"việc {i}", "step")
    assert [n["text"] for n in inbox.notes()] == ["việc 37", "việc 38", "việc 39"] and inbox.notes_file().stat().st_size < 600


def test_the_plugin_ships_the_hook():
    root = Path(__file__).resolve().parents[2]
    hooks = json.loads((root / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    commands = {name: rows[0]["hooks"][0] for name, rows in hooks.items()}
    assert set(commands) == {"PreToolUse", "Stop"} and all(h["command"].endswith('bin/oqa" dashboard hook') for h in commands.values())
    assert commands["PreToolUse"]["async"] and "async" not in commands["Stop"]             # a tool call never waits; the last words are not cut off
