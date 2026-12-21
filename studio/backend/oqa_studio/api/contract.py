from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
import inspect
import re
from typing import Any

from fastapi import FastAPI, File, Form, Header, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import schemas as s
from .command_routes import CommandJob
from .events import SessionEvent


class EventStreamResponse(StreamingResponse):
    media_type = "text/event-stream"


@dataclass(frozen=True)
class Route:
    method: str
    path: str
    operation_id: str
    result: Any = s.Acknowledged
    body: type[s.ContractModel] | None = None
    status: int = 200
    kind: str = "json"
    params: tuple[tuple[str, Any, Any], ...] = field(default_factory=tuple)


_revision = ("base_revision", int, Query(ge=0, alias="baseRevision"))
_idem = ("idempotency_key", str, Header(alias="Idempotency-Key", min_length=1, max_length=128))
_sitemap_profile = ("profile", str, Query(default="admin", min_length=1))
_command_scope = ("scope_key", str, Query(alias="scopeKey", min_length=1))


ROUTES = (
    Route("GET", "/ai-profiles", "listAiProfiles", list[s.AiProfile]),
    Route("POST", "/ai-profiles", "createAiProfile", s.AiProfile, s.AiProfileCreate, 201),
    Route("PATCH", "/ai-profiles/{id}", "updateAiProfile", s.AiProfile, s.AiProfilePatch),
    Route("DELETE", "/ai-profiles/{id}", "deleteAiProfile"),
    Route("POST", "/ai-profiles/{id}/probe", "probeAiProfile", s.AiProbe),
    Route("GET", "/ai-profiles/{id}/models", "listAiModels", list[s.AiModel]),
    Route("GET", "/ai-profiles/{id}/limits", "getAiLimits", s.Limits),
    Route("POST", "/ai-profiles/{id}/login", "startAiLogin", s.LoginAttempt, status=202),
    Route("POST", "/ai-profiles/{id}/logout", "logoutAiProfile"),
    Route("GET", "/login-attempts/{id}", "getLoginAttempt", s.LoginAttempt),
    Route("POST", "/login-attempts/{id}/complete", "completeAiLogin", s.LoginAttempt, s.LoginComplete, 202),
    Route("DELETE", "/login-attempts/{id}", "cancelAiLogin"),
    Route("GET", "/sessions", "listSessions", list[s.SessionSummary], params=(
        ("workspace_ref", str | None, Query(default=None, alias="workspaceRef")),
        ("phase", s.Phase | None, Query(default=None)),
        ("limit", int, Query(default=100, ge=1, le=1000)),
    )),
    Route("POST", "/sessions", "createSession", s.SessionDetail, s.SessionCreate, 201),
    Route("GET", "/sessions/{id}", "getSession", s.SessionDetail),
    Route("POST", "/sessions/{id}/workbooks", "uploadWorkbook", s.WorkbookRevision, status=201, params=(
        ("file", UploadFile, File()), ("base_revision", int, Form(ge=0, alias="baseRevision")),
    )),
    Route("POST", "/sessions/{id}/preflight", "preflightSession", list[s.PreflightItem]),
    Route("POST", "/sessions/{id}/analyze", "analyzeSession", s.JobAccepted, s.AnalyzeRequest, 202),
    Route("POST", "/sessions/{id}/chat", "chatSession", s.JobAccepted, s.ChatRequest, 202),
    Route("POST", "/sessions/{id}/reread", "rereadWorkbook", s.JobAccepted, s.RereadRequest, 202),
    Route("POST", "/sessions/{id}/cases", "addCase", s.CaseView, s.CaseAdd, 201),
    Route("PATCH", "/sessions/{id}/cases/{caseId}", "updateCase", s.CaseView, s.CasePatch),
    Route("DELETE", "/sessions/{id}/cases/{caseId}", "deleteCase", params=(_revision,)),
    Route("POST", "/sessions/{id}/hybrid/prepare", "prepareAllHybrid", s.JobAccepted, s.RevisionRequest, 202),
    Route("POST", "/sessions/{id}/cases/{caseId}/hybrid/prepare", "prepareHybrid", s.JobAccepted, s.RevisionRequest, 202),
    Route("GET", "/sessions/{id}/cases/{caseId}/hybrid/events", "hybridEvents", list[SessionEvent], params=(
        ("after", int, Query(default=0, ge=0)),
    )),
    Route("POST", "/sessions/{id}/proposals/{p}/apply", "applyProposal", s.SessionDetail, s.RevisionRequest),
    Route("POST", "/sessions/{id}/approve", "approveSession", s.JobAccepted, s.ApproveRequest, 202, params=(_idem,)),
    Route("POST", "/sessions/{id}/stop", "stopSession"),
    Route("POST", "/sessions/{id}/resume", "resumeSession", s.JobAccepted, status=202, params=(_idem,)),
    Route("POST", "/sessions/{id}/rerun", "rerunSession", s.JobAccepted, s.RerunRequest, 202, params=(_idem,)),
    Route("POST", "/sessions/{id}/permissions/{requestId}", "resolvePermission", body=s.DecisionRequest),
    Route("POST", "/sessions/{id}/turns/{turnId}/cancel", "cancelTurn"),
    Route("POST", "/sessions/{id}/env-gate/waive", "waiveEnvironmentGate", body=s.WaiverRequest),
    Route("POST", "/sessions/{id}/env-check/sync-lang", "syncLanguage"),
    Route("POST", "/sessions/{id}/env-check/accept-lang", "acceptLanguage"),
    Route("POST", "/sessions/{id}/cases/{caseId}/triage", "triageCase", body=s.TriageRequest),
    Route("POST", "/sessions/{id}/cases/{caseId}/review-pass", "reviewPass", body=s.ReviewPassRequest),
    Route("GET", "/sessions/{id}/events", "getSessionEvents", SessionEvent, kind="sse", params=(
        ("last_event_id", int | None, Header(default=None, ge=0, alias="Last-Event-ID")),
        ("after", int | None, Query(default=None, ge=0)),
    )),
    Route("GET", "/sessions/{id}/report", "getSessionReport", None, kind="xlsx"),
    Route("GET", "/artifacts/{id}", "getArtifact", None, kind="binary"),
    Route("GET", "/workspaces", "listWorkspaces", list[s.WorkspaceView]),
    Route("GET", "/workspaces/{id}", "getWorkspace", s.WorkspaceView),
    Route("PATCH", "/workspaces/{id}", "updateWorkspace", s.WorkspaceView, s.WorkspacePatch),
    Route("GET", "/workspaces/{id}/profiles", "listWorkspaceProfiles", list[s.WorkspaceProfile]),
    Route("POST", "/workspaces/{id}/profiles", "createWorkspaceProfile", s.WorkspaceProfile, s.WorkspaceProfileCreate, 201),
    Route("PATCH", "/workspaces/{id}/profiles/{profileId}", "updateWorkspaceProfile", s.WorkspaceProfile, s.WorkspaceProfilePatch),
    Route("POST", "/workspaces/{id}/check", "checkWorkspace", list[s.WorkspaceCheck]),
    Route("GET", "/workspaces/{id}/sitemap", "getSitemap", s.SitemapView, params=(_sitemap_profile,)),
    Route("POST", "/workspaces/{id}/sitemap/refresh", "refreshSitemap", s.SitemapView, s.SitemapRefresh),
    Route("GET", "/workspaces/{id}/screen-rules", "listScreenRules", list[s.ScreenRule], params=(
        ("screen_ref", str | None, Query(default=None, alias="screenRef")),
    )),
    Route("POST", "/workspaces/{id}/screen-rules", "createScreenRule", s.ScreenRule, s.ScreenRuleCreate, 201),
    Route("PATCH", "/workspaces/{id}/screen-rules/{ruleId}", "updateScreenRule", s.ScreenRule, s.ScreenRulePatch),
    Route("GET", "/workspaces/{id}/knowledge", "listKnowledge", list[s.KnowledgeEntry]),
    Route("POST", "/workspaces/{id}/knowledge", "createKnowledge", s.KnowledgeEntry, s.KnowledgeCreate, 201),
    Route("PATCH", "/workspaces/{id}/knowledge/{knowledgeId}", "updateKnowledge", s.KnowledgeEntry, s.KnowledgePatch),
    Route("DELETE", "/workspaces/{id}/knowledge/{knowledgeId}", "retireKnowledge"),
    Route("POST", "/recordings", "startRecording", s.Recording, s.RecordingStart, 201),
    Route("POST", "/recordings/{id}/stop", "stopRecording", s.Recording),
    Route("POST", "/recordings/{id}/draft", "draftRecording", s.JobAccepted, s.RecordingDraft, 202),
    Route("GET", "/commands", "listCommands", list[s.CommandView], params=(
        ("workspace_ref", str | None, Query(default=None, alias="workspaceRef")),
    )),
    Route("POST", "/commands", "createCommand", s.CommandView, s.CommandCreate, 201),
    Route("POST", "/commands/{key}/revisions", "createCommandRevision", s.CommandView, s.NewCommandRevision, 201),
    Route("POST", "/commands/{key}/revisions/{revision}/test", "testCommand", s.JobAccepted, s.CommandTest, 202,
          params=(_command_scope,)),
    Route("POST", "/commands/{key}/revisions/{revision}/publish", "publishCommand", s.CommandView, params=(_command_scope,)),
    Route("GET", "/command-jobs/{id}", "getCommandJob", CommandJob),
)


