"""`session watch --stream` (for the Monitor tool) and the dashboard's whole-event endpoint."""
import argparse

from oqa import session_cmds, store, workspace
from oqa.web import server


def _session(tmp_path):
    workspace.save("w_stream", {"envs": {"main": {"url": "http://x", "db": "d"}}, "profiles": {"admin": {"login": "a"}}})
    sid = store.new_session("w_stream", str(tmp_path / "wb.xlsx"), {"profile": "admin", "mode": "coordinator"})
    store.add_cases(sid, [{"id": "C1", "sheet": "S", "row": 2, "rows": [2], "title": "First", "steps": "1. Open", "expected": "ok"}])
    return sid


def _stream(sid, **kw):
    session_cmds._stream(argparse.Namespace(session=sid, after=kw.get("after", -1), follow=False))


def test_stream_prints_one_line_per_event_and_ends_with_the_session(tmp_path, capsys):
    sid = _session(tmp_path)
    store.event(sid, "agent_waiting", "C1")
    store.event(sid, "agent_call", "C1", {"role": "write"})                 # not for the coordinator: no line
    store.event(sid, "dashboard_action", None, {"route": "hint", "case": "C1", "text": "use the menu"})
    store.set_phase(sid, "DONE")
    _stream(sid, after=0)
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0].endswith("start an oqa-case sub-agent for this case") and lines[0].startswith("#") and "agent_waiting C1" in lines[0]
    assert any("dashboard_action" in line and "hint C1 use the menu" in line for line in lines)
    assert not any("agent_call" in line for line in lines)
    assert lines[-1].startswith("session_end DONE")


def test_stream_continues_from_its_saved_cursor(tmp_path, capsys):
    sid = _session(tmp_path)
    store.event(sid, "agent_waiting", "C1")
    store.set_phase(sid, "DONE")
    _stream(sid, after=0)
    capsys.readouterr()
    store.event(sid, "agent_question", "C1", {"question": "which tax?"})
    _stream(sid)                                                            # a re-armed monitor: only what is new
    out = capsys.readouterr().out
    assert "agent_question C1" in out and "which tax?" in out and "agent_waiting" not in out


def test_events_endpoint_returns_every_event_of_the_session(tmp_path):
    sid = _session(tmp_path)
    for n in range(120):                                                    # more than the 80 that /api/state shows
        store.event(sid, "run", "C1", {"attempt": n})
    events = store.events(sid, 0)
    assert len([e for e in events if e["kind"] == "run"]) == 120
    assert len(server.state(sid)["events"]) == 80
    assert callable(server.Handler.do_GET)
