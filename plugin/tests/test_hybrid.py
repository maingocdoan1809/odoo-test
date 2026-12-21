from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
from threading import Event, Thread
from unittest.mock import Mock

import pytest

from oqa.daemon.server import Owner, validate as request
from oqa.hybrid import validate
from oqa.hybrid.journal import Journal, Blocked
from oqa.hybrid.runner import Runner, LocatorError, last, fence
from tests.forms.test_form_browser import page, odoo


def recipe():
    target = {"model": "sale.order", "view": "form"}
    args = {"name": "name", "equals": {"ref": "C2"}}
    return {"binding": {"db": "local"}, "commands": [
        dict(id="C1", step=1, op="save", target=dict(target, id=91, marker={"field":"client_order_ref", "value":"{attempt}.C1"}, post={"name":"Q"}, action_xmlid="sale.action")),
        dict(id="C2", step=1, op="read", record="C1", args={"field": "name"}, target=target),
        dict(id="C3", step=1, op="expect.field", record="C1", args=args, point="row1", target=target)],
        "expected": {"row1": ["expect.field", args]}}


class UI:
    instance = "live"
    missing = None
    lost = False
    unknown = False
    mismatch = False
    proof = "image"
    fail = False
    sent = 0
    effects = 0

    def verify(self, state, cmd):
        if cmd.get("locator") == "other":
            raise Blocked("Wrong target")
        if self.missing == cmd["id"] and cmd.get("locator") != "same":
            raise LocatorError("Missing")
        if self.lost:
            raise Blocked("Lost")

    def perform(self, state, cmd, control):
        if cmd["op"] == "save":
            self.sent += 1
            self.effects += 1
            if self.fail:
                raise TimeoutError()
            return {"value": 91}
        assert cmd["target"]["id"] == 91
        if cmd["op"] == "read":
            return {"value": "Q"}
        assert cmd["args"]["equals"] == "Q"
        return {"actual": "X" if self.mismatch else "Q", "mismatch": self.mismatch, "proof": self.proof}

    def restore(self, s, cmd):
        return not self.lost

    def reconcile(self, s, cmd):
        return None if self.unknown else {"value": 91, "proof": "image", "effects": 1}


@pytest.fixture
def run(tmp_path):
    return Runner(Journal(tmp_path, "scope"), UI())


@pytest.mark.parametrize("bad", [{"id": "C1"}, {"op": "data.create"}, {"record": "C3"},
                                 {"args": {"field": {"ref": "C1"}}}, {"step": 4}])
def test_preflight(run, bad):
    p = recipe()
    p["commands"][1].update(bad)
    with pytest.raises(ValueError):
        run.start(p, "A")
    assert not run.ui.sent


def test_missing_point():
    p = recipe()
    with pytest.raises(ValueError):
        validate(p["commands"][:-1], p["expected"])


@pytest.mark.parametrize("missing", ["C1", "C2"])
def test_patch_and_regression(run, missing):
    run.ui.missing = missing
    s = run.run(run.start(recipe(), "A"))
    assert s["status"] == "PAUSED"
    new = run.patch(fence(s), {"locator": "same"})
    with pytest.raises(Blocked):
        run.patch(fence(s), {"locator": "same"})
    done = run.run(new)
    assert done["status"] == "PASS" and run.ui.sent == 1
    assert done["attempt"] == "A" and done["revision"] == 2
    assert run.run(run.start(dict(recipe(), commands=done["commands"]), "B", True))["status"] == "PASS"
    assert run.ui.effects == 2


@pytest.mark.parametrize("bad", [{"locator": "other"}, {"expected": "other"}, {"role": "admin"},
                                 {"op": "save"}, {"prefix": []}, {"proof": "fake"}, None])
def test_refuse(run, bad):
    run.ui.missing = "C1"
    s = run.run(run.start(recipe(), "A"))
    for _ in range(2):
        s = run.patch(fence(s), bad)
    assert s["status"] == "BLOCKED" and s["cursor"] == 0 and s["revision"] == 1
    assert not run.ui.sent


def test_moved_target(run):
    run.ui.missing = "C1"
    s = run.run(run.start(recipe(), "A"))
    s = run.patch(fence(s), {"locator": "same"})
    run.ui.lost = True
    assert run.run(s)["status"] == "BLOCKED"
    assert not run.ui.sent


@pytest.mark.parametrize("unknown", [True, False])
def test_ack(run, unknown):
    run.ui.fail = True
    run.ui.unknown = unknown
    s = run.run(run.start(recipe(), "A"))
    assert s["status"] == "UNKNOWN"
    s = run.run(run.resume(fence(s)))
    assert s["status"] == ("BLOCKED" if unknown else "PASS")
    if unknown:
        with pytest.raises(Blocked):
            run.start(recipe(), "B")
    assert run.ui.sent == run.ui.effects == 1


@pytest.mark.parametrize("proof,mismatch,status", [(None, False, "BLOCKED"), ("shot", True, "FAIL")])
def test_proof(run, proof, mismatch, status):
    run.ui.proof, run.ui.mismatch = proof, mismatch
    assert run.run(run.start(recipe(), "A"))["status"] == status


def test_old_owner(run):
    old = run.start(recipe(), "A")
    new = run.resume(fence(old))
    with pytest.raises(Blocked):
        run.advance(fence(old))
    assert not run.ui.sent
    assert run.run(new)["status"] == "PASS"
    assert run.ui.sent == 1


def test_late(run, monkeypatch):
    accept = run.accept
    monkeypatch.setattr(run, "accept", lambda token, result: token)
    token = run.advance(fence(run.start(recipe(), "A")))
    new = run.resume(token)
    assert new["cursor"] == 1
    with pytest.raises(Blocked):
        accept(token, {"value": 42})
    with run.journal.locked() as log:
        assert last(log) == new and log.events[-1]["event"] == "late"
    monkeypatch.setattr(run, "accept", accept)
    assert new["outputs"] == {"C1": 91}
    completed = run.run(new)
    assert completed["status"] == "PASS" and completed["outputs"]["C2"] == "Q"
    with run.journal.locked() as log:
        checkpoints = [e for e in log.events if e.get("completed") == "C1"]
        assert len(checkpoints) == 1
        assert checkpoints[0]["state"]["owner"] == new["owner"] != token["owner"]
        assert sum(e["event"] == "dispatch" and e["state"]["command"] == "C1" for e in log.events) == 1
    assert run.ui.effects == run.ui.sent == 1


@pytest.mark.parametrize("checkpoint", [False, True])
def test_torn_subprocess(run, checkpoint, monkeypatch):
    from oqa.hybrid import journal
    s = run.start(recipe(), "A")
    original = journal.durable

    def interrupt(stream, data):
        if (b'"event":"checkpoint"' if checkpoint else b'"event":"intent"') in data:
            original(stream, data[:-8])
            raise OSError("interrupted")
        original(stream, data)

    monkeypatch.setattr(journal, "durable", interrupt)
    with pytest.raises(OSError):
        run.advance(fence(s))
    assert run.ui.sent == int(checkpoint)
    code = """from oqa.hybrid.journal import Journal
from oqa.hybrid.runner import last
import sys
with Journal(sys.argv[1], 'scope').locked() as log:
    assert log.events[-1]['event'] == 'torn'
    print(last(log)['status'])
"""
    out = subprocess.check_output([sys.executable, "-c", code, str(run.journal.path.parent)], text=True)
    assert out.strip() == ("SENT" if checkpoint else "READY")
    monkeypatch.undo()
    if checkpoint:
        with run.journal.locked() as log:
            token = fence(last(log))
        assert run.resume(token)["cursor"] == 1
        assert run.ui.sent == 1


