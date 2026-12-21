from __future__ import annotations

import asyncio
from collections.abc import Mapping
from concurrent.futures import Future
import json
import subprocess
from threading import Lock
from uuid import uuid4

from pydantic import ValidationError

from oqa import OqaError
from oqa.run.verdict import MAX_ROUNDS

from ..agents.accounts import config_from_row, engine_plugin_version, skill_file, skill_version
from ..agents.adapters import ADAPTERS, Turn
from ..agents.transport import AgentError
from ..contracts import AnalysisEnvelope
from ..bridge.broker import scoped_server
from ..bridge.oqa_tools import build_tools, script_file
from ..bridge.scripts import ScriptRejected, check_script
from ..persistence.repositories import RevisionConflict, utc_ms
from ..contracts.visibility import visible_text
from .drafts import check_steps_split
from .events import SessionEvents
from .service import SessionError, Sessions


LEASE_MS = 45_000
TURN_INSTRUCTIONS = {
    "ANALYZE": "Analyse the selected OQA testcase workbook following the analyze skill below. Do not use a parser: read the whole workbook with dump_workbook, map every testcase with read_layout (read merged blocks as the skill says), then submit one versioned analysis envelope using submit_analysis. Preserve native OQA oracle quotes, IDs, fields and numbering. Ask the tester about anything unclear through questions with verdict needs_info.",
    "CHAT_REVIEW": "Answer the tester about this OQA workbook. For a requested edit or reread, use submit_analysis to propose patches. Do not apply any change or start a test. Read source using the OQA tools.",
    "PREPARE": "Use the approved snapshot and OQA API reference. For each approved case, generate only def test(o, data) and send it to write_script. Use lint_script and fix blocked scripts. Keep each approved step and its UI evidence. Do not start the batch yet.",
    "HYBRID_PREPARE": (
        "Translate the assigned testcase into a declarative Hybrid recipe. Read Odoo metadata using read_sitemap "
        "and then call submit_recipe with commands and expected. Keep the original numbered source steps and assertions. "
        "A command has id, step, op, args, target (model and view) and optional locator, point, or record. "
        "The expected map uses each source point as key and [op,args] as value. Read uses args={field}. "
        "Bind writes to target.id, a previous New command in target.draft, or an earlier Save output in record. "
        "Read after Save must set record to the Save command id. To use a Read output in another command, "
        "use a JSON object {ref:<read command id>} in the relevant argument, never a string placeholder. "
        "Save needs target.marker={field,value}, where value is '{attempt}.<save-command-id>', target.action_xmlid "
        "for reopening, and target.post with string postconditions. Apply the same marker in the Set command. "
        "Split field effects into individual commands. For relational fields use the exact display text. "
        "Open uses args={action:technical_action_xmlid} and New uses args={}. A parent form's embedded list uses "
        "line.new with exactly args={field:<technical one2many field>,control:<visible Add label>}, then "
        "line.input with exactly args={field:<same one2many>,line:<line.new command id>,"
        "values:{<line field>:<scalar>}}. Both target objects must be identical and refer to the parent draft. "
        "Use expect.field with args={name:<technical field>,equals:<display value>}; expected must mirror its args. "
        "Use the actual displayed UI status, not the backend selection key, for assertions on the screen. "
        "Use technical menu/action XML IDs from metadata. Use Search only for a field offered by the Odoo search box. "
        "If the saved reference is not searchable, search using the read document number; verify the exact reference in the form. "
        "If a required action or expected result cannot be represented, report the gap. Do not start Odoo or write Python."
    ),
    "JUDGE": "Work independently. Use judge_pending and read_judge_pack for each assigned case. "
             "Inspect the stamped image yourself and submit_judge according to the pack. Never guess the stamp.",
    "TRIAGE": "Use read_test_events and read_evidence. Classify pending failures using submit_triage when clear. Use repair_queue, write_repair_script, lint_script and run_repair for eligible script errors. Report uncertain cases for the tester. Never change the approved expected result.",
}


def stage_skill(skill: Path, stage: str) -> str:
    """The skill body of one stage, kept next to the main skill (skills/analyze/SKILL.md for ANALYZE)."""
    name = {"ANALYZE": "analyze"}.get(stage)
    path = skill.parent.parent / name / "SKILL.md" if name else None
    return path.read_text(encoding="utf-8-sig") if path and path.is_file() else ""


