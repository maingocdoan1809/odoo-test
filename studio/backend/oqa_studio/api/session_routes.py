from uuid import uuid4

from fastapi import Request
from starlette.background import BackgroundTask
from starlette.responses import FileResponse

from .contract import EventStreamResponse
from .schemas import CaseView, WorkbookRevision
from ..sessions.service import MAX_WORKBOOK_BYTES, SessionError


def _service(request):
    return request.app.state.sessions


def list_sessions(request, **filters):
    return _service(request).list(**filters)


def create_session(request, payload):
    sessions = _service(request)
    return sessions.detail(sessions.create(payload)["id"])


def get_session(request, id):
    from oqa import store

    with store.case_snapshot():
        return _service(request).detail(id, review_only=request.query_params.get("proposals") == "review")


def upload_workbook(request, id, file, base_revision):
    data = _service(request).put_workbook(id, file.filename or "", file.file.read(MAX_WORKBOOK_BYTES + 1), base_revision)
    return WorkbookRevision.model_validate({key: data[key] for key in WorkbookRevision.model_fields})


def _enqueue(request, id, payload, kind):
    body = payload.model_dump(mode="json", by_alias=True, exclude={"base_revision"}, exclude_none=True)
    key = request.headers.get("Idempotency-Key") or uuid4().hex
    return {"jobId": _service(request).enqueue_turn(id, kind, payload.base_revision, body, key)["id"]}


def analyze(request, id, payload):
    return _enqueue(request, id, payload, "analyze")


def chat(request, id, payload):
    return _enqueue(request, id, payload, "chat")


def reread(request, id, payload):
    return _enqueue(request, id, payload, "reread")


def prepare_hybrid(request, id, caseId, payload):
    key = request.headers.get("Idempotency-Key") or uuid4().hex
    job = _service(request).enqueue_turn(id, "hybrid_prepare", payload.base_revision, {"caseId": caseId}, key)
    return {"jobId": job["id"]}


def prepare_all_hybrid(request, id, payload):
    key = request.headers.get("Idempotency-Key") or uuid4().hex
    return {"jobId": _service(request).enqueue_turn(id, "hybrid_prepare_all", payload.base_revision, {}, key)["id"]}


def hybrid_events(request, id, caseId, after):
    from ..sessions.events import SessionEvents

    sessions = _service(request)
    sessions.get(id)
    with sessions.repos.db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM session_event WHERE session_id=? AND case_id=? AND kind='oqa.hybrid.command' "
            "AND seq>? ORDER BY seq LIMIT 500", (id, caseId, after),
        )
        return [SessionEvents.public(sessions.repos.events._load(row)) for row in rows]


def _case_view(row):
    return CaseView.model_validate({**row["payload"], "case_id": row["case_id"], "revision": row["revision"]})


def add_case(request, id, payload):
    sessions = _service(request)
    row = sessions.change_case(id, payload.case_id, payload)
    sessions.reconcile_oqa_review(id)
    return _case_view(row)


def update_case(request, id, caseId, payload):
    sessions = _service(request)
    row = sessions.change_case(id, caseId, payload)
    sessions.reconcile_oqa_review(id)
    return _case_view(row)


def delete_case(request, id, caseId, base_revision):
    sessions = _service(request)
    sessions.change_case(id, caseId, None, base_revision=base_revision)
    sessions.reconcile_oqa_review(id)
    return {}


def apply_proposal(request, id, p, payload):
    sessions = _service(request)
    sessions.apply_proposal(id, p, payload.base_revision)
    sessions.reconcile_oqa_review(id)
    return sessions.detail(id)


def approve(request, id, payload, idempotency_key):
    job = _service(request).approve(id, payload.base_revision, payload.snapshot_hash, payload.oqa_strategy_hash, "studio-user",
                                    idempotency_key)
    return {"jobId": job["id"]}


async def stop(request, id):
    request.app.state.worker.stop_session(id)
    return {}


def resume(request, id, idempotency_key):
    return {"jobId": _service(request).queue_run_control(id, "resume", idempotency_key)["id"]}


