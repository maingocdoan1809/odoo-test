import asyncio
from unittest.mock import Mock

import pytest

from oqa_studio.api.schemas import CasePatch
from oqa_studio.sessions.hybrid_prepare import prepare_case
from oqa_studio.sessions.service import SessionError
from oqa_studio.sessions.worker import SessionWorker
from test_session_service import ready, studio


CASE = "SALE!TC-01"
RECIPE = {
    "commands": [{"id": "Check", "step": 1, "op": "expect.text", "target": {"model": "sale.order"},
                  "args": {"text": "Done"}, "point": "Source1"}],
    "expected": {"Source1": ["expect.text", {"text": "Done"}]},
}


def choose_hybrid(studio):
    ready(studio)
    studio.service.change_case(studio.sid, CASE, CasePatch(baseRevision=2, runner="hybrid"))


def approve(studio, key):
    preview = studio.service.preview(studio.sid)
    return studio.service.approve(studio.sid, preview["data"]["revision"], preview["snapshotHash"],
                                  preview["oqaStrategyHash"], "tester", key)


def test_ai_prepares_draft_only_and_approval_captures_exact_recipe(studio):
    choose_hybrid(studio)
    with pytest.raises(SessionError, match="recipe"):
        approve(studio, "missing")
    worker = SessionWorker(studio.service)

    async def turn(job, session, stage, registry, cancelled, data):
        assert stage == "HYBRID_PREPARE" and data["caseId"] == CASE
        assert set(registry.tools) == {"read_sitemap", "submit_recipe"}
        submit = lambda arguments: registry.dispatch("tools/call", {"name": "submit_recipe", "arguments": arguments})
        assert submit(dict(RECIPE, expected={}))["isError"]
        assert not submit(RECIPE).get("isError")
        assert submit(RECIPE)["isError"]

    worker._turn = turn
    job = studio.service.enqueue_turn(studio.sid, "hybrid_prepare", 3, {"caseId": CASE}, "prepare")
    assert asyncio.run(worker.run_one())
    assert studio.repos.jobs.get(job["id"])["status"] == "succeeded"
    assert not studio.gateway.confirm.called and not studio.gateway.start_batch.called
    assert studio.service.detail(studio.sid).cases[0].hybrid_recipe == RECIPE
    old = studio.service.preview(studio.sid)
    changed = {**RECIPE, "commands": [{**RECIPE["commands"][0], "locator": "approved"}]}
    studio.service.change_case(studio.sid, CASE, CasePatch(baseRevision=4, hybridRecipe=changed))
    with pytest.raises(SessionError):
        studio.service.approve(studio.sid, 5, old["snapshotHash"], old["oqaStrategyHash"], "tester", "stale")
    execution = approve(studio, "execute")
    snapshot = studio.service.snapshots.get(execution["payload"]["approvalId"])
    assert snapshot["snapshot"]["cases"][0]["hybrid_recipe"] == changed


def test_late_prepare_cannot_replace_user_recipe(studio):
    choose_hybrid(studio)
    worker = SessionWorker(studio.service)

    async def turn(job, session, stage, registry, cancelled, data):
        assert not registry.dispatch("tools/call", {"name": "submit_recipe", "arguments": RECIPE}).get("isError")
        studio.service.change_case(studio.sid, CASE, CasePatch(baseRevision=3, runner="python"))

    worker._turn = turn
    job = studio.service.enqueue_turn(studio.sid, "hybrid_prepare", 3, {"caseId": CASE}, "prepare")
    asyncio.run(worker.run_one())
    assert studio.repos.jobs.get(job["id"])["status"] == "failed"
    assert studio.service.detail(studio.sid).cases[0].runner == "python"
    assert studio.service.detail(studio.sid).cases[0].hybrid_recipe is None


def test_web_stop_resumes_same_attempt_after_completed_command(studio, monkeypatch):
    from oqa_studio.sessions import hybrid

    choose_hybrid(studio)
    service, sid = studio.service, studio.sid
    service.change_case(sid, CASE, CasePatch(baseRevision=3, hybridRecipe=RECIPE))
    queued = approve(studio, "execute")
    approval = service.confirm_approval(queued["payload"]["approvalId"])
    worker = SessionWorker(service)
    monkeypatch.setattr(hybrid.store, "update_case", Mock())
    monkeypatch.setattr(hybrid, "persist", Mock(return_value="PASS"))
    commands = [dict(RECIPE["commands"][0], id=cid) for cid in ("One", "Two")]
    actions = []
    stop = asyncio.Event()

    def control(sid, cid, action, token, **kwargs):
        actions.append((action, token and token["attempt"]))
        cursor = {"start": 0, "events": 1, "resume": 1}.get(action, 2)
        if action == "advance" and actions.count(("advance", "a")) == 1:
            cursor = 1
            stop.set()
        return {"token": {"attempt": "a", "cursor": cursor, "revision": 1},
                "status": "PASS" if cursor == 2 else "READY", "commands": commands, "pending": False,
                "events": [], "results": [], "effects": {}, "unexecuted": []}

    studio.gateway.hybrid_control.side_effect = control
    first = asyncio.run(hybrid.execute_cases(worker, queued, service.get(sid), approval, {CASE}, stop))
    assert first["phase"] == "STOPPED"
    follow_up = service.queue_run_control(sid, "resume", "resume-once")
    second = asyncio.run(hybrid.execute_cases(worker, follow_up, service.get(sid), approval, {CASE}, asyncio.Event()))
    assert second == {"phase": "DONE", "attemptId": first["attemptId"]}
    assert actions == [("start", None), ("advance", "a"), ("events", "a"), ("resume", "a"), ("advance", "a")]
