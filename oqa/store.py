"""All state in one SQLite file (replaces v1's state/claims/flow/directives/agents/events JSON files).
One connection per call, WAL mode: the orchestrator threads, case subprocesses and the dashboard read and write safely."""
import json
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager

from . import OqaError, paths

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, ws TEXT, workbook TEXT, phase TEXT, created REAL, data TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS cases(session TEXT, id TEXT, seq INTEGER, raw TEXT, analysis TEXT, status TEXT, verdict TEXT,
    selected INTEGER DEFAULT 1, attempts INTEGER DEFAULT 0, result TEXT, script TEXT, replay TEXT, started REAL, finished REAL,
    PRIMARY KEY(session, id));
CREATE TABLE IF NOT EXISTS events(rowid INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT, at REAL, kind TEXT, case_id TEXT, data TEXT);
CREATE INDEX IF NOT EXISTS events_session_case_kind ON events(session, case_id, kind);
CREATE TABLE IF NOT EXISTS knowledge(id TEXT PRIMARY KEY, ws TEXT, scope TEXT, model TEXT, screen TEXT, kind TEXT, text TEXT,
    evidence TEXT, status TEXT, created REAL);
CREATE TABLE IF NOT EXISTS regressions(ws TEXT, env TEXT, script TEXT, case_id TEXT, status TEXT, detail TEXT, at REAL, seconds REAL,
    PRIMARY KEY(ws, env, script));