def test_corruption(run):
    run.start(recipe(), "A")
    path = run.journal.path
    data = bytearray(path.read_bytes())
    data[50] ^= 1
    path.write_bytes(data)
    with pytest.raises(Blocked):
        run.start(recipe(), "B")


def test_owner_timeout():
    entered, release = Event(), Event()

    def handle(req):
        entered.set()
        release.wait(3)
        return {"ok": True}

    browsers = Mock(handle=Mock(side_effect=handle))
    owner = Owner(browsers, ttl=.05)
    worker = Thread(target=owner.run)
    req = request({"session": "A", "command": "save", "timeout_s": .3})
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(owner.submit, req)
        worker.start()
        assert entered.wait(1)
        assert owner.submit(dict(req, timeout_s=.03))["code"] == "TIMEOUT"
        assert future.result()["code"] == "WRITE_OUTCOME_UNKNOWN"
        release.set()
    worker.join(2)
    assert browsers.handle.call_count == 1

@pytest.mark.parametrize("fault", ["ok", "lost_ack", "late_commit", "unknown"])
def test_browser_owner_dispatch(tmp_path, monkeypatch, fault):
    from contextvars import Context
    from types import SimpleNamespace
    from oqa.daemon.browser import Browsers
    from oqa.hybrid import cli
    from oqa.hybrid.service import digest
    from oqa.hybrid.browser_ui import BrowserUI

    monkeypatch.setenv("OQA_DAEMON_DIR", str(tmp_path))
    page = Mock()
    page.is_closed.return_value = False
    page.evaluate.return_value = ["local", 4, 1]
    page.locator.return_value.count.return_value = 0
    o = Mock(page=page, log={"steps": []}, action_view_modes=[], default_view=None, ui_vocab=None)
    o.where.return_value = {"model": "sale.order", "view": "form", "id": 91}
    o.list.facets.return_value = []
    o.form.read.side_effect = lambda field, *a: live.draft + ".C1" if field == "client_order_ref" else "Q"
    committed = []
    allow_commit, waiting, finished = Event(), Event(), Event()

    def delayed_commit():
        waiting.set()
        if allow_commit.wait(10):
            committed.append({"id": 91})
            finished.set()

    def save(**kwargs):
        if fault == "late_commit":
            Thread(target=delayed_commit, daemon=True).start()
            assert waiting.wait(2)
        if fault in ("ok", "lost_ack"):
            committed.append({"id":91})
        page.locator.return_value.count.return_value = 0
        if fault != "ok":
            raise TimeoutError("No acknowledgement")
    o.form.save.side_effect = save
    o.rpc.search_read.side_effect = lambda *a, **k: list(committed)
    o.expect_field.return_value = "Q"
    o.step.return_value = __import__("contextlib").nullcontext()
    o.evidence_dir = tmp_path
    monkeypatch.setattr(BrowserUI, "proof", lambda self: "img")
    monkeypatch.setattr(BrowserUI, "location", lambda self: o.where())
    live = SimpleNamespace(o=o, instance="live", ws="w", profile="p", env="main",
                           binding=None, page=page, dispatcher=None, local=Context(), vocab=None, data=None)
    browsers = Browsers()
    browsers.browser = Mock()
    owner = Owner(browsers, ttl=1)
    thread = Thread(target=owner.run, daemon=True)
    thread.start()

    def send(row):
        if row["command"] == "open":
            browsers.sessions[row["session"]] = live
            live.draft = row["session"][7:]
        return owner.submit(request(row))

    monkeypatch.setattr(cli, "execute", send)
    p = recipe()
    p["binding"].update(uid=4, company=1, ws="w", profile="p", env="main")
    for cmd in p["commands"]:
        cmd["target"].update(model="sale.order", view="form")
    p["commands"][0]["target"]["id"] = 91
    control = lambda action, **kw: cli.control(p, digest(p), action, **kw)
    result = control("start")
    assert result["status"] == "PAUSED", result
    assert not o.form.save.called
    page.locator.return_value.count.return_value = 1
    page.locator.return_value.get_attribute.return_value = "Save"
    bad = control("patch", token=result["token"], patch={"locator": "Other"})
    assert bad["status"] == "PAUSED" and not o.form.save.called
    good = control("patch", token=bad["token"], patch={"locator": "Save"})
    if fault != "ok":
        assert good["status"] == "UNKNOWN" and good["effects"] == {"C1":"unknown"}
        with owner.condition:
            owner.ttl = 0
            owner.condition.notify()
        thread.join(2)
        assert not thread.is_alive()
        live.instance = "reopened"
        owner = Owner(browsers, ttl=1)
        thread = Thread(target=owner.run, daemon=True)
        thread.start()
        if fault == "late_commit":
            assert waiting.is_set() and not committed and o.form.save.call_count == 1
            allow_commit.set()
            assert finished.wait(2)
        good = control("resume", token=good["token"])
        if fault == "unknown":
            assert good["status"] == "BLOCKED" and good["token"]["cursor"] == 0
            with pytest.raises(Blocked):
                control("start")
            assert o.form.save.call_count == 1 and committed == []
            thread.join(2)
            return
    assert good["status"] == "PASS", good
    assert good["effects"] == {"C1":1} and len(committed) == 1
    o.form.save.assert_called_once_with(retry_obscured=False)
    assert control("events", after=good["events"][-1]["seq"])["events"] == []
    assert control("export")["results"] == good["results"]
    thread.join(2)


def test_interrupted_recovery(run):
    run.journal.path.with_suffix(".recovering").write_text("tail")
    with pytest.raises(Blocked):
        run.start(recipe(), "A")


def test_stopped(run):
    run.ui.missing = "C1"
    s = run.run(run.start(recipe(), "A"))
    assert run.stop(fence(s))["status"] == "STOPPED"
    with pytest.raises(Blocked):
        run.patch(fence(s), {"locator": "same"})
    assert run.ui.sent == 0


def test_lost_draft(run):
    s = run.start(recipe(), "A")
    run.ui.lost = True
    assert run.resume(fence(s))["status"] == "BLOCKED"
    assert not run.ui.sent


def test_regression_never_repairs(run):
    run.ui.missing = "C1"
    s = run.run(run.start(recipe(), "A", True))
    assert s["status"] == "BLOCKED" and s["repairs"] == 0


def test_stale_owner_two_threads(run):
    old = run.start(recipe(), "A")

    def resume():
        try:
            return run.run(run.resume(fence(old)))["status"]
        except Blocked:
            return "STALE"

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: resume(), range(2)))
    assert sorted(results) == ["PASS", "STALE"]
    assert run.ui.sent == run.ui.effects == 1

