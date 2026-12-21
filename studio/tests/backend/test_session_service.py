import asyncio
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.request import ProxyHandler, Request, build_opener

import pytest

from oqa_studio.agents.adapters import TurnResult
from oqa_studio.agents.transport import AgentError
from oqa_studio.api.schemas import AnalysisEnvelope, CasePatch, SessionCreate
from oqa_studio.persistence.database import Database
from oqa_studio.persistence.repositories import Repositories
from oqa_studio.sessions.events import SessionEvents
from oqa_studio.sessions.service import SessionError, Sessions
from oqa_studio.sessions.worker import SessionWorker


@pytest.fixture
def studio(tmp_path):
    db = Database(tmp_path / "studio.db")
    db.migrate()
    repos = Repositories(db)
    repos.profiles.create(id="ai-1", name="Codex", provider="codex", model="example")
    gateway = Mock()
    gateway.get_workspace.return_value = {"envs": {"main": {}}, "profiles": [{"name": "qa"}]}
    gateway.new_session.return_value = {"session": "native-1"}
    gateway.cases.return_value = [{"id": "SALE!TC-01", "raw": {"title": "Order", "steps": "Confirm", "expected": "Done", "row": 3, "sheet": "SALE"},
                                   "selected": 1, "analysis": None, "status": "NEW"}]
    gateway.check_environment.return_value = {"lang": {"mismatch": False}}
    gateway.strategy_hash.return_value = "oa-sha"
    gateway.session.return_value = {"phase": "REVIEW", "data": {"confirmed": "oa-sha"}}
    gateway.environment_gate.return_value = {"items": [], "unresolved": []}
    gateway.review_queues.return_value = ({}, {})
    service = Sessions(repos, gateway, tmp_path / "artifacts")
    session = service.create(SessionCreate(workspaceRef="rtd", odooProfile="qa", aiProfileId="ai-1"))
    upload = service.put_workbook(session["id"], "Sales.xlsx", b"excel-fixture", 0)
    return SimpleNamespace(repos=repos, gateway=gateway, service=service, sid=session["id"], workbook=upload)


def envelope(studio, revision=1, operation="initial_analysis", **extras):
    return AnalysisEnvelope.model_validate({"sessionId": studio.sid, "baseRevision": revision,
        "workbookRevisionId": studio.workbook["id"], "operation": operation, **extras})


ANALYSIS = {"id": "SALE!TC-01", "profile": "qa", "lang": "en_US", "verdict": "ready", "screens": [],
            "steps": [{"n": 1, "action": "Confirm", "expected": "Done", "oracle": {"source": "testcase", "ref": "SALE!D3", "quote": "Done"}}]}


def plugin_skill(root):
    main = root / "skills" / "odoo-test" / "SKILL.md"
    (root / "skills" / "analyze").mkdir(parents=True, exist_ok=True)
    (root / "skills" / "analyze" / "SKILL.md").write_text("analyze skill")
    main.parent.mkdir(parents=True, exist_ok=True)
    return main


def ready(studio):
    studio.repos.sessions.bind_oqa(studio.sid, "native-1")
    studio.repos.sessions.update(studio.sid, phase="ANALYZING")
    with patch("oqa_studio.sessions.service.DEFAULT_RUNNER", "python"):   # these tests cover the Python path; hybrid is the product default
        studio.service.seed_cases(studio.sid, studio.gateway.cases.return_value, 1)
    proposal = studio.service.propose(envelope(studio, cases=[{"title": "Order", "analysis": ANALYSIS}]))
    studio.service.apply_proposal(studio.sid, proposal["id"], 1)

def test_review_snapshot_skips_applied_diffs_only(studio):
    ready(studio)
    full = studio.service.detail(studio.sid)
    review = studio.service.detail(studio.sid, review_only=True)
    assert [p.status for p in full.proposals] == ["applied"]
    assert review == full.model_copy(update={"proposals": []})


def test_case_snapshot_is_local_to_one_read(monkeypatch):
    from oqa import store

    read = Mock(side_effect=lambda sid: [{"id": sid}])
    monkeypatch.setattr(store, "_read_cases", read)
    with store.case_snapshot():
        assert store.cases("a") is store.cases("a")
        assert store.cases("b") == [{"id": "b"}]
    store.cases("a")
    assert read.call_count == 3



