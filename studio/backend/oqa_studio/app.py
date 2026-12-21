from collections.abc import Callable, Mapping
from contextlib import asynccontextmanager
import asyncio
import logging
import os
from pathlib import Path

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from oqa import OqaError

from .agents.accounts import Accounts, config_from_row
from .agents.transport import AgentError, discover_installed_clis
from .api import account_routes, command_routes, session_routes, workspace_routes
from .api.contract import create_app
from .api.local import protect_local, serve_web
from .contracts import ErrorResponse
from .bridge.scripts import ScriptRejected
from .commands import Commands
from .oqa_gateway import OqaGateway
from .persistence.database import Database
from .persistence.repositories import Repositories, RevisionConflict
from .recorder import Recorder
from .contracts.visibility import visible_text
from .sessions.service import SessionError, Sessions
from .sessions.worker import SessionWorker
from .settings import Settings
from uuid import uuid4


async def _worker_loop(worker, stop):
    while not stop.is_set():
        try:
            await worker.loop(stop)
        except Exception:
            logging.getLogger(__name__).exception("Studio worker stopped while processing a job")
            await asyncio.sleep(0.5)


def _known_error(request: Request, exc: Exception):
    code = getattr(exc, "code", "OQA_ERROR" if isinstance(exc, OqaError) else "INVALID_SCRIPT")
    if isinstance(exc, RevisionConflict):
        code = "REVISION_CONFLICT"
    status = 404 if code.endswith("_NOT_FOUND") else 409 if code in {
        "REVISION_CONFLICT", "INVALID_PHASE", "GATE_BLOCKED", "WORKBOOK_IN_USE", "PROFILE_UNAVAILABLE",
        "DUPLICATE_CASE", "PROFILE_BUSY", "PERMISSION_EXPIRED", "TURN_NOT_RUNNING", "LOGIN_IN_PROGRESS",
    } else 422
    error = ErrorResponse(code=code, message=visible_text(str(exc)), details=getattr(exc, "details", None),
                          request_id=getattr(request.state, "request_id", None) or uuid4().hex)
    return JSONResponse(error.model_dump(by_alias=True), status_code=status)


def seed_detected_profiles(repositories, *, detector=discover_installed_clis) -> list[dict]:
    """Seed one default profile per installed CLI on first launch (never overrides user profiles)."""
    if repositories.profiles.list(limit=1):
        return []
    created = []
    for spec in detector():
        created.append(repositories.profiles.create(**spec))
    return created


async def _probe_profiles(app, rows: list[dict]) -> None:
    for row in rows:
        try:
            app.state.ai_probes[row["id"]] = await app.state.accounts.probe(config_from_row(row))
        except Exception:
            logging.getLogger(__name__).debug("Initial CLI probe skipped for %s", row.get("provider"))


def create_studio_app(settings: Settings | None = None, handlers: Mapping[str, Callable] | None = None, *,
                      gateway_factory=OqaGateway, start_worker: bool = True,
                      auto_detect_profiles: bool = False):
    config = settings or Settings.from_environment()
    database = Database(config.database)

    @asynccontextmanager
    async def lifespan(app):
        await run_in_threadpool(database.migrate)
        app.state.settings = config
        app.state.repositories = Repositories(database)
        app.state.oqa = gateway_factory(config.artifact_root)
        app.state.sessions = Sessions(app.state.repositories, app.state.oqa, config.artifact_root)
        app.state.worker = SessionWorker(app.state.sessions)
        app.state.accounts = Accounts()
        app.state.ai_probes = {}
        app.state.commands = Commands(app.state.repositories, app.state.oqa, config.artifact_root)
        app.state.recorder = Recorder(app.state.repositories.entity("recording"), config.artifact_root)
        stop = asyncio.Event()
        if auto_detect_profiles and os.environ.get("OQA_STUDIO_NO_AUTODETECT") != "1":
            await run_in_threadpool(seed_detected_profiles, app.state.repositories)
        if start_worker:
            await run_in_threadpool(app.state.worker.reconcile_expired)
        background = asyncio.create_task(_worker_loop(app.state.worker, stop)) if start_worker else None
        probe_task = (
            asyncio.create_task(_probe_profiles(app, app.state.repositories.profiles.list(limit=100)))
            if auto_detect_profiles and os.environ.get("OQA_STUDIO_NO_AUTODETECT") != "1"
            else None
        )
        try:
            yield
        finally:
            stop.set()
            if probe_task and not probe_task.done():
                probe_task.cancel()
            if background:
                for signal in app.state.worker.running.values():
                    signal.set()
                try:
                    await asyncio.wait_for(background, 12)
                except TimeoutError:
                    pass
            await app.state.accounts.close()
            await app.state.recorder.close()
            await app.state.commands.close()

    defaults = account_routes.HANDLERS | session_routes.HANDLERS | workspace_routes.HANDLERS | command_routes.HANDLERS
    app = create_app(defaults | dict(handlers or {}), lifespan=lifespan)
    for error_type in (SessionError, OqaError, RevisionConflict, AgentError, ScriptRejected):
        app.add_exception_handler(error_type, _known_error)
    protect_local(app)
    dist = Path(os.environ.get("OQA_STUDIO_WEB_DIST") or Path(__file__).resolve().parents[2] / "web" / "dist")
    serve_web(app, dist)
    return app


app = create_studio_app(auto_detect_profiles=True)