def test_python_script_legacy_execution(tmp_path):
    from contextlib import nullcontext
    from oqa.run.case import Live
    from oqa.ui.data import Data
    from oqa.ui.session import Odoo
    script = tmp_path / "loop.py"
    script.write_text("""def helper(i):
    return i * 2

def test(o, data):
    values = []
    with o.step(1, 'loop'):
        for i in range(3):
            values.append(helper(i))
""")
    case = Live.__new__(Live)
    case.o = Odoo.__new__(Odoo)
    case.o.log = {"steps": [], "rpc_writes": [], "observed": []}
    case.o.step, case.o.ui_vocab = lambda *a: nullcontext(), None
    case.data = Data(case.o, run_id="run")
    case.ns = {"o": case.o, "data": case.data}
    case.case, case.env_name, case.profile = "legacy", "main", "admin"
    case.runs, case.plan, case.started, case.out = 0, {}, 0, tmp_path
    assert case.run(script)["verdict"] == "PASS"
    assert case.ns["values"] == [0, 2, 4]


def test_failed_intent_never_dispatches(run, monkeypatch):
    s = run.start(recipe(), "A")
    monkeypatch.setattr("oqa.hybrid.journal.durable", Mock(side_effect=OSError()))
    with pytest.raises(OSError):
        run.advance(fence(s))
    assert run.ui.sent == run.ui.effects == 0


def test_retry_before_dispatch(run, monkeypatch):
    from oqa.hybrid.runner import emit
    state = run.start(recipe(), "A")
    for i in range(2):
        state["status"] = "INTENT"
        with run.journal.locked() as log:
            emit(log, state, "intent")
        state = run.resume(fence(state))
        assert state["status"] == ("READY" if not i else "BLOCKED")
    assert run.ui.sent == 0


def test_read_timeout(run):
    real = run.ui.perform
    reads = []
    def perform(s, c, ctrl):
        if c["op"] == "read":
            reads.append(1)
            if len(reads) == 1:
                raise TimeoutError()
        return real(s, c, ctrl)
    run.ui.perform = perform
    s = run.run(run.start(recipe(), "A"))
    assert s["status"] == "PASS" and len(reads) == 2 and run.ui.sent == 1


def test_no_output_after_commit(run):
    run.ui.perform = lambda *a: {"value": None}
    state = run.run(run.start(recipe(), "A"))
    assert state["status"] == "BLOCKED" and state["pending"]
    with pytest.raises(Blocked):
        run.start(recipe(), "B")


def test_stopped_pending(run):
    run.ui.fail = True
    s = run.run(run.start(recipe(), "A"))
    stopped = run.stop(fence(s))
    done = run.resume(fence(stopped))
    assert done["status"] == "STOPPED" and not done["pending"]
    assert run.ui.sent == 1


@pytest.mark.parametrize("effect", ["RECORD_FAILED", "WRITE_OUTCOME_UNKNOWN", "EVIDENCE_FAILED"])
def test_reconcile_after_error(run, effect):
    real = run.ui.perform
    def perform(s, c, ctrl):
        result = real(s, c, ctrl)
        return {"error": effect} if c["op"] == "save" else result
    run.ui.perform = perform
    s = run.run(run.start(recipe(), "A"))
    assert run.run(run.resume(fence(s)))["status"] == "PASS"
    assert run.ui.sent == run.ui.effects == 1


def test_menu_requires_correct_model():
    from oqa.cli_commands import Dispatcher
    from oqa.ui.errors import ToolError
    o = Mock(log={"steps": []})
    o.where.return_value = {"model": "wrong"}
    with pytest.raises(ToolError, match="Wrong destination"):
        Dispatcher(o, None)._invoke("menu", {"path": "Sales", "model": "sale.order"})


@pytest.mark.parametrize("inline", [False, True])
def test_new_view(inline):
    from oqa.ui.session import Odoo
    from oqa.cli_commands import Dispatcher
    o = Mock(log={"steps": []})
    class List:
        inline_set = Mock()
        inline_save = Mock()
        def _inline_rows(self):
            return [1] if inline else []
    o.list = List()
    o.scope.return_value = o.page
    o.visible.return_value = [Mock()]
    Odoo.new(o)
    selector = o._wait_view.call_args.args[0]
    assert ".o_form_view" in selector and ".o_selected_row" in selector
    d = Dispatcher(o, None)
    d._invoke("set", {"values": {"name": "test"}})
    d._invoke("save", {})
    assert o.list.inline_save.called == o.list.inline_set.called == inline
    assert o.form.save.called == o.form.set.called == (not inline)


@pytest.mark.parametrize("actual,verdict", [("Required name", "PASS"), ("Other", "FAIL")])
def test_negative_proof(run, actual, verdict):
    from oqa.hybrid.browser_ui import BrowserUI
    ui = BrowserUI(Mock())
    ui.location = lambda: {"model": "sale.order"}
    ui.dispatcher.execute.return_value = {"actual": actual, "ok": True, "evidence": ["refused.png"]}
    run.ui.perform = ui.perform
    args = {"expect_error": True}
    p = {"binding": {}, "commands": [dict(id="C1", step=1, op="save", args=args, point="P",
                                         target={"model": "sale.order", "id":91, "view":"form", "refusal": "Required name"})],
         "expected": {"P": ["save", args]}}
    assert run.run(run.start(p, "A"))["status"] == verdict

def test_two_concurrent_patches(run):
    run.ui.missing = "C1"
    state = run.run(run.start(recipe(), "A"))
    def submit(_):
        try:
            return run.patch(fence(state), {"locator": "same"})
        except Blocked:
            return None
    with ThreadPoolExecutor(2) as pool:
        accepted = [s for s in pool.map(submit, range(2)) if s]
    assert len(accepted) == 1
    assert run.run(accepted[0])["status"] == "PASS"
    assert run.ui.sent == 1


@pytest.mark.parametrize("index", range(6))
def test_wrong_context(index):
    from oqa.hybrid.browser_ui import BrowserUI
    live = Mock(profile="admin", ws="rtd", env="main")
    live.o.page.evaluate.return_value = ["d", 4, 1]
    b = dict(db="d", uid=4, company=1, profile="admin", ws="rtd", env="main")
    b[list(b)[index]] = "other"
    with pytest.raises(Blocked):
        BrowserUI(live).context({"binding": b})


@pytest.mark.parametrize("bad", ["role", "company", "id", "db", "data", "assertion", "code", "rpc"])
def test_patch_cannot_change_recipe(run, bad):
    run.ui.missing = "C1"
    s = run.run(run.start(recipe(), "A"))
    for _ in range(2):
        s = run.patch(fence(s), {bad: "changed"})
        assert s["revision"] == 1 and s["cursor"] == 0
    assert s["status"] == "BLOCKED" and not run.ui.sent


