"""Find unfinished repairs and keep their attempt counts."""
import hashlib
from pathlib import Path

from .. import paths, store
from .context import script_for, session_dir
from .taxonomy import GUIDANCE

MAX_REPAIRS = 2
REPAIRABLE_VERDICTS = ("BLOCKED", "ERROR", "NEEDS_SETUP")
NOT_BY_EDITING = ("ENV", "PRODUCT", "UNDETERMINED", "DEPENDENCY")


def _file(sid):
    return session_dir(sid) / "repairs.json"


def _used(sid):
    f = _file(sid)
    return paths.read_json(f) if f.is_file() else {}


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if path and Path(path).is_file() else None


def queue(sid, scripts=None):
    """Cases that still wait for a script edit, with everything the coordinator needs to make it."""
    used, items = _used(sid), []
    for c in store.cases(sid):
        r = c.get("result") or {}
        if not c["selected"] or c["verdict"] not in REPAIRABLE_VERDICTS or r.get("repair_exhausted"):
            continue
        if (r.get("judge") or {}).get("state") == "pending":      # a raw result: the judges decide first whether it is a script problem
            continue
        cls = r.get("error_class") or ""
        if cls in NOT_BY_EDITING and not r.get("tool_gap"):
            continue
        n = used.get(c["id"], 0)
        script = script_for(c, scripts)
        items.append({"case": c["id"], "verdict": c["verdict"], "error_class": cls, "error": str(r.get("error") or "")[:1500],
                      "failed_step": next((s["n"] for s in r.get("steps", []) if s.get("status") in ("BLOCKED", "ERROR", "FAIL")), None),
                      "suggest": (r.get("tool_gap") or {}).get("suggest", []), "guidance": GUIDANCE.get(cls, ""),
                      "script": str(script) if script else None, "repairs_left": MAX_REPAIRS - n,
                      "edited": bool(script) and bool(r.get("script_sha256")) and _sha(script) != r["script_sha256"]})
    return items


def open_count(sid):
    return len(queue(sid))
