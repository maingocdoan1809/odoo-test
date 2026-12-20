import json
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError
import pytest

from oqa_studio.api.contract import ROUTES, create_app
from oqa_studio.api.events import SessionEvent
from oqa_studio.api.schemas import AiProfileCreate, AnalysisEnvelope
from oqa_studio.app import create_studio_app
from oqa_studio.settings import Settings


def test_exported_spec_matches_all_route_contracts():
    spec = create_app().openapi()
    file = Path(__file__).resolve().parents[2] / "shared-contract" / "openapi.json"
    assert spec == json.loads(file.read_text(encoding="utf-8"))
    assert len({route.operation_id for route in ROUTES}) == len(ROUTES)
    for route in ROUTES:
        operation = spec["paths"][f"/api/v1{route.path}"][route.method.lower()]
        assert operation["operationId"] == route.operation_id
        assert operation["responses"]["422"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
    sse = spec["paths"]["/api/v1/sessions/{id}/events"]["get"]["responses"]["200"]["content"]
    assert sse["text/event-stream"]["schema"]["discriminator"]["propertyName"] == "kind"
    upload = spec["paths"]["/api/v1/sessions/{id}/workbooks"]["post"]["requestBody"]
    assert set(upload["content"]) == {"multipart/form-data"}


def test_validation_errors_hide_submitted_credentials_and_use_shared_format():
    client = TestClient(create_app())
    response = client.post("/api/v1/login-attempts/abc/complete", json={"code": {"value": "sensitive-value"}})
    assert response.status_code == 422
    assert set(response.json()) == {"code", "message", "details", "requestId"}
    assert "sensitive-value" not in response.text


def test_route_adapter_delivers_typed_payload_and_path_query_values():
    calls = []

    def update(_request, id, caseId, payload):
        calls.append((id, caseId, payload.base_revision))
        return {"caseId": caseId, "title": payload.title, "revision": 4}

    client = TestClient(create_app({"updateCase": update}))
    reply = client.patch("/api/v1/sessions/s1/cases/Sales!02@7", json={"baseRevision": 3, "title": "Check sales order"})
    assert reply.status_code == 200
    assert reply.json()["caseId"] == "Sales!02@7"
    assert calls == [("s1", "Sales!02@7", 3)]


def test_backend_can_receive_workbook_with_fixed_multipart_field_names():
    async def upload(_request, id, file, base_revision):
        assert id == "s1" and base_revision == 0
        assert await file.read() == b"test"
        return {"id": "wb1", "revision": 1, "artifactId": "f1", "fileHash": "test", "filename": file.filename, "createdAt": 0}

    client = TestClient(create_app({"uploadWorkbook": upload}))
    reply = client.post("/api/v1/sessions/s1/workbooks", data={"baseRevision": "0"},
                        files={"file": ("fixture.xlsx", b"test")})
    assert reply.status_code == 201


def test_backend_boot_migrates_metadata_and_exposes_dependencies(tmp_path):
    config = Settings(tmp_path / "studio.db", tmp_path / "artifacts")
    app = create_studio_app(config)
    assert not config.database.exists()
    with TestClient(app) as client:
        assert client.get("/api/v1/health").json() == {"ok": True}
        assert config.database.exists()
        assert app.state.repositories.profiles.list() == []
        assert app.state.oqa.artifact_root == config.artifact_root


def test_ai_profile_disallows_credentials_and_unknown_providers():
    with pytest.raises(ValidationError):
        AiProfileCreate(name="Unknown", provider="other")
    with pytest.raises(ValidationError):
        AiProfileCreate(name="Codex", provider="codex", apiKey="sensitive")


def test_analysis_keeps_native_oqa_keys_and_rejects_a_missing_oracle():
    step = {"n": 1, "action": "Click", "expected": "Done", "oracle": {"source": "testcase", "ref": "Cases!B2", "quote": "Done"}}
    analysis = {"id": "Đơn hàng!TC 01", "verdict": "ready", "profile": "sales", "lang": "vi_VN",
                "screens": ["sale.action_orders"], "under_test": [["sale.order", "action_confirm"]], "steps": [step]}
    payload = {"sessionId": "s1", "baseRevision": 3, "workbookRevisionId": "wb1", "operation": "initial_analysis",
               "cases": [{"title": "Check order", "analysis": analysis}]}
    result = AnalysisEnvelope.model_validate(payload).model_dump(mode="json", by_alias=True)
    assert result["cases"][0]["analysis"]["under_test"] == [["sale.order", "action_confirm"]]
    step.pop("oracle")
    with pytest.raises(ValidationError, match="oracle"):
        AnalysisEnvelope.model_validate(payload)


def test_sse_models_validate_kind_payload_pair():
    events = TypeAdapter(SessionEvent)
    envelope = {"id": 1, "occurredAt": 0, "source": "agent", "kind": "agent.message.delta", "payload": {"messageId": "msg", "text": "Working"}}
    assert events.validate_python(envelope).payload.text == "Working"
    with pytest.raises(ValidationError):
        events.validate_python({**envelope, "kind": "oqa.step.started"})
