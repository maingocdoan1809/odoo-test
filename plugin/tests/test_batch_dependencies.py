from types import SimpleNamespace

import pytest

from oqa import store
from oqa.run import batch, dependencies, repair
from oqa.ui.data import Data


PREVIOUS = "Đã hoàn tất bước trước"
CHAIN = ("draft", "lookup", "modify", "remove")


def raw_case(cid, precondition="", sheet="Sheet"):
    return {"id": cid, "sheet": sheet, "precondition": precondition}


def script(folder, cid, label, method="key"):
    target = folder / f"{cid}.py"
    target.write_text(f"def test(o, data):\n    return data.{method}({label!r})\n", encoding="utf-8")
    return target


def test_25_chains_never_cross_worker_boundaries(tmp_path):
    cases = []
    for index in range(25):
        for step, verb in enumerate(CHAIN):
            cid = f"{verb}-{index}"
            cases.append({"id": cid, "raw": raw_case(cid, PREVIOUS if step else "")})
            script(tmp_path, cid, f"order-{index}", "uniq" if step == 1 else "key")
    links = dependencies.plan(cases, lambda c: tmp_path / f"{c['id']}.py")
    lanes = dependencies.lanes(cases, links, 4, "admin")
    assert sorted(map(len, lanes)) == [24, 24, 24, 28]
    for index in range(25):
        ids = [f"{verb}-{index}" for verb in CHAIN]
        lane, = [[c["id"] for c in lane] for lane in lanes if any(c["id"] == ids[0] for c in lane)]
        assert [cid for cid in lane if cid in ids] == ids


def test_labels_are_explicit_and_sheet_local(tmp_path):
    cases = []
    for cid, precondition, sheet in [
        ("root", "", "Sales"), ("independent", "", "Sales"),
        ("dependent", "The previous case has been completed", "Sales"), ("other-sheet", PREVIOUS, "Stock"),
    ]:
        cases.append({"id": cid, "raw": raw_case(cid, precondition, sheet)})
        script(tmp_path, cid, "same label")
    links = dependencies.plan(cases, lambda c: tmp_path / f"{c['id']}.py")
    assert "root" not in links
    assert links["dependent"].previous == "independent"
    assert links["other-sheet"].unresolved
    assert links["dependent"].labels == {"same label"}


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    store.init()
    sid = store.new_session("w", "workbook.xlsx", {})
    store.add_cases(sid, [raw_case(cid, PREVIOUS if cid in CHAIN[1:] else "")
                          for cid in (*CHAIN, "independent")])
    for cid in (*CHAIN, "independent"):
        target = script(tmp_path, cid, "one order")
        if cid in {"draft", "independent"}:
            with target.open("a", encoding="utf-8") as f:
                f.write("    data.key('per-case fixture')\n")
        store.update_case(sid, cid, analysis={"profile": "admin", "steps": []}, selected=1)
    attempts = {}
    fail = set()

    class FakeLive:
        def __init__(self, *args, **kwargs):
            self._env = {"url": "http://unused"}
            self.page = SimpleNamespace(goto=lambda *args, **kwargs: None)
            self.rpc = object()

        def bind_case(self, cid, plan, out):
            self.o = SimpleNamespace()
            self.data = Data(self.o, case=cid, run_id="browser")
            self.cid = cid

        def run(self, source):
            attempts[self.cid] = (self, self.data.key("one order"), self.data.key("per-case fixture"))
            return {"verdict": "FAIL" if self.cid in fail else "PASS", "steps": []}

        def close(self):
            pass

    monkeypatch.setattr(batch, "Live", FakeLive)
    monkeypatch.setattr(batch, "rpc_for", lambda *args: None)
    monkeypatch.setattr(batch, "precheck", lambda *args: (None, []))
    monkeypatch.setattr(batch.gates, "lang_block", lambda *args: None)
    monkeypatch.setattr(batch, "environment", lambda rpc: ({}, []))
    monkeypatch.setattr(batch.report, "write", lambda sid: None)

    def run(**kwargs):
        return batch.run_session(sid, scripts=str(tmp_path), parallel=4, out=None, **kwargs)

    return sid, run, attempts, fail


def test_runner_shares_only_chain_labels_and_resumes_prior_pass(scenario):
    sid, run, attempts, _ = scenario
    run(ids=["draft"])
    run()
    assert list(cid for cid in attempts if cid in CHAIN) == list(CHAIN)
    assert len({attempts[cid][1] for cid in CHAIN}) == 1
    assert attempts["independent"][1] != attempts["draft"][1]
    assert len({entry[2] for entry in attempts.values()}) == 5
    assert len({attempts[cid][0] for cid in CHAIN[1:]}) == 1
    assert all(store.case(sid, cid)["verdict"] == "PASS" for cid in CHAIN)


def test_runner_blocks_after_failed_case_and_leaves_other_cases_runnable(scenario):
    sid, run, attempts, fail = scenario
    fail.add("lookup")
    result = run()
    assert set(attempts) == {"draft", "lookup", "independent"}
    assert result["modify"]["dependency"] == "lookup"
    assert result["remove"]["dependency"] == "modify"
    assert result["modify"]["error_class"] == result["remove"]["error_class"] == "DEPENDENCY"
    assert result["modify"]["verdict"] == result["remove"]["verdict"] == "BLOCKED"
    assert not repair.queue(sid)


def test_runner_does_not_use_previous_marker_from_other_environment(scenario):
    _, run, attempts, _ = scenario
    run(ids=["draft"])
    result = run(ids=["lookup"], env_name="other")
    assert set(attempts) == {"draft"}
    assert result["lookup"]["error_class"] == "DEPENDENCY"
