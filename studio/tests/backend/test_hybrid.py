from unittest.mock import Mock

import pytest

from oqa import OqaError
from oqa.hybrid.service import digest
from oqa_studio.oqa_gateway import OqaGateway
from oqa_studio.bridge.oqa_tools import build_tools


def test_hybrid_approval_and_bridge(tmp_path, monkeypatch):
    g = OqaGateway(tmp_path, engine_root=tmp_path)
    recipe = {"commands": [{"id": "A", "step": 1, "op": "expect.text", "target": {"model": "sale.order"},
                            "args": {"text": "Draft"}, "point": "1"}],
              "expected": {"1": ["expect.text", {"text": "Draft"}]},
              "binding": dict(ws="rtd", db="test", uid=2, company=1, profile="p", env="main",
                              sid="S", case="C", confirmed="approved")}
    monkeypatch.setattr("oqa.daemon.browser.approved_plan", lambda *a: ("approved", {"steps": [1]}))
    with pytest.raises(OqaError):
        g.approve_hybrid("S", "C", recipe, "stale")
    g.approve_hybrid("S", "C", recipe, digest(recipe))
    control = Mock(return_value={"status": "PAUSED", "token": {"revision": 1}})
    monkeypatch.setattr("oqa.hybrid.cli.control", control)
    tools = build_tools("EXECUTE", {"oqa_session_id": "S"}, g, tmp_path, selected={"C"}, guard=lambda: None)
    def invoke(case):
        return tools.dispatch("tools/call", {"name": "hybrid_control",
                                             "arguments": {"case_id": case, "action": "events"}})
    assert invoke("other")["isError"]
    assert not control.called
    assert "checkpoint" in str(invoke("C"))
    assert control.call_count == 1
    assert control.call_args.kwargs["action"] == "events"


