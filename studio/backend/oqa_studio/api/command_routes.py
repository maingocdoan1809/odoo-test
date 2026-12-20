from fastapi import HTTPException
from starlette.responses import FileResponse

from ..evidence import get_evidence
from .schemas import CommandView, ContractModel


class CommandTestResult(ContractModel):
    verdict: str
    error: str = ""


class CommandJob(ContractModel):
    id: str
    action: str
    status: str
    command_id: str | None = None
    result: CommandView | CommandTestResult | None = None
    error: str | None = None


def _recording(row):
    if not row:
        raise HTTPException(404, {"code": "RECORDING_NOT_FOUND", "message": "Recording was not found"})
    fields = ("id", "status", "artifact_id", "workspace_ref", "odoo_env", "odoo_profile", "screen_ref", "session_id", "ai_profile_id")
    return {key: row[key] for key in fields}


async def start_recording(request, payload):
    state = request.app.state
    ws = state.oqa.get_workspace(payload.workspace_ref)
    if payload.odoo_env not in ws["envs"] or payload.odoo_profile not in {row["name"] for row in ws["profiles"]}:
        raise HTTPException(422, {"code": "INVALID_ENVIRONMENT", "message": "Unknown Odoo environment or profile"})
    if payload.screen_ref:
        catalog = state.oqa.read_sitemap(payload.workspace_ref, payload.odoo_profile)
        if not any(item.get("xmlid") == payload.screen_ref for item in catalog.get("actions", [])):
            raise HTTPException(422, {"code": "INVALID_SCREEN", "message": "Screen must be an action in the workspace sitemap"})
    if payload.session_id:
        session = state.sessions.get(payload.session_id)
        if (session["workspace_ref"], session["odoo_env"], session["odoo_profile"]) != (
                payload.workspace_ref, payload.odoo_env, payload.odoo_profile):
            raise HTTPException(409, {"code": "INVALID_SESSION", "message": "Recording must use its session environment"})
    if payload.ai_profile_id and not state.repositories.profiles.get(payload.ai_profile_id):
        raise HTTPException(404, {"code": "PROFILE_NOT_FOUND", "message": "AI profile was not found"})
    row = await state.recorder.start(payload, ws["envs"][payload.odoo_env]["url"], state.commands.save_recording)
    return _recording(row)


async def stop_recording(request, id):
    return _recording(await request.app.state.recorder.stop(id))


async def draft_recording(request, id, payload):
    state = request.app.state
    row = state.recorder.repo.get(id)
    _recording(row)
    return state.commands.draft(row, payload.command_key, payload.instructions)


def list_commands(request, workspace_ref):
    return request.app.state.commands.list(workspace_ref)


def create_command(request, payload):
    return request.app.state.commands.create(payload.command_key, payload, first=True)


def new_revision(request, key, payload):
    return request.app.state.commands.create(key, payload, first=False)


async def test_command(request, key, revision, scope_key, payload):
    return request.app.state.commands.test(scope_key, key, revision, payload)


def publish_command(request, key, revision, scope_key):
    return request.app.state.commands.publish(scope_key, key, revision)


def read_job(request, id):
    row = request.app.state.commands._job(id)
    if row is None:
        raise HTTPException(404, {"code": "JOB_NOT_FOUND", "message": "Command job was not found"})
    return row


def artifact(request, id):
    commands = request.app.state.commands
    if len(id) == 32 and all(c in "0123456789abcdef" for c in id):
        root = commands.root / "command-artifacts"
        recording = commands.artifact(id, "json").resolve()
        if recording.parent == root and recording.is_file():
            return FileResponse(recording, media_type="application/json")
        workbook = commands.repos.entity("workbook_revision").list(artifact_id=id, limit=1)
        if workbook:
            source = request.app.state.sessions.workbook_path(workbook[0]).resolve()
            if source.is_relative_to(commands.root / "sessions") and source.is_file():
                return FileResponse(source, filename=workbook[0]["filename"])
        revisions = commands.repo.list(artifact_id=id, limit=1)
        if revisions and (source := commands._source(revisions[0])).is_file():
            return FileResponse(source, media_type="text/plain; charset=utf-8")
    return get_evidence(request, id)


HANDLERS = {
    "startRecording": start_recording, "stopRecording": stop_recording, "draftRecording": draft_recording,
    "listCommands": list_commands, "createCommand": create_command, "createCommandRevision": new_revision,
    "testCommand": test_command, "publishCommand": publish_command, "getCommandJob": read_job, "getArtifact": artifact,
}