@pytest.mark.parametrize("op", ["click", "save"])
def test_real_adapter_wrong_control_before_dispatch(tmp_path, op):
    from oqa.hybrid.browser_ui import BrowserUI
    from oqa.cli_commands import Dispatcher
    live = Mock(instance="live")
    live.o.log = {"steps": []}
    live.dispatcher = Dispatcher(live.o, None)
    ui = BrowserUI(live)
    ui.context = lambda s: None
    ui.location = lambda: {"id": 4, "model": "sale.order", "view": "form"}
    root = live.o.page.locator.return_value
    candidates = root.locator.return_value if op == "click" else root
    candidates.count.return_value = 0
    p = recipe()
    c = p["commands"][0]
    c["target"].update(model="sale.order", id=4, view="form")
    if op == "click":
        c.update(op="click", args={"name": "send"})
        c["target"].update(action="send", type="object")
        p["commands"] = [c, dict(id="assert", step=1, op="expect.text", args={"text": "Draft"},
                                 point="state", target=c["target"])]
        p["expected"] = {"state": ["expect.text", {"text": "Draft"}]}
    runner = Runner(Journal(tmp_path, "ui"), ui)
    s = runner.run(runner.start(p, "A"))
    assert s["status"] == "PAUSED"
    if op == "click":
        node = root.get_by_role.return_value
        node.count.return_value = 1
        node.element_handle.return_value.get_attribute.side_effect = lambda k: "other" if k == "name" else "object"
    else:
        candidates.count.return_value = 1
        candidates.get_attribute.return_value = "Save"
        candidates.inner_text.return_value = "Save"
    result = runner.patch(fence(s), {"locator": "Other"})
    assert result["revision"] == 1 and result["cursor"] == 0
    assert not live.o.form.save.called
    with runner.journal.locked() as log:
        assert "Wrong" in log.events[-1]["reason"]
        assert not any(e["event"] == "dispatch" for e in log.events)


def test_no_autosave_on_navigation():
    from oqa.hybrid.browser_ui import BrowserUI
    ui = BrowserUI(Mock(instance="live"))
    ui.context = lambda s: None
    ui.location = lambda: {"model": "sale.order"}
    ui.o.page.locator.return_value.count.return_value = 1
    with pytest.raises(Blocked, match="auto-save"):
        ui.verify({"instance": "live"}, dict(op="open", args={}, target={"model": "sale.order"}))


@pytest.mark.parametrize("problem", ["missing", "mismatch", "wrong_id", "dialog", "wrong_model"])
def test_uncertain_commit_never_replays(run, problem):
    from oqa.hybrid.browser_ui import BrowserUI
    ui = BrowserUI(Mock(instance="live"))
    ui.context = lambda s: None
    ui.o.page.locator.return_value.count.return_value = 0
    ui.location = lambda: dict(id=None if problem == "missing" else 91,
                               model="wrong" if problem == "wrong_model" else "sale.order",
                               dialog=problem == "dialog")
    ui.o.form.read.return_value = "bad" if problem == "mismatch" else "ok"
    run.ui.reconcile = ui.reconcile
    run.ui.fail = True
    p = recipe()
    p["commands"][0]["target"] = dict(model="sale.order", view="form", id=92 if problem == "wrong_id" else 91,
                                     marker={"field": "name", "value": "{attempt}.C1"},
                                     action_xmlid="sale.action", post={"state": "ok"})
    s = run.run(run.start(p, "A"))
    assert run.resume(fence(s))["status"] == "BLOCKED"
    with pytest.raises(Blocked):
        run.start(p, "B")
    assert run.ui.sent == run.ui.effects == 1

@pytest.mark.parametrize("defect", ["preexisting", "duplicate", "post", "late", "ok"])
@pytest.mark.parametrize("operation", ["save", "autosave"])
def test_verified_effect_and_late_commit(run, defect, operation):
    from oqa.hybrid.browser_ui import BrowserUI
    adapter = BrowserUI(Mock(instance="live"))
    adapter.context = lambda s: None
    adapter.location = lambda: {"model":"sale.order", "view":"form", "id":91}
    adapter.proof = lambda: "proof"
    adapter.o.page.locator.return_value.count.return_value = 1
    adapter.o.form.read.side_effect = lambda field: "A.C1" if field == "client_order_ref" else (
        "wrong" if defect == "post" else "Q")
    committed = [{"id":91}] if defect == "preexisting" else []
    adapter.o.rpc.search_read.side_effect = lambda *a, **k: list(committed)
    def send(req):
        assert req["command"] == "save"
        adapter.o.page.locator.return_value.count.return_value = 0
        if defect != "late":
            committed.append({"id":91})
        if defect == "duplicate":
            committed.append({"id":92})
        return {"ok": True}
    adapter.dispatcher.execute.side_effect = send
    run.ui = adapter
    p = recipe()
    p["commands"][0]["op"] = operation
    s = run.advance(fence(run.start(p, "A")))
    if defect == "preexisting":
        assert s["status"] == "BLOCKED" and not adapter.dispatcher.execute.called
        return
    if defect != "ok":
        assert s["pending"] and s["cursor"] == 0
        s = run.resume(fence(s))
        assert s["status"] == "BLOCKED" and s["cursor"] == 0
        if defect == "late":
            committed.append({"id":91})
            s = run.resume(fence(s))
    if defect in ("late", "ok"):
        assert s["cursor"] == 1 and not s["pending"]
        assert s["results"][0]["result"]["effects"] == 1
    assert adapter.dispatcher.execute.call_count == 1


@pytest.mark.parametrize("op", ["line.add", "save", "set"])
def test_model_only_write_rejected(run, op):
    p = recipe()
    p["commands"][0].update(op=op, target={"model":"sale.order"}, args={
        "line.add":{"field":"order_line","values":{"name":"test"}},
        "save":{}, "set":{"values":{"name":"test"}}}[op])
    with pytest.raises(ValueError):
        run.start(p, "A")
    assert run.ui.sent == 0


def test_attempt_specific_reports_and_unknown_effects(tmp_path, monkeypatch):
    from oqa.hybrid.service import digest, journal
    from oqa.hybrid.cli import control
    monkeypatch.setenv("OQA_DAEMON_DIR", str(tmp_path))
    p = recipe()
    p["binding"].update(uid=4, company=1, ws="w", profile="p", env="main")
    runner = Runner(journal(p["binding"]), UI())
    real = runner.ui.perform
    def confirmed(s, c, ctrl):
        result = real(s, c, ctrl)
        if c["op"] == "save":
            result["effects"] = 1
        return result
    runner.ui.perform = confirmed
    runner.run(runner.start(p, "first"))
    runner.ui.fail = True
    runner.run(runner.start(p, "second"))
    def export(attempt):
        return control(p, digest(p), "export", token={"attempt":attempt})
    assert export("first")["effects"] == {"C1":1}
    assert export("first")["status"] == "PASS"
    assert export("second")["effects"] == {"C1":"unknown"}
    assert export("second")["status"] == "UNKNOWN"