def rerun(request, id, payload, idempotency_key):
    job = _service(request).queue_run_control(id, "rerun", idempotency_key, case_ids=payload.case_ids,
                                             failed_only=payload.failed_only,
                                             regression_attempt_id=payload.regression_attempt_id)
    return {"jobId": job["id"]}


async def decide(request, id, requestId, payload):
    request.app.state.worker.decide_permission(id, requestId, payload.decision)
    return {}


async def cancel_turn(request, id, turnId):
    request.app.state.worker.cancel_turn(id, turnId)
    return {}


def _native(request, id, phases):
    row = _service(request).get(id)
    if not row["oqa_session_id"] or row["phase"] not in phases:
        raise SessionError("INVALID_PHASE", "This operation is unavailable in the current phase.")
    return row["oqa_session_id"]


def preflight(request, id):
    row = _service(request).get(id)
    if row["phase"] not in {"DRAFT", "REVIEW"}:
        raise SessionError("INVALID_PHASE", "This operation is unavailable in the current phase.")
    return request.app.state.oqa.environment_preflight(row["workspace_ref"], row["odoo_env"], row["odoo_profile"])


def waive(request, id, payload):
    request.app.state.oqa.waive_environment(_native(request, id, {"REVIEW"}), payload.requirement, payload.reason)
    return {}


def sync_lang(request, id):
    request.app.state.oqa.check_environment(_native(request, id, {"REVIEW"}), language="sync")
    return {}


def accept_lang(request, id):
    request.app.state.oqa.check_environment(_native(request, id, {"REVIEW"}), language="accept")
    return {}


def _update_settled(request, id, sid):
    if request.app.state.oqa.session(sid)["phase"] == "DONE":
        request.app.state.repositories.sessions.update(id, phase="DONE")


def triage(request, id, caseId, payload):
    sid = _native(request, id, {"TRIAGE", "STOPPED"})
    request.app.state.oqa.triage(sid, caseId, payload.classification, payload.note, payload.bd_ref or "")
    _update_settled(request, id, sid)
    return {}


def review_pass(request, id, caseId, payload):
    sid = _native(request, id, {"TRIAGE", "STOPPED"})
    request.app.state.oqa.review_pass(sid, caseId, payload.action, payload.reason)
    _update_settled(request, id, sid)
    return {}


def events(request: Request, id, last_event_id, after):
    sessions = _service(request)
    sessions.get(id)
    cursor = last_event_id if last_event_id is not None else after or 0
    tail = sessions.repos.events.list(session_id=id, limit=1)
    current = tail[0]["seq"] if tail else 0

    async def stream():
        if cursor > current:
            yield 'event: reset\ndata: {}\n\n'
            return
        async for data in request.app.state.worker.events.stream(id, cursor):
            yield data

    return EventStreamResponse(stream(), headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def report(request, id):
    sid = _native(request, id, {"RUNNING", "TRIAGE", "STOPPED", "DONE"})
    path = _service(request).directory(id) / f"report-{uuid4().hex}.xlsx"
    request.app.state.oqa.write_report(sid, path)
    return FileResponse(path, filename="oqa-result.xlsx", background=BackgroundTask(path.unlink, missing_ok=True))


HANDLERS = {
    "listSessions": list_sessions, "createSession": create_session, "getSession": get_session,
    "uploadWorkbook": upload_workbook, "analyzeSession": analyze, "preflightSession": preflight, "chatSession": chat, "rereadWorkbook": reread,
    "addCase": add_case, "updateCase": update_case, "deleteCase": delete_case, "applyProposal": apply_proposal,
    "approveSession": approve, "stopSession": stop, "resumeSession": resume, "rerunSession": rerun,
    "prepareHybrid": prepare_hybrid, "prepareAllHybrid": prepare_all_hybrid, "hybridEvents": hybrid_events,
    "resolvePermission": decide, "cancelTurn": cancel_turn, "waiveEnvironmentGate": waive,
    "syncLanguage": sync_lang, "acceptLanguage": accept_lang, "triageCase": triage, "reviewPass": review_pass,
    "getSessionEvents": events, "getSessionReport": report,
}