def test_old_revision_and_stale_proposal_leave_new_user_edit_intact(studio):
    ready(studio)
    proposal = studio.service.propose(envelope(studio, 2, "chat_patch", patches=[{
        "caseId": "SALE!TC-01", "op": "update", "values": {"expected": "Updated by AI"}}]))
    changed = studio.service.change_case(studio.sid, "SALE!TC-01", CasePatch(baseRevision=2, expected="Edited by tester"))
    assert changed["payload"]["analysis"] is None
    with pytest.raises(SessionError) as error:
        studio.service.apply_proposal(studio.sid, proposal["id"], 2)
    assert error.value.code == "REVISION_CONFLICT"
    assert studio.service.proposal(studio.sid, proposal["id"])["status"] == "stale"
    assert studio.service.detail(studio.sid).cases[0].expected == "Edited by tester"


def test_read_only_proposal_cannot_replace_original_excel_citations(studio):
    ready(studio)
    proposal = studio.service.propose(envelope(studio, 2, "reread", patches=[{
        "caseId": "SALE!TC-01", "op": "update", "values": {"source": {"sheet": "Fake", "range": "A1"}}}]))
    with pytest.raises((SessionError, ValueError)):
        studio.service.apply_proposal(studio.sid, proposal["id"], 2)
    assert studio.service.get(studio.sid)["revision"] == 2


def test_snapshot_approval_and_queue_are_idempotent_and_fail_closed(studio):
    ready(studio)
    preview = studio.service.preview(studio.sid)
    args = (studio.sid, 2, preview["snapshotHash"], preview["oqaStrategyHash"], "tester", "approve")
    first = studio.service.approve(*args)
    assert first == studio.service.approve(*args)
    assert len(studio.repos.jobs.list(session_id=studio.sid)) == 1
    approval = studio.service.confirm_approval(first["payload"]["approvalId"])
    assert approval["status"] == "confirmed"
    studio.gateway.strategy_hash.return_value = "changed-oqa"
    with pytest.raises(SessionError, match="khớp"):
        studio.service.confirm_approval(approval["id"])


def test_approval_can_be_retried_after_a_job_fails_without_duplicating_snapshot(studio):
    ready(studio)
    preview = studio.service.preview(studio.sid)
    arguments = (studio.sid, 2, preview["snapshotHash"], preview["oqaStrategyHash"], "tester")
    first = studio.service.approve(*arguments, "first")
    studio.repos.jobs.claim_next("worker", 1000)
    studio.repos.jobs.finish(first["id"], "worker", "failed", {"code": "GATE_BLOCKED"})
    studio.repos.sessions.update(studio.sid, phase="REVIEW")
    second = studio.service.approve(*arguments, "retry")
    assert second["id"] != first["id"]
    assert second["payload"]["approvalId"] == first["payload"]["approvalId"]


def test_recovery_does_not_replay_an_uncertain_expired_job(studio):
    studio.service.enqueue_turn(studio.sid, "analyze", 1, {}, "analyze-1")
    claimed = studio.repos.jobs.claim_next("dead-worker", 100)
    studio.repos.jobs.update(claimed["id"], lease_until=0)
    affected = SessionWorker(studio.service).reconcile_expired()
    assert affected == [claimed["id"]]
    assert studio.repos.jobs.get(claimed["id"])["result"]["code"] == "LEASE_EXPIRED"
    assert studio.repos.jobs.claim_next("any-worker", 100) is None


def test_sse_replays_from_cursor_and_deduplicates_native_event(studio):
    hub = SessionEvents(studio.repos)
    first = hub.publish(studio.sid, "agent.plan.updated", {"steps": [{"text": "token=unsafe", "status": "running"}]}, source="agent")
    second = hub.publish(studio.sid, "oqa.phase.changed", {"phase": "RUNNING"}, source="oqa", source_event_id="native:10")
    assert first["payload"]["steps"][0]["text"] == "token=[redacted]"
    assert second == hub.publish(studio.sid, "oqa.phase.changed", {"phase": "RUNNING"}, source="oqa", source_event_id="native:10")
    assert hub.replay(studio.sid, first["id"]) == [second]

    async def replay():
        stream = hub.stream(studio.sid, first["id"])
        chunk = await anext(stream)
        await stream.aclose()
        return chunk

    assert asyncio.run(replay()).startswith(f"id: {second['id']}\n")