def _http_error(request: Request, status: int, code: str, message: str, details=None) -> JSONResponse:
    from uuid import uuid4

    error = s.ErrorResponse(code=code, message=message, details=details,
                            request_id=getattr(request.state, "request_id", None) or uuid4().hex)
    return JSONResponse(error.model_dump(by_alias=True), status_code=status)


def _endpoint(route: Route, handler: Callable | None):
    async def endpoint(**values):
        request = values.pop("request")
        if handler is None:
            return _http_error(request, 501, "NOT_IMPLEMENTED", "Operation is not connected to a service")
        if inspect.iscoroutinefunction(handler):
            return await handler(request, **values)
        return await run_in_threadpool(handler, request, **values)

    parameter = inspect.Parameter
    signature = [parameter("request", parameter.KEYWORD_ONLY, annotation=Request)]
    path_types = {"revision": int, "caseId": s.CaseId}
    signature.extend(parameter(name, parameter.KEYWORD_ONLY, annotation=path_types.get(name, s.SqlId))
                     for name in re.findall(r"\{(\w+)\}", route.path))
    if route.body:
        signature.append(parameter("payload", parameter.KEYWORD_ONLY, annotation=route.body))
    signature.extend(parameter(name, parameter.KEYWORD_ONLY, annotation=annotation, default=default)
                     for name, annotation, default in route.params)
    endpoint.__signature__ = inspect.Signature(signature)
    endpoint.__name__ = route.operation_id
    return endpoint


