"""A session: one analysis frozen for a run. `<home>/workspaces/<ws>/sessions/<sid>/`."""
from pathlib import Path

from . import home, workspace
from .testcase import store
from .errors import OqaError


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