"""

PHASES = ("ANALYZE", "REVIEW", "RUN", "REPORT", "DONE", "STOPPED")
_LEGACY_INTERRUPTED = {"ERROR", "NEEDS_FIX", "NEEDS_SETUP", "REFUSED"}


def db_path():
    return paths.home() / "oqa.db"


@contextmanager
def conn():
    with closing(sqlite3.connect(db_path(), timeout=30, isolation_level=None)) as c:
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA busy_timeout=30000")
        yield c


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


def _case_row(row):
    case = _row(row)
    if case is None:
        return None
    if case["verdict"] in _LEGACY_INTERRUPTED:
        case["verdict"] = "BLOCKED"
    if case["verdict"] in ("SKIPPED", "STOPPED"):
        case["verdict"] = None
    if (case.get("result") or {}).get("verdict") in _LEGACY_INTERRUPTED:
        case["result"]["verdict"] = "BLOCKED"
    replay = case.get("replay") or {}
    if replay.get("status") in _LEGACY_INTERRUPTED:
        replay["interrupted"] = replay["status"] == "ERROR"
        replay["status"] = "BLOCKED"
    return case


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


def add_cases(sid, raws):
    with conn() as c:
        for seq, raw in enumerate(raws):
            c.execute("INSERT OR REPLACE INTO cases(session,id,seq,raw,status) VALUES(?,?,?,?,?)", (sid, raw["id"], seq, _j(raw), "NEW"))


def cases(sid):
    with conn() as c:
        return [_case_row(r) for r in c.execute("SELECT * FROM cases WHERE session=? ORDER BY seq", (sid,)).fetchall()]


def case(sid, cid):
    with conn() as c:
        return _case_row(c.execute("SELECT * FROM cases WHERE session=? AND id=?", (sid, cid)).fetchone())


def update_case(sid, cid, **values):
    if not values:
        return
    cols = ", ".join(f"{k}=?" for k in values)
    vals = [(_j(v) if k in ("raw", "analysis", "result", "replay") else v) for k, v in values.items()]
    with conn() as c:
        c.execute(f"UPDATE cases SET {cols} WHERE session=? AND id=?", (*vals, sid, cid))


@contextmanager
def _review_transaction(sid):
    with conn() as c:
        c.execute("BEGIN IMMEDIATE")
        session = _row(c.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone())
        if not session or session["phase"] != "REVIEW":
            raise OqaError("Phiên hiện không ở bước duyệt.")
        yield c, session
        c.execute("COMMIT")


def select_review_cases(sid, selection):
    with _review_transaction(sid) as (c, _):
        c.executemany("UPDATE cases SET selected=? WHERE session=? AND id=?",
                      [(int(bool(on)), sid, cid) for cid, on in selection.items()])


def update_review_case(sid, cid, *, analysis=None, decision=None, skip=None, answers=None):
    with _review_transaction(sid) as (c, _):
        row = _row(c.execute("SELECT * FROM cases WHERE session=? AND id=?", (sid, cid)).fetchone())
        if not row:
            raise OqaError(f"Không tìm thấy case {cid}.")
        current = row["analysis"] or {}
        if analysis is not None and not isinstance(analysis, dict):
            raise OqaError("Phân tích phải là một đối tượng JSON.")
        revised = current.copy() if analysis is None else analysis.copy()
        if decision is not None:
            revised.setdefault("decisions", {})[str(decision["index"])] = decision["follow"]
        questions = revised.get("questions") or []
        if not isinstance(questions, list) or any(not isinstance(q, str) for q in questions):
            raise OqaError("Câu hỏi làm rõ phải là danh sách văn bản.")
        saved = {q: v for q, v in (current.get("answers") or {}).items() if q in questions}
        if answers is not None:
            if not isinstance(answers, dict) or any(q not in questions or not isinstance(v, str) for q, v in answers.items()):
                raise OqaError("Câu hỏi đã thay đổi. Tải lại phiên trước khi lưu câu trả lời.")
            for question, value in answers.items():
                if value.strip():
                    saved[question] = value.strip()
                else:
                    saved.pop(question, None)
        if saved:
            revised["answers"] = saved
        else:
            revised.pop("answers", None)
        selected = row["selected"] if skip is None else int(not skip)
        c.execute("UPDATE cases SET analysis=?, selected=? WHERE session=? AND id=?", (_j(revised), selected, sid, cid))
    event(sid, "reviewed", cid, {"by": "user"})


def confirm_review(sid, sha, by, validate):
    with _review_transaction(sid) as (c, session):
        selected = [_row(r) for r in c.execute("SELECT * FROM cases WHERE session=? AND selected=1 ORDER BY seq", (sid,))]
        validate(selected)
        for case in selected:
            skipped = (case["analysis"] or {}).get("verdict") == "skip"
            c.execute("UPDATE cases SET status=?, verdict=NULL WHERE session=? AND id=?",
                      ("SKIPPED" if skipped else "QUEUED", sid, case["id"]))
        data = session["data"]
        data.update(confirmed=sha, confirmed_by=by)
        c.execute("UPDATE sessions SET data=?, phase='RUN' WHERE id=?", (_j(data), sid))
    event(sid, "phase", data={"phase": "RUN"})
    event(sid, "confirmed", data={"sha": sha, "by": by})


def event(sid, kind, case_id=None, data=None):
    init()
    with conn() as c:
        return c.execute("INSERT INTO events(session,at,kind,case_id,data) VALUES(?,?,?,?,?)", (sid, time.time(), kind, case_id, _j(data or {}))).lastrowid


def events(sid, after=0, case_id=None):
    with conn() as c:
        q = "SELECT rowid, * FROM events WHERE session=? AND rowid>?" + (" AND case_id=?" if case_id else "") + " ORDER BY rowid"
        args = (sid, after, case_id) if case_id else (sid, after)
        return [_row(r) for r in c.execute(q, args).fetchall()]


def claim_case(sid, worker):
    """Return this worker's active claim or atomically claim a published case attempt."""
    with conn() as c:
        c.execute("BEGIN IMMEDIATE")
        owned = c.execute("""
            SELECT id FROM cases AS case_row
            WHERE session=? AND selected=1 AND status='RUNNING'
              AND EXISTS (SELECT 1 FROM events WHERE session=case_row.session AND case_id=case_row.id
                  AND kind='agent_claimed' AND json_extract(data, '$.attempt')=case_row.attempts
                  AND json_extract(data, '$.worker')=?)
            ORDER BY seq LIMIT 1
        """, (sid, worker)).fetchone()
        if owned:
            c.execute("COMMIT")
            return owned["id"]
        row = c.execute("""
            SELECT id, attempts FROM cases AS case_row
            WHERE session=? AND selected=1 AND status='RUNNING'
              AND EXISTS (SELECT 1 FROM events WHERE session=case_row.session AND case_id=case_row.id
                  AND kind='agent_waiting' AND json_extract(data, '$.attempt')=case_row.attempts)
              AND NOT EXISTS (SELECT 1 FROM events WHERE session=case_row.session AND case_id=case_row.id
                  AND kind='agent_claimed' AND json_extract(data, '$.attempt')=case_row.attempts)
            ORDER BY seq LIMIT 1
        """, (sid,)).fetchone()
        if row:
            c.execute("INSERT INTO events(session,at,kind,case_id,data) VALUES(?,?,?,?,?)",
                      (sid, time.time(), "agent_claimed", row["id"], _j({"worker": worker, "attempt": row["attempts"]})))
        c.execute("COMMIT")
        return row["id"] if row else None


def questions(sid, case_id=None):
    """What the case agents asked the user, oldest first. Each: id (the event rowid), case_id, text, options, at, and the answer
    (text, at, by) or None while it waits. The dashboard shows them and takes the answers; the asking agent waits for its answer."""
    with conn() as c:
        sql = "SELECT rowid, at, kind, case_id, data FROM events WHERE session=? AND kind IN ('agent_question','user_answer')"
        rows = [_row(r) for r in c.execute(sql + " ORDER BY rowid", (sid,))]
    answers = {r["data"].get("question"): r for r in rows if r["kind"] == "user_answer"}
    out = []
    for r in rows:
        if r["kind"] != "agent_question" or (case_id and r["case_id"] != case_id):
            continue
        answer = answers.get(r["rowid"])
        out.append({"id": r["rowid"], "case_id": r["case_id"], "text": r["data"].get("question", ""), "options": r["data"].get("options") or [], "at": r["at"],
                    "answer": ({"text": answer["data"].get("text", ""), "at": answer["at"], "by": answer["data"].get("by", "dashboard")} if answer else None)})
    return out


