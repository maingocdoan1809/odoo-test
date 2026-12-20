from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3

import pytest

from oqa_studio.persistence.database import Database
from oqa_studio.persistence.repositories import ENTITIES, Repositories, RevisionConflict
from oqa_studio.settings import Settings


@pytest.fixture
def database(tmp_path):
    database = Database(tmp_path / "studio.db")
    database.migrate()
    return database


@pytest.fixture
def repos(database):
    repos = Repositories(database)
    repos.profiles.create(id="profile", name="Codex", provider="codex")
    repos.sessions.create(id="session", workspace_ref="rtd", oqa_session_id="oqa-1", provider_conversation_id="thread-1",
                          odoo_env="main", odoo_profile="admin", ai_profile_id="profile")
    return repos


def test_migration_enables_wal_foreign_keys_and_is_idempotent(database):
    database.migrate()
    with database.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")} == set(ENTITIES)


def test_config_uses_database_override(monkeypatch, tmp_path):
    expected = tmp_path / "override.db"
    monkeypatch.setenv("OQA_STUDIO_DB", str(expected))
    assert Settings.from_environment().database == expected
    assert not expected.exists()


def test_newer_database_is_rejected(database):
    with database.write() as conn:
        conn.execute("PRAGMA user_version = 99")
    with pytest.raises(RuntimeError, match="newer"):
        database.migrate()


def test_migration_refuses_an_oqa_or_other_database(tmp_path):
    database = Database(tmp_path / "other.db")
    with database.connect() as conn:
        conn.execute("CREATE TABLE sessions (id TEXT)")
    with pytest.raises(RuntimeError, match="not a Studio database"):
        database.migrate()
    with database.connect() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")} == {"sessions"}


def test_migration_statement_failure_rolls_back(tmp_path, monkeypatch):
    original_read = Path.read_text

    def broken_read(self, *args, **kwargs):
        if self.name == "001_initial.sql":
            return "CREATE TABLE partial (id TEXT);\nINVALID STATEMENT;\n"
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", broken_read)
    database = Database(tmp_path / "failed.db")
    with pytest.raises(sqlite3.OperationalError):
        database.migrate()
    with database.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
        assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'partial'").fetchone() is None


@pytest.mark.parametrize(("table", "index", "fields"), [
    ("test_session", "uq_session_oqa", dict(oqa_session_id="oqa-2", workspace_ref="rtd", odoo_env="main",
                                            odoo_profile="admin", ai_profile_id="profile")),
    ("test_session", "uq_agent_conversation", dict(provider_conversation_id="thread-2", workspace_ref="rtd",
                                                    odoo_env="main", odoo_profile="admin", ai_profile_id="profile")),
    ("job", "uq_job_key", dict(session_id="session", kind="analyze", idempotency_key="same")),
    ("session_event", "uq_session_cursor", dict(session_id="session", seq=1, kind="test", source="studio", payload={}, occurred_at=0)),
    ("case_draft", "uq_case_revision", dict(session_id="session", revision=1, case_id="TC-01", payload={})),
    ("command_revision", "uq_command_revision", dict(scope_key="rtd", command_key="confirm", revision=1,
                                                      authored_by="tester", status="draft", compatibility={}, parameters={})),
])
def test_unique_indexes_enforce_domain_identity(repos, table, index, fields):
    repository = repos.entity(table)
    assert repository.create(**fields)
    with pytest.raises(sqlite3.IntegrityError):
        repository.create(**fields)
    with repos.db.connect() as conn:
        assert index in {row["name"] for row in conn.execute(f"PRAGMA index_list({table})")}


def test_crud_serializes_json_and_rejects_cross_session_workbook(repos):
    workbook = repos.entity("workbook_revision")
    item = workbook.create(id="workbook", session_id="session", revision=1, artifact_id="upload",
                           filename="fixture.xlsx", file_hash="sha", manifest={"sheets": ["Tiếng Việt"]})
    assert workbook.get(item["id"])["manifest"] == {"sheets": ["Tiếng Việt"]}
    assert workbook.list(session_id="others") == []
    assert workbook.update(item["id"], manifest={"cases": 2})["manifest"]["cases"] == 2
    repos.sessions.create(id="other", workspace_ref="rtd", odoo_env="main", odoo_profile="admin", ai_profile_id="profile")
    with pytest.raises(sqlite3.IntegrityError):
        repos.entity("analysis_proposal").create(session_id="other", workbook_revision_id="workbook", base_revision=1, changes=[])
    assert workbook.delete(item["id"]) is True
    assert workbook.get(item["id"]) is None


def test_revision_compare_and_swap_and_immutable_provider_binding(repos):
    assert repos.sessions.update_revision("session", 0, phase="REVIEW")["revision"] == 1
    with pytest.raises(RevisionConflict, match="current"):
        repos.sessions.update_revision("session", 0)
    assert repos.sessions.bind_conversation("session", "thread-1")["provider_conversation_id"] == "thread-1"
    with pytest.raises(RevisionConflict, match="bound"):
        repos.sessions.bind_conversation("session", "new-thread")


def test_jobs_are_idempotent_and_serialize_per_session(repos):
    first, new = repos.jobs.enqueue("session", "analyze", "same", {"text": "example"})
    assert new
    assert repos.jobs.enqueue("session", "analyze", "same", {"text": "example"}) == (first, False)
    with pytest.raises(RevisionConflict, match="different action"):
        repos.jobs.enqueue("session", "chat", "same", {})
    second, _ = repos.jobs.enqueue("session", "execute", "different", {})
    assert repos.jobs.claim_next("worker", 5000)["id"] == first["id"]
    assert repos.jobs.claim_next("other", 5000) is None
    with pytest.raises(RevisionConflict, match="lease"):
        repos.jobs.finish(first["id"], "other", "succeeded", {})
    repos.jobs.finish(first["id"], "worker", "succeeded", {"size": 2})
    assert repos.jobs.claim_next("other", 5000)["id"] == second["id"]


def test_event_cursor_monotonically_advances_under_concurrent_writes(repos):
    def write(i):
        return repos.events.append("session", "oqa.step.started", "oqa", {"step": i}, source_event_id=str(i))

    with ThreadPoolExecutor(max_workers=5) as pool:
        ids = {item["seq"] for item in pool.map(write, range(12))}
    assert ids == set(range(1, 13))
    assert write(1)["seq"] in ids
    assert [item["seq"] for item in repos.events.after("session", 9)] == [10, 11, 12]
