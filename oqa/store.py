"""All state in one SQLite file (replaces v1's state/claims/flow/directives/agents/events JSON files).
One connection per call, WAL mode: the orchestrator threads, case subprocesses and the dashboard read and write safely."""
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager

from . import paths

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, ws TEXT, workbook TEXT, phase TEXT, created REAL, data TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS cases(session TEXT, id TEXT, seq INTEGER, raw TEXT, analysis TEXT, status TEXT, verdict TEXT,
    selected INTEGER DEFAULT 1, attempts INTEGER DEFAULT 0, result TEXT, script TEXT, replay TEXT, started REAL, finished REAL,
    PRIMARY KEY(session, id));
CREATE TABLE IF NOT EXISTS events(rowid INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT, at REAL, kind TEXT, case_id TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS knowledge(id TEXT PRIMARY KEY, ws TEXT, scope TEXT, model TEXT, screen TEXT, kind TEXT, text TEXT,
    evidence TEXT, status TEXT, created REAL);
CREATE TABLE IF NOT EXISTS regressions(ws TEXT, env TEXT, script TEXT, case_id TEXT, status TEXT, detail TEXT, at REAL, seconds REAL,
    PRIMARY KEY(ws, env, script));
"""

PHASES = ("ANALYZE", "REVIEW", "RUN", "REPORT", "DONE", "STOPPED")


def db_path():
    return paths.home() / "oqa.db"


@contextmanager
def conn():
    c = sqlite3.connect(db_path(), timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=30000")
    try:
        yield c
    finally:
        c.close()


def init():
    with conn() as c:
        c.executescript(SCHEMA)


def _j(value):
    return json.dumps(value, ensure_ascii=False) if value is not None else None


def _row(row, json_cols=("raw", "analysis", "result", "replay", "data", "detail")):
    if row is None:
        return None
    out = dict(row)
    for k in json_cols:
        if k in out and isinstance(out[k], str):
            try:
                out[k] = json.loads(out[k])
            except ValueError:
                pass
    return out


# sessions -----------------------------------------------------------------

def new_session(ws, workbook, data=None):
    init()
    sid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    with conn() as c:
        c.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?)", (sid, ws, str(workbook), "ANALYZE", time.time(), _j(data or {})))
    event(sid, "session_created", data={"ws": ws, "workbook": str(workbook)})
    return sid


def session(sid):
    init()
    with conn() as c:
        return _row(c.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone())


def sessions(ws=None, limit=50):
    init()
    with conn() as c:
        q = "SELECT * FROM sessions" + (" WHERE ws=?" if ws else "") + " ORDER BY created DESC LIMIT ?"
        return [_row(r) for r in c.execute(q, ((ws, limit) if ws else (limit,))).fetchall()]


def set_phase(sid, phase):
    assert phase in PHASES, phase
    with conn() as c:
        c.execute("UPDATE sessions SET phase=? WHERE id=?", (phase, sid))
    event(sid, "phase", data={"phase": phase})


def update_session_data(sid, **values):
    with conn() as c:
        c.execute("BEGIN IMMEDIATE")
        data = json.loads(c.execute("SELECT data FROM sessions WHERE id=?", (sid,)).fetchone()[0] or "{}")
        data.update(values)
        c.execute("UPDATE sessions SET data=? WHERE id=?", (_j(data), sid))
        c.execute("COMMIT")
    return data


# cases --------------------------------------------------------------------

def add_cases(sid, raws):
    with conn() as c:
        for seq, raw in enumerate(raws):
            c.execute("INSERT OR REPLACE INTO cases(session,id,seq,raw,status) VALUES(?,?,?,?,?)", (sid, raw["id"], seq, _j(raw), "NEW"))


def cases(sid):
    with conn() as c:
        return [_row(r) for r in c.execute("SELECT * FROM cases WHERE session=? ORDER BY seq", (sid,)).fetchall()]


def case(sid, cid):
    with conn() as c:
        return _row(c.execute("SELECT * FROM cases WHERE session=? AND id=?", (sid, cid)).fetchone())


def update_case(sid, cid, **values):
    if not values:
        return
    cols = ", ".join(f"{k}=?" for k in values)
    vals = [(_j(v) if k in ("raw", "analysis", "result", "replay") else v) for k, v in values.items()]
    with conn() as c:
        c.execute(f"UPDATE cases SET {cols} WHERE session=? AND id=?", (*vals, sid, cid))


# events -------------------------------------------------------------------

def event(sid, kind, case_id=None, data=None):
    init()
    with conn() as c:
        c.execute("INSERT INTO events(session,at,kind,case_id,data) VALUES(?,?,?,?,?)", (sid, time.time(), kind, case_id, _j(data or {})))


def events(sid, after=0, case_id=None):
    with conn() as c:
        q = "SELECT rowid, * FROM events WHERE session=? AND rowid>?" + (" AND case_id=?" if case_id else "") + " ORDER BY rowid"
        args = (sid, after, case_id) if case_id else (sid, after)
        return [_row(r) for r in c.execute(q, args).fetchall()]


# knowledge ----------------------------------------------------------------

def add_knowledge(ws, text, *, model="", screen="", kind="quirk", evidence="", status="draft", scope="workspace"):
    init()
    kid = uuid.uuid4().hex[:10]
    with conn() as c:
        c.execute("INSERT INTO knowledge VALUES(?,?,?,?,?,?,?,?,?,?)", (kid, ws, scope, model, screen, kind, text, evidence, status, time.time()))
    return kid


def knowledge(ws, status=None):
    init()
    with conn() as c:
        q = "SELECT * FROM knowledge WHERE (ws=? OR scope='shared')" + (" AND status=?" if status else "") + " ORDER BY created"
        return [dict(r) for r in c.execute(q, (ws, status) if status else (ws,)).fetchall()]


def set_knowledge(kid, **values):
    cols = ", ".join(f"{k}=?" for k in values)
    with conn() as c:
        c.execute(f"UPDATE knowledge SET {cols} WHERE id=?", (*values.values(), kid))


def delete_knowledge(kid):
    with conn() as c:
        c.execute("DELETE FROM knowledge WHERE id=?", (kid,))


# regression ---------------------------------------------------------------

def record_regression(ws, env, script, case_id, status, detail, seconds):
    init()
    with conn() as c:
        c.execute("INSERT OR REPLACE INTO regressions VALUES(?,?,?,?,?,?,?,?)", (ws, env, script, case_id, status, _j(detail), time.time(), seconds))


def regressions(ws):
    init()
    with conn() as c:
        return [_row(r) for r in c.execute("SELECT * FROM regressions WHERE ws=? ORDER BY script, env", (ws,)).fetchall()]