def test_worker_analyze_and_chat_keep_one_provider_conversation(studio, tmp_path):
    skill = plugin_skill(tmp_path)
    skill.write_text("Use OQA only", encoding="utf-8")
    studio.gateway.environment_gate.return_value = {"items": [], "unresolved": []}
    studio.gateway.read_case_sitemap.return_value = {"complete": True}
    turns = []

    class FakeProvider:
        async def turn(self, profile, turn):
            assert ("Use OQA only" in turn.prompt) == (turn.conversation_id is None)
            turns.append(turn.conversation_id)
            turn.bind("provider-session-1")
            if "submit_analysis" in turn.prompt and "initial_analysis" in turn.prompt:
                raw = envelope(studio, cases=[{"title": "Order", "analysis": ANALYSIS}]).model_dump(by_alias=True, mode="json")
                return TurnResult("provider-session-1", json.dumps(raw))
            return TurnResult("provider-session-1", "Reviewed")

    worker = SessionWorker(studio.service, adapters={"codex": FakeProvider()}, skill_lookup=lambda _: skill)
    analyze = studio.service.enqueue_turn(studio.sid, "analyze", 1, {}, "analyze-1")
    assert asyncio.run(worker.run_one())
    assert studio.repos.jobs.get(analyze["id"])["status"] == "succeeded"
    assert studio.service.get(studio.sid)["provider_conversation_id"] == "provider-session-1"
    assert studio.service.get(studio.sid)["phase"] == "REVIEW"
    chat = studio.service.enqueue_turn(studio.sid, "chat", 2, {"message": "Read the case again"}, "chat-1")
    assert asyncio.run(worker.run_one())
    assert studio.repos.jobs.get(chat["id"])["status"] == "succeeded"
    assert turns == [None, "provider-session-1"]
    studio.gateway.read_case_sitemap.assert_called_once()
    assert "Read the case again" in [item.content for item in studio.service.detail(studio.sid).chat]


@pytest.mark.parametrize("workers, expected", [(4, 4), (0, 1), (32, 16)])
def test_worker_uses_same_conversation_for_approved_execution_and_persists_oqas_events(studio, tmp_path, workers, expected):
    ready(studio)
    studio.repos.sessions.bind_conversation(studio.sid, "native-ai-01")
    skill = plugin_skill(tmp_path)
    skill.write_text("Use OQA only", encoding="utf-8")
    studio.gateway.get_workspace.return_value = {"workers": workers}
    studio.gateway.preflight.return_value = {"blocked": None, "warnings": []}
    def start_batch(*args, **kwargs):
        studio.gateway.session.return_value = {"phase": "DONE", "data": {"confirmed": "oa-sha"}}
        return SimpleNamespace(pid=1, poll=lambda: 0, returncode=0)

    studio.gateway.start_batch.side_effect = start_batch
    events = [
        {"rowid": 1, "kind": "step_finished", "case_id": "SALE!TC-01", "data": {"step": 1, "status": "PASS"}},
        {"rowid": 2, "kind": "case_done", "case_id": "SALE!TC-01", "data": {"verdict": "PASS"}},
        {"rowid": 3, "kind": "phase", "case_id": None, "data": {"phase": "DONE"}},
    ]
    studio.gateway.events_after.side_effect = [[], events]
    conversations = []

    def call(bridge, name, arguments):
        request = Request(f"http://127.0.0.1:{bridge.env['OQA_BRIDGE_PORT']}/tool",
                          data=json.dumps({"method": "tools/call", "params": {"name": name, "arguments": arguments}}).encode(),
                          headers={"Authorization": f"Bearer {bridge.env['OQA_BRIDGE_TOKEN']}"})
        with build_opener(ProxyHandler({})).open(request, timeout=5) as response:
            return json.loads(response.read())

    class FakeProvider:
        async def turn(self, profile, turn):
            conversations.append(turn.conversation_id)
            if "For each approved case" in turn.prompt:
                payload = {"case_id": "SALE!TC-01", "source": 'def test(o, data):\n    o.expect_visible(view="form")\n'}
                assert not (await asyncio.to_thread(call, turn.bridge, "write_script", payload)).get("isError")
            else:
                raise AssertionError("Unexpected extra agent turn")
            return TurnResult("native-ai-01", "Accepted")

    preview = studio.service.preview(studio.sid)
    job = studio.service.approve(studio.sid, 2, preview["snapshotHash"], "oa-sha", "tester", "approve")
    worker = SessionWorker(studio.service, adapters={"codex": FakeProvider()}, skill_lookup=lambda _: skill)
    assert asyncio.run(worker.run_one())
    assert studio.repos.jobs.get(job["id"])["status"] == "succeeded"
    assert conversations == ["native-ai-01"]
    assert studio.gateway.start_batch.call_args.kwargs["parallel"] == expected
    assert studio.service.get(studio.sid)["phase"] == "DONE"
    assert {item["kind"] for item in worker.events.replay(studio.sid)} >= {"oqa.step.finished", "oqa.case.updated"}


