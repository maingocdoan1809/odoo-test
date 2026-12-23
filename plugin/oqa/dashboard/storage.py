"""How much room the sessions take, and deleting the ones whose results were downloaded. The pictures are nearly all of it."""
import os
import shutil
import time
from contextlib import suppress
from pathlib import Path

from .. import home, session, workspace
from ..browser import client
from ..errors import OqaError
from . import inbox, readmodel

EXPORTED = "exported.json"
CLOSE_SECONDS = 10


def size(folder) -> int:
    """Bytes of every file below `folder`. A file that disappears meanwhile (a session is running) counts as nothing."""
    total = 0
    with suppress(FileNotFoundError, NotADirectoryError), os.scandir(folder) as entries:
        for entry in entries:
            with suppress(FileNotFoundError):
                total += size(entry.path) if entry.is_dir(follow_symlinks=False) else entry.stat(follow_symlinks=False).st_size
    return total


def mark_exported(folder):
    """The user has the report file. Called once it was sent completely."""
    home.write_json(folder / EXPORTED, {"at": time.time()})


def exported(folder) -> bool:
    """The user downloaded the results as they are now: a case that ran again after that needs a new download."""
    at = (home.read_json(folder / EXPORTED) or {}).get("at", 0)
    results = [p.stat().st_mtime for p in (folder / "results").glob("*.json")]
    return bool(at) and at >= max(results, default=0)


def busy(folder) -> bool:
    return session.is_running(folder) or readmodel.jobs.running_for(folder.name) is not None


def row(folder) -> dict:
    return {**readmodel.session_summary(folder), "bytes": size(folder), "exported": exported(folder), "busy": busy(folder)}


def overview() -> dict:
    """Every session of every workspace, the largest first, and what each workspace takes in all."""
    names = workspace.names()
    sessions = [row(folder) for name in names for folder in readmodel.session_dirs(name)]
    spaces = [{"name": name, "bytes": size(home.workspace_dir(name)), "sessions": sum(s["workspace"] == name for s in sessions)} for name in names]
    return {"bytes": sum(s["bytes"] for s in spaces), "free": shutil.disk_usage(home.require()).free,
            "workspaces": sorted(spaces, key=lambda s: -s["bytes"]), "sessions": sorted(sessions, key=lambda s: -s["bytes"])}


def close_browsers(folder):
    """The browsers a stuck case kept open write into the folder."""
    names = client.running_in(folder)
    for name in names:
        with suppress(OqaError, OSError):
            client.call(name, "close")
    end = time.monotonic() + CLOSE_SECONDS
    while names and client.running_in(folder) and time.monotonic() < end:
        time.sleep(0.1)


def delete(sid, force=False) -> dict:
    """Remove a session with its pictures. Its analysis, the scripts of the analysis and what the tests made in Odoo stay."""
    folder = session.find(sid)
    if busy(folder):
        raise OqaError(f"{sid} is running. Stop it first: oqa run {sid} --stop")
    if not force and readmodel.session_summary(folder)["phase"] == "done" and not exported(folder):
        raise OqaError(f"The results of {sid} were not downloaded yet. Download the report first.")
    close_browsers(folder)
    freed, trash = size(folder), home.require() / "trash"
    trash.mkdir(exist_ok=True)
    try:
        folder.rename(trash / home.new_id(f"{sid}-"))                # it is gone at once or not at all, never half
    except OSError as error:
        raise OqaError(f"{sid} was not deleted, one of its files is open in another program: {error}") from error
    for request in inbox.all_requests(200):
        if request["params"].get("session") == sid and request["status"] in ("pending", "running"):
            inbox.finish(request["id"], False, "The session was deleted")
    empty(trash)
    return {"deleted": sid, "bytes": freed}


def empty(trash: Path):
    """What Windows does not let go of now is removed with the next session."""
    for left in trash.iterdir():
        shutil.rmtree(left, ignore_errors=True)