class SessionWorker:
    def __init__(self, sessions: Sessions, *, adapters: Mapping | None = None, skill_lookup=skill_file):
        self.sessions = sessions
        self.repos = sessions.repos
        self.messages = self.repos.entity("chat_message")
        self.turns = self.repos.entity("agent_turn")
        self.attempts = self.repos.entity("run_attempt")
        self.permissions = self.repos.entity("permission_request")
        self.usage = self.repos.entity("agent_usage_snapshot")
        self.gateway = sessions.gateway
        self.events = SessionEvents(self.repos)
        self.adapters = ADAPTERS if adapters is None else adapters
        self.skill_lookup = skill_lookup
        self.identity = uuid4().hex
        self.running: dict[str, asyncio.Event] = {}
        self.waiting: dict[str, asyncio.Future] = {}

    async def run_one(self) -> bool:
        job = self.repos.jobs.claim_next(self.identity, LEASE_MS)
        if job is None:
            return False
        cancelled = asyncio.Event()
        self.running[job["id"]] = cancelled
        heartbeat = asyncio.create_task(self._heartbeat(job["id"], cancelled))
        try:
            if job["kind"] in {"analyze", "reread", "chat"}:
                result = await self._review_job(job, cancelled)
            elif job["kind"] == "hybrid_prepare":
                from .hybrid_prepare import prepare_case
                result = await prepare_case(self, job, cancelled)
            elif job["kind"] == "hybrid_prepare_all":
                from .hybrid_prepare import prepare_all
                result = await prepare_all(self, job, cancelled)
            elif job["kind"] in {"execute", "resume", "rerun"}:
                result = await self._execute_job(job, cancelled)
            else:
                raise SessionError("UNSUPPORTED_JOB", "Công việc chưa có worker xử lý.")
            self.repos.jobs.finish(job["id"], self.identity, "succeeded", result)
        except (AgentError, OqaError, SessionError, ValidationError, ScriptRejected, RevisionConflict, OSError, ValueError) as error:
            code = getattr(error, "code", "OQA_JOB_FAILED")
            message = visible_text(str(error))[:1500] if not isinstance(error, ValidationError) else "AI proposal validation failed"
            status = "cancelled" if cancelled.is_set() or code == "TURN_CANCELLED" else "failed"
            state = self.sessions.get(job["session_id"])
            if state["phase"] in {"ANALYZING", "PREPARING"}:
                phase = "REVIEW" if self.sessions.cases(state["id"]) else "DRAFT"
                self.repos.sessions.update(state["id"], phase=phase, blocked_reason=message)
            self.events.publish(state["id"], "session.gate.updated", {"conditions": [{"code": code, "message": message}]},
                                job_id=job["id"])
            self.repos.jobs.finish(job["id"], self.identity, status, {"code": code, "message": message})
        except asyncio.CancelledError:
            cancelled.set()
            raise
        except Exception:
            self.repos.jobs.finish(job["id"], self.identity, "failed", {"code": "INTERNAL_ERROR", "message": "Studio worker failed"})
            raise
        finally:
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)
            self.running.pop(job["id"], None)
        return True

    async def loop(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            if await self.run_one():
                continue
            try:
                await asyncio.wait_for(stop.wait(), 0.25)
            except TimeoutError:
                continue

    async def _heartbeat(self, job_id: str, cancelled: asyncio.Event) -> None:
        while not cancelled.is_set():
            await asyncio.sleep(LEASE_MS / 3000)
            with self.repos.db.write() as conn:
                result = conn.execute("UPDATE job SET lease_until=?, updated_at=? WHERE id=? AND lease_owner=? AND status='running'",
                                      (utc_ms() + LEASE_MS, utc_ms(), job_id, self.identity))
                if result.rowcount != 1:
                    cancelled.set()

    def reconcile_expired(self) -> list[str]:
        """Recover the local queue after restart without replaying a side effect."""
        affected = []
        with self.repos.db.write() as conn:
            rows = conn.execute("SELECT * FROM job WHERE status='running' AND lease_until < ?", (utc_ms(),)).fetchall()
            for record in rows:
                job = self.repos.jobs._load(record)
                session = self.sessions.get(job["session_id"], conn)
                native = self.gateway.session(session["oqa_session_id"]) if session["oqa_session_id"] else None
                phase = session["phase"]
                if phase == "RUNNING" and native:
                    # A standalone batch may still be running. Keep its job in place until a worker can observe it.
                    if native["phase"] == "RUN" and self.gateway.runner_active(session["oqa_session_id"]):
                        continue
                    phase = {"DONE": "DONE", "STOPPED": "STOPPED", "REPORT": "TRIAGE", "RUN": "STOPPED"}.get(native["phase"], "REVIEW")
                elif phase in {"PREPARING", "ANALYZING"}:
                    phase = "REVIEW" if self.sessions._cases(conn, session["id"]) else "DRAFT"
                self.repos.sessions._update(conn, session["id"], {"phase": phase})
                self.repos.jobs._update(conn, job["id"], {"status": "failed", "lease_until": None, "lease_owner": None,
                    "result": {"code": "LEASE_EXPIRED", "message": "Previous worker interrupted; verify OQA before retrying"}})
                affected.append(job["id"])
        return affected

    def cancel_turn(self, session_id: str, turn_id: str) -> None:
        turn = self.turns.get(turn_id)
        if not turn or turn["session_id"] != session_id or turn["status"] != "running":
            raise SessionError("TURN_NOT_RUNNING", "Lượt AI không hoạt động trong phiên này.")
        signal = self.running.get(turn["job_id"])
        if not signal:
            raise SessionError("WORKER_UNAVAILABLE", "Không tìm thấy worker của lượt AI.")
        signal.set()

    def stop_session(self, session_id: str) -> None:
        session = self.sessions.get(session_id)
        if session["phase"] not in {"PREPARING", "RUNNING", "TRIAGE"}:
            raise SessionError("INVALID_PHASE", "Phiên chưa có lượt chạy để dừng.")
        if session["oqa_session_id"]:
            self.gateway.stop(session["oqa_session_id"])
        with self.repos.db.write() as conn:
            queued = conn.execute(
                "SELECT id FROM job WHERE session_id=? AND status='queued' AND kind IN ('execute', 'resume', 'rerun')",
                (session_id,),
            ).fetchall()
            for job in queued:
                self.repos.jobs._update(conn, job["id"], {
                    "status": "cancelled", "result": {"code": "TURN_CANCELLED", "message": "Tester stopped the OQA attempt"},
                })
            self.repos.sessions._update(conn, session_id, {"phase": "STOPPED"})
        for job in self.repos.jobs.list(session_id=session_id, status="running"):
            if signal := self.running.get(job["id"]):
                signal.set()

    def decide_permission(self, session_id: str, request_id: str, decision: str) -> None:
        if decision not in {"accept", "decline", "cancel"}:
            raise SessionError("INVALID_REQUEST", "Quyết định quyền không hợp lệ.")
        with self.repos.db.write() as conn:
            item = self.permissions._get(conn, request_id)
            target = self.waiting.get(request_id)
            if (not item or item["session_id"] != session_id or item["decision"] or item["expires_at"] <= utc_ms()
                    or target is None or target.done()):
                raise SessionError("PERMISSION_EXPIRED", "Yêu cầu quyền đã hết hạn hoặc được xử lý.")
            self.permissions._update(conn, request_id, {"decision": decision, "decided_at": utc_ms()})
        target.set_result(decision)

    async def _review_job(self, job: dict, cancelled: asyncio.Event) -> dict:
        session = self.sessions.get(job["session_id"])
        kind, body = job["kind"], job["payload"]
        revision = body["baseRevision"]
        self.sessions._check(session, revision)
        if kind == "chat" and not session["oqa_session_id"]:
            raise SessionError("WORKBOOK_REQUIRED", "Phân tích workbook trước khi mở chat testcase.")
        workbook = self.sessions.workbook(session["id"], body.get("workbookRevisionId"))
        if workbook is None:
            raise SessionError("WORKBOOK_REQUIRED", "Workbook không tồn tại trong phiên.")
        if not session["oqa_session_id"]:
            native = await asyncio.to_thread(self.gateway.new_session, session["workspace_ref"], self.sessions.workbook_path(workbook),
                                             env=session["odoo_env"], profile=session["odoo_profile"], header_read=False)
            session = self.repos.sessions.bind_oqa(session["id"], native["session"])
        sid = session["oqa_session_id"]
        if kind == "analyze":
            session = self.repos.sessions.update(session["id"], phase="ANALYZING", blocked_reason=None)
            self.sessions.seed_cases(session["id"], self.gateway.cases(sid), revision)
        elif kind == "chat":
            self.messages.create(session_id=session["id"], role="user", content=visible_text(body["message"]))

        issued = []

        def submit(envelope: AnalysisEnvelope):
            if envelope.session_id != session["id"] or envelope.base_revision != revision or envelope.workbook_revision_id != workbook["id"]:
                raise OqaError("Analysis envelope does not match the active workbook and revision")
            try:
                check_steps_split(envelope)
            except ValueError as error:
                raise OqaError(str(error)) from error
            try:
                row = self.sessions.propose(envelope)
            except SessionError as error:
                raise OqaError(str(error)) from error
            issued.append(row)
            return {"proposalId": row["id"], "status": row["status"]}

        stage = "ANALYZE" if kind == "analyze" else "CHAT_REVIEW"
        scripts = self.sessions.directory(session["id"]) / "scripts"
        picked = set(body["caseIds"]) if body.get("caseIds") else None
        registry = build_tools(stage, session, self.gateway, scripts, selected=picked, submit=submit,
                               layout_applied=lambda: self.sessions.seed_cases(session["id"], self.gateway.cases(sid), revision))
        instructions = body.get("message") or body.get("instructions") or ("Read the workbook again" if kind == "reread" else "")
        from ..commands import Commands

        commands = Commands(self.repos, self.gateway, self.sessions.root)
        catalog = await asyncio.to_thread(commands.catalog, session["workspace_ref"], session["odoo_profile"])
        final = await self._turn(job, session, stage, registry, cancelled, {
            "workbookRevisionId": workbook["id"], "caseIds": body.get("caseIds"),
            "operation": {"analyze": "initial_analysis", "chat": "chat_patch", "reread": "reread"}[kind],
            "request": visible_text(instructions),
            "availableTemplates": catalog,
            "templateUse": "Only propose published compatible commands as templates with key, revision and bindings.",
        })
        if not issued and kind in {"analyze", "reread"}:
            text = final.strip()
            if text.startswith("```json") and text.endswith("```"):
                text = text[7:-3].strip()
            submit(AnalysisEnvelope.model_validate_json(text))
        if kind == "analyze" and issued and issued[-1]["status"] == "ready":
            self.sessions.apply_proposal(session["id"], issued[-1]["id"], revision)
            await asyncio.to_thread(self.sessions.reconcile_oqa_review, session["id"])
            await self._review_checks(job, self.sessions.get(session["id"]), scripts, cancelled)
        else:
            for row in issued:
                event = "ready" if row["status"] == "ready" else "stale"
                self.events.publish(session["id"], f"session.proposal.{event}", {"proposalId": row["id"], "revision": revision}, job_id=job["id"])
        return {"proposalIds": [item["id"] for item in issued]}

    async def _review_checks(self, job, session, scripts, cancelled):
        sid = session["oqa_session_id"]
        try:
            gate = await asyncio.to_thread(self.gateway.environment_gate, sid)
            if gate.get("unresolved"):
                raise OqaError("Unresolved environment requirements: " + str(gate["unresolved"]))
            check = await asyncio.to_thread(self.gateway.check_environment, sid, language="sync")
            if (check.get("lang") or {}).get("mismatch"):
                raise OqaError("Odoo language requires review")
            seen = set()
            while not cancelled.is_set():
                page = await asyncio.to_thread(self.gateway.read_case_sitemap, sid)
                if page["complete"]:
                    break
                cursor = (page["screen"], page["part"])
                if cursor in seen:
                    raise OqaError("Sitemap gate made no progress")
                seen.add(cursor)
        except (OqaError, AgentError, OSError) as error:
            self.events.publish(session["id"], "session.gate.updated", {"conditions": [{"code": "REVIEW_GATE", "message": visible_text(str(error))}]},
                                job_id=job["id"])

    async def _turn(self, job, session, stage, registry, cancelled, data: dict, *, judge_bind=None) -> str:
        session = self.sessions.get(session["id"])
        profile = config_from_row(self.repos.profiles.get(session["ai_profile_id"]) or {})
        if not profile.provider:
            raise AgentError("PROFILE_UNAVAILABLE", "CLI profile is unavailable")
        from dataclasses import replace
        profile = replace(profile, model=session.get("ai_model") or profile.model, effort=session.get("ai_effort") or profile.effort)
        skill = self.skill_lookup(profile)
        if skill is None:
            raise AgentError("SKILL_UNAVAILABLE", "Cài plugin odoo-test cho profile CLI trước khi chạy.")
        expected_version = engine_plugin_version() if self.skill_lookup is skill_file else None
        if expected_version and skill_version(skill) != expected_version:
            raise AgentError("SKILL_VERSION_MISMATCH", f"Đồng bộ plugin của profile CLI lên OQA {expected_version} trước khi chạy.")
        if stage == "ANALYZE" and not stage_skill(skill, stage):
            raise AgentError("SKILL_UNAVAILABLE", "Plugin odoo-test của profile CLI chưa có skill analyze. Cập nhật plugin trước khi phân tích.")
        if cancelled.is_set():
            raise AgentError("TURN_CANCELLED", "AI turn was cancelled")
        turn_row = self.sessions.begin_turn(job, stage)
        turn_id = turn_row["id"]
        isolated = stage in {"HYBRID_PREPARE", "EXECUTE"}
        conversation = None if judge_bind or isolated else session["provider_conversation_id"]

        def emit(kind, payload):
            self.events.publish(session["id"], kind, payload, source="agent", job_id=job["id"], turn_id=turn_id)
            if kind in {"agent.usage.updated", "agent.limits.updated"}:
                self.usage.create(ai_profile_id=profile.id, session_id=session["id"], turn_id=turn_id,
                    kind="usage" if kind == "agent.usage.updated" else "limits", payload=payload, occurred_at=utc_ms())

        prompt = "\n\n".join(("Use the installed odoo-test skill, constrained to the assigned stage and exposed MCP tools.",
                ("Call read_observation to inspect the paused screen image, visible controls and notebook tabs, "
                 "then propose exactly one equivalent locator via propose_locator (use 'tab:<Tab Name>' to switch "
                 "to the notebook tab holding the field). Do not execute actions."
                 if stage == "EXECUTE" else TURN_INSTRUCTIONS[stage]), "" if conversation else skill.read_text(encoding="utf-8-sig"),
                stage_skill(skill, stage),
                json.dumps({"sessionId": session["id"], "baseRevision": session["revision"], "schemaVersion": 1, **data}, ensure_ascii=False)))
        scope = self.sessions.directory(session["id"]) / (
            f"judge-{turn_id}" if judge_bind else f"hybrid-{turn_id}" if isolated else "agent"
        )
        scope.mkdir(exist_ok=True)

        async def permission(provider_id, title):
            # Adapters may request permission only for the phase-scoped Studio MCP bridge.
            if profile.policy == "auto":
                return "accept"
            return await self._permission(session["id"], turn_id, provider_id, title, emit)

        try:
            with scoped_server(registry) as bridge:
                result = await self.adapters[profile.provider].turn(profile, Turn(
                    prompt, scope, conversation, emit,
                    judge_bind or (lambda cid: None if isolated else self.repos.sessions.bind_conversation(session["id"], cid)),
                    cancelled, bridge,
                    permission if profile.policy in {"ask", "auto"} else None))
        except BaseException:
            self.sessions.finish_turn(turn_id, "cancelled" if cancelled.is_set() else "failed")
            raise
        self.sessions.finish_turn(turn_id, "succeeded")
        if result.text and not judge_bind:
            self.messages.create(session_id=session["id"], turn_id=turn_id, role="assistant", content=visible_text(result.text))
        return result.text

    async def _permission(self, session_id, turn_id, provider_id, title, emit) -> str:
        row = self.permissions.create(session_id=session_id, turn_id=turn_id, provider_request_id=provider_id,
                                              payload={"name": visible_text(title)}, expires_at=utc_ms() + 60_000)
        key = row["id"]
        future = asyncio.get_running_loop().create_future()
        self.waiting[key] = future
        emit("agent.permission.requested", {"requestId": key, "name": title, "status": "pending", "expiresAt": row["expires_at"]})
        decision = "cancel"
        try:
            decision = await asyncio.wait_for(future, 60)
            return decision
        except TimeoutError:
            return decision
        finally:
            self.waiting.pop(key, None)
            current = self.permissions.get(key)
            if current and not current["decision"]:
                self.permissions.update(key, decision=decision, decided_at=utc_ms())
            emit("agent.permission.resolved", {"requestId": key, "name": title, "status": decision})

    async def _judge_cases(self, job, session, scripts, selected, guard, cancelled):
        sid = session["oqa_session_id"]
        identities = {session["provider_conversation_id"]}
        for _ in range(MAX_ROUNDS):
            for role in ("author", "verifier"):
                pending = await asyncio.to_thread(self.gateway.judge_pending, sid)
                ids = {cid for cid, info in pending.items()
                       if cid in selected and role in info["waiting_for"]}
                if not ids or cancelled.is_set():
                    continue
                identity = []

                def bind(cid):
                    if not cid or (cid in identities and not identity) or (identity and identity[0] != cid):
                        raise OqaError("Judge must use an independent conversation")
                    identities.add(cid)
                    identity[:] = [cid]

                def agent():
                    if not identity:
                        raise OqaError("Judge conversation has not started")
                    return identity[0]

                tools = build_tools("TRIAGE", session, self.gateway, scripts, selected=ids,
                                    guard=guard, judge_role=role, judge_agent=agent)
                await self._turn(job, session, "JUDGE", tools, cancelled,
                                 {"role": role, "caseIds": sorted(ids)}, judge_bind=bind)
            if not await asyncio.to_thread(self.gateway.judge_pending, sid):
                break

    async def _execute_job(self, job: dict, cancelled: asyncio.Event) -> dict:
        session = self.sessions.get(job["session_id"])
        session_id, sid = session["id"], session["oqa_session_id"]
        if job["kind"] == "execute" and job["payload"].get("hybridReview"):
            await asyncio.to_thread(self.gateway.check_hybrid_review, sid)
        approval = await asyncio.to_thread(self.sessions.confirm_approval, job["payload"]["approvalId"])
        target_cases = {case["caseId"] for case in approval["snapshot"]["cases"]}
        selected = set(job["payload"].get("caseIds") or [])
        if selected:
            target_cases &= selected
        scripts = self.sessions.directory(session_id) / f"scripts-{approval['id']}"
        scripts.mkdir(exist_ok=True)
        if job["kind"] == "rerun" and job["payload"].get("failedOnly"):
            target_cases &= {c["id"] for c in self.gateway.cases(sid)
                             if c.get("verdict") in {"FAIL", "BLOCKED"}}
        if not target_cases:
            self.repos.sessions.update(session_id, phase="DONE")
            return {"phase": "DONE", "attemptId": None}
        if hasattr(type(self.gateway), "hybrid_file"):
            selected_cases = {case["caseId"]: case for case in approval["snapshot"]["cases"]
                              if case["caseId"] in target_cases}
            hybrid = {cid for cid, case in selected_cases.items() if case.get("runner") == "hybrid" or (
                case.get("runner") is None and self.gateway.hybrid_file(sid, cid).is_file())}
            regression_id = job["payload"].get("regressionAttemptId")
            if regression_id and hybrid != target_cases:
                raise SessionError("GATE_BLOCKED", "Hồi quy không AI chỉ chạy testcase Hybrid đã duyệt.")
            if hybrid:
                from .hybrid import execute_cases
                for cid in sorted(hybrid):
                    case = selected_cases[cid]
                    if case.get("runner") != "hybrid":
                        continue
                    if not case.get("hybrid_recipe"):
                        raise SessionError("GATE_BLOCKED", f"Thiếu recipe Hybrid đã duyệt cho {cid}.")
                    if job["kind"] != "resume" or not self.gateway.hybrid_file(sid, cid).is_file():
                        baseline = self.attempts.get(regression_id) if regression_id else None
                        await asyncio.to_thread(
                            self.gateway.install_hybrid, sid, cid, case["hybrid_recipe"], approval["oqa_strategy_hash"],
                            regression_attempt=baseline["oqa_attempt_ref"] if baseline else None,
                        )
                outcome = await execute_cases(self, job, session, approval, hybrid, cancelled,
                                              mixed=hybrid != target_cases)
                target_cases -= hybrid
                if not target_cases or outcome["phase"] != "RUNNING":
                    return outcome
        elif any(case.get("runner") == "hybrid" and case["caseId"] in target_cases
                 for case in approval["snapshot"]["cases"]):
            raise SessionError("GATE_BLOCKED", "Hybrid runner không có sẵn.")
        from ..commands import Commands, inline_commands

        registry = Commands(self.repos, self.gateway, self.sessions.root)
        templates = await asyncio.to_thread(registry.prepare_templates, approval["snapshot"])

        def bundle(case_id, source):
            return inline_commands(source, templates[case_id])

        def guard():
            if cancelled.is_set():
                raise OqaError("The execution turn has been cancelled")
            try:
                self.sessions.confirm_approval(approval["id"])
            except SessionError as exc:
                raise OqaError(str(exc)) from exc

        if job["kind"] == "execute":
            prepare = build_tools("PREPARE", session, self.gateway, scripts, selected=target_cases, guard=guard, bundle=bundle)
            await self._turn(job, session, "PREPARE", prepare, cancelled, {
                "approved": {**approval["snapshot"], "cases": [
                    case for case in approval["snapshot"]["cases"] if case["caseId"] in target_cases
                ]}, "templateUse": (
                    "For each pinned template, add a standalone o.template('key@revision') inside the relevant o.step. "
                    "The bridge replaces the marker with the approved revision and binds its parameters."),
            })
        for cid in target_cases:
            path = script_file(scripts, cid)
            if not path.is_file():
                raise SessionError("TOOL_GAP", f"AI chưa chuẩn bị được script OQA cho case {cid}.")
            check_script(path.read_text(encoding="utf-8"))
            preflight = await asyncio.to_thread(self.gateway.preflight, sid, cid, path)
            if preflight["blocked"]:
                raise SessionError("GATE_BLOCKED", f"Script của {cid} chưa qua preflight OQA.")

        runners: list[tuple[subprocess.Popen, dict, Future]] = []
        launch_lock = Lock()
        loop = asyncio.get_running_loop()



        def launch(*, repairing=False, previous_attempts=0):
            with launch_lock:
                if len(runners) > previous_attempts:
                    return {"attemptId": runners[-1][1]["id"], "status": "running"}
                guard()
                workspace = self.gateway.get_workspace(session["workspace_ref"])
                parallel = max(1, min(16, int(workspace.get("workers") or 1)))
                attempt = self.attempts.create(session_id=session_id, approval_id=approval["id"], job_id=job["id"],
                                                        status="starting", case_ids=sorted(target_cases))
                log = scripts / f"{attempt['id']}.log"
                try:
                    previous_events = self.gateway.events_after(sid)
                    cursor = previous_events[-1]["rowid"] if previous_events else 0
                    if repairing:
                        runner = self.gateway.start_repair(sid, scripts, log, target_cases, parallel=parallel)
                    elif job["kind"] == "resume":
                        runner = self.gateway.resume(sid, scripts, log, ids=target_cases, parallel=parallel)
                    elif job["kind"] == "rerun":
                        cases = target_cases
                        runner = self.gateway.rerun(sid, scripts, log, ids=cases, parallel=parallel)
                    else:
                        runner = self.gateway.start_batch(sid, scripts, log, ids=target_cases, parallel=parallel)
                except (OSError, OqaError):
                    self.attempts.update(attempt["id"], status="failed", finished_at=utc_ms())
                    raise
                self.attempts.update(attempt["id"], status="running", oqa_attempt_ref=str(runner.pid))
                self.repos.sessions.update(session_id, phase="RUNNING")
                watch = asyncio.run_coroutine_threadsafe(self._watch_batch(job, session, attempt, runner, cancelled, cursor), loop)
                runners.append((runner, attempt, watch))
                return {"attemptId": attempt["id"], "status": "running"}

        await asyncio.to_thread(launch)
        _, attempt, watch = runners[0]
        await asyncio.wrap_future(watch)
        native = self.gateway.session(sid)
        for _ in range(3):
            if cancelled.is_set() or native["phase"] != "RUN":
                break
            self.repos.sessions.update(session_id, phase="TRIAGE")
            await self._judge_cases(job, session, scripts, target_cases, guard, cancelled)
            native = self.gateway.session(sid)
            if cancelled.is_set() or native["phase"] != "RUN" or self.gateway.judge_pending(sid):
                break
            previous = len(runners)
            runner_tools = build_tools("TRIAGE", session, self.gateway, scripts, selected=target_cases, guard=guard, bundle=bundle,
                                       run_repair=lambda: launch(repairing=True, previous_attempts=previous))
            try:
                await self._turn(job, session, "TRIAGE", runner_tools, cancelled, {
                    "approvalId": approval["id"], "templates": {
                        case_id: list(revisions) for case_id, revisions in templates.items() if revisions},
                    "templateUse": "Preserve pinned templates as standalone o.template('key@revision') statements.",
                })
            except AgentError:
                if len(runners) == previous:
                    raise
            if len(runners) > previous:
                _, attempt, watch = runners[-1]
                await asyncio.wrap_future(watch)
            native = self.gateway.session(sid)
            if len(runners) == previous:
                break
        phase = "STOPPED" if cancelled.is_set() else {"DONE": "DONE", "STOPPED": "STOPPED"}.get(native["phase"], "TRIAGE")
        self.repos.sessions.update(session_id, phase=phase)
        self.events.publish(session_id, "oqa.phase.changed", {"phase": phase, "oqaPhase": native["phase"]},
                            source="oqa", job_id=job["id"], attempt_id=attempt["id"])
        if cancelled.is_set():
            raise AgentError("TURN_CANCELLED", "Tester stopped the OQA attempt")
        return {"phase": phase, "attemptId": attempt["id"]}

    async def _watch_batch(self, job, session, attempt, runner, cancelled, cursor):
        sid = session["oqa_session_id"]
        stop_requested = False
        while True:
            if cancelled.is_set() and not stop_requested:
                await asyncio.to_thread(self.gateway.stop, sid)
                stop_requested = True
            finished = runner.poll() is not None
            for event in await asyncio.to_thread(self.gateway.events_after, sid, cursor):
                cursor = event["rowid"]
                self._forward_oqa(job, session, attempt, event)
            if finished:
                break
            await asyncio.sleep(0.25)
        native = self.gateway.session(sid)
        final = "stopped" if native["phase"] == "STOPPED" or cancelled.is_set() else "done" if runner.returncode in (0, 1) else "failed"
        self.attempts.update(attempt["id"], status=final, finished_at=utc_ms())

    def _forward_oqa(self, job, session, attempt, event):
        kind, data, cid = event["kind"], event["data"], event["case_id"]
        mapped = None
        if kind == "phase":
            phase = {"RUN": "RUNNING", "STOPPED": "STOPPED", "DONE": "DONE", "REPORT": "TRIAGE"}.get(data.get("phase"))
            if phase:
                mapped = ("oqa.phase.changed", {"phase": phase, "oqaPhase": data["phase"]})
        elif kind in {"case_started", "case_done"} and cid:
            mapped = ("oqa.case.updated", {"caseId": cid, "status": "RUNNING" if kind == "case_started" else "DONE",
                                          "verdict": data.get("verdict")})
        elif kind in {"step_started", "step_finished"} and cid:
            step = data.get("step") or data.get("n")
            if isinstance(step, int) and step > 0:
                mapped = ("oqa.step.started" if kind == "step_started" else "oqa.step.finished",
                          {"caseId": cid, "step": step, "status": data.get("status") or ("RUNNING" if kind == "step_started" else "DONE"),
                           "title": data.get("title")})
        if mapped:
            self.events.publish(session["id"], *mapped, source="oqa", job_id=job["id"], attempt_id=attempt["id"],
                                case_id=cid, source_event_id=f"{session['oqa_session_id']}:{event['rowid']}")
