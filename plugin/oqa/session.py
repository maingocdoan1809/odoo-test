"""A session: one analysis frozen for a run. `<home>/workspaces/<ws>/sessions/<sid>/`."""
import os
import time
from pathlib import Path

from . import home, workspace
from .testcase import store
from .recipe import prepare
from .errors import OqaError


RUN_SEEN_SECONDS = 30


def create(ws, analysis_id, env="main", profile="admin") -> Path:
    data = workspace.load(ws)
    if env not in data["envs"] or profile not in data["profiles"]:
        raise OqaError(f"Workspace {ws} has no environment {env!r} with profile {profile!r}. It has: {', '.join(data['envs'])} / {', '.join(data['profiles'])}.")
    analysis = store.load(ws, analysis_id)
    sid = home.new_id("s-")
    folder = home.workspace_dir(ws) / "sessions" / sid
    (folder / "recipes").mkdir(parents=True)
    home.write_json(folder / "analysis.json", analysis)
    home.write_json(folder / "session.json", {"id": sid, "workspace": ws, "analysis": analysis_id, "env": env, "profile": profile})
    prepare.seed(folder, analysis, ws, env, profile)
    return folder


def find(sid) -> Path:
    """The folder of a session, whichever workspace it belongs to."""
    home.valid_name(sid)
    for ws in workspace.names():
        folder = home.workspace_dir(ws) / "sessions" / sid
        if (folder / "session.json").is_file():
            return folder
    raise OqaError(f"Session {sid} does not exist. Start one: oqa start WORKSPACE --analysis ID")


def load(sid):
    """(folder, session.json, analysis.json)."""
    folder = find(sid)
    return folder, home.read_json(folder / "session.json"), home.read_json(folder / "analysis.json")


def browser_name(sid, slot=1) -> str:
    """The browser of a run. Slot 1 is the one the user watches and the AI takes over; the others only run cases beside it."""
    return f"run-{sid}" if slot == 1 else f"run-{sid}.{slot}"


def browser_dir(folder, slot=1) -> Path:
    return folder / ("browser" if slot == 1 else f"browser-{slot}")


def browser_slots(folder) -> list[int]:
    """The slots that ever had a browser in this session."""
    return [1] + sorted(int(p.name.partition("-")[2]) for p in folder.glob("browser-*") if p.name.partition("-")[2].isdigit())


def command_events(folder) -> list[dict]:
    """What every browser of the session was asked and answered, by time."""
    rows = [e for slot in browser_slots(folder) for e in home.read_journal(browser_dir(folder, slot) / "commands.jsonl")]
    return sorted(rows, key=lambda e: e["at"])


def state_file(folder, case_id) -> Path:
    return folder / "run-state" / f"{case_id}.json"


def request_file(folder, case_id) -> Path:
    """What a paused case asks of the agent."""
    return folder / "repair" / f"{case_id}.request.json"


def patch_file(folder, case_id) -> Path:
    """The agent's answer to a control that was not found."""
    return folder / "repair" / f"{case_id}.patch.json"


def running_file(folder) -> Path:
    return folder / "running.json"


def mark_running(folder, waits_for=""):
    """Said again every few seconds by a run that is going on: it takes the answers of the agent by itself. `waits_for`: the session that uses the
    database now, when this one has not begun yet."""
    home.write_json(running_file(folder), {"pid": os.getpid(), "at": time.time(), "waits_for": waits_for})


def unmark_running(folder):
    running_file(folder).unlink(missing_ok=True)


def is_running(folder) -> bool:
    return time.time() - (home.read_json(running_file(folder)) or {}).get("at", 0) < RUN_SEEN_SECONDS


def waits_for(folder) -> str:
    """The session this one waits for, because it uses the same database, or ''."""
    return (home.read_json(running_file(folder)) or {}).get("waits_for", "") if is_running(folder) else ""


def unreviewed(folder) -> list[str]:
    """Cases that did not pass and that no agent looked at since. A script runs for the first time in a real run, so the script may be what is wrong."""
    seen = home.read_json(folder / "reviewed.json", {}) or {}
    states = {p.stem: home.read_json(p) or {} for p in sorted((folder / "run-state").glob("*.json"))}
    return [case for case, s in states.items() if s.get("status") in ("FAIL", "BLOCKED") and seen.get(case) != s.get("run_key")]


def review(folder, case_id=None):
    """What did not pass is a result of the screen, not of the script: the agent looked at every one, or at `case_id`."""
    seen = home.read_json(folder / "reviewed.json", {}) or {}
    for case in [c for c in unreviewed(folder) if case_id in (None, c)]:
        seen[case] = (home.read_json(state_file(folder, case)) or {}).get("run_key")
    home.write_json(folder / "reviewed.json", seen)


def confirmed(folder) -> list[str] | None:
    """The case ids the user confirmed for testing, or None when they have not chosen (then every ready case counts)."""
    return home.read_json(folder / "confirmed.json")


def confirm(folder, case_ids) -> list[str]:
    rows = sorted(set(case_ids))
    home.write_json(folder / "confirmed.json", rows)
    return rows


def scope(folder, analysis) -> list[str]:
    """The ready cases a run covers: the confirmed ones, or all ready cases when nothing was confirmed."""
    ready = [c["id"] for c in analysis["cases"] if c["verdict"] == "ready"]
    chosen = confirmed(folder)
    return ready if chosen is None else [c for c in ready if c in chosen]
