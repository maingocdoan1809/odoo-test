from __future__ import annotations

import json
import os
from pathlib import Path, PureWindowsPath
import tempfile
from typing import Callable, Literal

from pydantic import BaseModel, ConfigDict, Field

from oqa import OqaError
from oqa.run import prompts

from ..contracts import AnalysisEnvelope
from ..contracts.visibility import visible_text
from .broker import JudgeEvidence, Tool, ToolRegistry
from .scripts import check_script


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CaseInput(Input):
    case_id: str = Field(min_length=1, max_length=512)



class HybridInput(CaseInput):
    action: Literal["start", "events", "resume", "patch", "stop", "export"]
    token: dict | None = None
    locator: str | None = None
    after: int = Field(default=0, ge=0)


class JudgeCase(CaseInput):
    role: Literal["author", "verifier"]


class JudgeAnswer(JudgeCase):
    answer: dict


class RecordingInput(CaseInput):
    jsonl: str = Field(min_length=1, max_length=100_000)


class ScriptInput(CaseInput):
    source: str = Field(min_length=1, max_length=100_000)


class CursorInput(Input):
    after: int = Field(default=0, ge=0)


class ScreenInput(Input):
    screen: str | None = None
    part: int | None = Field(default=None, gt=0)


class LayoutInput(Input):
    layout: list[dict] | dict


class PageInput(Input):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20_000, ge=1, le=24_000)


class CasesInput(Input):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=40)


class TriageInput(CaseInput):
    classification: str
    note: str
    bd_ref: str = ""


def script_file(scripts: Path, case_id: str) -> Path:
    name = f"{case_id}.py"
    path = PureWindowsPath(name)
    if (path.name != name or name in {".py", "..py", "...py"} or path.is_reserved()
            or any(char in name for char in '\\/:<>"|?*\x00')):
        raise OqaError("Case ID cannot be used as an OQA script filename on Windows")
    file = scripts / name
    if not file.resolve().is_relative_to(scripts.resolve()):
        raise OqaError("Script path is outside the approved session directory")
    return file


def _safe(value):
    if isinstance(value, dict):
        return {key: _safe(item) for key, item in value.items()
                if key.lower().replace("_", "") not in {"password", "passwords", "token", "apikey", "authorization", "cookie"}}
    if isinstance(value, list):
        return [_safe(item) for item in value]
    return visible_text(value) if isinstance(value, str) else value


def _page(text: str, page: PageInput) -> dict:
    end = min(len(text), page.offset + page.limit)
    return {"text": visible_text(text[page.offset:end]), "total": len(text), "nextOffset": end if end < len(text) else None}


