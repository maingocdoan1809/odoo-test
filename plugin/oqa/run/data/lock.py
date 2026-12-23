"""One run at a time on a database. Two runs would see each other's data, and both would report what is not there.

The lock is a file in the data folder, so it holds between the runs of this computer only. A run that died stops saying it is alive, and the
next one takes the lock over.
"""
import hashlib
import json
import os
import threading
import time
from contextlib import contextmanager

from ... import home

BEAT = 2
DEAD_AFTER = 30
LOOK_AGAIN = 0.5


def key(url, db) -> str:
    return hashlib.sha256(f"{url.rstrip('/').lower()}|{db}".encode()).hexdigest()[:12]


def path(url, db):
    folder = home.require() / "locks"
    folder.mkdir(exist_ok=True)
    return folder / f"{key(url, db)}.json"


def holder(file) -> dict | None:
    """Who has it now, or None."""
    row = home.read_json(file)
    try:
        at = row["at"] if row else file.stat().st_mtime                  # just being written
    except OSError:
        return None
    return (row or {"session": "another run"}) if time.time() - at < DEAD_AFTER else None


def _create(file, row) -> bool:
    try:
        with open(file, "x", encoding="utf-8") as stream:
            json.dump(row, stream)
        return True
    except (FileExistsError, PermissionError):
        return False


def _take(file, row) -> bool:
    if _create(file, row):
        return True
    if holder(file):
        return False
    turn = file.with_suffix(".takeover")                                 # of several runs that see a dead one, one at a time looks again and replaces it
    if not _create(turn, row):
        if not holder(turn):
            turn.unlink(missing_ok=True)
        return False
    try:
        if not file.exists() or holder(file):
            return False
        home.write_json(file, row)
        return True
    finally:
        turn.unlink(missing_ok=True)


@contextmanager
def hold(url, db, sid, waiting=lambda other: None, stopped=lambda: False):
    """Yields True with the lock held, or False when the user stopped the session while it waited. `waiting(session)` is called again and again
    with the session that has the lock."""
    file, token = path(url, db), f"{os.getpid()}-{time.time_ns()}"
    row = {"session": sid, "pid": os.getpid(), "token": token, "at": time.time()}
    while not _take(file, {**row, "at": time.time()}):
        if other := holder(file):
            waiting(other["session"])
        if stopped():
            yield False
            return
        time.sleep(LOOK_AGAIN)
    done = threading.Event()

    def beat():
        while not done.wait(BEAT):
            if (home.read_json(file) or {}).get("token") == token:       # not when this computer slept and another run took over
                home.write_json(file, {**row, "at": time.time()})

    alive = threading.Thread(target=beat, daemon=True)
    alive.start()
    try:
        yield True
    finally:
        done.set()
        alive.join()
        if (home.read_json(file) or {}).get("token") == token:
            file.unlink(missing_ok=True)
