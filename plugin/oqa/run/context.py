"""Where a session and its cases keep their files."""
from pathlib import Path

from .. import paths, store


def session_dir(sid):
    sess = store.session(sid)
    return paths.ws_dir(sess["ws"]) / "sessions" / sid


def case_dir(sid, cid):
    return session_dir(sid) / "cases" / cid.replace("!", "_").replace("/", "_")


def script_for(c, scripts):
    if scripts and (Path(scripts) / f"{c['id']}.py").is_file():
        return Path(scripts) / f"{c['id']}.py"
    return Path(c["script"]) if c.get("script") and Path(c["script"]).is_file() else None