def test_autosave_checkpoint_precedes_navigation_failure(run):
    p = recipe()
    p["commands"][0]["op"] = "autosave"
    p["commands"].insert(1, dict(id="Navigate", step=1, op="menu", args={"path":"Sales"},
                                 target={"model":"sale.order"}))
    def apply(state, cmd, ctrl):
        if cmd["op"] == "autosave":
            run.ui.sent += 1
            run.ui.effects += 1
            return {"value":91, "effects":1}
        raise TimeoutError()
    run.ui.perform = apply
    s = run.run(run.start(p, "A"))
    assert s["status"] == "UNKNOWN" and s["command"] == "Navigate"
    assert s["outputs"] == {"C1":91} and run.ui.sent == run.ui.effects == 1
    with run.journal.locked() as log:
        assert [e["completed"] for e in log.events if e["event"] == "checkpoint"] == ["C1"]


def test_line_commands_require_same_parent_and_single_field():
    p = recipe()
    target = {"model": "sale.order", "view": "form", "id": 91}
    p["commands"][:0] = [
        dict(id="Row", step=1, op="line.new", target=target,
             args={"field":"order_line", "control":"Add a product"}),
        dict(id="Product", step=1, op="line.input", target=dict(target),
             args={"field":"order_line", "line":"Row", "values":{"product_id":"Sample"}})]
    validate(p["commands"], p["expected"])
    p["commands"][1]["target"]["id"] = 92
    with pytest.raises(ValueError):
        validate(p["commands"], p["expected"])
    p["commands"][1]["target"]["id"] = 91
    p["commands"][1]["args"]["values"]["price_unit"] = 1
    with pytest.raises(ValueError):
        validate(p["commands"], p["expected"])


def test_embedded_line_rechecks_record_and_row(monkeypatch):
    from oqa.hybrid.browser_ui import BrowserUI
    ui = BrowserUI(Mock(instance="browser"))
    ui.context = lambda s: None
    loc = {"model":"sale.order", "view":"form", "id":92}
    ui.location = lambda: loc
    state = {"attempt":"A","instance":"browser"}
    cmd = dict(id="Row", op="line.new", target={"model":"sale.order","view":"form","id":91},
               args={"field":"order_line","control":"Add a product"})
    monkeypatch.setattr("oqa.ui.controls.matches_label", lambda link, name: True)
    button = Mock()
    ui.o.visible.return_value = [button]
    row = ui.o.form.lines._field.return_value.locator.return_value
    row.count.return_value = 0
    with pytest.raises(Blocked):
        ui.verify(state, cmd)
    assert not button.element_handle.called
    loc["id"] = 91
    control = ui.verify(state, cmd)
    row.count.return_value = 1
    ui.perform(state, cmd, control)
    assert button.element_handle.return_value.click.call_count == 1
    assert not ui.o.form.lines._fill.called
    cmd.update(id="Product", op="line.input", args={"field":"order_line","line":"Row","values":{"product_id":"Sample"}})
    row.get_attribute.return_value = "A.Other"
    with pytest.raises(Blocked):
        ui.verify(state, cmd)
    assert not ui.o.form.lines._fill.called
    row.get_attribute.return_value = "A.Row"
    ui.perform(state, cmd, ui.verify(state, cmd))
    assert ui.o.form.lines._fill.call_count == 1


@pytest.mark.parametrize("mode", ["confirmed", "unverified", "no_proof", "refusal"])
def test_refusal_effects(run, mode):
    from oqa.hybrid.service import report
    from oqa.hybrid.browser_ui import BrowserUI
    ui = BrowserUI(Mock(instance="live"))
    ui.context = lambda s: None
    ui.location = lambda: {"model":"sale.order", "view":"form", "id":91}
    ui.o.page.locator.return_value.count.return_value = 1
    ui.o.form.read.side_effect = lambda field: "A.C1" if field == "client_order_ref" else "Q"
    ui.o.rpc.search_read.side_effect = lambda *a, **k: [{"id":91}] if ui.dispatcher.execute.called else []
    ui.dispatcher.execute.return_value = ({"ok":True, "actual":"Required"} if mode == "refusal" else
                                          {"ok":False, "code":"ASSERTION_FAILED", "actual":"save succeeded"})
    ui.proof = lambda: None if mode == "no_proof" else "unexpected.png"
    run.ui = ui
    p = recipe()
    save = p["commands"][0]
    save.update(point="negative", args={"expect_error": True})
    save["target"]["refusal"] = "Required"
    if mode in ("unverified", "refusal"):
        del save["target"]["marker"]
    p.update(commands=[save], expected={"negative":["save", save["args"]]})
    s = run.run(run.start(p,"A"))
    assert s["status"] == {"no_proof":"BLOCKED","refusal":"PASS"}.get(mode,"FAIL")
    assert s["pending"] == (mode in ("no_proof","unverified"))
    with run.journal.locked() as log:
        assert report(s, log.events)["effects"] == {"C1":{"confirmed":1,"refusal":0}.get(mode,"unknown")}
    if s["pending"]:
        with pytest.raises(Blocked):
            run.start(p, "B")
    assert ui.dispatcher.execute.call_count == 1


def test_stopped_report_requires_proof(run):
    from oqa.hybrid.service import report
    run.ui.fail = True
    pending = run.run(run.start(recipe(), "A"))
    stopped = run.stop(fence(pending))
    run.ui.reconcile = lambda *a: {"value":91, "effects":1}
    waiting = run.resume(fence(stopped))
    assert waiting["status"] == "STOPPED" and waiting["pending"]
    run.ui.reconcile = lambda *a: {"value":91, "effects":1, "proof":"img"}
    done = run.resume(fence(waiting))
    assert done["status"] == "STOPPED" and not done["pending"]
    assert done["cursor"] == stopped["cursor"] == 0
    with run.journal.locked() as log:
        assert report(done, log.events)["effects"] == {"C1":1}
    assert run.ui.sent == 1


@pytest.mark.parametrize("switch", ["parent", "tag", "editor"])
def test_change_between_verify_and_fill(switch):
    from oqa.hybrid.browser_ui import BrowserUI
    ui = BrowserUI(Mock(instance="live"))
    ui.context = lambda s: None
    loc = {"model":"sale.order", "id":91, "view":"form"}
    ui.location = lambda: loc
    row = ui.o.form.lines._field.return_value.locator.return_value
    row.count.return_value = 1
    row.get_attribute.return_value = "A.Row"
    cmd = dict(id="Fill",op="line.input",target=dict(loc),
               args={"line":"Row", "field":"order_line","values":{"product_id":"Example"}})
    s = {"attempt":"A","instance":"live","cursor":1}
    handle = ui.verify(s, cmd)
    if switch == "parent":
        loc["id"] = 92
    elif switch == "tag":
        row.get_attribute.return_value = "A.Other"
    else:
        handle.evaluate.return_value = False
    with pytest.raises(Blocked):
        ui.perform(s, cmd, handle)
    assert not ui.o.form.lines._fill.called and s["cursor"] == 1


