import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from fastapi.testclient import TestClient

from oqa_studio.agents.adapters import ADAPTERS, TurnResult
from oqa_studio.api import account_routes, command_routes, session_routes, workspace_routes
from oqa_studio.api.contract import ROUTES
from oqa_studio.app import create_studio_app
from oqa_studio.bridge.scripts import check_script
from oqa_studio.commands import inline_commands
from oqa_studio.settings import Settings


def _studio(tmp_path):
    app = create_studio_app(Settings(tmp_path / "studio.db", tmp_path / "artifacts"),
                            gateway_factory=lambda _: Mock(), start_worker=False)
    return app


def _configure(app):
    gateway = app.state.oqa
    workspace = {"id": "sales", "envs": {"main": {"url": "http://localhost:8069", "db": ""}},
                 "profiles": [{"name": "qa", "login": "qa"}]}
    gateway.get_workspace.return_value = workspace
    gateway.list_workspaces.return_value = [workspace]
    gateway.lint_script.return_value = []
    gateway.list_knowledge.return_value = []
    gateway.read_sitemap.return_value = {"profile": "qa", "version": "18.0", "actions": [{"xmlid": "sale.order"}]}


def test_every_declared_http_operation_has_a_handler():
    handlers = account_routes.HANDLERS | command_routes.HANDLERS | session_routes.HANDLERS | workspace_routes.HANDLERS
    assert {route.operation_id for route in ROUTES} == handlers.keys()


def test_api_session_and_sse_replay_and_block_cross_origin(tmp_path):
    app = _studio(tmp_path)
    with TestClient(app) as client:
        _configure(app)
        blocked = client.post("/api/v1/ai-profiles", headers={"Origin": "https://other.example"},
                              json={"name": "Other", "provider": "codex"})
        assert blocked.status_code == 403
        assert client.get("/api/v1/health", headers={"Host": "unknown.example"}).status_code == 400
        profile = client.post("/api/v1/ai-profiles", json={"name": "QA", "provider": "codex"})
        assert profile.status_code == 201
        ws = client.get("/api/v1/workspaces").json()[0]
        created = client.post("/api/v1/sessions", json={"workspaceRef": ws["id"], "odooProfile": "qa",
                              "aiProfileId": profile.json()["id"]})
        assert created.status_code == 201
        sid = created.json()["id"]
        route = f"/api/v1/sessions/{sid}"
        workbook = client.post(route + "/workbooks", data={"baseRevision": "0"}, files={"file": ("Sales.xlsx", b"fixture")})
        assert workbook.status_code == 201
        assert client.get(f"/api/v1/artifacts/{workbook.json()['artifactId']}").content == b"fixture"
        added = client.post(route + "/cases", json={"caseId": "TC-1", "title": "Original", "baseRevision": 1})
        assert added.status_code == 201
        stale = client.patch(route + "/cases/TC-1", json={"baseRevision": 1, "title": "Stale"})
        assert stale.status_code == 409 and stale.json()["code"] == "REVISION_CONFLICT"
        job = client.post(route + "/analyze", headers={"Idempotency-Key": "analysis"}, json={"baseRevision": 2})
        assert job.status_code == 202
        assert client.post(route + "/analyze", headers={"Idempotency-Key": "analysis"},
                           json={"baseRevision": 2}).json() == job.json()
        hub = app.state.worker.events
        first = hub.publish(sid, "agent.message.final", {"messageId": "one", "text": "One"})
        second = hub.publish(sid, "agent.message.final", {"messageId": "two", "text": "Two"})

        original = hub.stream

        async def first_available(session_id, cursor):
            async with asyncio.timeout(1):
                stream = original(session_id, cursor)
                try:
                    yield await anext(stream)
                finally:
                    await stream.aclose()

        hub.stream = first_available
        resumed = client.get(route + "/events?after=0", headers={"Last-Event-ID": str(first["id"])})
        assert resumed.headers["content-type"].startswith("text/event-stream")
        assert f"id: {second['id']}" in resumed.text and "One" not in resumed.text
        assert "event: reset" in client.get(route + "/events?after=999").text


