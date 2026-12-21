"""Child processes that run one script in its own Chromium (used by replay)."""
import atexit
import os
import re
import subprocess
import sys
import threading
from contextlib import suppress
from pathlib import Path

from . import OqaError, paths, store

def plan_of(c):
    a = c["analysis"] or {}
    steps = a.get("steps", [])
    pgadmin_step = next((s["n"] for s in steps if s.get("database") is not None
                         or re.search(r"\bpgadmin\b", s.get("action") or "", re.I)), None)
    expected_fields = {s["n"]: list(dict.fromkeys(str(f) for f in (s.get("fields") or s.get("expected_fields") or []) if f))
                       for s in steps if s.get("fields") or s.get("expected_fields")}
    input_fields = {s["n"]: list(dict.fromkeys(str(f) for f in (s.get("inputs") or []) if f)) for s in steps if s.get("inputs")}
    required_buttons = {s["n"]: list(dict.fromkeys(str(b) for b in (s.get("buttons") or []) if b)) for s in steps if s.get("buttons")}
    hidden_fields = {s["n"]: list(dict.fromkeys(str(f) for f in (s.get("hidden") or []) if f)) for s in steps if s.get("hidden")}
    when = {s["n"]: dict(s["when"]) for s in steps if isinstance(s.get("when"), dict) and s["when"]}
    non_default_before = {s["n"]: list(dict.fromkeys(str(f) for f in (s.get("non_default_before") or []) if f))
                          for s in steps if s.get("non_default_before")}
    return {"steps": [s["n"] for s in steps], **({"pgadmin_step": pgadmin_step} if pgadmin_step else {}), "screens": a.get("screens", []),
            **({"expected_fields": expected_fields} if expected_fields else {}),
            **({"non_default_before": non_default_before} if non_default_before else {}),
            **({"input_fields": input_fields} if input_fields else {}),
            **({"required_buttons": required_buttons} if required_buttons else {}),
            **({"hidden_fields": hidden_fields} if hidden_fields else {}),
            **({"when": when} if when else {}),
            "under_test": [list(t) for t in a.get("under_test", []) if len(t) == 2],
            "setup_allowed": [[s["model"], s["op"]] for s in a.get("setup", []) if s.get("via") == "rpc"]}


def _launch_case(sess, c, out, run_id, env_name, headless, *args, **streams):
    a = c["analysis"] or {}
    plan_file = out / "plan.json"
    paths.write_json(plan_file, plan_of(c))
    cmd = [sys.executable, "-m", "oqa.run.case", "--ws", sess["ws"], "--env", env_name, "--profile", a.get("profile") or "admin",
           "--out", str(out), "--case", c["id"], "--plan", str(plan_file), "--run-id", run_id, *args]
    files = sess["data"].get("files_dir")
    if files:
        cmd += ["--files", files]
    if not headless:
        cmd.append("--headed")
    return subprocess.Popen(cmd, cwd=str(Path(__file__).parent.parent), text=True, encoding="utf-8", errors="replace",
                            env={**os.environ, "PYTHONUTF8": "1"}, **streams, **paths.popen_group())


def _run_subprocess(sess, c, script, out, run_id, env_name="main", headless=True):
    args = ["--script", str(script)]
    proc = _launch_case(sess, c, out, run_id, env_name, headless, *args,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with _children_lock:
        _children[proc] = sess["id"]
    try:
        _, err = proc.communicate(timeout=900)
    except subprocess.TimeoutExpired:
        paths.kill_tree(proc)
        err = "timeout"
    except Exception as exc:
        paths.kill_tree(proc)
        err = str(exc)
    finally:
        with _children_lock:
            _children.pop(proc, None)
    detail = paths.clean(err)[-800:] or f"exit code {proc.returncode}; no result was produced"
    return paths.read_json(out / "result.json") or {"verdict": "ERROR", "error": f"runner crashed: {detail}", "steps": []}


_children = {}
_children_lock = threading.Lock()
_stop = threading.Event()
REQUEST_TIMEOUT_S = 600


def _cleanup_children():
    with _children_lock:
        procs = list(_children)
        _children.clear()
    for p in procs:
        paths.kill_tree(p)


atexit.register(_cleanup_children)


def approved_plan(sid, cid, ws, env, profile):
    from . import analyze
    analyze.require_confirmed(sid)
    session = store.session(sid)
    case = store.case(sid, cid)
    cfg = session["data"]
    if not case or not case["selected"] or session["ws"] != ws or cfg.get("env", "main") != env:
        raise ValueError("Case is not selected for this workspace and environment")
    if ((case["analysis"] or {}).get("profile") or cfg.get("profile") or "admin") != profile:
        raise ValueError("Approved profile differs")
    return cfg["confirmed"], plan_of(case)
