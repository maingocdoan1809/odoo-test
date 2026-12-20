from __future__ import annotations

from collections.abc import Mapping
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from oqa import OqaError

from ..api.schemas import AnalysisEnvelope, CaseAdd, CasePatch, SessionCreate, SessionDetail, SessionSummary
from ..oqa_gateway import OqaGateway
from ..persistence.repositories import Repositories, RevisionConflict, utc_ms
from .projections import detail_fields


class SessionError(ValueError):
    def __init__(self, code: str, message: str, *, details=None):
        super().__init__(message)
        self.code = code
        self.details = details


MUTABLE = {"DRAFT", "REVIEW"}
MAX_WORKBOOK_BYTES = 50 * 1024 * 1024
_PATCHES = {"insert", "update", "delete"}
_RAW_FIELDS = ("title", "precondition", "steps", "expected", "role", "data")


def _hash(data: dict) -> str:
    return sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Sessions:
    def __init__(self, repos: Repositories, gateway: OqaGateway, artifact_root: Path):
        self.repos = repos
        self.gateway = gateway
        self.root = artifact_root.resolve()
        self.workbooks = repos.entity("workbook_revision")
        self.drafts = repos.entity("case_draft")
        self.proposals = repos.entity("analysis_proposal")
        self.snapshots = repos.entity("approval_snapshot")
        self.messages = repos.entity("chat_message")
        self.turns = repos.entity("agent_turn")
        self.attempts = repos.entity("run_attempt")
        self.permissions = repos.entity("permission_request")
        self.usage = repos.entity("agent_usage_snapshot")

    def get(self, session_id: str, conn: sqlite3.Connection | None = None) -> dict:
        session = self.repos.sessions._get(conn, session_id) if conn else self.repos.sessions.get(session_id)
        if session is None:
            raise SessionError("SESSION_NOT_FOUND", "Phiên kiểm thử không tồn tại.")
        return session

    def create(self, request: SessionCreate) -> dict:
        profile = self.repos.profiles.get(request.ai_profile_id)
        if not profile or not profile["enabled"]:
            raise SessionError("PROFILE_UNAVAILABLE", "Profile AI chưa khả dụng.")
        workspace = self.gateway.get_workspace(request.workspace_ref)
        if request.odoo_env not in workspace["envs"] or not any(p["name"] == request.odoo_profile for p in workspace["profiles"]):
            raise SessionError("INVALID_ENVIRONMENT", "Workspace thiếu môi trường hoặc profile Odoo đã chọn.")
        data = request.model_dump()
        data["ai_model"] = data["ai_model"] or profile["model"]
        data["ai_effort"] = data["ai_effort"] or profile["effort"]
        return self.repos.sessions.create(**data)

    def summary(self, row: dict) -> SessionSummary:
        names = SessionSummary.model_fields.keys() - {"workbook"}
        workbook = self.workbook(row["id"])
        if workbook:
            workbook = {key: value for key, value in workbook.items() if key in {
                "id", "revision", "artifact_id", "file_hash", "filename", "created_at"}}
        return SessionSummary.model_validate({key: value for key, value in row.items() if key in names} | {"workbook": workbook})

    def list(self, **filters) -> list[SessionSummary]:
        return [self.summary(row) for row in self.repos.sessions.list(**{k: v for k, v in filters.items() if v is not None})]

    def detail(self, session_id: str, *, review_only: bool = False) -> SessionDetail:
        summary = self.summary(self.get(session_id))
        chat = [{key: row[key] for key in ("id", "role", "content", "created_at", "turn_id")}
                for row in reversed(self.messages.list(session_id=session_id, limit=250))]
        preview = self.preview(session_id)
        tail = self.repos.events.list(session_id=session_id, limit=1)
        return SessionDetail(**summary.model_dump(), **detail_fields(self, summary, review_only=review_only), chat=chat,
                             event_cursor=tail[0]["seq"] if tail else 0, snapshot_hash=preview["snapshotHash"],
                             oqa_strategy_hash=preview["oqaStrategyHash"])

    def directory(self, session_id: str) -> Path:
        self.get(session_id)
        directory = (self.root / "sessions" / session_id).resolve()
        if not directory.is_relative_to(self.root):
            raise SessionError("INVALID_ARTIFACT", "Thư mục phiên nằm ngoài vùng lưu dữ liệu.")
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    @staticmethod
    def _check(session: Mapping, revision: int, *, phases=MUTABLE) -> None:
        if session["revision"] != revision:
            raise SessionError("REVISION_CONFLICT", "Phiên đã được cập nhật. Hãy tải lại để xem thay đổi.",
                               details={"baseRevision": revision, "currentRevision": session["revision"]})
        if session["phase"] not in phases:
            raise SessionError("INVALID_PHASE", "Thao tác này chưa khả dụng ở trạng thái hiện tại.")

    def put_workbook(self, session_id: str, filename: str, content: bytes, revision: int) -> dict:
        suffix = Path(filename).suffix.lower()
        if suffix not in {".xlsx", ".xlsm"} or not content or len(content) > MAX_WORKBOOK_BYTES:
            raise SessionError("INVALID_WORKBOOK", "Chọn file .xlsx hoặc .xlsm, dung lượng tối đa 50 MB.")
        artifact_id = uuid4().hex
        file = self.directory(session_id) / f"{artifact_id}{suffix}"
        try:
            with self.repos.db.write() as conn:
                session = self.get(session_id, conn)
                self._check(session, revision, phases={"DRAFT"})
                if session["oqa_session_id"]:
                    raise SessionError("WORKBOOK_IN_USE", "Dùng Đọc lại Excel hoặc tạo phiên mới để đổi workbook đã phân tích.")
                file.write_bytes(content)
                workbook = self.workbooks._insert(conn, {"session_id": session_id, "revision": revision + 1,
                      "artifact_id": artifact_id, "file_hash": sha256(content).hexdigest(), "filename": Path(filename).name})
                self.repos.sessions._update(conn, session_id, {"revision": revision + 1})
        except BaseException:
            file.unlink(missing_ok=True)
            raise
        return workbook

    def workbook(self, session_id: str, revision_id: str | None = None) -> dict | None:
        filters = {"session_id": session_id}
        if revision_id:
            filters["id"] = revision_id
        entries = self.workbooks.list(limit=1, **filters)
        return entries[0] if entries else None

    def workbook_path(self, workbook: dict) -> Path:
        return self.directory(workbook["session_id"]) / (workbook["artifact_id"] + Path(workbook["filename"]).suffix.lower())

    def _cases(self, conn: sqlite3.Connection, session_id: str, *, include_deleted: bool = False) -> list[dict]:
        rows = conn.execute("""
            SELECT d.* FROM case_draft d WHERE d.session_id = ?
            AND d.revision = (SELECT max(x.revision) FROM case_draft x WHERE x.session_id = d.session_id AND x.case_id = d.case_id)
            ORDER BY d.rowid
            """, (session_id,))
        return [self.drafts._load(row) for row in rows if include_deleted or not row["deleted"]]

    def cases(self, session_id: str) -> list[dict]:
        with self.repos.db.connect() as conn:
            return self._cases(conn, session_id)

    def _draft(self, conn, session_id, revision, cid, payload, *, deleted=False):
        return self.drafts._insert(conn, {"session_id": session_id, "revision": revision, "case_id": cid,
                                         "payload": payload, "source": payload.get("source") or {},
                                         "selected": int(payload.get("selected", True)), "deleted": int(deleted)})

    @staticmethod
    def _payload_update(previous: dict, changes: Mapping) -> dict:
        result = {**previous, **changes}
        if any(key in changes and changes[key] != previous.get(key) for key in _RAW_FIELDS):
            result.setdefault("templates", [])
            if "analysis" not in changes:
                result.update(analysis=None, templates=[])
        if result.get("runner") != "hybrid" or (
                "hybrid_recipe" not in changes and
                any(result.get(key) != previous.get(key) for key in (*_RAW_FIELDS, "analysis"))):
            result.pop("hybrid_recipe", None)
        if result.get("hybrid_recipe") is not None:
            from .hybrid_prepare import validate_recipe
            validate_recipe(result["hybrid_recipe"], result.get("analysis"))
        return result

    def change_case(self, session_id: str, case_id: str, request: CasePatch | CaseAdd | None,
                    *, base_revision: int | None = None) -> dict:
        adding = isinstance(request, CaseAdd)
        revision = request.base_revision if request is not None else base_revision
        with self.repos.db.write() as conn:
            session = self.get(session_id, conn)
            self._check(session, revision)
            rows = {row["case_id"]: row for row in self._cases(conn, session_id)}
            previous = rows.get(case_id)
            if adding and previous:
                raise SessionError("DUPLICATE_CASE", "Mã testcase đã tồn tại trong phiên.")
            if not adding and not previous:
                raise SessionError("CASE_NOT_FOUND", "Testcase không còn tồn tại.")
            changes = request.model_dump(exclude={"base_revision", "case_id"}, exclude_unset=True, mode="json") if request else {}
            if request and any(changes.get(key, True) is None for key in (*_RAW_FIELDS, "selected")):
                raise SessionError("INVALID_CASE", "Trường testcase không được đặt thành null.")
            payload = self._payload_update(previous["payload"] if previous else {}, changes)
            item = self._draft(conn, session_id, revision + 1, case_id, payload, deleted=request is None)
            self.repos.sessions._update(conn, session_id, {"revision": revision + 1})
            return item

    def propose(self, envelope: AnalysisEnvelope) -> dict:
        with self.repos.db.write() as conn:
            session = self.get(envelope.session_id, conn)
            workbook = self.workbooks._get(conn, envelope.workbook_revision_id)
            if not workbook or workbook["session_id"] != session["id"]:
                raise SessionError("INVALID_ANALYSIS", "File Excel không thuộc phiên hiện tại.")
            stale = session["revision"] != envelope.base_revision
            if session["phase"] not in {"ANALYZING", "DRAFT", "REVIEW"}:
                stale = True
            return self.proposals._insert(conn, {"session_id": session["id"], "base_revision": envelope.base_revision,
                       "workbook_revision_id": workbook["id"], "status": "stale" if stale else "ready",
                       "changes": envelope.model_dump(mode="json", by_alias=True)})

    def proposal(self, session_id: str, proposal_id: str) -> dict:
        proposal = self.proposals.get(proposal_id)
        if not proposal or proposal["session_id"] != session_id:
            raise SessionError("PROPOSAL_NOT_FOUND", "Không tìm thấy đề xuất AI của phiên.")
        if proposal["status"] == "ready" and proposal["base_revision"] != self.get(session_id)["revision"]:
            return {**proposal, "status": "stale"}
        return proposal

    def apply_proposal(self, session_id: str, proposal_id: str, revision: int) -> dict:
        with self.repos.db.write() as conn:
            session = self.get(session_id, conn)
            self._check(session, revision, phases={"ANALYZING", "DRAFT", "REVIEW"})
            row = self.proposals._get(conn, proposal_id)
            if not row or row["session_id"] != session_id or row["status"] != "ready" or row["base_revision"] != revision:
                raise SessionError("REVISION_CONFLICT", "Bản đề xuất AI cần được tạo lại trên revision hiện tại.")
            envelope = AnalysisEnvelope.model_validate(row["changes"])
            existing = {item["case_id"]: item["payload"] for item in self._cases(conn, session_id)}
            operations = self._proposal_operations(envelope, existing)
            if not operations:
                raise SessionError("INVALID_ANALYSIS", "Bản đề xuất chưa có thay đổi testcase.")
            for cid, operation, changes in operations:
                previous = existing.get(cid, {})
                payload = self._payload_update(previous, changes)
                self._draft(conn, session_id, revision + 1, cid, payload, deleted=operation == "delete")
            self.proposals._update(conn, proposal_id, {"status": "applied"})
            return self.repos.sessions._update(conn, session_id, {"revision": revision + 1, "phase": "REVIEW"})

    @staticmethod
    def _proposal_operations(envelope: AnalysisEnvelope, existing: dict) -> list[tuple]:
        operations = []
        seen = set()
        for item in envelope.cases:
            cid = item.analysis.id
            if cid not in existing or cid in seen:
                raise SessionError("INVALID_ANALYSIS", "AI phải phân tích các case đã đọc theo mã testcase gốc.")
            seen.add(cid)
            operations.append((cid, "update", {"analysis": item.analysis.model_dump(mode="json", exclude_none=True),
                                               "templates": [t.model_dump(mode="json", by_alias=True) for t in item.templates]}))
        for patch in envelope.patches:
            cid, op = patch.get("caseId"), patch.get("op")
            values = patch.get("values", {})
            if (not isinstance(cid, str) or not cid.strip() or cid in seen or op not in _PATCHES or not isinstance(values, dict)
                    or (op == "insert") == (cid in existing)):
                raise SessionError("INVALID_ANALYSIS", "Thay đổi AI có thao tác hoặc mã testcase không hợp lệ.")
            if set(values) - {*_RAW_FIELDS, "selected", "source", "analysis", "templates"}:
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

    def seed_cases(self, session_id: str, cases: list[dict], expected_revision: int) -> None:
        with self.repos.db.write() as conn:
            session = self.get(session_id, conn)
            self._check(session, expected_revision, phases={"ANALYZING"})
            if self._cases(conn, session_id, include_deleted=True):
                return
            for case in cases:
                raw = case["raw"]
                source = {"sheet": raw.get("sheet") or "", "range": str(raw.get("row") or "")} if raw.get("sheet") else None
                payload = {**{key: raw.get(key, "") for key in _RAW_FIELDS}, "selected": bool(case["selected"]), "source": source}
                self._draft(conn, session_id, expected_revision, case["id"], payload)

    def preview(self, session_id: str) -> dict:
        session = self.get(session_id)
        workbook = self.workbook(session_id)
        selected = [{"caseId": row["case_id"], **row["payload"]} for row in self.cases(session_id) if row["selected"]]
        selected.sort(key=lambda row: row["caseId"])
        snapshot = {"sessionId": session_id, "revision": session["revision"], "workbookRevisionId": (workbook or {}).get("id"),
                    "workspaceRef": session["workspace_ref"], "odooEnv": session["odoo_env"], "odooProfile": session["odoo_profile"],
                    "aiProfileId": session["ai_profile_id"], "cases": selected}
        return {"data": snapshot, "snapshotHash": _hash(snapshot), "oqaStrategyHash": self.gateway.strategy_hash(session["oqa_session_id"])
                if session["oqa_session_id"] else None}

    def enqueue_turn(self, session_id: str, kind: str, revision: int, payload: dict, key: str) -> dict:
        with self.repos.db.write() as conn:
            session = self.get(session_id, conn)
            self._check(session, revision)
            if kind == "hybrid_prepare":
                self._check(session, revision, phases={"REVIEW"})
                pending = conn.execute(
                    "SELECT 1 FROM job WHERE session_id=? AND status IN ('queued','running')",
                    (session_id,),
                ).fetchone()
                prior = conn.execute(
                    "SELECT 1 FROM job WHERE session_id=? AND idempotency_key=?", (session_id, key),
                ).fetchone()
                if pending and not prior:
                    raise SessionError("SESSION_BUSY", "Đợi lượt AI hiện tại hoàn tất.")
                target = next((row for row in self._cases(conn, session_id)
                               if row["case_id"] == payload["caseId"]), None)
                if (not target or not target["selected"] or target["payload"].get("runner") != "hybrid"
                        or not target["payload"].get("analysis")):
                    raise SessionError("GATE_BLOCKED", "Chọn Hybrid và phân tích testcase trước khi soạn recipe.")
            if kind in {"analyze", "reread"} and not self.workbook(session_id):
                raise SessionError("WORKBOOK_REQUIRED", "Hãy tải file Excel lên trước khi phân tích.")
            return self._queue(conn, session_id, kind, key, {**payload, "baseRevision": revision})

    def _queue(self, conn: sqlite3.Connection, session_id: str, kind: str, key: str, payload: dict) -> dict:
        if not key.strip() or len(key) > 128:
            raise SessionError("INVALID_REQUEST", "Khóa idempotency không hợp lệ.")
        row = self.repos.jobs._load(conn.execute("SELECT * FROM job WHERE session_id=? AND idempotency_key=?", (session_id, key)).fetchone())
        if row:
            if row["kind"] != kind or row["payload"] != payload:
                raise RevisionConflict("Idempotency key already describes a different job")
            return row
        return self.repos.jobs._insert(conn, {"session_id": session_id, "kind": kind, "idempotency_key": key, "payload": payload})

    def approve(self, session_id: str, revision: int, snapshot_hash: str, oqa_hash: str, actor: str, key: str) -> dict:
        if not actor.strip():
            raise SessionError("INVALID_REQUEST", "Cần xác nhận của tester.")
        with self.repos.db.write() as conn:
            session = self.get(session_id, conn)
            prior = self.repos.jobs._load(conn.execute("SELECT * FROM job WHERE session_id=? AND idempotency_key=?",
                                                      (session_id, key)).fetchone())
            if prior:
                if prior["kind"] == "execute" and prior["payload"].get("snapshotHash") == snapshot_hash:
                    return prior
                raise RevisionConflict("Idempotency key already describes a different approval")
            self._check(session, revision, phases={"REVIEW"})
            if conn.execute("SELECT 1 FROM job WHERE session_id=? AND status IN ('queued','running')", (session_id,)).fetchone():
                raise SessionError("SESSION_BUSY", "Đợi lượt AI hiện tại hoàn tất trước khi duyệt phiên.")
            preview = self.preview(session_id)
            data = preview["data"]
            if preview["snapshotHash"] != snapshot_hash or preview["oqaStrategyHash"] != oqa_hash:
                raise SessionError("REVISION_CONFLICT", "Bản duyệt hoặc kế hoạch OQA đã thay đổi.")
            if any(case.get("runner") == "hybrid" and not case.get("hybrid_recipe") for case in data["cases"]):
                raise SessionError("GATE_BLOCKED", "Các testcase Hybrid được chọn cần có recipe đã kiểm tra.")
            if not data["workbookRevisionId"] or not data["cases"] or any(not case.get("analysis") for case in data["cases"]):
                raise SessionError("GATE_BLOCKED", "Các testcase được chọn chưa có phân tích hợp lệ.")
            approval = self.snapshots._load(conn.execute(
                "SELECT * FROM approval_snapshot WHERE session_id=? AND snapshot_hash=?", (session_id, snapshot_hash)
            ).fetchone())
            if approval is None:
                approval = self.snapshots._insert(conn, {"session_id": session_id, "revision": revision,
                         "workbook_revision_id": data["workbookRevisionId"], "snapshot_hash": snapshot_hash,
                         "oqa_strategy_hash": oqa_hash, "approved_by": actor, "snapshot": data})
            elif approval["status"] == "stale" or approval["oqa_strategy_hash"] != oqa_hash:
                raise SessionError("REVISION_CONFLICT", "Bản duyệt trước không còn khớp với OQA.")
            payload = {"approvalId": approval["id"], "snapshotHash": snapshot_hash}
            if any(case.get("runner") == "hybrid" for case in data["cases"]):
                payload["hybridReview"] = True
            job = self._queue(conn, session_id, "execute", key, payload)
            self.repos.sessions._update(conn, session_id, {"phase": "PREPARING", "blocked_reason": None})
            return job

    def confirm_approval(self, approval_id: str) -> dict:
        approval = self.snapshots.get(approval_id)
        if not approval or approval["status"] == "stale":
            raise SessionError("GATE_BLOCKED", "Bản duyệt không còn hiệu lực.")
        session = self.get(approval["session_id"])
        if session["phase"] not in {"PREPARING", "RUNNING", "TRIAGE", "STOPPED"}:
            raise SessionError("INVALID_PHASE", "Phiên chưa được duyệt để chạy.")
        if self.preview(session["id"])["snapshotHash"] != approval["snapshot_hash"]:
            raise SessionError("REVISION_CONFLICT", "Revision đã thay đổi kể từ lúc duyệt.")
        sid = session["oqa_session_id"]
        live = self.gateway.session(sid)
        native_selection = {case["id"] for case in self.gateway.cases(sid) if case["selected"]}
        if native_selection != {case["caseId"] for case in approval["snapshot"]["cases"]}:
            raise SessionError("GATE_BLOCKED", "Danh sách case được chọn trong OQA không khớp bản duyệt.")
        if self.gateway.strategy_hash(sid) != approval["oqa_strategy_hash"]:
            raise SessionError("GATE_BLOCKED", "Kế hoạch OQA không còn khớp với bản duyệt.")
        if live["data"].get("confirmed") != approval["oqa_strategy_hash"]:
            self.gateway.confirm(sid, approval["oqa_strategy_hash"], approval["approved_by"])
        return self.snapshots.update(approval_id, status="confirmed")

    def queue_run_control(self, session_id: str, action: str, key: str, *, case_ids: list[str] | None = None,
                          failed_only: bool = False, regression_attempt_id: str | None = None) -> dict:
        if action not in {"resume", "rerun"}:
            raise SessionError("INVALID_REQUEST", "Thao tác runner không hợp lệ.")
        with self.repos.db.write() as conn:
            session = self.get(session_id, conn)
            snapshot = self.snapshots._load(conn.execute("SELECT * FROM approval_snapshot WHERE session_id=? AND revision=? AND status='confirmed' ORDER BY created_at DESC LIMIT 1",
                                                         (session_id, session["revision"])).fetchone())
            if snapshot is None:
                raise SessionError("GATE_BLOCKED", "Phiên chưa có bản duyệt còn hiệu lực.")
            payload = {"approvalId": snapshot["id"], "snapshotHash": snapshot["snapshot_hash"],
                       "caseIds": sorted(set(case_ids or [])), "failedOnly": failed_only}
            if regression_attempt_id is not None:
                attempt = self.attempts._get(conn, regression_attempt_id)
                if (action != "rerun" or failed_only or len(payload["caseIds"]) != 1 or not attempt
                        or attempt["session_id"] != session_id or attempt["approval_id"] != snapshot["id"]
                        or attempt["status"] != "done" or attempt["case_ids"] != payload["caseIds"]
                        or not attempt["oqa_attempt_ref"] or not any(
                            case["caseId"] == payload["caseIds"][0] and case.get("runner") == "hybrid"
                            for case in snapshot["snapshot"]["cases"])):
                    raise SessionError("GATE_BLOCKED", "Chọn lượt Hybrid đã hoàn tất của đúng testcase để chạy hồi quy.")
                payload["regressionAttemptId"] = attempt["id"]
            previous = conn.execute("SELECT 1 FROM job WHERE session_id=? AND idempotency_key=?", (session_id, key)).fetchone()
            if previous:
                return self._queue(conn, session_id, action, key, payload)
            phases = {"STOPPED"} if action == "resume" else {"STOPPED", "DONE"}
            if session["phase"] not in phases:
                raise SessionError("INVALID_PHASE", "Phiên phải dừng hoặc hoàn tất trước thao tác này.")
            if not set(payload["caseIds"]) <= {item["caseId"] for item in snapshot["snapshot"]["cases"]}:
                raise SessionError("GATE_BLOCKED", "Case chạy lại nằm ngoài bản duyệt.")
            if failed_only and case_ids:
                raise SessionError("INVALID_REQUEST", "Chọn danh sách case hoặc chỉ chạy lại case lỗi.")
            job = self._queue(conn, session_id, action, key, payload)
            self.repos.sessions._update(conn, session_id, {"phase": "PREPARING"})
            return job

    def begin_turn(self, job: dict, stage: str) -> dict:
        return self.turns.create(session_id=job["session_id"], job_id=job["id"], stage=stage, status="running")

    def finish_turn(self, turn_id: str, status: str) -> None:
        self.turns.update(turn_id, status=status, finished_at=utc_ms())

    def reconcile_oqa_review(self, session_id: str) -> None:
        """Mirror the editable Studio draft through public OQA operations."""
        session = self.get(session_id)
        sid = session["oqa_session_id"]
        if not sid or session["phase"] not in {"REVIEW", "ANALYZING", "DRAFT"}:
            return
        existing = {case["id"]: case for case in self.gateway.cases(sid)}
        cases = {item["case_id"]: item["payload"] for item in self.cases(session_id)}
        if missing := existing.keys() - cases.keys():
            self.gateway.drop_cases(sid, missing)
        additions, changes = [], []
        for cid, draft in cases.items():
            desired = {key: draft.get(key, "") for key in _RAW_FIELDS}
            if cid not in existing:
                additions.append({"id": cid, **desired})
            elif any(existing[cid]["raw"].get(key, "") != value for key, value in desired.items()):
                changes.append({"id": cid, **desired})
        if additions:
            self.gateway.add_cases(sid, additions)
        if changes:
            self.gateway.patch_cases(sid, changes)
        selected = [cid for cid, case in cases.items() if case.get("selected", True)]
        self.gateway.select_cases(sid, selected)
        answers = [case["analysis"] for cid, case in cases.items() if cid in selected and case.get("analysis")]
        if answers:
            self.gateway.import_analysis(sid, answers)
