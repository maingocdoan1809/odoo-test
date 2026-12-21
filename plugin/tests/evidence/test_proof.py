import threading
from unittest.mock import MagicMock

import pytest

from oqa.run import batch, lint
from oqa.ui.data import Data
from oqa.ui.errors import ExpectFailed, ToolError
from oqa.ui.session import Odoo


def _odoo(tmp_path):
    page = MagicMock()
    page.screenshot.return_value = b"png"
    o = Odoo(page, MagicMock(), evidence_dir=tmp_path)
    o.compact_evidence = True
    o.ws, o.env_name = "ws", "main"
    return o


def _screen(o, texts, attrs=None):
    nodes = []
    for text in texts:
        node = MagicMock()
        node.is_visible.return_value = True
        node.inner_text.return_value = text
        node.get_attribute.side_effect = lambda name, attrs=attrs: (attrs or {}).get(name)
        nodes.append(node)
    root = MagicMock()
    root.locator.return_value.all.return_value = nodes
    o.control._root = lambda scope: root
    return root


def test_oracle_gives_the_value_and_marks_it_as_its_source(tmp_path):
    o = _odoo(tmp_path)
    o.rpc.call.return_value = 4
    with o.step(1, "kpi"):
        n = o.oracle("Open cases", lambda r: r.search_count("sn.task.sla", [("a", "=", 1)]), fmt="{} 件".format)
        _screen(o, ["4 件"])
        o.expect_dom("KPI 1", ".kpi", equals=n)
    check = o.log["steps"][0]["checks"][0]
    assert n == "4 件" and check["source"] == "oracle" and check["items"] == ["4件"]
    assert o.log["oracle"] == [{"label": "Open cases", "value": "4 件", "step": 1}]


def test_a_typed_value_is_a_literal(tmp_path):
    o = _odoo(tmp_path)
    _screen(o, ["4 件"])
    with o.step(1, "kpi"):
        o.expect_dom("KPI 1", ".kpi", equals="4 件")
    assert o.log["steps"][0]["checks"][0]["source"] == "literal"


def test_oracle_cannot_write(tmp_path):
    o = _odoo(tmp_path)
    with pytest.raises(ToolError, match="would change data"):
        o.oracle("x", lambda r: r.call("res.partner", "unlink", [1]))


def test_expect_dom_fails_with_what_the_screen_showed(tmp_path):
    o = _odoo(tmp_path)
    _screen(o, ["11 件"])
    with pytest.raises(ExpectFailed, match="11件"), o.step(1, "kpi"):
        o.expect_dom("KPI 1", ".kpi", equals="4 件")


def test_expect_dom_count_contains_and_attribute(tmp_path):
    o = _odoo(tmp_path)
    _screen(o, ["a", "b"], {"class": "btn-primary"})
    with o.step(1, "x"):
        o.expect_dom("two nodes", ".n", count=2)
        o.expect_dom("text", ".n", contains="b")
        o.expect_dom("class", ".n", equals=["btn-primary", "btn-primary"], attr="class")
    with pytest.raises(ToolError, match="exactly one"):
        o.expect_dom("x", ".n")


