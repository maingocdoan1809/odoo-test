import hashlib
import tempfile
import types
from pathlib import Path

import openpyxl
from PIL import Image

from oqa import store
from oqa.run import batch


GOOD = 'def test(o, data):\n    with o.step(1, "Open"):\n        o.expect_visible(view="form")\n'
VACUOUS = 'def test(o, data):\n    with o.step(1, "Open"):\n        o.expect_field("name", matches=".*")\n'


class FakeLive:
    """One 'browser' for the whole group: counts how often it is opened and logs in."""
    opened = 0
    fail_at = None
    points = None
    free = False

    def __init__(self, ws, env, profile, out, **kw):
        FakeLive.opened += 1
        self._env = {"url": "http://x"}
        self.page = types.SimpleNamespace(goto=lambda *a, **k: None)
        self.o = types.SimpleNamespace(step_progress=None)
        self.step_progress = None
        self.closed = False
        self.rpc = types.SimpleNamespace(version=[19, 0], call=lambda *a, **k: [{"name": "base", "latest_version": "19.0.1"}])

    def bind_case(self, case, plan, out):
        self.case = case

    def run(self, script):
        fail = self.case == "C2" or FakeLive.fail_at == 2
        for n, status in ((1, "PASS"), (2, "FAIL" if fail else "PASS")):
            self.o.step_progress({"n": n, "status": "RUNNING"})
            self.o.step_progress({"n": n, "status": status, "evidence": [{"path": f"{self.case}-{n}.png"}] if n == 1 else [], "seconds": 0.1})
        shots = []
        for phase in ("before", "after"):
            png = Path(tempfile.mkdtemp()) / f"{self.case}-{phase}.png"
            Image.new("RGB", (4, 4)).save(png)
            shots.append({"path": str(png), "phase": phase, "caption": phase})
        return {"case": self.case, "verdict": "FAIL" if fail else "PASS", "error": "", **({"free": [{"action": "goto"}]} if FakeLive.free else {}), "steps": [
            {"n": 1, "status": "PASS", "evidence": shots, "points": (FakeLive.points or {}).get(1, [])}, {"n": 2, "status": "FAIL" if fail else "PASS", "evidence": shots[:1]}]}

    def close(self, **kw):
        self.closed = True


def _session(tmp_path, ids):
    store.init()
    wb = openpyxl.Workbook()
    wb.active.title = "Testcases"
    wb.active.append(["ID", "Title"])
    for n, i in enumerate(ids, 2):
        wb.active.append([i, f"title {i}"])
    wb.save(tmp_path / "wb.xlsx")
    sid = store.new_session("w", str(tmp_path / "wb.xlsx"), {})
    store.add_cases(sid, [{"id": i, "sheet": "Testcases", "row": n, "rows": [n], "title": f"title {i}", "steps": "", "expected": ""}
                          for n, i in enumerate(ids, 2)])
    for i in ids:
        script = tmp_path / f"{i}.py"
        script.write_text(GOOD, encoding="utf-8", newline="\n")
        store.update_case(sid, i, analysis={"profile": "admin", "steps": [{"n": 1}, {"n": 2}]}, selected=1)
    return sid


def test_one_browser_per_group_and_each_case_keeps_its_own_result(tmp_path, monkeypatch):
    FakeLive.opened = 0
    monkeypatch.setattr(batch, "Live", FakeLive)
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    sid = _session(tmp_path, ["C1", "C2", "C3"])
    results = batch.run_session(sid, scripts=str(tmp_path), out=None)
    assert FakeLive.opened == 1
    assert {k: v["verdict"] for k, v in results.items()} == {"C1": "PASS", "C2": "FAIL", "C3": "PASS"}
    assert store.case(sid, "C2")["verdict"] == "FAIL" and store.case(sid, "C3")["verdict"] == "PASS"


