"""SessionStart hook (Claude Code / AGY / Codex):
Prints a concise 1-line summary if an active or recently stopped oqa session exists in `<OQA_HOME>/oqa.db`.
Pure stdlib (< 20ms); silent when no unfinished session exists.
"""
import os
import sqlite3
import sys
from pathlib import Path


def _oqa_home():
    env = os.environ.get("OQA_HOME")
    return Path(env).expanduser() if env else Path.home() / ".odoo-test-v2"


def active_summary(home=None):
    db = (Path(home) if home else _oqa_home()) / "oqa.db"
    if not db.is_file():
        return ""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        row = con.execute(
            "SELECT id, ws, phase FROM sessions WHERE phase IN ('ANALYZE', 'REVIEW', 'RUN', 'STOPPED') "
            "ORDER BY created DESC LIMIT 1"
        ).fetchone()
        if not row:
            return ""
        sid, ws, phase = row
        total = con.execute("SELECT COUNT(*) FROM cases WHERE session=? AND selected=1", (sid,)).fetchone()[0]
        passed = con.execute("SELECT COUNT(*) FROM cases WHERE session=? AND selected=1 AND verdict='PASS'", (sid,)).fetchone()[0]
        return f"[oqa] Latest unfinished session: {sid} (ws={ws}, phase={phase}, {passed}/{total} PASS). Check with `oqa session summary --session {sid}`."
    finally:
        con.close()


def main():
    msg = active_summary()
    if msg:
        print(msg)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(0)
