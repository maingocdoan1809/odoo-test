from collections.abc import Mapping
import json
import sqlite3
import time
from uuid import uuid4

from .database import Database


def utc_ms() -> int:
    return time.time_ns() // 1_000_000


def encode_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


class RevisionConflict(ValueError):
    """A caller attempted to change a draft revision that is no longer current."""


class EntityRepository:
    """Internal CRUD for a named entity with a fixed, migrated schema."""

    def __init__(self, db: Database, table: str, *json_columns: str):
        if table not in ENTITIES:
            raise ValueError(f"Unknown Studio entity: {table}")
        self.db = db
        self.table = table
        self.json_columns = frozenset(json_columns)
        with db.connect() as conn:
            self.columns = frozenset(row["name"] for row in conn.execute(f"PRAGMA table_info({table})"))

    def _columns(self, columns) -> None:
        if unknown := set(columns) - self.columns:
            raise ValueError(f"Unknown {self.table} fields: {', '.join(sorted(unknown))}")

    def _format(self, values: Mapping) -> dict:
        self._columns(values)
        return {key: encode_json(value) if key in self.json_columns and value is not None else value
                for key, value in values.items()}

    def _load(self, row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        return {key: json.loads(value) if key in self.json_columns and value is not None else value
                for key, value in dict(row).items()}

    def _insert(self, conn: sqlite3.Connection, values: Mapping) -> dict:
        values = dict(values)
        values.setdefault("id", uuid4().hex)
        for key in ("created_at", "updated_at"):
            if key in self.columns:
                values.setdefault(key, utc_ms())
        values = self._format(values)
        marks = ", ".join("?" for _ in values)
        conn.execute(f"INSERT INTO {self.table} ({', '.join(values)}) VALUES ({marks})", list(values.values()))
        return self._get(conn, values["id"])

    def _get(self, conn: sqlite3.Connection, entity_id: str) -> dict | None:
        return self._load(conn.execute(f"SELECT * FROM {self.table} WHERE id = ?", (entity_id,)).fetchone())

    def _update(self, conn: sqlite3.Connection, entity_id: str, values: Mapping) -> dict | None:
        values = dict(values)
        if "id" in values:
            raise ValueError("Entity ID is immutable")
        if "updated_at" in self.columns:
            values.setdefault("updated_at", utc_ms())
        values = self._format(values)
        if values:
            assignments = ", ".join(f"{name} = ?" for name in values)
            conn.execute(f"UPDATE {self.table} SET {assignments} WHERE id = ?", [*values.values(), entity_id])
        return self._get(conn, entity_id)

    def create(self, **values) -> dict:
        with self.db.write() as conn:
            return self._insert(conn, values)

    def get(self, entity_id: str) -> dict | None:
        with self.db.connect() as conn:
            return self._get(conn, entity_id)

    def list(self, *, limit: int = 100, **filters) -> list[dict]:
        if not 1 <= limit <= 1000:
            raise ValueError("Limit must be between 1 and 1000")
        filters = self._format(filters)
        where = " AND ".join(f"{key} IS ?" for key in filters) or "1"
        with self.db.connect() as conn:
            rows = conn.execute(f"SELECT * FROM {self.table} WHERE {where} ORDER BY rowid DESC LIMIT ?",
                                [*filters.values(), limit]).fetchall()
        return [self._load(row) for row in rows]

    def update(self, entity_id: str, **values) -> dict | None:
        with self.db.write() as conn:
            return self._update(conn, entity_id, values)

    def delete(self, entity_id: str) -> bool:
        with self.db.write() as conn:
            return conn.execute(f"DELETE FROM {self.table} WHERE id = ?", (entity_id,)).rowcount == 1


class SessionRepository(EntityRepository):
    def bind_oqa(self, session_id: str, oqa_session_id: str) -> dict:
        return self._bind(session_id, "oqa_session_id", oqa_session_id)

    def bind_conversation(self, session_id: str, conversation_id: str) -> dict:
        return self._bind(session_id, "provider_conversation_id", conversation_id)

    def _bind(self, session_id: str, field: str, value: str) -> dict:
        if not value:
            raise ValueError("Binding cannot be empty")
        with self.db.write() as conn:
            row = self._get(conn, session_id)
            if row is None:
                raise KeyError(session_id)
            if row[field] not in (None, value):
                raise RevisionConflict(f"{field} is already bound")
            return self._update(conn, session_id, {field: value})

    def update_revision(self, session_id: str, expected_revision: int, **values) -> dict:
        with self.db.write() as conn:
            row = self._get(conn, session_id)
            if row is None:
                raise KeyError(session_id)
            if row["revision"] != expected_revision:
                raise RevisionConflict(f"Expected revision {expected_revision}; current is {row['revision']}")
            return self._update(conn, session_id, {**values, "revision": expected_revision + 1})


class JobRepository(EntityRepository):
    def enqueue(self, session_id: str, kind: str, key: str, payload: dict) -> tuple[dict, bool]:
        with self.db.write() as conn:
            row = self._load(conn.execute("SELECT * FROM job WHERE session_id = ? AND idempotency_key = ?",
                                          (session_id, key)).fetchone())
            if row is not None:
                if row["kind"] != kind or row["payload"] != payload:
                    raise RevisionConflict("Idempotency key was already used for a different action")
                return row, False
            return self._insert(conn, {"session_id": session_id, "kind": kind, "idempotency_key": key,
                                       "payload": payload}), True

    def claim_next(self, worker: str, lease_ms: int) -> dict | None:
        if lease_ms <= 0:
            raise ValueError("Lease duration must be positive")
        with self.db.write() as conn:
            row = conn.execute("""
                SELECT queued.id FROM job AS queued
                WHERE queued.status = 'queued' AND NOT EXISTS (
                    SELECT 1 FROM job AS active WHERE active.session_id = queued.session_id AND active.status = 'running'
                ) ORDER BY queued.created_at, queued.rowid LIMIT 1
                """).fetchone()
            if row is None:
                return None
            return self._update(conn, row["id"], {"status": "running", "lease_owner": worker,
                                                 "lease_until": utc_ms() + lease_ms})

    def finish(self, job_id: str, worker: str, status: str, result: dict) -> dict:
        if status not in {"succeeded", "failed", "cancelled"}:
            raise ValueError("Invalid terminal job status")
        with self.db.write() as conn:
            job = self._get(conn, job_id)
            if job is None:
                raise KeyError(job_id)
            if job["lease_owner"] != worker or job["status"] != "running":
                raise RevisionConflict("Job is not running under this worker's lease")
            return self._update(conn, job_id, {"status": status, "result": result,
                                              "lease_owner": None, "lease_until": None})


class EventRepository(EntityRepository):
    def append(self, session_id: str, kind: str, source: str, payload: dict, **context) -> dict:
        with self.db.write() as conn:
            if (origin := context.get("source_event_id")) is not None:
                row = conn.execute("SELECT * FROM session_event WHERE session_id = ? AND source = ? AND source_event_id = ?",
                                   (session_id, source, origin)).fetchone()
                if row is not None:
                    return self._load(row)
            seq = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM session_event WHERE session_id = ?",
                               (session_id,)).fetchone()[0]
            return self._insert(conn, {"occurred_at": utc_ms(), **context, "session_id": session_id,
                                       "seq": seq, "kind": kind, "source": source, "payload": payload})

    def after(self, session_id: str, cursor: int = 0, *, limit: int = 100) -> list[dict]:
        if cursor < 0 or not 1 <= limit <= 1000:
            raise ValueError("Invalid event cursor or limit")
        with self.db.connect() as conn:
            rows = conn.execute("SELECT * FROM session_event WHERE session_id = ? AND seq > ? ORDER BY seq LIMIT ?",
                                (session_id, cursor, limit)).fetchall()
        return [self._load(row) for row in rows]


ENTITIES = {
    "ai_profile": (), "test_session": (), "workbook_revision": ("manifest",),
    "case_draft": ("source", "payload"), "analysis_proposal": ("changes", "provenance"),
    "approval_snapshot": ("snapshot",), "job": ("payload", "result"), "agent_turn": (),
    "run_attempt": ("case_ids",), "session_event": ("payload",), "screen_rule": ("payload", "source_refs"),
    "recording": (), "command_revision": ("compatibility", "parameters", "source_refs"), "chat_message": (),
    "agent_usage_snapshot": ("payload",), "permission_request": ("payload",),
}


class Repositories:
    def __init__(self, db: Database):
        self.db = db
        self.profiles = EntityRepository(db, "ai_profile")
        self.sessions = SessionRepository(db, "test_session")
        self.jobs = JobRepository(db, "job", *ENTITIES["job"])
        self.events = EventRepository(db, "session_event", *ENTITIES["session_event"])

    def entity(self, name: str) -> EntityRepository:
        if name not in ENTITIES:
            raise ValueError(f"Unknown Studio entity: {name}")
        return EntityRepository(self.db, name, *ENTITIES[name])
