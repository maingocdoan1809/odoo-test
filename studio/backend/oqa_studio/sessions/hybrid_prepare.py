"""Prepare a declarative Hybrid draft without granting execution rights."""
from pydantic import Field, JsonValue

from oqa import OqaError
from oqa.command_spec import CALLS
from oqa.hybrid.schema import OPS

from ..agents.transport import AgentError
from ..contracts import CasePatch
from ..bridge.broker import Tool, ToolRegistry
from ..bridge.oqa_tools import Input, ScreenInput
from .drafts import validate_recipe
from .errors import SessionError


class RecipeInput(Input):
    commands: list[dict[str, JsonValue]] = Field(min_length=1, max_length=250)
    expected: dict[str, JsonValue]


async def prepare_case(worker, job, cancelled):
    return await _prepare(worker, job, cancelled, job["payload"]["caseId"], job["payload"]["baseRevision"])


def needs_recipe(row) -> bool:
    case = row["payload"]
    analysis = case.get("analysis") or {}
    return bool(row["selected"] and case.get("runner") == "hybrid" and analysis.get("verdict") == "ready"
                and not case.get("hybrid_recipe"))


async def prepare_all(worker, job, cancelled):
    """One recipe per selected, ready case that has none. A case the AI cannot prepare is reported and the next one goes on."""
    sessions = worker.sessions
    done, failed = [], {}
    for row in sessions.cases(job["session_id"]):
        if cancelled.is_set():
            break
        if not needs_recipe(row):
            continue
        cid = row["case_id"]
        revision = sessions.get(job["session_id"])["revision"]
        try:
            await _prepare(worker, job, cancelled, cid, revision)
            done.append(cid)
        except (AgentError, OqaError, SessionError) as error:
            if getattr(error, "code", "") == "TURN_CANCELLED":
                raise
            failed[cid] = str(error)[:300]
            worker.events.publish(job["session_id"], "session.gate.updated", {"conditions": [
                {"code": getattr(error, "code", "HYBRID_PREPARE_FAILED"), "message": f"{cid}: {str(error)[:300]}"}]},
                job_id=job["id"], case_id=cid)
    if failed and not done:
        raise SessionError("TOOL_GAP", "AI chưa soạn được recipe Hybrid cho case nào.")
    return {"prepared": done, "failed": failed}


async def _prepare(worker, job, cancelled, cid, revision):
    sessions = worker.sessions
    session = sessions.get(job["session_id"])
    sessions._check(session, revision, phases={"REVIEW"})
    row = next((current for current in sessions.cases(session["id"]) if current["case_id"] == cid), None)
    if not row or not row["selected"] or row["payload"].get("runner") != "hybrid":
        raise SessionError("GATE_BLOCKED", "Testcase Hybrid không còn được chọn.")
    case = row["payload"]
    candidates = []

    def submit(data):
        if cancelled.is_set() or candidates:
            raise OqaError("The recipe proposal is closed")
        recipe = data.model_dump(mode="json")
        try:
            validate_recipe(recipe, case.get("analysis"))
        except SessionError as exc:
            raise OqaError(str(exc)) from exc
        candidates.append(recipe)
        return {"submitted": True}

    def read_screen(data):
        return worker.gateway.read_case_sitemap(session["oqa_session_id"], screen=data.screen, part=data.part)

    registry = ToolRegistry("HYBRID_PREPARE", {
        "read_sitemap": Tool("Read Odoo menu, actions and field metadata; page using part", ScreenInput, read_screen),
        "submit_recipe": Tool("Submit declarative commands and source expectations for operator review", RecipeInput, submit),
    })
    await worker._turn(job, session, "HYBRID_PREPARE", registry, cancelled, {
        "caseId": cid, "testcase": case,
        "operationArguments": {
            op: {"required": CALLS[op][1], "optional": CALLS[op][2]} for op in sorted(OPS & CALLS.keys())
        } | {"set": {"required": ["values"]}, "read": {"required": ["field"]},
             "line.new": {"required": ["field", "control"]}, "line.input": {"required": ["field", "line", "values"]},
             "autosave": {"required": []}},
    })
    if cancelled.is_set() or not candidates:
        raise SessionError("TOOL_GAP", "AI chưa gửi được recipe Hybrid hợp lệ.")
    draft = sessions.change_case(session["id"], cid, CasePatch(baseRevision=revision, hybridRecipe=candidates[0]))
    worker.events.publish(session["id"], "session.hybrid.recipe", {"caseId": cid, "revision": draft["revision"]},
                           job_id=job["id"], case_id=cid)
    return {"caseId": cid, "revision": draft["revision"]}