def test_steps_reach_the_event_log_as_they_finish(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "Live", FakeLive)
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    sid = _session(tmp_path, ["C1"])
    batch.run_session(sid, scripts=str(tmp_path), out=None)
    kinds = [(e["kind"], e["data"].get("step")) for e in store.events(sid, 0, "C1") if e["kind"].startswith("step_")]
    assert kinds == [("step_started", 1), ("step_finished", 1), ("step_started", 2), ("step_finished", 2)]


def test_missing_evidence_is_reported_per_step(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "Live", FakeLive)
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    sid = _session(tmp_path, ["C1"])
    batch.run_session(sid, scripts=str(tmp_path), out=None)
    assert batch.evidence_gaps(sid) == {"C1": [2]}      # step 2 has a picture before the step but none after


def test_case_without_script_is_blocked_not_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "Live", FakeLive)
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    sid = _session(tmp_path, ["C1"])
    results = batch.run_session(sid, scripts=str(tmp_path / "nowhere"), out=None)
    assert results["C1"]["verdict"] == "BLOCKED"


def test_a_failing_report_keeps_the_results_and_leaves_the_session_in_report(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "Live", FakeLive)

    def broken(sid):
        raise KeyError("sheet")
    monkeypatch.setattr(batch.report, "write", broken)
    sid = _session(tmp_path, ["C1", "C2"])
    batch.run_session(sid, scripts=str(tmp_path), out=None)
    assert store.session(sid)["phase"] == "RUN"           # C2 FAILED: the session waits for someone to judge it
    batch.settle_triage(sid, "C2", "product", "screen differs from the approved text", "testcase row 3")
    batch.finish_if_ready(sid)
    assert store.session(sid)["phase"] == "REPORT"
    assert [store.case(sid, i)["verdict"] for i in ("C1", "C2")] == ["PASS", "FAIL"]
    assert any(e["kind"] == "report_failed" for e in store.events(sid))
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    assert batch.write_report(sid) and store.session(sid)["phase"] == "DONE"


def test_the_real_report_is_written_from_the_stored_results(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "Live", FakeLive)
    sid = _session(tmp_path, ["C1"])
    batch.run_session(sid, scripts=str(tmp_path), out=None)
    assert store.session(sid)["phase"] == "DONE"
    assert batch.summary(sid)["counts"] == {"PASS": 1}
    assert not [e for e in store.events(sid) if e["kind"] == "report_failed"]


def test_a_script_that_breaks_the_rules_runs_with_warnings_and_only_a_script_that_cannot_run_is_blocked(tmp_path, monkeypatch):
    FakeLive.opened = 0
    monkeypatch.setattr(batch, "Live", FakeLive)
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    sid = _session(tmp_path, ["C1", "C3"])
    (tmp_path / "C1.py").write_text(VACUOUS, encoding="utf-8")
    (tmp_path / "C3.py").write_text("def test(o, data:\n", encoding="utf-8")
    results = batch.run_session(sid, scripts=str(tmp_path), out=None)
    assert results["C1"]["verdict"] == "PASS"                                   # it ran: the AI decides how to write the script
    assert any("vacuous assertion" in w["text"] for w in results["C1"]["warnings"])
    assert results["C3"]["verdict"] == "BLOCKED" and results["C3"]["error_class"] == "SCRIPT"
    assert FakeLive.opened == 1


def test_every_attempt_keeps_its_own_script_and_the_environment_it_ran_on(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "Live", FakeLive)
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    sid = _session(tmp_path, ["C1"])
    first = batch.run_session(sid, scripts=str(tmp_path), out=None)["C1"]
    kept = Path(store.case(sid, "C1")["script"])
    assert kept.read_text(encoding="utf-8") == GOOD and kept != tmp_path / "C1.py"
    assert first["script_sha256"] == hashlib.sha256(GOOD.encode()).hexdigest()
    assert first["environment"]["odoo"] == "19.0" and first["environment"]["modules"] == 1
    (tmp_path / "C1.py").write_text(GOOD + "# edited\n", encoding="utf-8")
    store.update_case(sid, "C1", status="QUEUED", verdict=None)
    second = batch.run_session(sid, scripts=str(tmp_path), out=None)["C1"]
    assert second["script_sha256"] != first["script_sha256"]
    assert kept.read_text(encoding="utf-8") == GOOD                              # the first attempt's script is untouched