class SessionCompression:
    """Compress large session snapshots without buffering events or media."""

    def __init__(self, app):
        from starlette.middleware.gzip import GZipMiddleware

        self.app = app
        self.compressed = GZipMiddleware(app, minimum_size=4096, compresslevel=3)

    async def __call__(self, scope, receive, send):
        detail = scope["type"] == "http" and scope["method"] == "GET" and re.fullmatch(
            r"/api/v1/sessions/[^/]+", scope["path"])
        await (self.compressed if detail else self.app)(scope, receive, send)


def create_app(handlers: Mapping[str, Callable] | None = None, *, lifespan=None) -> FastAPI:
    app = FastAPI(title="OQA Studio", version="1.0.0", lifespan=lifespan)
    app.add_middleware(SessionCompression)
    handlers = handlers or {}

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        fields = [{"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]} for error in exc.errors()]
        return _http_error(request, 422, "INVALID_REQUEST", "Request validation failed", fields)

    @app.exception_handler(StarletteHTTPException)
    async def http_exception(request: Request, exc: StarletteHTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
        response = _http_error(request, exc.status_code, detail.get("code", f"HTTP_{exc.status_code}"),
                               detail.get("message", "Request failed"), detail.get("details"))
        response.headers.update(exc.headers or {})
        return response

    async def health() -> s.Acknowledged:
        return s.Acknowledged()

    app.add_api_route("/api/v1/health", health, methods=["GET"], operation_id="getHealth")
    for route in ROUTES:
        responses = {code: {"model": s.ErrorResponse} for code in (400, 404, 409, 422)}
        if route.kind != "json":
            # Errors still use JSON on endpoints whose successful response is SSE or a file.
            responses = {code: {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorResponse"}}}}
                         for code in responses}
        options = {"response_model": route.result}
        if route.kind == "sse":
            responses[200] = {"model": route.result, "description": "Persisted session events ordered by cursor"}
            options = {"response_model": None, "response_class": EventStreamResponse}
        elif route.kind in {"xlsx", "binary"}:
            mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if route.kind == "xlsx" else "application/octet-stream"
            responses[200] = {"content": {mime: {"schema": {"type": "string", "format": "binary"}}}}
            options = {"response_model": None, "response_class": StreamingResponse}
        app.add_api_route(f"/api/v1{route.path}", _endpoint(route, handlers.get(route.operation_id)),
                          methods=[route.method], status_code=route.status, operation_id=route.operation_id,
                          responses=responses, **options)
    return app