@pytest.mark.parametrize("verdict", ["PASS", "FAIL", "BLOCKED", "STOPPED", "RESUME", "UNCERTAIN", "AFTER_SAVE"])
def test_worker_hybrid_job_events_and_export(tmp_path, monkeypatch, verdict):
    import asyncio
    from contextvars import Context
    from threading import Thread
    from types import SimpleNamespace
    from oqa import store
    from oqa.daemon.browser import Browsers
    from oqa.daemon.server import Owner, validate
    from oqa.hybrid import cli
    from oqa.hybrid.runner import LocatorError, Blocked
    from oqa_studio.sessions.worker import SessionWorker

    monkeypatch.setenv("OQA_DAEMON_DIR", str(tmp_path))
    monkeypatch.setattr("oqa.daemon.browser.approved_plan", lambda *a: ("approved", {"steps": [1]}))
    chain = verdict == "AFTER_SAVE"
    proposals = []
    if chain:
        verdict = "PASS"
    uncertain = verdict == "UNCERTAIN"
    if uncertain:
        verdict = "BLOCKED"
    resume = verdict == "RESUME"
    if resume:
        verdict = "PASS"
    gateway = OqaGateway(tmp_path, engine_root=tmp_path)
    gateway.evidence_root = lambda sid: tmp_path / "evidence"
    gateway.start_batch = Mock(side_effect=AssertionError("unexpected batch"))
    gateway.resume = Mock(side_effect=AssertionError("unexpected batch resume"))
    seen = []
    monkeypatch.setattr(store, "update_case", Mock())
    monkeypatch.setattr(store, "finish_case", lambda sid, cid, result, *args: seen.append(result))
    p = {"commands": [{"id":"Check", "step":1, "op":"expect.field", "target":{"model":"sale.order", "id":91},
                       "args":{"name":"name","equals":"Q"}, "point":"one"}],
         "expected":{"one":["expect.field", {"name":"name","equals":"Q"}]},
         "binding":dict(ws="rtd",db="local",uid=4,company=1,profile="p",env="main",
                        sid="S",case="C",confirmed="approved")}
    if chain:
        form = dict(model="sale.order", view="form")
        target = dict(form, id=91, action_xmlid="sale.action", post={"name":"Q"},
                      marker={"field":"client_order_ref", "value":"{attempt}.C1"})
        args = {"name":"name", "equals":{"ref":"C2"}}
        p["commands"] = [
            dict(id="C1", step=1, op="save", target=target),
            dict(id="C2", step=1, op="read", record="C1", target=form, args={"field":"name"}),
            dict(id="C3", step=1, op="expect.field", record="C1", target=form, args=args, point="one")]
        p["expected"] = {"one":["expect.field", args]}
    if uncertain:
        for name in ("Second", "First"):
            target = dict(model="sale.order", view="form", id=91, action_xmlid="sale.action",
                          marker={"field":"client_order_ref","value":"{attempt}."+name}, post={"name":"Q"})
            p["commands"].insert(0, dict(id=name, op="save", step=1, target=target))
        p["commands"][-1]["step"] = 2
        monkeypatch.setattr("oqa.daemon.browser.approved_plan", lambda *a: ("approved", {"steps":[1,2]}))
    gateway.approve_hybrid("S","C",p,digest(p))
    calls = []
    class FakeUI:
        instance = "instance"
        def __init__(self, live):
            self.live = live
        def context(self, recipe):
            pass
        def verify(self, state, command):
            if uncertain or (chain and command["id"] != "C2"):
                return
            if verdict == "BLOCKED":
                raise Blocked("Wrong record")
            if not command.get("locator"):
                raise LocatorError("Missing field")
        def perform(self, state, command, ctrl):
            calls.append(command["id"])
            if command["id"] == "Second":
                return {"error":"ACK lost"}
            image = tmp_path / "sessions" / "proof.png"
            image.parent.mkdir(exist_ok=True)
            image.write_bytes(b"test image")
            if chain and command["id"] != "C1":
                assert command["target"]["id"] == 91 and state["revision"] == 2
                if command["id"] == "C2":
                    assert command["locator"] == "name"
                    return {"value": "Q"}
                assert command["args"]["equals"] == "Q"
            if uncertain or chain and command["id"] == "C1":
                return {"value":91, "proof":str(image), "effects":1}
            return {"actual":"Q" if verdict=="PASS" else "X", "mismatch":verdict=="FAIL", "proof":str(image)}
        def reconcile(self, state, cmd):
            return None
        def restore(self, state, cmd):
            return True
    monkeypatch.setattr("oqa.hybrid.service.BrowserUI", FakeUI)
    browsers = Browsers()
    browsers.browser = Mock()
    live = SimpleNamespace(page=Mock(), instance="instance", local=Context(), dispatcher=Mock(), vocab=None,
                           binding=("S","C","approved"), ws="rtd", profile="p", env="main", context=Mock())
    live.page.is_closed.return_value = False
    owner = Owner(browsers, ttl=5)
    thread = Thread(target=owner.run, daemon=True)
    thread.start()
    headed = []
    def send(row):
        if row["command"] == "open":
            headed.append(row["args"]["headed"])
            browsers.sessions[row["session"]] = live
        return owner.submit(validate(row))
    monkeypatch.setattr(cli, "execute", send)
    sessions = Mock(gateway=gateway)
    sessions.get.return_value = {"id":"web", "oqa_session_id":"S"}
    sessions.directory.return_value = tmp_path
    sessions.confirm_approval.return_value = {"id":"approval","snapshot":{"cases":[{"caseId":"C"}]}}
    sessions.attempts.create.return_value = {"id":"attempt"}
    worker = SessionWorker(sessions)
    events = []
    def append(session_id, kind, source, payload, **fields):
        row = {"seq":len(events)+1, "kind":kind, "source":source, "payload":payload,
               "turn_id":None, "case_id":None, **fields}
        events.append(row)
        return row
    sessions.repos.events.append.side_effect = append
    sessions.repos.events.after.side_effect = lambda session_id, cursor: events[cursor:]
    async def repair(job, session, stage, registry, cancelled, data):
        if verdict == "STOPPED":
            cancelled.set()
            return
        paused = gateway.hybrid_control("S", "C", "events")
        revision = paused["token"]
        if chain:
            assert paused["status"] == "PAUSED" and calls == ["C1"]
            assert (revision["cursor"], revision["revision"], revision["command"]) == (1, 1, "C2")
            proposals.append(revision["attempt"])
        tools = build_tools("EXECUTE", session, gateway, tmp_path, selected={"C"}, guard=lambda: None)
        for field, value in [("revision", 99), ("cursor", 99), ("attempt", "wrong")]:
            rejected = tools.dispatch("tools/call", {"name":"hybrid_control", "arguments":{
                "case_id":"C", "action":"patch", "locator":"name", "token":{**revision, field:value}}})
            assert rejected["isError"] and calls == (["C1"] if chain else [])
        assert gateway.hybrid_control("S","C","events")["token"] == revision
        writer = build_tools("PREPARE", session, gateway, tmp_path, selected={"C"}, guard=lambda: None)
        rejected = writer.dispatch("tools/call", {"name":"write_script", "arguments":{
            "case_id":"C", "source":"def test(o, data):\\n    o.expect_visible(view='form')"}})
        assert rejected["isError"] and not (tmp_path / "C.py").exists()
        answer = registry.dispatch("tools/call", {"name":"propose_locator", "arguments":{"locator":"name"}})
        assert not answer.get("isError")
    worker._turn = repair
    job = dict(kind="execute", session_id="web", id="job", payload={"approvalId":"approval"})
    try:
        if resume:
            started = gateway.hybrid_control("S", "C", "start", single=True)
            sessions.attempts.list.return_value = [dict(id="attempt", approval_id="approval",
                case_ids=["C"], status="running", oqa_attempt_ref=started["token"]["attempt"])]
            job["kind"] = "resume"
        result = asyncio.run(worker._execute_job(job, asyncio.Event()))
        assert headed[-1] is True
        if resume:
            assert not sessions.attempts.create.called
            assert gateway.hybrid_control("S","C","events")["token"]["attempt"] == started["token"]["attempt"]
        assert result["phase"] == {"PASS":"DONE","FAIL":"TRIAGE","BLOCKED":"TRIAGE","STOPPED":"STOPPED"}[verdict]
        view = gateway.hybrid_control("S","C","events")
        token = view["token"]
        for _ in range(2):
            assert not gateway.hybrid_control("S","C","events",token=token,after=view["events"][-1]["seq"])["events"]
        assert gateway.hybrid_control("S","C","export",token=token)["status"] == verdict
        if verdict != "STOPPED":
            from oqa_studio.evidence import case_result
            web = case_result(seen[0], gateway.evidence_root("S"), tmp_path,
                              oqa_session_id="S", case_id="C", attempt=1)
            exported = gateway.hybrid_control("S","C","export",token=token)
            assert web["verdict"] == exported["status"] == verdict
            sse = [e["payload"] for e in events if e["kind"] == "oqa.case.updated"][-1]
            assert sse["verdict"] == verdict
            for key in ("effects", "reason", "unexecuted"):
                assert sse[key] == web[key] == exported[key]
            if verdict == "BLOCKED":
                if uncertain:
                    assert web["effects"] == {"First":1,"Second":"unknown"}
                    assert web["unexecuted"] == ["Check"]
                    assert web["steps"][1]["status"] == "SKIPPED"
                assert web["reason"] == ("ACK lost" if uncertain else "Wrong record")
                assert web["steps"][0]["reason"] == web["reason"]
                assert web["reason"] in web["steps"][0]["actual"]
            assert web["steps"][0]["status"] == verdict
            if chain:
                assert calls == ["C1", "C2", "C3"] and proposals == [token["attempt"]]
                assert exported["effects"] == {"C1": 1}
                assert [row["revision"] for row in exported["results"]] == [1, 2, 2]
                assert [e["command"] for e in exported["events"] if e["event"] == "dispatch"] == calls
                assert [e["after"] for e in exported["events"] if e["event"] == "patch"] == ["name"]
            elif verdict != "BLOCKED":
                assert web["steps"][0]["actual"] == [exported["results"][0]["result"]["actual"]]
        assert calls == (["C1","C2","C3"] if chain else ["First","Second"] if uncertain else ["Check"] if verdict in ("PASS","FAIL") else [])
        assert events[-1]["kind"] == "oqa.phase.changed"
        async def reconnect():
            stream = worker.events.stream("web", len(events)-1, heartbeat=0)
            try:
                assert "oqa.phase.changed" in await stream.__anext__()
                assert "heartbeat" in await stream.__anext__()
            finally:
                await stream.aclose()
        for _ in range(2):
            asyncio.run(reconnect())
        assert not gateway.start_batch.called and not gateway.resume.called
    finally:
        with owner.condition:
            owner.ttl = 0
            owner.condition.notify()
        thread.join(2)