def test_worker_rejects_plugin_version_mismatch_before_contacting_provider(studio, tmp_path, monkeypatch):
    directory = tmp_path / "plugin"
    skill = directory / "skills" / "odoo-test" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("Old skill", encoding="utf-8")
    (directory / "plugin.json").write_text('{"version":"2.3.2"}', encoding="utf-8")
    monkeypatch.setenv("OQA_STUDIO_PLUGIN_DIR", str(directory))
    monkeypatch.setattr("oqa_studio.sessions.worker.engine_plugin_version", lambda: "2.8.0")
    adapter = Mock()
    worker = SessionWorker(studio.service, adapters={"codex": adapter})
    job = studio.service.enqueue_turn(studio.sid, "analyze", 1, {}, "analyze-1")
    with pytest.raises(AgentError) as error:
        asyncio.run(worker._turn(job, studio.service.get(studio.sid), "ANALYZE", None, asyncio.Event(), {}))
    assert error.value.code == "SKILL_VERSION_MISMATCH"
    adapter.turn.assert_not_called()


def test_new_cases_default_to_hybrid_runner(studio):
    studio.repos.sessions.update(studio.sid, phase="ANALYZING")
    studio.service.seed_cases(studio.sid, studio.gateway.cases.return_value, 1)
    cases = studio.service.cases(studio.sid)
    assert cases and all(row["payload"]["runner"] == "hybrid" for row in cases)


def test_analyze_stage_loads_the_analyze_skill_next_to_the_main_skill(tmp_path):
    from oqa_studio.sessions.worker import stage_skill

    main = tmp_path / "skills" / "odoo-test" / "SKILL.md"
    main.parent.mkdir(parents=True)
    main.write_text("main")
    (tmp_path / "skills" / "analyze").mkdir()
    (tmp_path / "skills" / "analyze" / "SKILL.md").write_text("merge cells")
    assert stage_skill(main, "ANALYZE") == "merge cells"
    assert stage_skill(main, "PREPARE") == ""


def test_prepare_all_skips_unready_cases_and_continues_after_a_failure(monkeypatch):
    from oqa_studio.sessions import hybrid_prepare
    from oqa_studio.sessions.errors import SessionError as Error

    def row(cid, verdict="ready", recipe=None, runner="hybrid", selected=True):
        return {"case_id": cid, "selected": selected, "payload": {
            "runner": runner, "hybrid_recipe": recipe, "analysis": {"verdict": verdict}}}

    rows = [row("A"), row("B", verdict="needs_info"), row("C", recipe={"commands": []}), row("D", runner="python"),
            row("E", selected=False), row("F"), row("G")]
    called = []

    async def fake(worker, job, cancelled, cid, revision):
        called.append(cid)
        if cid == "F":
            raise Error("TOOL_GAP", "no recipe")

    monkeypatch.setattr(hybrid_prepare, "_prepare", fake)
    worker = SimpleNamespace(sessions=SimpleNamespace(cases=lambda sid: rows, get=lambda sid: {"revision": 3}),
                             events=SimpleNamespace(publish=Mock()))
    result = asyncio.run(hybrid_prepare.prepare_all(worker, {"id": "j", "session_id": "s"}, asyncio.Event()))
    assert called == ["A", "F", "G"]
    assert result["prepared"] == ["A", "G"] and list(result["failed"]) == ["F"]
    worker.events.publish.assert_called_once()
