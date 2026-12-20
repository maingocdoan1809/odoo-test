"""Execute approved Hybrid recipes on the ordinary Studio job and event channels."""
import asyncio
from pathlib import Path
from shutil import copyfile
from time import time

from pydantic import Field

from oqa import OqaError, store
from oqa.daemon.platform import directory

from ..agents.transport import AgentError
from ..bridge.broker import JudgeEvidence, Tool, ToolRegistry
from ..bridge.oqa_tools import Input
from ..evidence import _publish
from ..persistence.repositories import utc_ms
from .service import SessionError


class Proposal(Input):
    locator: str = Field(min_length=1, max_length=128)


async def propose(worker, job, session, cancelled, result):
    proposals = []
    observation = dict(result.get("observation") or {})
    image_path = observation.pop("image", None)
    allowed = (directory() / "sessions").resolve()
    command = result["commands"][result["token"]["cursor"]]
    reason = result["events"][-1].get("reason")

    def read_observation(_):
        lines = [f"COMMAND {command['id']} ({command['op']})  REASON {reason or '(none)'}",
                 f"LOCATION {observation.get('location') or {}}"]
        if tabs := observation.get("tabs"):
            lines.append("NOTEBOOK TABS: " + ", ".join(tabs))
        if elements := observation.get("elements"):
            lines.append(f"VISIBLE ELEMENTS ({len(elements)}):")
            lines.extend(elements)
        text = "\n".join(lines)
        if isinstance(image_path, str):
            source = Path(image_path).resolve()
            if source.is_relative_to(allowed) and source.suffix == ".png" and source.is_file():
                return JudgeEvidence(text, source.read_bytes())
        return {"text": text, "imageAvailable": False}

    def submit(data):
        if cancelled.is_set() or proposals:
            raise OqaError("Proposal closed")
        proposals.append({"locator": data.locator})
        return {"submitted": True}

    tools = ToolRegistry("EXECUTE", {
        "read_observation": Tool("Inspect the paused screen image, notebook tabs, and visible controls", Input, read_observation),
        "propose_locator": Tool("Submit one UI locator (field label, button text, or 'tab:<Tab Name>')", Proposal, submit),
    })
    data = {"command": command, "observation": {**observation, "hasImage": bool(image_path)}, "reason": reason}
    try:
        await asyncio.wait_for(worker._turn(job, session, "EXECUTE", tools, cancelled, data), 120)
    except asyncio.TimeoutError:
        return None
    return proposals[0] if proposals else None


def persist(gateway, sid, cid, result):
    """Publish only verified evidence inside the standard case evidence root."""
    attempt = result["token"]["attempt"]
    root = gateway.evidence_root(sid) / ("hybrid-" + attempt)
    allowed = (directory() / "sessions").resolve()
    rows = {row["command"]: row for row in result["results"]}
    steps = {}
    for cmd in result["commands"]:
        step = steps.setdefault(cmd["step"], {"n": cmd["step"], "title": cmd["id"], "status": "PASS",
                                               "expected": [], "actual": [], "evidence": []})
        row = rows.get(cmd["id"])
        if not row:
            if step["status"] == "PASS":
                step["status"] = "BLOCKED" if result["token"]["command"] == cmd["id"] else "SKIPPED"
            if result["token"]["command"] == cmd["id"] and result.get("reason"):
                step["reason"] = result["reason"]
                step["actual"].append(result["reason"])
            continue
        value = row["result"]
        if row["point"]:
            step["expected"].append(str(row["expected"]))
            step["actual"].append(str(value.get("actual")))
        if value.get("mismatch"):
            step["status"] = "FAIL"
        if value.get("proof"):
            source = Path(value["proof"]).resolve()
            if not source.is_relative_to(allowed) or source.suffix != ".png" or not source.is_file():
                raise OqaError("Missing hybrid evidence")
            root.mkdir(parents=True, exist_ok=True)
            dest = root / (cmd["id"] + ".png")
            copyfile(source, dest)
            step["evidence"].append({"path": str(dest), "caption": cmd["id"]})
    verdict = result["status"] if result["status"] in {"PASS", "FAIL", "BLOCKED"} else "BLOCKED"
    store.finish_case(sid, cid, {"verdict": verdict, "case": cid, "steps": list(steps.values()),
                                 "run_id": attempt, "effects": result["effects"], "reason": result.get("reason"),
                                 "unexecuted": result["unexecuted"]}, None, time())
    return verdict