@pytest.mark.parametrize("empty", [True, False])
def test_failed_only_before_runner_selection(tmp_path, monkeypatch, empty):
    import asyncio
    from unittest.mock import AsyncMock
    from oqa_studio.sessions.worker import SessionWorker
    from oqa_studio.sessions import hybrid
    from oqa_studio.bridge.oqa_tools import script_file
    gateway = OqaGateway(tmp_path, engine_root=tmp_path)
    cases = [{"id":kind+v, "verdict":"PASS" if empty else v}
             for kind in ("H","P") for v in ("PASS","FAIL","BLOCKED")]
    gateway.cases = lambda sid: cases
    gateway.get_workspace = lambda key: {}
    gateway.events_after = lambda sid: []
    gateway.session = lambda sid: {"phase":"DONE"}
    gateway.preflight = Mock(return_value={"blocked":False})
    gateway.rerun = Mock(return_value=Mock(pid=123))
    hybrid_runner = AsyncMock(return_value={"phase":"RUNNING"})
    monkeypatch.setattr(hybrid, "execute_cases", hybrid_runner)
    sessions = Mock(gateway=gateway)
    sessions.get.return_value = dict(id="web", oqa_session_id="S", workspace_ref="rtd")
    sessions.directory.return_value = tmp_path
    sessions.confirm_approval.return_value = {"id":"approval","snapshot":{"workspaceRef":"rtd",
        "cases":[{"caseId":c["id"]} for c in cases]}}
    attempts = Mock()
    attempts.create.return_value = {"id":"attempt"}
    sessions.repos.entity.side_effect = lambda name: attempts if name == "run_attempt" else Mock()
    scripts = tmp_path / "scripts-approval"
    scripts.mkdir()
    for c in cases:
        if c["id"].startswith("H"):
            path = gateway.hybrid_file("S", c["id"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        elif c["verdict"] != "PASS":
            script_file(scripts, c["id"]).write_text("def test(o, data):\n    o.expect_visible(view='form')\n")
    worker = SessionWorker(sessions)
    worker.events = Mock()
    worker._watch_batch = AsyncMock()
    job = dict(kind="rerun", session_id="web", id="job", payload={"approvalId":"approval","failedOnly":True})
    asyncio.run(worker._execute_job(job, asyncio.Event()))
    if empty:
        assert not hybrid_runner.called and not gateway.rerun.called and not attempts.create.called
    else:
        assert set(hybrid_runner.call_args.args[4]) == {"HFAIL","HBLOCKED"}
        assert gateway.rerun.call_args.kwargs["ids"] == {"PFAIL","PBLOCKED"}


@pytest.mark.parametrize("proof", [False, True])
def test_worker_stop_reconciles_only(tmp_path, proof):
    import asyncio
    from oqa_studio.sessions.worker import SessionWorker
    from oqa_studio.sessions.hybrid import execute_cases
    gateway = Mock()
    sessions = Mock(gateway=gateway)
    sessions.attempts.list.return_value = [dict(id="web-attempt", approval_id="a", case_ids=["C"],
                                                status="stopped", oqa_attempt_ref="A")]
    def control(sid, cid, action, token, **kw):
        assert token["attempt"] == "A" and action in {"events","resume"}
        unresolved = action == "events" or not proof
        return {"token":{"attempt":"A","cursor":0}, "commands":[], "events":[], "status":"STOPPED",
                "pending":unresolved, "effects":{"C1":"unknown" if unresolved else 1}, "unexecuted":["C2"]}
    gateway.hybrid_control.side_effect = control
    worker = SessionWorker(sessions)
    worker.events = Mock()
    r = asyncio.run(execute_cases(worker, {"kind":"resume","id":"job"},
        {"id":"web","oqa_session_id":"S"}, {"id":"a"}, {"C"}, asyncio.Event()))
    assert r == {"phase":"STOPPED", "attemptId":"web-attempt"}
    assert [c.args[2] for c in gateway.hybrid_control.call_args_list] == ["events","resume"]
    assert worker.events.publish.call_args_list[0].args[2]["effects"] == {"C1":1 if proof else "unknown"}
    assert not sessions.attempts.create.called


def test_two_agent_timeouts_block_command(tmp_path):
    import asyncio
    from unittest.mock import AsyncMock
    from oqa.hybrid.journal import Journal
    from oqa.hybrid.runner import Runner, LocatorError, fence
    from oqa.hybrid.service import report
    from oqa_studio.sessions.hybrid import propose

    ui = Mock(instance="live")
    ui.verify.side_effect = LocatorError("Missing field")
    runner = Runner(Journal(tmp_path, "timeout"), ui)
    args = {"name": "name", "equals": "Q"}
    recipe = dict(binding={"db":"local"},
                  commands=[dict(id="Check", op="expect.field", step=1, point="one",
                                 args=args, target={"model":"sale.order"})],
                  expected={"one":["expect.field",args]})
    worker = Mock()
    worker._turn = AsyncMock(side_effect=asyncio.TimeoutError)
    state = runner.run(runner.start(recipe, "A"))
    for _ in range(2):
        assert state["status"] == "PAUSED"
        with runner.journal.locked() as log:
            result = report(state, log.events)
        patch = asyncio.run(propose(worker, {}, {}, asyncio.Event(), result))
        assert patch is None
        state = runner.patch(fence(state), patch)
    assert state["status"] == "BLOCKED" and state["repairs"] == worker._turn.await_count == 2
    ui.perform.assert_not_called()


def test_propose_exposes_read_observation_with_image_and_dom(tmp_path, monkeypatch):
    import asyncio
    from oqa_studio.sessions import hybrid

    monkeypatch.setenv("OQA_DAEMON_DIR", str(tmp_path))
    shot = tmp_path / "sessions" / "paused.png"
    shot.parent.mkdir(parents=True, exist_ok=True)
    shot.write_bytes(b"\x89PNG\r\n\x1a\npayload")

    captured = {}

    class DummyWorker:
        async def _turn(self, job, session, stage, tools, cancelled, data):
            captured["data"] = data
            captured["obs"] = tools.dispatch("tools/call", {"name": "read_observation", "arguments": {}})
            captured["prop"] = tools.dispatch("tools/call", {"name": "propose_locator", "arguments": {"locator": "tab:Other Info"}})
            return ""

    paused = {
        "commands": [{"id": "C2", "op": "read", "args": {"field": "client_order_ref"}}],
        "token": {"cursor": 0, "revision": 1, "attempt": "A"},
        "events": [{"event": "technical", "reason": "Field unavailable"}],
        "observation": {
            "location": {"model": "sale.order", "view": "form", "id": 91},
            "image": str(shot),
            "tabs": ["Order Lines", "Other Info"],
            "elements": ["#1 input.o_input [10,20 100x24] name=name"],
        },
    }
    proposal = asyncio.run(hybrid.propose(DummyWorker(), {}, {}, asyncio.Event(), paused))
    assert proposal == {"locator": "tab:Other Info"}
    assert "image" not in captured["data"]["observation"] and captured["data"]["observation"]["hasImage"] is True
    content = captured["obs"]["content"]
    assert content[0]["type"] == "text" and "NOTEBOOK TABS: Order Lines, Other Info" in content[0]["text"]
    assert "#1 input.o_input" in content[0]["text"]
    assert content[1]["type"] == "image" and content[1]["mimeType"] == "image/png"


