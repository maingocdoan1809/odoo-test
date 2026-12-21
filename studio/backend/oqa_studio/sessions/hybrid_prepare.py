"""Prepare a declarative Hybrid draft without granting execution rights."""
from pydantic import Field, JsonValue

from oqa import OqaError
from oqa.command_spec import CALLS
from oqa.hybrid.schema import OPS

from ..contracts import CasePatch
from ..bridge.broker import Tool, ToolRegistry
from ..bridge.oqa_tools import Input, ScreenInput
from .drafts import validate_recipe
from .errors import SessionError


class RecipeInput(Input):
    commands: list[dict[str, JsonValue]] = Field(min_length=1, max_length=250)
    expected: dict[str, JsonValue]


async def prepare_case(worker, job, cancelled):
    sessions = worker.sessions
    session = sessions.get(job["session_id"])
    payload = job["payload"]
    cid, revision = payload["caseId"], payload["baseRevision"]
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