def test_command_revision_can_run_test_publish_and_bundle(tmp_path):
    app = _studio(tmp_path)
    source = 'def test(o, data):\n    with o.step(1, "Open"):\n        o.expect_visible(view=bindings["view"])\n'
    with TestClient(app) as client:
        _configure(app)
        app.state.commands.run = Mock(return_value={"verdict": "PASS"})
        payload = {"commandKey": "show_form", "scopeKey": "sales", "source": source,
                   "compatibility": {"workspaceRefs": ["sales"], "screenRefs": ["sale.order"]},
                   "parameters": {"properties": {"view": {"type": "string"}}, "required": ["view"]}}
        response = client.post("/api/v1/commands", json=payload)
        assert response.status_code == 201
        endpoint = "/api/v1/commands/show_form/revisions/1"
        assert client.post(endpoint + "/publish?scopeKey=sales").status_code == 422
        test = client.post(endpoint + "/test?scopeKey=sales", json={"workspaceRef": "sales", "odooProfile": "qa",
                           "bindings": {"view": "form"}})
        assert test.status_code == 202
        id = test.json()["jobId"]

        async def wait_test():
            if task := app.state.commands.tasks.get(id):
                await task

        client.portal.call(wait_test)
        assert client.get(f"/api/v1/command-jobs/{id}").json()["result"]["verdict"] == "PASS"
        assert client.post(endpoint + "/publish?scopeKey=sales").json()["status"] == "published"
        snapshot = {"workspaceRef": "sales", "odooProfile": "qa", "cases": [
            {"caseId": "TC-1", "analysis": {"profile": "qa"}, "templates": [
                {"key": "show_form", "revision": 1, "bindings": {"view": "form"}},
            ]},
        ]}
        templates = app.state.commands.prepare_templates(snapshot)
        code = inline_commands('def test(o, data):\n    with o.step(7, "Case"):\n        o.template("show_form@1")\n', templates["TC-1"])
        check_script(code)
        assert "o.template" not in code and "o.step(7" in code and "o.step(1" not in code
        assert "commandTemp1_bindings" in code


def test_recorder_artifact_drops_values_and_password_fields_and_drafts(tmp_path, monkeypatch):
    app = _studio(tmp_path)
    with TestClient(app) as client:
        _configure(app)
        frame = object()
        page = SimpleNamespace(main_frame=frame, url="http://localhost:8069/web", is_closed=lambda: True,
                               add_init_script=Mock())

        def expose(_name, receive):
            receive({"frame": frame}, {"kind": "change", "field": "partner_id", "value": "Sensitive customer"})
            receive({"frame": frame}, {"kind": "change", "field": "password", "label": "Password"})
            receive({"frame": object()}, {"kind": "click", "field": "foreign_iframe"})

        page.expose_binding = expose
        page.evaluate = Mock()
        open_screen = Mock()
        app.state.recorder.browser = Mock(return_value=SimpleNamespace(page=page, close=Mock(), o=SimpleNamespace(open=open_screen)))
        profile = app.state.repositories.profiles.create(name="QA", provider="codex")
        recording = client.post("/api/v1/recordings", json={"workspaceRef": "sales", "odooProfile": "qa",
                                                           "aiProfileId": profile["id"], "screenRef": "sale.order"})
        assert recording.status_code == 201
        open_screen.assert_called_once_with("sale.order")
        stopped = client.post(f"/api/v1/recordings/{recording.json()['id']}/stop").json()
        data = client.get(f"/api/v1/artifacts/{stopped['artifactId']}").json()
        assert data == {"events": [{"field": "partner_id", "kind": "change"}]}
        ai = AsyncMock(return_value=TurnResult("draft-1", json.dumps({
            "source": 'def test(o, data):\n    with o.step(1, "Open"):\n        o.expect_visible(view="form")\n',
            "parameters": {},
        })))
        monkeypatch.setattr(ADAPTERS["codex"], "turn", ai)
        queued = client.post(f"/api/v1/recordings/{stopped['id']}/draft", json={"commandKey": "captured"})
        assert queued.status_code == 202
        job_id = queued.json()["jobId"]

        async def wait_draft():
            if task := app.state.commands.tasks.get(job_id):
                await task

        client.portal.call(wait_draft)
        draft = client.get(f"/api/v1/command-jobs/{job_id}").json()
        assert draft["result"]["commandKey"] == "captured" and draft["result"]["status"] == "draft"
        prompt = ai.call_args.args[1].prompt
        assert "partner_id" in prompt and "Sensitive customer" not in prompt and "foreign_iframe" not in prompt


def test_stop_cancels_an_execution_job_before_the_worker_claims_it(tmp_path):
    app = _studio(tmp_path)
    with TestClient(app) as client:
        repos = app.state.repositories
        profile = repos.profiles.create(name="QA", provider="codex")
        session = repos.sessions.create(workspace_ref="sales", odoo_env="main", odoo_profile="qa",
                                        ai_profile_id=profile["id"], phase="PREPARING")
        job, _ = repos.jobs.enqueue(session["id"], "execute", "approval", {})
        assert client.post(f"/api/v1/sessions/{session['id']}/stop").status_code == 200
        assert repos.jobs.get(job["id"])["status"] == "cancelled"
        assert repos.jobs.claim_next("another-worker", 100) is None
        assert repos.sessions.get(session["id"])["phase"] == "STOPPED"
