"""Preserve AI profile references when removing a configured profile."""

import sqlite3

from fastapi import HTTPException, Request

from .schemas import Acknowledged


def delete_profile(request: Request, id: str) -> Acknowledged:
    repositories = request.app.state.repositories
    with repositories.db.write() as conn:
        try:
            removed = conn.execute("DELETE FROM ai_profile WHERE id = ?", (id,)).rowcount
        except sqlite3.IntegrityError as exc:
            if exc.sqlite_errorname not in {"SQLITE_CONSTRAINT_FOREIGNKEY", "SQLITE_CONSTRAINT_TRIGGER"}:
                raise
            repositories.profiles._update(conn, id, {"enabled": 0})
        else:
            if not removed:
                raise HTTPException(404, {"code": "PROFILE_NOT_FOUND", "message": "AI profile was not found"})
    return Acknowledged()
