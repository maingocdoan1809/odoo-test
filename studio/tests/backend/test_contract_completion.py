from unittest.mock import Mock

from fastapi.testclient import TestClient

from oqa_studio.api.schemas import AiProfileCreate, AiProfilePatch, AnalysisEnvelope, CasePatch
from oqa_studio.app import create_studio_app
from oqa_studio.oqa_locator import locate_oqa_root
from oqa_studio.settings import Settings


def test_delete_profile_removes_unused_and_preserves_existing_session(tmp_path):
    app = create_studio_app(Settings(tmp_path / "studio.db", tmp_path / "artifacts"))
    with TestClient(app) as client:
        repo = app.state.repositories
        request = AiProfileCreate(name="Auto QA", provider="agy", policy="auto")
        assert AiProfilePatch(policy="auto").policy == "auto"
        unused = repo.profiles.create(**request.model_dump())
        used = repo.profiles.create(**request.model_dump(exclude={"name"}), name="Existing QA")
        session = repo.sessions.create(workspace_ref="sales", odoo_env="main", odoo_profile="admin", ai_profile_id=used["id"])
        assert client.delete(f"/api/v1/ai-profiles/{unused['id']}").json() == {"ok": True}
        assert repo.profiles.get(unused["id"]) is None
        assert client.delete(f"/api/v1/ai-profiles/{unused['id']}").status_code == 404
        assert client.delete(f"/api/v1/ai-profiles/{used['id']}").json() == {"ok": True}
        assert not repo.profiles.get(used["id"])["enabled"]
        assert repo.sessions.get(session["id"])["ai_profile_id"] == used["id"]


def test_session_snapshot_keeps_original_diff_and_serves_only_scoped_images(tmp_path):
    app = create_studio_app(Settings(tmp_path / "studio.db", tmp_path / "artifacts"))
    native_root = tmp_path / "native" / "cases"
    native_root.mkdir(parents=True)
    screenshot = native_root / "step.png"
    screenshot.write_bytes(b"example-screenshot")
    unrelated = tmp_path / "outside.png"
    unrelated.write_bytes(b"private-file")
    native_cases = [{"id": "TC-1", "raw": {"title": "Original"}, "selected": True, "status": "DONE", "verdict": "FAIL",
                     "result": {"steps": [{"n": 1, "status": "FAIL", "checks": [{"detail": "Still pending"}],
                        "point_status": [{"text": "Confirmed"}], "evidence": [
                            {"phase": "before", "path": str(screenshot)}, {"phase": "after", "path": str(unrelated)}]}]}}]
    with TestClient(app) as client:
        repos, service = app.state.repositories, app.state.sessions
        profile = repos.profiles.create(name="QA", provider="codex")
        sid = repos.sessions.create(workspace_ref="sales", odoo_env="main", odoo_profile="qa", ai_profile_id=profile["id"])["id"]
        workbook = service.put_workbook(sid, "Cases.xlsx", b"test-fixture", 0)
        repos.sessions.bind_oqa(sid, "native-1")
        repos.sessions.update(sid, phase="ANALYZING")
        service.seed_cases(sid, native_cases, 1)
        repos.sessions.update(sid, phase="REVIEW")
        gate = {"items": [{"id": "clock", "status": "missing"}], "unresolved": ["clock"]}
        service.gateway = Mock()
        service.gateway.cases.return_value = native_cases
        service.gateway.strategy_hash.return_value = "sha"
        service.gateway.evidence_root.return_value = native_root
        service.gateway.environment_gate.return_value = gate
        service.gateway.review_queues.return_value = ({"TC-1": "Still pending"}, {})
        service.usage.create(ai_profile_id=profile["id"], session_id=sid, kind="usage", occurred_at=1,
                             payload={"availability": "available", "sessionTokens": 5, "provider": "codex", "timestamp": 1})
        service.propose(AnalysisEnvelope(session_id=sid, base_revision=1, workbook_revision_id=workbook["id"],
                                         operation="chat_patch", patches=[{
                                             "caseId": "TC-1", "op": "update", "values": {"title": "AI update"}}]))
        service.change_case(sid, "TC-1", CasePatch(base_revision=1, title="Edited by tester"))
        response = client.get(f"/api/v1/sessions/{sid}")
        assert response.status_code == 200
        snapshot = response.json()
        proposal = snapshot["proposals"][0]
        assert proposal["status"] == "stale"
        assert proposal["changes"][0]["before"]["title"] == "Original"
        assert proposal["changes"][0]["after"]["title"] == "AI update"
        assert snapshot["blockers"] == gate["items"]
        assert snapshot["usage"]["sessionTokens"] == 5
        assert snapshot["counts"] == {"FAIL": 1}
        assert snapshot["pendingTriage"] == [{"caseId": "TC-1", "reason": "Still pending"}]
        case = snapshot["cases"][0]
        assert case["title"] == "Edited by tester"
        step = case["result"]["steps"][0]
        assert step["expected"] == ["Confirmed"] and step["actual"] == ["Still pending"]
        assert "afterArtifactId" not in step and str(native_root) not in response.text
        assert client.get(f"/api/v1/artifacts/{step['beforeArtifactId']}").content == screenshot.read_bytes()
        assert client.get("/api/v1/artifacts/outside.png").status_code == 404


def test_locator_supports_legacy_checkout_and_prefers_plugin_layout(tmp_path, monkeypatch):
    monkeypatch.delenv("OQA_STUDIO_OQA_ROOT", raising=False)
    legacy = tmp_path / "oqa"
    legacy.mkdir()
    (legacy / "__init__.py").touch()
    assert locate_oqa_root(tmp_path) == tmp_path
    bundled = tmp_path / "plugin" / "oqa"
    bundled.mkdir(parents=True)
    (bundled / "__init__.py").touch()
    assert locate_oqa_root(tmp_path) == bundled.parent


def test_limits_endpoint_matches_response_schema(tmp_path):
    from unittest.mock import AsyncMock

    app = create_studio_app(Settings(tmp_path / "studio.db", tmp_path / "artifacts"))
    with TestClient(app) as client:
        profile = app.state.repositories.profiles.create(name="Agy", provider="agy", policy="auto")
        app.state.accounts.limits = AsyncMock(return_value={
            "availability": "available",
            "windows": [{"label": "Gemini Models · 5 giờ", "usedPercent": 54, "resetAt": 1797670059000}],
            "timestamp": 1797660000000,
            "provider": "agy",
        })
        response = client.get(f"/api/v1/ai-profiles/{profile['id']}/limits")
        assert response.status_code == 200
        assert response.json() == {
            "availability": "available",
            "windows": [{"label": "Gemini Models · 5 giờ", "usedPercent": 54.0, "resetAt": 1797670059000}],
            "timestamp": 1797660000000,
        }


def test_sitemap_endpoint_filters_extra_native_fields(tmp_path):
    app = create_studio_app(Settings(tmp_path / "studio.db", tmp_path / "artifacts"))
    with TestClient(app) as client:
        app.state.oqa.read_sitemap = Mock(return_value={
            "profile": "admin",
            "version": 19,
            "built": 1797660000,
            "screens": {"sale.action_orders": {}},
            "actions": [{"xmlid": "sale.action_orders", "name": "Orders", "model": "sale.order", "menu": "Sales"}],
            "catalog": {"menus": [], "views": []},
        })
        response = client.get("/api/v1/workspaces/rtd/sitemap?profile=admin")
        assert response.status_code == 200
        body = response.json()
        assert body["profile"] == "admin"
        assert body["version"] == "19"
        assert len(body["actions"]) == 1
        assert "built" not in body and "screens" not in body


