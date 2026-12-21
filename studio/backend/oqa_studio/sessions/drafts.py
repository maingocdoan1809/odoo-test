"""Validate and apply changes to testcase drafts without accessing storage."""
import re
from collections.abc import Mapping
import json

from oqa.hybrid.schema import validate

from ..contracts import AnalysisEnvelope, CasePatch
from .errors import SessionError

RAW_FIELDS = ("title", "precondition", "steps", "expected", "role", "data")
_PATCHES = {"insert", "update", "delete"}


def validate_recipe(recipe, analysis):
    try:
        if set(recipe) != {"commands", "expected"} or len(json.dumps(recipe)) > 128_000:
            raise ValueError("Provide only commands and expected within the recipe size limit")
        if len(recipe["commands"]) > 250:
            raise ValueError("A recipe supports at most 250 commands")
        commands = validate(recipe["commands"], recipe["expected"])
        if {c["step"] for c in commands} != {step["n"] for step in (analysis or {}).get("steps", [])}:
            raise ValueError("Recipe must cover the analysed testcase steps")
        for command in commands:
            target = command["target"]
            if command["op"] == "read" and (not target.get("view") or not (
                    target.get("id") or target.get("draft") or command.get("record"))):
                raise ValueError(f"{command['id']}: bind Read to a form and a record, Save output, or draft")
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise SessionError("INVALID_RECIPE", f"Recipe Hybrid chưa hợp lệ. {exc}") from exc


DEFAULT_RUNNER = "hybrid"


def payload_update(previous: dict, changes: Mapping) -> dict:
    result = {**previous, **changes}
    if not previous:
        result.setdefault("runner", DEFAULT_RUNNER)
    if any(key in changes and changes[key] != previous.get(key) for key in RAW_FIELDS):
        result.setdefault("templates", [])
        if "analysis" not in changes:
            result.update(analysis=None, templates=[])
    if result.get("runner") != "hybrid" or (
            "hybrid_recipe" not in changes and
            any(result.get(key) != previous.get(key) for key in (*RAW_FIELDS, "analysis"))):
        result.pop("hybrid_recipe", None)
    if result.get("hybrid_recipe") is not None:
        validate_recipe(result["hybrid_recipe"], result.get("analysis"))
    return result

_NUMBERED = re.compile(r"^\s*\d+\s*[.)]\s", re.M)


def check_steps_split(envelope: AnalysisEnvelope) -> None:
    """A step holds one action. A cell with several numbered lines must become several steps, or the check lands on the wrong one."""
    for item in envelope.cases:
        for step in item.analysis.steps:
            if len(_NUMBERED.findall(step.action)) > 1:
                raise ValueError(
                    f"{item.analysis.id} step {step.n}: action holds {len(_NUMBERED.findall(step.action))} numbered lines. "
                    "Submit one step per numbered line, with its own n, and put each expected result on the step it belongs to.")


def proposal_operations(envelope: AnalysisEnvelope, existing: dict) -> list[tuple]:
    operations = []
    seen = set()
    for item in envelope.cases:
        cid = item.analysis.id
        if cid not in existing or cid in seen:
            raise SessionError("INVALID_ANALYSIS", "AI phải phân tích các case đã đọc theo mã testcase gốc.")
        seen.add(cid)
        changes = {"analysis": item.analysis.model_dump(mode="json", exclude_none=True),
                   "templates": [t.model_dump(mode="json", by_alias=True) for t in item.templates]}
        if not str(existing[cid].get("title") or "").strip():       # the workbook has no title: the AI names the case, a title from the file is kept
            changes["title"] = item.title
        operations.append((cid, "update", changes))
    for patch in envelope.patches:
        cid, op = patch.get("caseId"), patch.get("op")
        values = patch.get("values", {})
        if (not isinstance(cid, str) or not cid.strip() or cid in seen or op not in _PATCHES or not isinstance(values, dict)
                or (op == "insert") == (cid in existing)):
            raise SessionError("INVALID_ANALYSIS", "Thay đổi AI có thao tác hoặc mã testcase không hợp lệ.")
        if set(values) - {*RAW_FIELDS, "selected", "source", "analysis", "templates"}:
            raise SessionError("INVALID_ANALYSIS", "Bản đề xuất có trường testcase không được phép.")
        if op == "insert" and (not isinstance(values.get("title"), str) or not values["title"].strip()):
            raise SessionError("INVALID_ANALYSIS", "Testcase mới cần tiêu đề.")
        parsed = CasePatch.model_validate({"baseRevision": envelope.base_revision, **values})
        changes = parsed.model_dump(exclude={"base_revision"}, exclude_unset=True, mode="json")
        if changes.get("analysis") and changes["analysis"]["id"] != cid:
            raise SessionError("INVALID_ANALYSIS", "Mã testcase trong phân tích không khớp với thay đổi.")
        if "source" in values:
            raise SessionError("INVALID_ANALYSIS", "Nguồn Excel chỉ do OQA xác nhận.")
        seen.add(cid)
        operations.append((cid, op, changes))
    return operations
