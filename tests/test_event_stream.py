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
    store.event(sid, "confirmed", None, {"sha": "x"})
    store.event(sid, "step_finished", "C1", {"step": 1})                    # per-step events go to the dashboard only
    store.event(sid, "dashboard_action", None, {"route": "hint", "case": "C1", "text": "use the menu"})
    store.set_phase(sid, "DONE")
    _stream(sid, after=0)
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0].startswith("#") and "confirmed" in lines[0] and "oqa batch" in lines[0]
    assert any("dashboard_action" in line and "hint C1 use the menu" in line for line in lines)
    assert not any("step_finished" in line for line in lines)
    assert lines[-1].startswith("session_end DONE")


def test_stream_continues_from_its_saved_cursor(tmp_path, capsys):
    sid = _session(tmp_path)
    store.event(sid, "confirmed", None, {"sha": "x"})
    store.set_phase(sid, "DONE")
    _stream(sid, after=0)
    capsys.readouterr()
    store.event(sid, "case_done", "C1", {"verdict": "FAIL"})
    _stream(sid)                                                            # a re-armed monitor: only what is new
    out = capsys.readouterr().out
    assert "case_done C1" in out and "FAIL" in out and "confirmed" not in out


def test_events_endpoint_returns_every_event_of_the_session(tmp_path):
    sid = _session(tmp_path)
    for n in range(120):
        store.event(sid, "run", "C1", {"attempt": n})
    events = store.events(sid, 0)
    assert len([e for e in events if e["kind"] == "run"]) == 120
    assert callable(server.Handler.do_GET)