def build_tools(stage: str, session: dict, gateway, scripts: Path, *, selected: set[str] | None = None,
                submit: Callable | None = None, layout_applied: Callable | None = None,
                guard: Callable | None = None, run_batch: Callable | None = None,
                run_repair: Callable | None = None, bundle: Callable | None = None,
                judge_role: str | None = None, judge_agent: Callable | None = None) -> ToolRegistry:
    sid = session.get("oqa_session_id")
    if not sid:
        raise OqaError("The session has no OQA workbook")

    def need_case(cid: str):
        if selected is not None and cid not in selected:
            raise OqaError("Case is outside the approved snapshot")

    def require_approval():
        if guard is None:
            raise OqaError("An approved review snapshot is required")
        guard()

    def submit_analysis(p: AnalysisEnvelope):
        if p.session_id != session["id"] or p.base_revision != session["revision"]:
            raise OqaError("Proposal does not match the bound Studio session and revision")
        return submit(p)

    def apply_layout(p: LayoutInput):
        if gateway.cases(sid):
            raise OqaError("Workbook layout mapping is only available before OQA has read its cases")
        result = gateway.read_layout(sid, p.layout)
        if layout_applied:
            layout_applied()
        return _safe(result)

    def compile_recording(p: RecordingInput):
        from oqa.cli_compiler import compile_events

        need_case(p.case_id)
        require_approval()
        case = next((c for c in gateway.cases(sid) if c["id"] == p.case_id and c["selected"]), None)
        if case is None:
            raise OqaError("Recording case is not selected")
        analysis = case.get("analysis") or {}
        profile = analysis.get("profile") or session.get("odoo_profile") or "admin"
        try:
            rows = [json.loads(line) for line in p.jsonl.splitlines() if line.strip()]
            compiled = compile_events(rows)
            if set(compiled) != {p.case_id} or any(row["profile"] != profile for row in rows):
                raise OqaError("Recording does not match approved case and profile")
            approved = {step["n"] for step in analysis.get("steps", [])}
            steps = {r["step"]["n"] if isinstance(r["step"], dict) else r["step"]
                     for r in rows if not r["setup"]}
            if not approved or steps != approved:
                raise OqaError("Recording steps do not match approved analysis")
            script = ScriptInput(case_id=p.case_id, source=compiled[p.case_id])
        except (TypeError, ValueError, KeyError, RecursionError) as exc:
            raise OqaError("Invalid CLI recording") from exc
        return write_script(script)

    def write_script(p: ScriptInput):
        require_approval()
        need_case(p.case_id)
        if hasattr(type(gateway), "hybrid_file") and gateway.hybrid_file(sid, p.case_id).is_file():
            raise OqaError("Use a scoped hybrid locator patch for this case")
        if stage == "TRIAGE" and not any(item["case"] == p.case_id and item["repairs_left"] > 0
                                         for item in gateway.repair_queue(sid, scripts)):
            raise OqaError("This case is not eligible for an OQA script repair")
        source = bundle(p.case_id, p.source) if bundle else p.source
        check_script(source)
        file = script_file(scripts, p.case_id)
        scripts.mkdir(parents=True, exist_ok=True)
        pending = None
        try:
            with tempfile.NamedTemporaryFile(dir=scripts, suffix=".tmp", delete=False, mode="w", encoding="utf-8", newline="\n") as handle:
                pending = Path(handle.name)
                handle.write(source)
            os.replace(pending, file)
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)
        return {"caseId": p.case_id, "written": True}

    def lint_script(p: CaseInput):
        require_approval()
        need_case(p.case_id)
        file = script_file(scripts, p.case_id)
        if not file.is_file():
            raise OqaError("Write this testcase script before linting")
        return {"lint": gateway.lint_script(file), **gateway.preflight(sid, p.case_id, file)}

    def evidence(p: CaseInput):
        need_case(p.case_id)
        case = next((item for item in gateway.cases(sid) if item["id"] == p.case_id), None)
        if case is None:
            raise OqaError("OQA case not found")
        result = case.get("result") or {}
        steps = [{"step": item.get("n") or item.get("number"), "status": item.get("status"), "error": item.get("error"),
                  "claims": item.get("claims")} for item in result.get("steps", [])]
        return _safe({"caseId": p.case_id, "verdict": case.get("verdict"), "steps": steps, "error": result.get("error")})

    def run_approved(_):
        require_approval()
        if run_batch is None:
            raise OqaError("This tool turn cannot start an OQA batch")
        return run_batch()

    def triage(p: TriageInput):
        require_approval()
        need_case(p.case_id)
        return {"complete": gateway.triage(sid, p.case_id, p.classification, p.note, p.bd_ref)}

    def repair_selected(_):
        require_approval()
        if run_repair is None:
            raise OqaError("This turn cannot launch a repair")
        return run_repair()

    def read_cases(page: CasesInput):
        cases = [case for case in gateway.cases(sid) if selected is None or case["id"] in selected]
        end = page.offset + page.limit
        return _safe({"cases": [{"id": case["id"], "raw": case["raw"], "analysis": case.get("analysis")}
                                 for case in cases[page.offset:end]], "nextOffset": end if end < len(cases) else None})

    tools = {
        "read_cases": Tool("Read paginated OQA testcase source and imported analysis", CasesInput, read_cases),
        "read_sitemap": Tool("Read the next OQA sitemap segment, or specify screen and part", ScreenInput,
                              lambda p: _safe(gateway.read_case_sitemap(sid, screen=p.screen, part=p.part))),
    }
    if stage in {"ANALYZE", "CHAT_REVIEW"}:
        tools.update({
            "dump_workbook": Tool("Read Excel cell content and layout prompts; follow nextOffset", PageInput,
                                  lambda p: _page(gateway.dump_workbook(sid), p)),
            "analysis_prompt": Tool("Read the native OQA analysis prompt with BD and testcase citations; follow nextOffset", PageInput,
                                    lambda p: _page(gateway.analysis_prompt(sid, selected), p)),
        })
        if submit:
            tools["submit_analysis"] = Tool("Submit a proposed analysis or case patch to Studio review", AnalysisEnvelope, submit_analysis)
    if stage == "ANALYZE":
        tools["read_layout"] = Tool("Map an unrecognized workbook layout before the first analysis", LayoutInput, apply_layout)
    if stage == "CHECK_REVIEW":
        tools["env_gate"] = Tool("Read environment blockers for the reviewed OQA cases", Input,
                                 lambda _: _safe(gateway.environment_gate(sid)))
    if stage in {"PREPARE", "EXECUTE", "TRIAGE"}:
        tools["reference"] = Tool("Read the installed OQA script API", Input, lambda _: prompts.api())
    if stage == "PREPARE":
        tools["compile_recording"] = Tool("Compile one approved CLI JSONL v1 case into its OQA script",
                                          RecordingInput, compile_recording)
        tools.update(write_script=Tool("Write an approved case script using only OQA helpers", ScriptInput, write_script),
                     lint_script=Tool("Check the script with OQA lint and preflight", CaseInput, lint_script))

        def propose_hybrid(p):
            from oqa.hybrid.service import digest
            require_approval()
            need_case(p.case_id)
            recipe = json.loads(p.source)
            checksum = digest(recipe)
            binding = recipe["binding"]
            if binding.get("sid") != sid or binding.get("case") != p.case_id:
                raise OqaError("Wrong hybrid session or case")
            target = gateway.hybrid_file(sid, p.case_id).with_suffix(".proposal.json")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(recipe, ensure_ascii=False), encoding="utf8")
            return {"caseId": p.case_id, "digest": checksum, "requiresApproval": True}

        if hasattr(type(gateway), "hybrid_file"):
            tools["propose_hybrid"] = Tool("Propose a declarative recipe JSON in source for operator approval. "
                                          "Include binding, commands and source point expectations.",
                                          ScriptInput, propose_hybrid)
    if stage in {"EXECUTE", "TRIAGE"}:
        tools["read_test_events"] = Tool("Read OQA events after a cursor", CursorInput,
                                         lambda p: _safe(gateway.events_after(sid, p.after)[-80:]))
        tools["read_evidence"] = Tool("Read checked steps and evidence summary for an approved case", CaseInput, evidence)
    if stage == "EXECUTE":
        tools["run_approved_batch"] = Tool("Start OQA for the explicitly approved snapshot", Input, run_approved)

        def hybrid(p):
            require_approval()
            need_case(p.case_id)
            result = gateway.hybrid_control(sid, p.case_id, p.action, token=p.token,
                                               patch={"locator": p.locator}, after=p.after)
            result["checkpoint"] = result.pop("token")
            return _safe(result)

        if hasattr(type(gateway), "hybrid_control"):
            tools["hybrid_control"] = Tool("Run separately approved hybrid case, read events, resume, stop, "
                                           "export or patch only the paused locator using checkpoint as token",
                                           HybridInput, hybrid)
    if stage == "TRIAGE":
        def pending(_):
            require_approval()
            return {cid: {"round": info["round"], "waiting_for": info["waiting_for"]}
                    for cid, info in gateway.judge_pending(sid).items()
                    if (selected is None or cid in selected)
                    and (not judge_role or judge_role in info["waiting_for"])}

        def check_role(p):
            need_case(p.case_id)
            require_approval()
            if not judge_agent or p.role != judge_role:
                raise OqaError("Judge role is not assigned to this conversation")
            item = gateway.judge_pending(sid).get(p.case_id)
            if not item or p.role not in item["waiting_for"]:
                raise OqaError("Case is not awaiting this judge")

        def read_pack(p):
            check_role(p)
            text = gateway.judge_pack(sid, p.case_id, p.role)
            return JudgeEvidence(text, gateway.judge_image(sid, p.case_id, p.role))

        def submit_verdict(p):
            check_role(p)
            return gateway.submit_judge(sid, p.case_id, p.role, p.answer, agent=judge_agent())

        tools["judge_pending"] = Tool("List pending approved cases", Input, pending)
        if judge_role:
            # A verifier must not see the other judge's answers, script or raw run.
            return ToolRegistry(stage, {
                "judge_pending": tools["judge_pending"],
                "read_judge_pack": Tool("Read the assigned evidence and stamped image", JudgeCase, read_pack),
                "submit_judge": Tool("Submit the assigned independent judgment", JudgeAnswer, submit_verdict),
            })
        tools.update(submit_triage=Tool("Classify a pending OQA failure from its evidence", TriageInput, triage),
                     repair_queue=Tool("List cases eligible for repair under OQA limits", Input,
                        lambda _: _safe([item for item in gateway.repair_queue(sid, scripts)
                                         if selected is None or item["case"] in selected])),
                     write_repair_script=Tool("Update the approved script for a repair-eligible case", ScriptInput, write_script),
                     lint_script=Tool("Check the edited case script with OQA lint and preflight", CaseInput, lint_script),
                     run_repair=Tool("Run edited scripts through native OQA repair gates", Input, repair_selected))
    return ToolRegistry(stage, tools)
