"""SessionStart hook (Claude Code / AGY / Codex):
Prints concise 1-line reminders when there is an unfinished session, a workspace missing a sitemap,
or draft knowledge waiting for approval. Pure stdlib (< 20ms); silent when nothing needs attention.
"""
import os
import sqlite3
import sys
from pathlib import Path


def _oqa_home():
    env = os.environ.get("OQA_HOME")
    return Path(env).expanduser() if env else Path.home() / ".odoo-test-v2"


def active_summary(home=None):
    root = Path(home) if home else _oqa_home()
    lines = []
    # 1. Check workspaces missing a sitemap
    ws_root = root / "workspaces"
    if ws_root.is_dir():
        missing_maps = []
        for ws_dir in sorted(ws_root.iterdir()):
            if ws_dir.is_dir() and (ws_dir / "workspace.json").is_file():
                if not any(ws_dir.glob("sitemap*.json")):
                    missing_maps.append(ws_dir.name)
        if missing_maps:
            lines.append(f"[oqa] Missing sitemap for workspace(s): {', '.join(missing_maps)} (run: oqa sitemap build --ws <name>).")

    # 2. Check SQLite for unfinished session and pending draft knowledge
    db = root / "oqa.db"
    if db.is_file():
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            row = con.execute(
                "SELECT id, ws, phase FROM sessions WHERE phase IN ('ANALYZE', 'REVIEW', 'RUN', 'STOPPED') "
                "ORDER BY created DESC LIMIT 1"
            ).fetchone()
            if row:
                sid, ws, phase = row
                total = con.execute("SELECT COUNT(*) FROM cases WHERE session=? AND selected=1", (sid,)).fetchone()[0]
                passed = con.execute("SELECT COUNT(*) FROM cases WHERE session=? AND selected=1 AND verdict='PASS'", (sid,)).fetchone()[0]
                lines.append(f"[oqa] Latest unfinished session: {sid} (ws={ws}, phase={phase}, {passed}/{total} PASS). Check: oqa session summary --session {sid}. To follow its events start the Monitor tool on: oqa session watch --session {sid} --stream --follow")
            try:
                drafts = con.execute("SELECT ws, COUNT(*) FROM knowledge WHERE status='draft' GROUP BY ws ORDER BY ws").fetchall()
                if drafts:
                    summary = ", ".join(f"{w} ({n})" for w, n in drafts)
                    lines.append(f"[oqa] Draft knowledge waiting approval: {summary}. Review: oqa knowledge list --ws <name>")
            except sqlite3.OperationalError:
                pass
        finally:
            con.close()
    return "\n".join(lines)


def main():
    msg = active_summary()
    if msg:
        print(msg)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(0)
