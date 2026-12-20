"""Regression checks for Studio batch startup and judge isolation."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from oqa import OqaError, store
from oqa.run import batch, judge
from oqa_studio.bridge.oqa_tools import build_tools
from oqa_studio.oqa_gateway import OqaGateway
from oqa_studio.sessions.worker import SessionWorker


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    gateway = OqaGateway(tmp_path)
    monkeypatch.setattr(gateway, "_session", lambda sid: {"ws": "demo", "data": {"env": "main"}})
    monkeypatch.setattr("oqa_studio.oqa_gateway.workspace.load", lambda ws: {"name": ws})
    monkeypatch.setattr(batch, "rpc_for", Mock(side_effect=lambda *_: object()))
    return gateway


def test_rpc_cache_threads_profile_and_expiry(gateway):
    with ThreadPoolExecutor(5) as pool:
        clients = list(pool.map(gateway._rpc_for_session, ["s"] * 10))
    assert len(set(clients)) == 1
    assert gateway._rpc_for_session("s", "sales") is not clients[0]
    assert batch.rpc_for.call_count == 2
    read = Mock(side_effect=[OqaError("Session expired"), "ok"])
    assert gateway._read_rpc("s", read) == "ok"
    assert batch.rpc_for.call_count == 3
    assert gateway._rpc_for_session("s") is not clients[0]
    with pytest.raises(ConnectionError):
        gateway._read_rpc("s", Mock(side_effect=ConnectionError()))
    assert batch.rpc_for.call_count == 4
    denied = Mock(side_effect=OqaError("Permission denied"))
    with pytest.raises(OqaError):
        gateway._read_rpc("s", denied)
    denied.assert_called_once()


def test_preflight_reuse_and_invalidation(gateway, monkeypatch):
    script = gateway.artifact_root / "TC.py"
    script.write_text("first")
    case = {"analysis": {"profile": "sales"}, "selected": True}
    monkeypatch.setattr(store, "case", lambda *_: case)
    monkeypatch.setattr(batch, "precheck", Mock(return_value=(None, [])))
    check = lambda: gateway.preflight("sid", "TC", script)
    check()["warnings"].append("external")
    assert check()["warnings"] == []
    assert batch.precheck.call_count == 1
    script.write_text("edited")
    check()
    case["analysis"]["profile"] = "admin"
    check()
    gateway.invalidate_workspace("demo")
    check()
    assert batch.precheck.call_count == 4
    case["selected"] = False
    with pytest.raises(OqaError):
        check()


def test_judge_bridge_enforces_role_snapshot_and_stamp_transport(tmp_path):
    gateway, guard = Mock(), Mock()
    gateway.judge_pending.return_value = {"T": {"round": 1, "waiting_for": ["author", "verifier"]}}
    gateway.judge_pack.return_value = "stamped"
    gateway.judge_image.return_value = b"image"
    gateway.submit_judge.return_value = {"accepted": True}
    registry = build_tools("TRIAGE", {"oqa_session_id": "s"}, gateway, tmp_path,
                           selected={"T"}, guard=guard, judge_role="verifier", judge_agent=lambda: "thread2")
    assert set(registry.tools) == {"judge_pending", "read_judge_pack", "submit_judge"}

    def call(tool, **kwargs):
        return registry.dispatch("tools/call", {"name": tool, "arguments": kwargs})

    assert call("read_judge_pack", case_id="T", role="author")["isError"]
    assert call("read_judge_pack", case_id="X", role="verifier")["isError"]
    pack = call("read_judge_pack", case_id="T", role="verifier")
    assert pack["content"][1]["type"] == "image"
    assert not call("submit_judge", case_id="T", role="verifier", answer={}).get("isError")
    gateway.submit_judge.assert_called_once_with("s", "T", "verifier", {}, agent="thread2")
    assert guard.called


def test_finish_only_after_last_judgment(gateway, monkeypatch):
    monkeypatch.setattr(judge, "submit", Mock(return_value={"accepted": True}))
    monkeypatch.setattr(judge, "pending", Mock(side_effect=[{"T": {}}, {}]))
    monkeypatch.setattr(batch, "finish_if_ready", Mock())
    gateway.submit_judge("s", "T", "author", {}, agent="one")
    batch.finish_if_ready.assert_not_called()
    gateway.submit_judge("s", "T", "verifier", {}, agent="two")
    batch.finish_if_ready.assert_called_once_with("s")


def test_review_reads_all_pages_without_ai():
    worker = Mock()
    worker.gateway.environment_gate.return_value = {"unresolved": []}
    worker.gateway.check_environment.return_value = {"lang": {"mismatch": False}}
    worker.gateway.read_case_sitemap.side_effect = [{"screen": "A", "part": 1, "complete": False},
                                                    {"complete": True}]
    asyncio.run(SessionWorker._review_checks(worker, {}, {"oqa_session_id": "s"}, None, asyncio.Event()))
    assert worker.gateway.read_case_sitemap.call_count == 2
    worker.events.publish.assert_not_called()


def test_hundred_scripts_share_login_and_reuse_second_check(gateway, monkeypatch):
    monkeypatch.setattr(store, "case", lambda *_: {"selected": True, "analysis": {}})
    monkeypatch.setattr(batch, "precheck", Mock(return_value=(None, [])))
    path = gateway.artifact_root / "sample.py"
    path.write_text("source")
    for _ in range(2):
        for i in range(100):
            gateway.preflight("session", str(i), path)
    assert batch.rpc_for.call_count == 1
    assert batch.precheck.call_count == 100


def test_judge_uses_separate_conversations(tmp_path):
    worker = Mock()
    session = {"oqa_session_id": "s", "provider_conversation_id": "main"}
    waiting = ["author", "verifier"]
    worker.gateway.judge_pending.side_effect = lambda _: (
        {"T": {"waiting_for": waiting, "round": 1}} if waiting else {})
    worker.gateway.submit_judge.return_value = {"accepted": True}

    async def turn(job, current, stage, registry, cancelled, data, judge_bind):
        role = data["role"]
        with pytest.raises(OqaError):
            judge_bind("main")
        if role == "verifier":
            with pytest.raises(OqaError):
                judge_bind("author-thread")
        judge_bind(role + "-thread")
        reply = registry.dispatch("tools/call", {"name": "submit_judge",
                                  "arguments": {"case_id": "T", "role": role, "answer": {}}})
        assert not reply.get("isError")
        waiting.remove(role)

    worker._turn = turn
    asyncio.run(SessionWorker._judge_cases(worker, {}, session, tmp_path, {"T"}, Mock(), asyncio.Event()))
    assert not waiting
    assert [item.kwargs["agent"] for item in worker.gateway.submit_judge.call_args_list] == [
        "author-thread", "verifier-thread"]


def test_evidence_lazy_load_skips_hashing_and_streams_on_demand(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    from oqa_studio import evidence

    allowed = tmp_path / "cases"
    allowed.mkdir()
    img = allowed / "s01_after.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\nfirst-image")
    outside = tmp_path / "secret.png"
    outside.write_bytes(b"\x89PNG\r\n\x1a\nsecret")
    root = tmp_path / "artifacts"
    raw = {
        "verdict": "PASS",
        "steps": [{
            "n": 1,
            "evidence": [
                {"path": str(img), "phase": "after", "caption": "Save"},
                {"path": str(outside), "phase": "extra"},
            ],
        }],
    }

    # Building session detail must NOT read or copy PNG files.
    orig_open = evidence.Path.open
    reads = []

    def tracked_open(self, *args, **kwargs):
        if self.suffix.lower() == ".png":
            reads.append(self)
        return orig_open(self, *args, **kwargs)

    monkeypatch.setattr(evidence.Path, "open", tracked_open)
    projected = evidence.case_result(raw, None, root, oqa_session_id="s-1", case_id="QA01-C")
    aid_ok = projected["steps"][0]["afterArtifactId"]
    aid_outside = projected["steps"][0]["evidence"][1]["artifactId"]
    assert aid_ok.startswith("live.") and aid_ok.endswith(".png")
    assert projected["steps"][0]["evidence"][0]["caption"] == "Save"
    assert reads == []
    assert not (root / "evidence").exists()

    # On-demand GET streams the exact file when inside allowed root, and rejects paths outside it.
    fake_gateway = SimpleNamespace(
        evidence_root=lambda _sid: allowed,
        cases=lambda _sid: [{"id": "QA01-C", "result": raw}],
    )
    fake_req = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(oqa=fake_gateway, settings=SimpleNamespace(artifact_root=root)))
    )
    resp = evidence.get_evidence(fake_req, aid_ok)
    assert resp.media_type == "image/png"
    assert Path(resp.path).resolve() == img.resolve()
    fake_gateway.cases = lambda _: [{"id": "QA01-C", "attempts": 2, "result": raw}]
    assert evidence._resolve_live_evidence(fake_req, aid_ok) is None
    fresh = evidence.case_result(raw, None, root, oqa_session_id="s-1", case_id="QA01-C", attempt=2)
    new_id = fresh["steps"][0]["afterArtifactId"]
    assert new_id != aid_ok
    assert evidence._resolve_live_evidence(fake_req, new_id)
    fake_gateway.cases = lambda _: [{"id": "QA01-C", "result": raw}]

    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        evidence.get_evidence(fake_req, aid_outside)
    assert exc.value.status_code == 404




def test_recording_uses_approved_case_and_profile_and_stable_source(tmp_path):
    import json

    gateway, guard = Mock(), Mock()
    gateway.cases.return_value = [{"id": "T", "selected": True,
                                  "analysis": {"profile": "sales", "steps": [{"n": 1}]}}]
    tools = build_tools("PREPARE", {"oqa_session_id": "s"}, gateway, tmp_path, selected={"T"}, guard=guard)
    event = {"schema_version": 1, "case": "T", "profile": "sales", "step": 1, "assert": True,
             "command": "expect.visible", "args": {"view": "list"}, "setup": False}

    def send(**changes):
        return tools.dispatch("tools/call", {"name": "compile_recording",
                              "arguments": {"case_id": "T", "jsonl": json.dumps(event | changes)}})

    for changes in ({"case": "X"}, {"profile": "admin"}, {"step": 2}):
        assert send(**changes)["isError"]
    assert not list(tmp_path.glob("*.py"))
    assert not send().get("isError")
    file = next(tmp_path.glob("*.py"))
    source = file.read_bytes()
    assert b"o.expect_visible" in source
    assert not send().get("isError")
    assert file.read_bytes() == source
    assert guard.called