def answer_question(sid, qid, text, by="dashboard"):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 3000:
        raise OqaError("Câu trả lời cần có từ 1 đến 3000 ký tự.")
    question = next((q for q in questions(sid) if q["id"] == qid), None)
    if question is None:
        raise OqaError("Không tìm thấy câu hỏi này trong phiên.")
    if question["answer"]:
        raise OqaError("Câu hỏi này đã được trả lời.")
    event(sid, "user_answer", question["case_id"], {"question": qid, "text": text.strip(), "by": by})
    return {"question": qid, "case": question["case_id"]}


def case_hints(sid, cid=None):
    with conn() as c:
        sql = "SELECT rowid, at, case_id, data FROM events WHERE session=? AND kind='user_hint'"
        args = (sid, cid) if cid else (sid,)
        return [_row(row) for row in c.execute(sql + (" AND case_id=?" if cid else "") + " ORDER BY rowid", args)]


def submit_case_hint(sid, cid, text):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 3000:
        raise OqaError("Gợi ý cần có từ 1 đến 3000 ký tự.")
    with conn() as c:
        c.execute("BEGIN IMMEDIATE")
        sess = c.execute("SELECT phase FROM sessions WHERE id=?", (sid,)).fetchone()
        case = _case_row(c.execute("SELECT * FROM cases WHERE session=? AND id=?", (sid, cid)).fetchone())
        if (not sess or sess["phase"] not in ("RUN", "REPORT", "DONE", "STOPPED") or not case
                or not case["selected"] or case["status"] == "SKIPPED" or case["verdict"] in ("PASS", "FAIL")):
            raise OqaError("Case không nhận gợi ý ở trạng thái hiện tại.")
        retry = case["status"] == "DONE" and case["verdict"] == "BLOCKED"
        start = retry and sess["phase"] == "DONE"
        if retry:
            c.execute("UPDATE cases SET status='QUEUED', verdict=NULL WHERE session=? AND id=?", (sid, cid))
        if start:
            c.execute("UPDATE sessions SET phase='RUN' WHERE id=?", (sid,))
        c.execute("INSERT INTO events(session,at,kind,case_id,data) VALUES(?,?,?,?,?)",
                  (sid, time.time(), "user_hint", cid, _j({"text": text.strip(), "retry": retry})))
        c.execute("COMMIT")
    return {"queued": retry, "start": start, "paused": sess["phase"] == "STOPPED"}


def finish_case(sid, cid, result, script, finished, last_hint):
    with conn() as c:
        c.execute("BEGIN IMMEDIATE")
        retry = result["verdict"] == "BLOCKED" and c.execute(
            "SELECT 1 FROM events JOIN sessions ON sessions.id=events.session "
            "WHERE events.session=? AND events.case_id=? AND kind='user_hint' AND events.rowid>? AND phase='RUN'",
            (sid, cid, last_hint)).fetchone()
        c.execute("UPDATE cases SET status=?, verdict=?, result=?, script=?, finished=? WHERE session=? AND id=?",
                  ("QUEUED" if retry else "DONE", None if retry else result["verdict"], _j(result),
                   script, finished, sid, cid))
        c.execute("COMMIT")
    return bool(retry)


def advance_if_idle(sid, current, next_phase):
    with conn() as c:
        changed = c.execute(
            "UPDATE sessions SET phase=? WHERE id=? AND phase=? AND NOT EXISTS ("
            "SELECT 1 FROM cases WHERE session=? AND selected=1 AND status IN ('QUEUED','STOPPED','RUNNING'))",
            (next_phase, sid, current, sid)).rowcount
    if changed:
        event(sid, "phase", data={"phase": next_phase})
    return bool(changed)


def ask_agent(sid, ask, role, prompt, *, case_id=None, batch=None, **kwargs):
    if session(sid)["data"].get("mode") == "coordinator" and not getattr(ask, "kept", False):
        raise OqaError("This session is coordinated by the running AI session: oqa never starts another AI CLI for it. "
                       "Use `oqa session ...` and the sub-agents of your own CLI.")
    started = time.perf_counter()
    outcome = "error"
    try:
        answer = ask(role, prompt, **kwargs)
        outcome = "returned"
        return answer
    finally:
        event(sid, "agent_call", case_id, {"role": role, "seconds": round(time.perf_counter() - started, 3),
                                           "outcome": outcome, "batch": batch})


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


def record_regression(ws, env, script, case_id, status, detail, seconds):
    init()
    with conn() as c:
        c.execute("INSERT OR REPLACE INTO regressions VALUES(?,?,?,?,?,?,?,?)", (ws, env, script, case_id, status, _j(detail), time.time(), seconds))


def regressions(ws):
    init()
    with conn() as c:
        rows = [_row(r) for r in c.execute("SELECT * FROM regressions WHERE ws=? ORDER BY script, env", (ws,)).fetchall()]
        for row in rows:
            if row["status"] in _LEGACY_INTERRUPTED:
                row["status"] = "BLOCKED"
        return rows


def delete_cases(sid, ids):
    with conn() as c:
        c.executemany("DELETE FROM cases WHERE session=? AND id=?", [(sid, i) for i in ids])
