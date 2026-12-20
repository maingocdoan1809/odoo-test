from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
import sqlite3


STUDIO_APPLICATION_ID = 0x4F515354


class Database:
    """Open short-lived connections and serialize each Studio write transaction."""

    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn
        finally:
            conn.close()

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def migrate(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        migrations = sorted(Path(__file__).with_name("migrations").glob("[0-9]*_*.sql"))
        versions = [int(path.name.split("_", 1)[0]) for path in migrations]
        if not versions or versions != list(range(1, len(versions) + 1)):
            raise RuntimeError("Studio migration versions must be consecutive")
        with self.connect() as conn:
            self._require_studio_database(conn)
            conn.execute("PRAGMA journal_mode = WAL")
        with self.write() as conn:
            self._require_studio_database(conn)
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version > versions[-1]:
                raise RuntimeError(f"Studio database schema {version} is newer than this application")
            for number, path in zip(versions, migrations, strict=True):
                if number > version:
                    self._apply_migration(conn, path)
                    conn.execute(f"PRAGMA user_version = {number}")
            conn.execute(f"PRAGMA application_id = {STUDIO_APPLICATION_ID}")

    @staticmethod
    def _require_studio_database(conn: sqlite3.Connection) -> None:
        application_id = conn.execute("PRAGMA application_id").fetchone()[0]
        if application_id == STUDIO_APPLICATION_ID:
            return
        if application_id or conn.execute("SELECT 1 FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' LIMIT 1").fetchone():
            raise RuntimeError("Configured SQLite file is not a Studio database")

    @staticmethod
    def _apply_migration(conn: sqlite3.Connection, path: Path) -> None:
        lines: list[str] = []
        for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
            if not lines and (not line.strip() or line.lstrip().startswith("--")):
                continue
            lines.append(line)
            statement = "".join(lines)
            if sqlite3.complete_statement(statement):
                conn.execute(statement)
                lines.clear()
        if lines:
            raise ValueError(f"Incomplete SQL statement in {path.name}")