def test_exclusive_cases_run_one_after_another(tmp_path, monkeypatch):
    from oqa.ui import proof

    contenders = threading.Barrier(4, timeout=5)
    lock = threading.RLock()
    inside, overlap = [], []

    class ContendedLock:
        def __enter__(self):
            contenders.wait()
            lock.acquire()

        def __exit__(self, *_):
            lock.release()

    monkeypatch.setitem(proof._LOCKS, ("ws", "rule:d0067"), ContendedLock())

    def case():
        o = _odoo(tmp_path)
        with o.exclusive("rule:d0067"):
            inside.append(1)
            overlap.append(len(inside) > 1)
            inside.pop()

    threads = [threading.Thread(target=case) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert overlap == [False] * 4


def test_a_global_write_without_the_lock_is_noted(tmp_path):
    o = _odoo(tmp_path)
    o.rpc.call.return_value = [1]
    data = Data(o, case="c")
    o.in_setup = True
    data._guard("ir.rule", "write", [1])
    with o.exclusive("rule"):
        data._guard("ir.rule", "write", [2])
    notes = [n for w in o.log["write_notes"] for n in w["notes"]]
    assert notes.count("global_unlocked") == 1


def test_shared_fixture_is_built_once(tmp_path):
    built = []
    first, second = _odoo(tmp_path), _odoo(tmp_path)
    for o in (first, second):
        o.in_setup = True
        o.data = MagicMock()
    one = first.shared("groups-test", lambda data: built.append(1) or {"g1": 7})
    two = second.shared("groups-test", lambda data: built.append(1) or {"g1": 8})
    assert one == two == {"g1": 7} and built == [1]
    second.in_setup = False
    with pytest.raises(ToolError, match="inside"):
        second.shared("x", lambda data: 1)


def test_shared_fixture_is_isolated_by_run_scope_and_reset(tmp_path):
    from oqa.ui import proof

    a, b = _odoo(tmp_path), _odoo(tmp_path)
    for o, scope in ((a, "run-1"), (b, "run-2")):
        o.in_setup = True
        o.data = MagicMock()
        o.shared_scope = scope
    assert a.shared("same-key", lambda data: {"v": 1}) == {"v": 1}
    assert b.shared("same-key", lambda data: {"v": 2}) == {"v": 2}
    proof.reset_shared("run-1")
    assert a.shared("same-key", lambda data: {"v": 3}) == {"v": 3}
    assert b.shared("same-key", lambda data: {"v": 99}) == {"v": 2}
    proof.reset_shared("run-2")


def _case(expected, points=()):
    return {"analysis": {"steps": [{"n": 1, "expected": expected, "points": list(points)}]}, "raw": {}}


def test_a_typed_number_that_is_not_in_the_testcase_holds_the_pass():
    res = {"verdict": "PASS", "steps": [{"n": 1, "status": "PASS", "checks": [
        {"detail": "a", "source": "literal", "items": ["4件"]}, {"detail": "b", "source": "literal", "items": ["302件"]},
        {"detail": "c", "source": "oracle", "items": ["9件"]}]}]}
    out = batch.unsourced_expected(_case("1. Open Cases = 4 件"), res)
    assert out == {1: ["302件"]}
    res["unsourced_expected"] = out
    assert "unsourced_expected(1)" in batch.review_flags(res)


def test_review_flags_name_global_writes_and_lint_warnings():
    res = {"verdict": "PASS", "steps": [], "write_notes": [{"model": "ir.rule", "op": "write", "notes": ["global_unlocked"]}],
           "warnings": [{"kind": "lint", "text": "x"}, {"kind": "preflight", "text": "y"}]}
    assert batch.review_flags(res) == ["rpc_global_unlocked", "lint_warnings(1)"]


def test_shared_helpers_are_importable_and_copied(tmp_path, monkeypatch):
    common = tmp_path / "common"
    monkeypatch.setattr(batch, "session_dir", lambda sid: tmp_path)
    folder = tmp_path / "case"
    folder.mkdir()
    assert batch.use_shared("s", folder) is None
    (common / "shared.py").write_text("def twice(n):\n    return n * 2\n", encoding="utf-8")
    digest = batch.use_shared("s", folder)
    import shared
    assert shared.twice(2) == 4 and digest and (folder / "shared.py").is_file()


def test_lint_allows_shared_imports_and_flags_private_calls():
    source = "from shared import twice\n\ndef test(o, data):\n    with o.step(1, 'x'):\n        o._expect_view_value('a', 1, 1, [])\n"
    problems = lint.check(source)
    assert not any("Import" in p for p in problems)
    assert any("o._expect_view_value is private" in p for p in problems)
    assert lint.check_shared("import time\ndef f():\n    time.sleep(1)\n")
    assert not lint.check_shared("def f(o):\n    return o\n")
