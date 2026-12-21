"""Build the session review snapshot from Studio revisions and OQA results."""

from collections import Counter
import json
from pathlib import Path

from pydantic import ValidationError

from ..contracts import AnalysisEnvelope, CaseView, ProposalView, SessionSummary
from ..evidence import case_result
from ..oqa_gateway import OqaGateway
from ..persistence.repositories import Repositories, utc_ms
from ..contracts.visibility import visible_payload

from .drafts import payload_update, proposal_operations
from .errors import SessionError


def _proposal_views(repos: Repositories, summary: SessionSummary, *, review_only: bool = False) -> list[ProposalView]:
    views = []
    bases = {}
    with repos.db.connect() as conn:
        reports = repos.entity("analysis_proposal").list(session_id=summary.id)
        for row in reports:
            if review_only and row["status"] not in {"ready", "stale"}:
                continue
            revision = row["base_revision"]
            if revision not in bases:
                records = conn.execute("""
                    SELECT d.case_id, d.payload FROM case_draft AS d
                    WHERE d.session_id = ? AND NOT d.deleted AND d.revision = (
                        SELECT max(x.revision) FROM case_draft AS x
                        WHERE x.session_id = d.session_id AND x.case_id = d.case_id AND x.revision <= ?
                    )
                    """, (summary.id, revision))
                bases[revision] = {record["case_id"]: json.loads(record["payload"]) for record in records}
            base = bases[revision]
            envelope = AnalysisEnvelope.model_validate(row["changes"])
            status = row["status"]
            if status == "ready" and (revision != summary.revision or summary.phase not in {"ANALYZING", "DRAFT", "REVIEW"}):
                status = "stale"
            try:
                operations = proposal_operations(envelope, base)
            except (SessionError, ValidationError):
                operations = []
                label = "Đề xuất có thay đổi không hợp lệ."
            else:
                label = f"{len(operations)} thay đổi testcase"
            changes = [
                {"op": op, "caseId": cid, "before": base.get(cid),
                 "after": payload_update(base.get(cid, {}), changes) if op != "delete" else None}
                for cid, op, changes in operations
            ]
            views.append(ProposalView(id=row["id"], base_revision=revision, status=status, operation=envelope.operation,
                                      summary=label, changes=changes, created_at=row["created_at"]))
    return views


TITLE_MAX = 160


def display_title(value) -> str:
    """A workbook cell can hold a row number and the whole procedure; the view must still render, so shorten it for display only."""
    lines = [line.strip() for line in str(value or "").splitlines() if line.strip()]
    if len(lines) > 1 and lines[0].isdigit():
        lines = lines[1:]
    text = " ".join(lines)
    return text if len(text) <= TITLE_MAX else text[:TITLE_MAX - 1].rstrip() + "…"


def detail_fields(summary: SessionSummary, drafts: list[dict], gateway: OqaGateway, root: Path,
                  repos: Repositories, *, review_only: bool = False) -> dict:
    sid = summary.oqa_session_id
    native = {item["id"]: item for item in gateway.cases(sid)} if sid else {}
    evidence = gateway.evidence_root(sid).resolve() if sid and any(item.get("result") for item in native.values()) else None
    cases = []
    for draft in drafts:
        case_id = draft["case_id"]
        state = native.get(case_id, {})
        result = None if state.get("status") == "RUNNING" else state.get("result")
        case = {key: value for key, value in draft["payload"].items() if key in CaseView.model_fields}
        case["title"] = display_title(case.get("title")) or case_id        # a workbook without a title cell still needs a name
        cases.append(CaseView.model_validate(case | {
            "case_id": case_id, "revision": draft["revision"], "status": state.get("status"),
            "verdict": state.get("verdict"),
            "result": visible_payload(
                case_result(result, evidence, root, oqa_session_id=sid, case_id=case_id,
                            attempt=state.get("attempts") or 0)
            ) if result else None,
        }))

    env_gate = visible_payload(gateway.environment_gate(sid)) if sid else None
    unresolved = set(env_gate["unresolved"]) if env_gate else set()
    blockers = [item for item in env_gate["items"] if item["id"] in unresolved] if env_gate else []
    triage, reviews = gateway.review_queues(sid) if sid else ({}, {})
    usage = repos.entity("agent_usage_snapshot").list(session_id=summary.id, kind="usage", limit=1)
    now = utc_ms()
    permissions = [
        {"requestId": row["id"], "name": row["payload"]["name"], "status": "pending", "expiresAt": row["expires_at"]}
        for row in repos.entity("permission_request").list(session_id=summary.id, decision=None) if row["expires_at"] > now
    ]
    counts = Counter(case.verdict for case in cases if case.selected and case.verdict)
    jobs = repos.entity("job")
    ai_busy = any(jobs.list(session_id=summary.id, status=status, limit=1) for status in ("running", "queued"))
    return {
        "cases": cases, "proposals": _proposal_views(repos, summary, review_only=review_only), "blockers": blockers, "env_gate": env_gate,
        "pending_triage": [{"caseId": cid, "reason": visible_payload(reason)} for cid, reason in triage.items()],
        "pending_reviews": [{"caseId": cid, "flags": visible_payload(flags)} for cid, flags in reviews.items()],
        "pending_permissions": permissions, "ai_busy": ai_busy, "usage": usage[0]["payload"] if usage else None, "counts": dict(counts),
    }