def test_durable_intent_resume_before_send(run):
    from oqa.hybrid.runner import emit
    s = run.start(recipe(), "A")
    with run.journal.locked() as log:
        s.update(status="INTENT", trial=1)
        emit(log, s, "intent")
    old = fence(s)
    replacement = Runner(run.journal, run.ui)
    ready = replacement.resume(old)
    with pytest.raises(Blocked):
        run.advance(old)
    assert replacement.run(ready)["status"] == "PASS"
    assert run.ui.sent == run.ui.effects == 1


def test_menu_rejects_wrong_model_before_following_step(run):
    from oqa.hybrid.browser_ui import BrowserUI
    ui = BrowserUI(Mock())
    ui.location = lambda: {"model":"account.move"}
    ui.dispatcher.execute.return_value = {"ok":True}
    ui.proof = lambda: "wrong-model.png"
    run.ui.perform = ui.perform
    p = recipe()
    p["commands"].insert(0, dict(id="Menu", step=1, op="menu", args={"path":"Sales"},
                                 target={"model":"sale.order"}))
    s = run.run(run.start(p, "A"))
    assert s["status"] == "BLOCKED" and s["cursor"] == 0 and not s["pending"]
    ui.dispatcher.execute.assert_called_once_with({"command":"menu","args":{"path":"Sales"}})


def test_two_accepted_repairs_exhaust_limit(run):
    run.ui.missing = "C1"
    s = run.run(run.start(recipe(), "A"))
    for i in (1,2):
        s = run.patch(fence(s), {"locator":"same"})
        assert s["revision"] == i + 1
        run.ui.verify = Mock(side_effect=LocatorError("unstable field"))
        s = run.run(s)
        del run.ui.verify
    assert s["status"] == "BLOCKED" and s["repairs"] == 2 and run.ui.sent == 0


def test_dropdown_menu_prioritizes_floating_leaf_over_same_name_parent():
    from oqa.ui.session import Odoo
    o = Mock()
    parent, child = Mock(), Mock()
    child.count.side_effect = [0,0,1,1]
    def locator(selector):
        result = Mock()
        result.filter.return_value = child if ".o-dropdown--menu" in selector else parent
        return result
    o.page.locator.side_effect = locator
    Odoo.menu(o, "Sales / Products / Products")
    assert [c.args[0] for c in o._click_target.call_args_list] == [parent.first, child.first]


@pytest.mark.parametrize("problem", ["Missing attempt marker on the edited record", "Unclassified UI response"])
def test_block_before_write_with_reason(run, problem):
    from oqa.hybrid.service import report
    from oqa.hybrid.browser_ui import BrowserUI

    adapter = BrowserUI(Mock(instance="live"))
    adapter.context = lambda s: None
    adapter.location = lambda: {"model": "sale.order", "view": "form", "id": 91}
    adapter.o.page.locator.return_value.count.return_value = 1
    adapter.o.rpc.search_read.return_value = []
    if problem.startswith("Missing"):
        adapter.o.form.read.return_value = ""
    else:
        adapter.o.form.read.side_effect = RuntimeError(problem)
    run.ui = adapter
    state = run.run(run.start(recipe(), "A"))
    with run.journal.locked() as log:
        exported = report(state, log.events)
        assert log.events[-1]["reason"] == problem
        assert not any(e["event"] == "dispatch" for e in log.events)
    assert exported["status"] == "BLOCKED" and exported["reason"] == problem
    adapter.dispatcher.execute.assert_not_called()


def test_repair_navigation_after_autosave(run):
    plan = recipe()
    plan["commands"][0]["op"] = "autosave"
    plan["commands"].insert(1, dict(id="Navigate", step=1, op="menu", args={"path":"Sales"},
                                    target={"model":"sale.order"}))
    original = run.ui.perform
    run.ui.missing = "Navigate"

    def apply(state, cmd, control):
        if cmd["op"] == "autosave":
            return original(state, dict(cmd, op="save"), control)
        if cmd["op"] == "menu":
            return {"location": {"model": "sale.order"}}
        return original(state, cmd, control)

    run.ui.perform = apply
    state = run.run(run.start(plan, "A"))
    assert state["status"] == "PAUSED" and state["outputs"] == {"C1": 91}
    state = run.run(run.patch(fence(state), {"locator": "same"}))
    assert state["status"] == "PASS" and run.ui.effects == run.ui.sent == 1



def test_marker_postcondition_is_bound_to_attempt_without_mutating_recipe():
    from oqa.hybrid.runner import current
    p = recipe()
    target = p["commands"][0]["target"]
    target["post"] = {"client_order_ref": "{attempt}.C1", "name": "Q"}
    state = dict(commands=p["commands"], outputs={}, attempt="B", cursor=0)
    resolved = current(state)["target"]
    assert resolved["post"] == {"client_order_ref": "B.C1", "name": "Q"}
    assert target["post"]["client_order_ref"] == "{attempt}.C1"


def test_menu_waits_for_controller_without_second_click():
    from oqa.cli_commands import Dispatcher
    o = Mock(log={"steps": []})
    o.where.side_effect = [{"model": "old"}, {"model": "sale.order"}]
    Dispatcher(o, None)._invoke("menu", {"path":"Sales", "model":"sale.order"})
    o.menu.assert_called_once_with("Sales")
    o.page.wait_for_function.assert_called_once()


@pytest.mark.parametrize("wrong", ["record", "button"])
def test_two_wrong_click_targets(run, wrong):
    from oqa.hybrid.browser_ui import BrowserUI
    from oqa.cli_commands import Dispatcher

    live = Mock(instance="live")
    live.o.log = {"steps": []}
    live.dispatcher = Dispatcher(live.o, None)
    ui = BrowserUI(live)
    run.ui = ui
    ui.context = lambda s: None
    location = dict(model="sale.order", view="form", id=91)
    ui.location = lambda: location.copy()
    target = dict(location, action="send", type="object")
    args = {"text": "Draft"}
    plan = dict(binding={"db": "local"}, expected={"state": ["expect.text", args]}, commands=[
        dict(id="Button", step=1, op="click", args={"name":"send"}, target=target),
        dict(id="Check", step=1, op="expect.text", args=args, target=target, point="state")])
    root = live.o.page.locator.return_value
    root.locator.return_value.count.return_value = 0
    state = run.run(run.start(plan, "A"))
    assert state["status"] == "PAUSED"
    candidate = root.get_by_role.return_value
    candidate.count.return_value = 1
    button = candidate.element_handle.return_value
    attrs = {"name": "send" if wrong == "record" else "cancel", "type": "object"}
    button.get_attribute.side_effect = attrs.get
    if wrong == "record":
        location["id"] = 92
    for status in ("PAUSED", "BLOCKED"):
        state = run.patch(fence(state), {"locator": "Send" if wrong == "record" else "Cancel"})
        assert (state["status"], state["revision"], state["cursor"]) == (status, 1, 0)
        assert not state["pending"] and not state["results"]
        with run.journal.locked() as log:
            event = log.events[-1]
            assert event["event"] == "rejected"
            assert event["reason"] == ("Wrong record" if wrong == "record" else "Wrong action or control type")
            assert not any(e["event"] == "dispatch" for e in log.events)
        button.click.assert_not_called()
        live.o.form.save.assert_not_called()


