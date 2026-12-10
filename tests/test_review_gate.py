"""A PASS that carries a review flag is final only after its independent review: the run waits, approve or reject clears it."""
import argparse
import json
import queue
import threading
import time

import pytest

from oqa import OqaError, analyze, cli, flow, replay, report, session_cmds, store, workspace
from oqa.run import runlog

FLAGGED = {"verdict": "PASS", "free": [{"action": "http", "why": "endpoint", "step": 1}],
           "steps": [{"n": 1, "status": "PASS", "checks": [{"kind": "field", "detail": "ok"}]}]}
CLEAN = {"verdict": "PASS", "steps": [{"n": 1, "status": "PASS", "checks": [{"kind": "field", "detail": "ok"}]}]}


def _session(tmp_path):
    workspace.save("w_gate", {"envs": {"main": {"url": "http://x", "db": "d"}}, "profiles": {"admin": {"login": "a"}}})
    sid = store.new_session("w_gate", str(tmp_path / "wb.xlsx"), {"profile": "admin", "mode": "coordinator"})
    store.add_cases(sid, [
        {"id": "C1", "sheet": "S", "row": 2, "rows": [2], "title": "First", "steps": "1. Open", "expected": "ok"},
        {"id": "C2", "sheet": "S", "row": 3, "rows": [3], "title": "Second", "steps": "1. Open", "expected": "ok"},
    ])
    return sid


def _done(sid, cid, result):
    store.update_case(sid, cid, status="DONE", verdict="PASS", result=result)
    return runlog.require_review(sid, cid)


def test_unflagged_pass_owes_no_review(tmp_path):
    sid = _session(tmp_path)
    assert _done(sid, "C2", CLEAN) == []
    assert runlog.pending_reviews(sid) == {}


def test_flagged_pass_is_pending_until_approved(tmp_path, capsys):
    sid = _session(tmp_path)
    assert _done(sid, "C1", FLAGGED) == ["uses_free(1)"]
    assert runlog.pending_reviews(sid) == {"C1": ["uses_free(1)"]}
    assert runlog.summary(sid)["pending_reviews"] == {"C1": ["uses_free(1)"]}

    assert cli.main(["session", "approve-pass", "--session", sid, "--case", "C1", "--reason", "screens prove it"]) == 0
    assert json.loads(capsys.readouterr().out)["review"] == "APPROVE"
    assert runlog.pending_reviews(sid) == {}
    done = [e for e in store.events(sid, 0, "C1") if e["kind"] == "review_done"]
    assert done[-1]["data"]["verdict"] == "APPROVE"


def test_approve_pass_refuses_a_case_with_no_review_waiting(tmp_path):
    sid = _session(tmp_path)
    _done(sid, "C2", CLEAN)
    args = argparse.Namespace(session=sid, case="C2", reason=None)
    with pytest.raises(OqaError):
        session_cmds._approve_pass(args)


def test_reject_clears_the_review_and_a_new_pass_owes_a_new_one(tmp_path, capsys):
    sid = _session(tmp_path)
    _done(sid, "C1", FLAGGED)
    assert cli.main(["session", "reject-pass", "--session", sid, "--case", "C1", "--reason", "tautology"]) == 0
    capsys.readouterr()
    assert store.case(sid, "C1")["status"] == "QUEUED"
    assert runlog.pending_reviews(sid) == {}                  # the case runs again, nothing to review yet
    assert [e["data"]["verdict"] for e in store.events(sid, 0, "C1") if e["kind"] == "review_done"] == ["REJECT"]

    _done(sid, "C1", FLAGGED)                                 # the rerun passes with the flag again
    assert runlog.pending_reviews(sid) == {"C1": ["uses_free(1)"]}


def test_watch_reports_the_review_and_names_the_next_commands():
    text = session_cmds.WATCHED["review_required"]
    assert "oqa-reviewer" in text and "approve-pass" in text and "reject-pass" in text


def test_run_session_waits_for_the_review_before_it_reports(tmp_path, monkeypatch):
    sid = _session(tmp_path)
    store.set_phase(sid, "RUN")
    _done(sid, "C1", FLAGGED)
    _done(sid, "C2", CLEAN)
    monkeypatch.setattr(analyze, "require_confirmed", lambda s: store.session(s))
    monkeypatch.setattr(replay, "start", lambda *a, **k: None)
    monkeypatch.setattr(flow, "_replay_queue", queue.Queue())        # other tests leave unfinished items in the global one
    flow._stop.clear()
    reports = []
    monkeypatch.setattr(report, "write", lambda s: reports.append(s))

    runner = threading.Thread(target=flow.run_session, args=(sid,), daemon=True)
    runner.start()
    time.sleep(2.5)
    assert store.session(sid)["phase"] == "RUN" and not reports      # waiting for the reviewer
    assert runner.is_alive()

    runlog.settle_review(sid, "C1", "APPROVE", "ok")
    runner.join(timeout=10)
    assert not runner.is_alive()
    assert reports == [sid] and store.session(sid)["phase"] == "DONE"
