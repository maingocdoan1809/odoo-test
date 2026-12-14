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
        fail = self.case == "C2"
        for n, status in ((1, "PASS"), (2, "FAIL" if fail else "PASS")):
            self.o.step_progress({"n": n, "status": "RUNNING"})
            self.o.step_progress({"n": n, "status": status, "evidence": [{"path": f"{self.case}-{n}.png"}] if n == 1 else [], "seconds": 0.1})
        shots = []
        for phase in ("before", "after"):
            png = Path(tempfile.mkdtemp()) / f"{self.case}-{phase}.png"
            Image.new("RGB", (4, 4)).save(png)
            shots.append({"path": str(png), "phase": phase, "caption": phase})
        return {"case": self.case, "verdict": "FAIL" if fail else "PASS", "error": "", "steps": [
            {"n": 1, "status": "PASS", "evidence": shots}, {"n": 2, "status": "FAIL" if fail else "PASS", "evidence": shots[:1]}]}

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
        script.write_text(GOOD, encoding="utf-8")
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


def test_a_script_that_breaks_the_rules_is_blocked_before_any_browser_opens(tmp_path, monkeypatch):
    FakeLive.opened = 0
    monkeypatch.setattr(batch, "Live", FakeLive)
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    sid = _session(tmp_path, ["C1", "C3"])
    (tmp_path / "C1.py").write_text(VACUOUS, encoding="utf-8")
    results = batch.run_session(sid, scripts=str(tmp_path), out=None)
    assert results["C1"]["verdict"] == "BLOCKED" and results["C1"]["error_class"] == "SCRIPT"
    assert "vacuous assertion" in results["C1"]["error"]
    assert results["C3"]["verdict"] == "PASS" and FakeLive.opened == 1          # the other case still ran
    event = next(e for e in store.events(sid, 0, "C1") if e["kind"] == "precheck_failed")
    assert event["data"]["error_class"] == "SCRIPT"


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


def test_preflight_findings_block_the_case_with_their_class(tmp_path, monkeypatch):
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
    assert results["C1"]["verdict"] == "BLOCKED" and results["C1"]["error_class"] == "ENV" and results["C1"]["dependency"] == "group"
    assert results["C3"]["verdict"] == "PASS" and len(seen) == 2