def command_event(worker, job, attempt, cid, result, event, command=None, output=None, *, detail=None, reason=None):
    token = result["token"]
    output = dict(output or {})
    proof = output.pop("proof", None)
    details = dict(detail or {})
    image = proof or details.pop("image", None)
    artifact = None
    if isinstance(image, str):
        artifact = _publish(Path(image), (directory() / "sessions").resolve(), worker.gateway.artifact_root / "evidence")
    native_attempt = token["attempt"]
    origin = f"hybrid:{native_attempt}:{event['seq']}" if "seq" in event else None
    worker.events.publish(job["session_id"], "oqa.hybrid.command", {
        "caseId": cid, "nativeAttempt": native_attempt, "revision": event.get("revision") or token["revision"],
        "cursor": event.get("cursor", token["cursor"]), "status": event.get("status") or result["status"],
        "event": event["event"], "command": command, "result": output or None,
        "detail": details, "reason": reason or event.get("reason"), "artifactId": artifact,
    }, source="oqa", job_id=job["id"], attempt_id=attempt["id"], case_id=cid, source_event_id=origin)


async def execute_cases(worker, job, session, approval, ids, cancelled, *, mixed=False):
    gateway, sessions = worker.gateway, worker.sessions
    session_id, sid = session["id"], session["oqa_session_id"]
    attempts = sessions.attempts
    phase = "RUNNING" if mixed else "DONE"
    prior = attempts.list(session_id=session_id) if job["kind"] == "resume" else []
    last_id = None
    for cid in sorted(ids):
        managed = any(case["caseId"] == cid and case.get("runner") == "hybrid"
                      for case in approval.get("snapshot", {}).get("cases", []))
        if cancelled.is_set():
            phase = "STOPPED"
            break
        existing = next((a for a in prior if a["approval_id"] == approval["id"]
                         and a["case_ids"] == [cid] and a.get("oqa_attempt_ref")), None)
        if existing and existing["status"] == "done":
            last_id = existing["id"]
            continue
        attempt = existing or attempts.create(session_id=session_id, approval_id=approval["id"],
                                              job_id=job["id"], status="starting", case_ids=[cid])
        last_id = attempt["id"]
        sessions.repos.sessions.update(session_id, phase="RUNNING")
        token = {"attempt": existing["oqa_attempt_ref"]} if existing else None
        action = "events" if existing else "start"
        patch = None
        started = set()
        seen = 0
        result = None
        try:
            while True:
                if cancelled.is_set():
                    if not token:
                        phase = "STOPPED"
                        break
                    if managed and result and not result["pending"] and result["status"] in {"READY", "PAUSED"}:
                        phase = "STOPPED"
                        command_event(worker, job, attempt, cid, result, {"event": "suspended", "status": "STOPPED"},
                                      result["commands"][token["cursor"]])
                        break
                    if action != "events":
                        action = "stop"
                else:
                    await asyncio.to_thread(sessions.confirm_approval, approval["id"])
                    if result and action == "advance":
                        command_event(worker, job, attempt, cid, result, {"event": "executing", "status": "RUNNING"},
                                      result["commands"][token["cursor"]])
                result = await asyncio.to_thread(gateway.hybrid_control, sid, cid, action,
                                                 token=token, patch=patch, single=True,
                                                 headed=job.get("payload", {}).get("headed", True))
                token = result["token"]
                attempts.update(last_id, status="running", oqa_attempt_ref=token["attempt"])
                if action == "start":
                    store.update_case(sid, cid, status="RUNNING", verdict=None)
                    worker._forward_oqa(job, session, attempt, dict(kind="case_started", data={}, case_id=cid,
                                        rowid=f"hybrid-{token['attempt']}-start"))
                commands = {c["id"]: c for c in result["commands"]}
                outputs = {row["command"]: row["result"] for row in result.get("results", [])}
                for event in result["events"]:
                    if event["seq"] <= seen:
                        continue
                    seen = event["seq"]
                    cmd = commands.get(event.get("completed") or event.get("command"))
                    if event["event"] not in {"intent", "proposal", "ui-result"}:
                        detail = {key: event[key] for key in ("before", "after") if key in event}
                        if event["event"] == "technical" and result["status"] == "PAUSED":
                            detail.update(result.get("observation", {}))
                        output = event.get("proof")
                        if event["event"] in {"checkpoint", "triage"}:
                            output = outputs.get(event.get("completed") or event.get("command"))
                        command_event(worker, job, attempt, cid, result, event, cmd, output, detail=detail)
                    if action == "events":
                        continue
                    if not cmd:
                        continue
                    step = cmd["step"]
                    kind = None
                    if event["event"] == "intent" and step not in started:
                        started.add(step)
                        kind = "step_started"
                    if event["event"] == "checkpoint" and (
                            not event["command"] or commands[event["command"]]["step"] != step):
                        kind = "step_finished"
                    if kind:
                        worker._forward_oqa(job, session, attempt, dict(kind=kind, data={"step": step, "title": cmd["id"]},
                                            case_id=cid, rowid=f"hybrid-{token['attempt']}-{seen}"))
                status = result["status"]
                if status == "STOPPED" and result["pending"] and action == "events" and not cancelled.is_set():
                    action = "resume"
                    continue
                if status in {"PASS", "FAIL", "STOPPED"} or (status == "BLOCKED" and action != "events"):
                    if status == "STOPPED":
                        phase = "STOPPED"
                    else:
                        verdict = await asyncio.to_thread(persist, gateway, sid, cid, result)
                        if verdict != "PASS":
                            phase = "TRIAGE"
                    worker.events.publish(session_id, "oqa.case.updated", {
                        "caseId": cid, "status": "STOPPED" if status == "STOPPED" else "DONE",
                        "verdict": None if status == "STOPPED" else verdict,
                        "effects": result["effects"], "reason": result.get("reason"),
                        "unexecuted": result["unexecuted"]}, source="oqa", job_id=job["id"],
                        attempt_id=last_id, case_id=cid, source_event_id=f"{sid}:hybrid-{token['attempt']}-done-{seen}")
                    break
                if action == "events" or status == "UNKNOWN":
                    action = "resume"
                elif status == "PAUSED" and not cancelled.is_set():
                    try:
                        patch = await propose(worker, job, session, cancelled, result)
                    except AgentError as exc:
                        patch = None
                        command_event(worker, job, attempt, cid, result, {"event": "repair_failed"},
                                      result["commands"][token["cursor"]], reason=str(exc))
                    if patch and not cancelled.is_set():
                        original = result["commands"][token["cursor"]]
                        command_event(worker, job, attempt, cid, result, {"event": "repair_proposed"}, original,
                                      detail={"before": original.get("locator"), "after": patch["locator"]})
                    action = "patch"
                elif status == "READY":
                    action = "advance"
                elif not cancelled.is_set():
                    raise OqaError("Unexpected hybrid state")
            attempts.update(last_id, status="stopped" if phase == "STOPPED" else "done", finished_at=utc_ms())
            if phase in ("STOPPED", "TRIAGE"):
                break
        except Exception:
            attempts.update(last_id, status="failed", finished_at=utc_ms())
            worker.repos.sessions.update(session_id, phase="STOPPED" if cancelled.is_set() else "TRIAGE")
            raise
    worker.repos.sessions.update(session_id, phase=phase)
    worker.events.publish(session_id, "oqa.phase.changed", {"phase": phase, "oqaPhase": "RUN" if phase == "RUNNING" else phase},
                          source="oqa", job_id=job["id"], attempt_id=last_id)
    return {"phase": phase, "attemptId": last_id}
