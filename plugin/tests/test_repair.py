"""A BLOCKED case waits for a script edit and reruns only after one, at most MAX_REPAIRS times."""
import time

from oqa import store
from oqa.run import batch, repair
from tests.conftest import _session


def _block(sid, script, error="ToolError: No row opened", cls="UI", **extra):
    store.finish_case(sid, "C1", {"verdict": "BLOCKED", "error": error, "error_class": cls, "steps": [],
                                   "script_sha256": repair._sha(script), **extra}, str(script), time.time())


def test_blocked_case_waits_for_an_edit_then_reruns(tmp_path, monkeypatch):
    sid = _session(tmp_path)
    script = tmp_path / "C1.py"
    script.write_text("o.step(1)\n")
    store.update_case(sid, "C1", script=str(script))
    _block(sid, script, tool_gap={"call": "o.form.lines.add", "suggest": ["o.free('ui', ...)"]})
    [item] = repair.queue(sid)
    assert item["case"] == "C1" and item["edited"] is False and item["repairs_left"] == 2 and item["suggest"]
    assert batch.finish_if_ready(sid) is False                      # the session does not close over a repairable case
    ran = []
    monkeypatch.setattr(batch, "run_session", lambda sid, ids=None, **kw: ran.append(ids))
    assert repair.run(sid) == ([], ["C1"]) and not ran              # no edit, no rerun
    script.write_text("o.step(1)\no.free('ui', why='the table opens a dialog', op='click', name='Add')\n")
    assert repair.run(sid) == (["C1"], []) and ran == [{"C1"}]


def test_repairs_end_after_the_limit(tmp_path, monkeypatch):
    sid = _session(tmp_path)
    script = tmp_path / "C1.py"
    script.write_text("# v0\n")
    store.update_case(sid, "C1", script=str(script))
    _block(sid, script)

    def rerun_and_block_again(sid, ids=None, **kw):
        _block(sid, script, error="still blocked")
    monkeypatch.setattr(batch, "run_session", rerun_and_block_again)
    for n in range(repair.MAX_REPAIRS):
        assert repair.queue(sid)
        script.write_text(f"# edit {n + 1}\n")
        assert repair.run(sid)[0] == ["C1"]
    assert store.case(sid, "C1")["result"].get("repair_exhausted") is True
    assert repair.queue(sid) == []


def test_env_and_product_are_not_repaired_by_editing(tmp_path):
    sid = _session(tmp_path)
    script = tmp_path / "C1.py"
    script.write_text("x\n")
    _block(sid, script, cls="ENV")
    assert repair.queue(sid) == []


def test_missing_stored_sha_is_not_an_edit(tmp_path):
    sid = _session(tmp_path)
    script = tmp_path / "C1.py"
    script.write_text("x\n")
    store.update_case(sid, "C1", script=str(script))
    _block(sid, script)
    r = dict(store.case(sid, "C1")["result"]); r.pop("script_sha256"); store.update_case(sid, "C1", result=r)
    assert repair.queue(sid)[0]["edited"] is False


def test_crashed_rerun_gives_the_repair_back(tmp_path, monkeypatch):
    import pytest
    sid = _session(tmp_path)
    script = tmp_path / "C1.py"
    script.write_text("a\n")
    store.update_case(sid, "C1", script=str(script))
    _block(sid, script)
    script.write_text("b\n")

    def boom(*a, **k):
        raise RuntimeError("browser died")
    monkeypatch.setattr(batch, "run_session", boom)
    with pytest.raises(RuntimeError):
        repair.run(sid)
    assert store.case(sid, "C1")["verdict"] == "BLOCKED" and repair.queue(sid)[0]["repairs_left"] == 2


def test_giveup_closes_the_session_and_keeps_blocked(tmp_path, monkeypatch):
    sid = _session(tmp_path)
    script = tmp_path / "C1.py"
    script.write_text("a\n")
    store.update_case(sid, "C1", script=str(script))
    _block(sid, script)
    assert repair.queue(sid)
    done, _ = repair.give_up(sid)
    assert done == ["C1"] and repair.queue(sid) == []
    c = store.case(sid, "C1")
    assert c["verdict"] == "BLOCKED" and c["result"]["repair_given_up"] is True


def test_batch_records_script_sha_when_browser_start_fails(tmp_path, monkeypatch):
    from oqa import OqaError
    sid = _session(tmp_path)
    script = tmp_path / "C1.py"
    script.write_text('def test(o, data):\n    with o.step(1, "x"):\n        o.expect_visible(view="form")\n', encoding="utf-8")
    store.update_case(sid, "C1", script=str(script), analysis={"profile": "admin", "steps": [{"n": 1}]})

    class BoomLive:
        def __init__(self, *a, **k):
            raise OqaError("Cannot connect to Odoo")

    monkeypatch.setattr(batch, "Live", BoomLive)
    monkeypatch.setattr(batch.report, "write", lambda s: None)
    batch.run_session(sid, scripts=str(tmp_path), out=None)
    [item] = repair.queue(sid, scripts=str(tmp_path))
    assert item["edited"] is False
    script.write_text('def test(o, data):\n    with o.step(1, "fixed"):\n        o.expect_visible(view="form")\n', encoding="utf-8")
    [item2] = repair.queue(sid, scripts=str(tmp_path))
    assert item2["edited"] is True

