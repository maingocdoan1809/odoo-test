"""Where oqa keeps its files, and UTF-8 everywhere (Windows consoles, Store Python, Japanese and Vietnamese paths)."""
import json
import os
import re
import sys
import time
from pathlib import Path
from uuid import uuid4

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def run_id():
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8]


def utf8_console():
    os.environ.setdefault("PYTHONUTF8", "1")
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def kill_tree(proc):
    """Kill a child and everything it started (Chromium, node). Windows: taskkill /T; elsewhere the process group."""
    import subprocess
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=20)
        else:
            import signal
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


def popen_group():
    """Popen kwargs that put the child in its own group so kill_tree can reach its children."""
    import subprocess
    return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}


def home() -> Path:
    """%USERPROFILE%/.odoo-test-v2 or ~/.odoo-test-v2. Never under AppData: Store Python virtualizes it and other programs cannot see the files."""
    root = Path(os.environ.get("OQA_HOME") or Path.home() / ".odoo-test-v2")
    root.mkdir(parents=True, exist_ok=True)
    return root


def ws_dir(ws: str) -> Path:
    if ws in (".", "..") or not re.fullmatch(r"[\w.-]+", ws or ""):
        from . import OqaError
        raise OqaError(f"Workspace name {ws!r} may only use letters, digits, '.', '_' and '-'.")
    path = home() / "workspaces" / ws
    path.mkdir(parents=True, exist_ok=True)
    return path


def clean(text) -> str:
    return ANSI.sub("", text if isinstance(text, str) else (text or b"").decode("utf-8", "replace"))


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, ValueError):
        return default


def write_json(path, data):
    """Atomic, UTF-8 without BOM, LF."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