def test_advance_releases_journal_lock_while_perform_is_running(run):
    entered, release = Event(), Event()
    real_perform = run.ui.perform

    def slow_perform(state, cmd, control):
        entered.set()
        assert release.wait(5)
        return real_perform(state, cmd, control)

    run.ui.perform = slow_perform
    start = run.start(recipe(), "A")
    token = fence(start)
    result = []

    def worker():
        try:
            result.append(("ok", run.advance(token)))
        except Blocked as exc:
            result.append(("blocked", str(exc)))

    t = Thread(target=worker)
    t.start()
    assert entered.wait(2)
    # Journal lock must NOT be held during ui.perform(), so stop() succeeds immediately.
    with run.journal.locked() as log:
        dispatched = fence(last(log))
    assert dispatched["status"] == "SENT"
    stopped = run.stop(dispatched)
    assert stopped["status"] == "STOPPED" and stopped["pending"]
    release.set()
    t.join(5)
    assert result and result[0][0] == "blocked"
    with run.journal.locked() as log:
        assert log.events[-1]["event"] == "late"
        assert last(log)["status"] == "STOPPED" and last(log)["cursor"] == 0


def test_cli_stop_during_daemon_dispatch(monkeypatch, tmp_path):
    from oqa.hybrid import cli
    from oqa.hybrid.service import digest, journal

    monkeypatch.setenv("OQA_DAEMON_DIR", str(tmp_path))
    plan = recipe()
    plan["binding"].update(uid=4, company=1, ws="w", profile="p", env="main")
    approval = digest(plan)
    ui = UI()
    runner = Runner(journal(plan["binding"]), ui)
    original = ui.perform
    entered, release = Event(), Event()

    def slow_perform(*args):
        entered.set()
        assert release.wait(5)
        return original(*args)

    ui.perform = slow_perform
    browsers = Mock()

    def handle(row):
        try:
            action = row["args"]["action"]
            result = getattr(runner, action)(row["args"]["token"])
            return {"ok": True, "data": result}
        except Blocked as exc:
            return {"ok": False, "message": str(exc)}

    browsers.handle.side_effect = handle
    owner = Owner(browsers, ttl=1)
    owner_thread = Thread(target=owner.run, daemon=True)
    owner_thread.start()
    monkeypatch.setattr(cli, "execute", lambda row: owner.submit(request(row)))
    start = runner.start(plan, "A")
    with ThreadPoolExecutor(max_workers=2) as pool:
        advance = pool.submit(cli.control, plan, approval, "advance", token=fence(start), single=True)
        try:
            assert entered.wait(2)
            current = cli.control(plan, approval, "events", token=fence(start))
            assert current["status"] == "SENT"
            stop = pool.submit(cli.control, plan, approval, "stop", token=fence(start))
            stopped = stop.result(timeout=1)
            assert stopped["status"] == "STOPPED" and stopped["pending"]
        finally:
            release.set()
        assert advance.result(timeout=2)["status"] == "STOPPED"
    owner_thread.join(2)


def test_locator_tab_switch_and_label_widget_fallback():
    from oqa.hybrid.browser_ui import BrowserUI

    live = Mock(instance="live")
    ui = BrowserUI(live)
    ui.context = lambda s: None
    ui.location = lambda: {"model": "sale.order", "view": "form", "id": 91}
    opened_tabs = []
    widget_sentinel = Mock(name="widget")

    def open_tab(*, label):
        opened_tabs.append(label)

    def get_widget(field, for_read=False):
        if "Other Info" in opened_tabs:
            return widget_sentinel
        raise RuntimeError("hidden on another tab")

    live.o.notebook.open.side_effect = open_tab
    live.o.form.widget.side_effect = get_widget
    state = {"attempt": "A", "instance": "live"}
    cmd = {"id": "Read", "op": "read", "args": {"field": "client_order_ref"},
           "target": {"model": "sale.order", "view": "form", "id": 91}}
    with pytest.raises(LocatorError):
        ui.verify(state, cmd)
    assert ui.verify(state, {**cmd, "locator": "tab:Other Info"}) is widget_sentinel
    assert opened_tabs == ["Other Info"]

    # Label fallback: when o.form.widget() fails, verified ancestor .o_field_widget is returned.
    opened_tabs.clear()
    label_node = live.o.page.get_by_label.return_value
    label_node.count.return_value = 1
    label_node.evaluate.return_value = "client_order_ref"
    ancestor = label_node.locator.return_value
    ancestor.count.return_value = 1
    ancestor.is_visible.return_value = True
    assert ui.verify(state, {**cmd, "locator": "Customer Reference"}) is ancestor


def test_tab_locator_opens_real_notebook(page, tmp_path):
    from types import SimpleNamespace
    from oqa.hybrid.browser_ui import BrowserUI

    page.set_content("""<div class="o_form_view"><div class="o_notebook">
      <button role="tab" aria-selected="false"
        onclick="this.setAttribute('aria-selected', 'true'); document.querySelector('#panel').hidden = false">
        Other Info
      </button>
      <div id="panel" hidden>
        <div class="o_field_widget" name="client_order_ref"><input value="PO-1"></div>
      </div>
    </div></div>""")
    o = odoo(page, tmp_path, None)
    ui = BrowserUI(SimpleNamespace(instance="live", o=o, dispatcher=None))
    ui.context = lambda s: None
    ui.location = lambda: {"model": "sale.order", "view": "form", "id": 91}
    state = {"attempt": "A", "instance": "live"}
    cmd = {"id": "C1", "op": "read", "args": {"field": "client_order_ref"},
           "target": ui.location(), "locator": "tab:Other Info"}
    assert ui.perform(state, cmd, ui.verify(state, cmd))["value"] == "PO-1"
    assert page.get_by_role("tab").get_attribute("aria-selected") == "true"


@pytest.mark.parametrize("op", ["read", "set", "expect.field"])
def test_label_locator_uses_selected_widget_on_real_dom(page, tmp_path, op):
    from types import SimpleNamespace
    from oqa.cli_commands import Dispatcher
    from oqa.hybrid.browser_ui import BrowserUI

    page.set_content("""<div class="o_form_view">
      <div class="o_field_widget o_field_char" name="client_order_ref"><input value="Other"></div>
      <div class="o_field_widget o_field_char" name="client_order_ref">
        <label>Customer Reference <input value="Selected"></label>
      </div>
    </div>""")
    o = odoo(page, tmp_path, None)
    o.current = None
    o.shadow = None
    ui = BrowserUI(SimpleNamespace(instance="live", o=o, dispatcher=Dispatcher(o, None)))
    ui.context = lambda s: None
    ui.location = lambda: {"model": "sale.order", "view": "form", "id": 91}
    args = {"read": {"field": "client_order_ref"}, "set": {"values": {"client_order_ref": "Changed"}},
            "expect.field": {"name": "client_order_ref", "equals": "Selected"}}[op]
    cmd = {"id": "C1", "op": op, "args": args, "target": ui.location(), "locator": "Customer Reference"}
    if op == "expect.field":
        cmd["point"] = "p1"
    state = {"attempt": "A", "instance": "live"}
    result = ui.perform(state, cmd, ui.verify(state, cmd))
    if op == "read":
        assert result["value"] == "Selected"
    elif op == "set":
        assert page.get_by_label("Customer Reference").input_value() == "Changed"
        assert page.locator("input").first.input_value() == "Other"
    else:
        assert result["actual"] == "Selected" and not result["mismatch"]