def test_preflight_findings_are_warnings_next_to_the_result(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "Live", FakeLive)
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    monkeypatch.setattr(batch.workspace, "load", lambda ws: {})
    monkeypatch.setattr(batch, "rpc_for", lambda *a, **k: object())
    sid = _session(tmp_path, ["C1", "C3"])
    seen = []

    def fake(source, screen_of, rpc, intent=None):
        seen.append(intent)
        return ("field 'x' is not in the view (needs group g)", "group", []) if len(seen) == 1 else ("", None, [])
    monkeypatch.setattr(batch.preflight, "check", fake)
    results = batch.run_session(sid, scripts=str(tmp_path), out=None)
    assert results["C1"]["verdict"] == "PASS" and results["C1"]["warnings"] == [{"kind": "preflight", "text": "field 'x' is not in the view (needs group g)"}]
    assert results["C3"]["warnings"] == [] and len(seen) == 2


def test_every_expected_point_is_listed_and_an_unchecked_one_holds_the_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "Live", FakeLive)
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    sid = _session(tmp_path, ["C3"])
    store.update_case(sid, "C3", analysis={"profile": "admin", "steps": [
        {"n": 1, "action": "a", "expected": "1. Hiển thị 4 件\n   - CS1\n2. Số màu đỏ\n3. Đơn vị 件 màu đen"}]})
    FakeLive.points = {1: [{"k": 1, "text": "x", "checks": ["4 件"]}, {"k": 2, "text": "y", "checks": ["red"]}]}
    res = batch.run_session(sid, scripts=str(tmp_path), out=None)["C3"]
    FakeLive.points = None
    status = res["steps"][0]["point_status"]
    assert [(p["k"], p["covered"]) for p in status] == [(1, True), (2, True), (3, False)]
    assert status[0]["text"].startswith("Hiển thị 4 件") and "CS1" in status[0]["text"]       # a sub-bullet stays with its point
    assert res["uncovered_points"] == {1: [3]} and res["review_flags"] == ["uncovered_points(1)"]
    assert set(batch.pending_reviews(sid)) == {"C3"}


def test_split_points_keeps_a_text_without_numbers_as_one_point():
    assert batch.split_points("Hiển thị đúng") == ["Hiển thị đúng"] and batch.split_points("") == []


def test_stop_is_scoped_per_session(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    sid_a = _session(tmp_path / "a", ["C1"])
    sid_b = _session(tmp_path / "b", ["C1"])
    batch._stop_event(sid_a).clear()
    batch._stop_event(sid_b).clear()
    batch.stop(sid_a)
    assert batch._stop_event(sid_a).is_set() is True
    assert batch._stop_event(sid_b).is_set() is False


def test_stop_does_not_kill_another_sessions_replay(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from oqa import runner

    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    sid_a = _session(tmp_path / "a", ["C1"])
    sid_b = _session(tmp_path / "b", ["C1"])
    process = Mock()
    monkeypatch.setattr(runner, "_launch_case", lambda *a, **k: process)
    kill = Mock()
    monkeypatch.setattr(runner.paths, "kill_tree", kill)
    kills_after_first_stop = []

    def communicate(timeout):
        batch.stop(sid_a)
        kills_after_first_stop.append(kill.call_count)
        batch.stop(sid_b)
        return "", ""

    process.communicate.side_effect = communicate
    runner._run_subprocess(store.session(sid_b), store.case(sid_b, "C1"), "script", tmp_path, "run")
    assert kills_after_first_stop == [0]
    kill.assert_called_once_with(process)