def test_label_locator_sets_selected_relation_on_real_dom(page, tmp_path):
    from types import SimpleNamespace
    from oqa.cli_commands import Dispatcher
    from oqa.hybrid.browser_ui import BrowserUI

    page.set_content("""<div class="o_form_view">
      <div class="o_field_widget o_field_many2one" name="partner_id">
        <input value="Other">
      </div>
      <div class="o_field_widget o_field_many2one" name="partner_id">
        <label>Customer <input value="Selected"></label>
        <ul class="o-autocomplete--dropdown-menu">
          <li class="o-autocomplete--dropdown-item"
              onclick="this.closest('.o_field_widget').querySelector('input').value = this.innerText; this.remove()">
            Updated Company
          </li>
        </ul>
      </div>
    </div>""")
    o = odoo(page, tmp_path, None)
    o.current = None
    o.shadow = None
    ui = BrowserUI(SimpleNamespace(instance="live", o=o, dispatcher=Dispatcher(o, None)))
    ui.context = lambda s: None
    ui.location = lambda: {"model": "sale.order", "view": "form", "id": 91}
    cmd = {"id": "C1", "op": "set", "args": {"values": {"partner_id": "Updated Company"}},
           "target": ui.location(), "locator": "Customer"}
    state = {"attempt": "A", "instance": "live"}
    assert "error" not in ui.perform(state, cmd, ui.verify(state, cmd))
    assert page.get_by_label("Customer").input_value() == "Updated Company"
    assert page.locator("input").first.input_value() == "Other"


@pytest.mark.parametrize("legacy_baseline", [False, True])
def test_markerless_save_does_not_reconcile_unrelated_write(run, legacy_baseline):
    from oqa.hybrid.browser_ui import BrowserUI

    # Draft save without marker is still rejected.
    draft_plan = {
        "binding": {"db": "local"},
        "commands": [
            {"id": "N1", "step": 1, "op": "new", "args": {}, "target": {"model": "sale.order", "view": "form"}},
            {"id": "S1", "step": 1, "op": "save", "args": {},
             "target": {"model": "sale.order", "view": "form", "draft": "N1", "post": {"name": "Q"}, "action_xmlid": "sale.action"}},
            {"id": "E1", "step": 1, "op": "expect.text", "args": {"text": "Q"}, "point": "p1",
             "target": {"model": "sale.order", "view": "form"}},
        ],
        "expected": {"p1": ["expect.text", {"text": "Q"}]},
    }
    with pytest.raises(ValueError, match="marker"):
        validate(draft_plan["commands"], draft_plan["expected"])

    adapter = BrowserUI(Mock(instance="live"))
    adapter.context = lambda s: None
    adapter.location = lambda: {"model": "sale.order", "view": "form", "id": 91}
    adapter.proof = lambda: "proof.png"
    adapter.o.page.locator.return_value.count.return_value = 1
    adapter.o.form.read.return_value = "Updated"
    write_date = ["2026-12-20 10:00:00"]
    adapter.o.rpc.search_read.side_effect = lambda *a, **k: [{"id": 91, "write_date": write_date[0]}]
    adapter.dispatcher.execute.side_effect = TimeoutError("lost ack")
    run.ui = adapter
    plan = {
        "binding": {"db": "local"},
        "commands": [
            {"id": "C1", "step": 1, "op": "save", "args": {},
             "target": {"model": "sale.order", "view": "form", "id": 91,
                        "post": {"note": "Updated"}, "action_xmlid": "sale.action"}},
            {"id": "C2", "step": 1, "op": "expect.field", "record": "C1",
             "args": {"name": "note", "equals": "Updated"}, "point": "p1",
             "target": {"model": "sale.order", "view": "form"}},
        ],
        "expected": {"p1": ["expect.field", {"name": "note", "equals": "Updated"}]},
    }
    s = run.advance(fence(run.start(plan, "A")))
    assert s["status"] == "UNKNOWN" and s["pending"]
    if legacy_baseline:
        # An attempt journaled by the old runner still carries this baseline.
        s["baseline"] = {"record_id": 91, "trial": s["trial"], "write_date": write_date[0]}
        with run.journal.locked() as log:
            log.add({"event": "inspect", "state": s})
    adapter.o.page.locator.return_value.count.return_value = 0
    blocked = run.resume(fence(s))
    assert blocked["status"] == "BLOCKED" and blocked["cursor"] == 0
    # An unrelated write changes the timestamp. The asserted field already matched before dispatch.
    write_date[0] = "2026-12-20 10:00:05"
    recovered = run.resume(fence(blocked))
    assert recovered["status"] == "BLOCKED" and recovered["cursor"] == 0 and recovered["pending"]
    adapter.o.open.assert_not_called()


@pytest.mark.parametrize("save_result", [{"result": [{"id": 91}]}, {"result": [{"id": 92}]}, {"error": {"code": 200}}])
def test_markerless_save_requires_its_own_acknowledgement(page, tmp_path, run, save_result):
    from types import SimpleNamespace
    from oqa.cli_commands import Dispatcher
    from oqa.hybrid.browser_ui import BrowserUI

    html = """<div class="o_form_view">
        <div class="o_field_widget" name="client_order_ref"><input value="PO-1"></div>
        <button class="o_form_button_save" onclick="save(this)">Save</button>
    </div><script>
      async function save(button) {
        await fetch('/web/dataset/call_kw/sale.order/web_save', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({params: {model: 'sale.order', method: 'web_save',
            args: [[91], {client_order_ref: 'PO-1'}]}})
        });
        button.remove();
      }
    </script>"""
    requests = []

    def respond(route):
        if route.request.method == "POST":
            requests.append(route.request.post_data_json)
            route.fulfill(json=save_result)
        else:
            route.fulfill(content_type="text/html", body=html)

    page.route("http://odoo.test/**", respond)
    page.goto("http://odoo.test/")
    o = odoo(page, tmp_path, None)
    o.current = None
    o.shadow = None
    ui = BrowserUI(SimpleNamespace(instance="live", o=o, dispatcher=Dispatcher(o, None)))
    ui.context = lambda s: None
    ui.location = lambda: {"model": "sale.order", "view": "form", "id": 91}
    run.ui = ui
    plan = recipe()
    plan["commands"][0]["target"] = {**ui.location(), "post": {"client_order_ref": "PO-1"},
                                    "action_xmlid": "sale.action"}
    result = run.advance(fence(run.start(plan, "A")))
    assert len(requests) == 1
    if save_result.get("result") == [{"id": 91}]:
        assert result["status"] == "READY" and result["cursor"] == 1
        assert result["results"][0]["result"]["effects"] == 1
    else:
        assert result["status"] == "UNKNOWN" and result["cursor"] == 0

