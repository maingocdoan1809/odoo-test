"""Child processes that run scripts (one Chromium per process): a one-shot run and the live process that keeps its browser open."""
import atexit
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
from contextlib import suppress
from pathlib import Path

from . import OqaError, paths, store
from .run.deadline import DeadlineExceeded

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


def _run_subprocess(sess, c, script, out, run_id, env_name="main", headless=True, *, deadline=None):
    if deadline is not None:
        deadline.check()
    args = ["--script", str(script)]
    if deadline is not None and headless:
        args.append("--compact-evidence")
    proc = _launch_case(sess, c, out, run_id, env_name, headless, *args,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with _children_lock:
        _children.add(proc)
    try:
        _, err = proc.communicate(timeout=deadline.remaining() if deadline is not None else 900)
    except subprocess.TimeoutExpired:
        paths.kill_tree(proc)
        if deadline is not None:
            raise DeadlineExceeded(f"{deadline.label} time limit reached during replay") from None
        err = "timeout"
    except Exception as exc:
        paths.kill_tree(proc)
        err = str(exc)
    finally:
        with _children_lock:
            _children.discard(proc)
    detail = paths.clean(err)[-800:] or f"exit code {proc.returncode}; no result was produced"
    return paths.read_json(out / "result.json") or {"verdict": "ERROR", "error": f"runner crashed: {detail}", "steps": []}


_children = set()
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


class LiveProc:
    def __init__(self, sess, c, out, run_id, env_name="main", headless=True, *, deadline=None):
        """c["fixture_run"]: setup records are reused across the attempts of this case run (fixtures.json beside the runs)."""
        self.out = Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.session, self.case = sess["id"], c["id"]
        self.execution = None
        self.deadline = deadline
        if deadline is not None:
            deadline.check()
        reuse = (["--fixture-run", c["fixture_run"], "--fixtures", str(self.out.parent / "fixtures.json")]
                 if c.get("fixture_run") else [])
        self._stderr_path = self.out / "browser.stderr.log"
        self._stderr_file = self._stderr_path.open("w", encoding="utf-8", errors="replace")
        try:
            self.proc = _launch_case(sess, c, self.out, run_id, env_name, headless, "--serve", *reuse, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=self._stderr_file)
        except Exception:
            self._stderr_file.close()
            raise
        with _children_lock:
            _children.add(self.proc)
        self.timer = None
        if deadline is not None:
            self.timer = threading.Timer(deadline.remaining(), paths.kill_tree, (self.proc,))
            self.timer.daemon = True
            self.timer.start()
        self.ready = None

    def _stderr_tail(self):
        stderr_file = getattr(self, "_stderr_file", None)
        stderr_path = getattr(self, "_stderr_path", None)
        if stderr_file is None or stderr_path is None:
            return ""
        with suppress(OSError):
            stderr_file.flush()
            text = paths.clean(stderr_path.read_text(encoding="utf-8", errors="replace")).strip()
            if text:
                return text[-400:]
        return ""

    def _activity(self, kind, **data):
        with suppress(sqlite3.Error, OSError):
            store.event(self.session, kind, self.case, {"execution": self.execution, **data})

    def _line(self):
        timed_out = threading.Event()

        def _abort():
            timed_out.set()
            paths.kill_tree(self.proc)

        req_timer = None
        if getattr(self, "deadline", None) is None:
            req_timer = threading.Timer(REQUEST_TIMEOUT_S, _abort)
            req_timer.daemon = True
            req_timer.start()
        try:
            while True:
                line = self.proc.stdout.readline()
                if not line:
                    if timed_out.is_set():
                        raise OqaError(f"the case browser timed out after {REQUEST_TIMEOUT_S}s")
                    tail = self._stderr_tail()
                    raise OqaError(f"the case browser stopped: {tail}" if tail else "the case browser stopped")
                try:
                    message = json.loads(line)
                except ValueError:               # a stray line from a library: not part of the protocol
                    continue
                if not isinstance(message, dict):
                    continue
                if "progress" not in message:
                    return message
                record = message["progress"]
                kind = "step_started" if record["status"] == "RUNNING" else "step_finished"
                self._activity(kind, step=record["n"], **record)
        finally:
            if req_timer is not None:
                req_timer.cancel()

    def _request(self, op, **data):
        self.proc.stdin.write(json.dumps({"op": op, **data}) + "\n")
        self.proc.stdin.flush()
        return self._line()

    def inspect(self):
        try:
            return self._request("inspect") if self.ready and self.ready.get("ready") else {}
        except (OqaError, ValueError, OSError) as err:
            return {"unavailable": str(err)}

    def probe(self, command, sequence):
        try:
            return self._request("probe", command=command, sequence=sequence)
        except (OqaError, ValueError, OSError) as err:
            return {"changed": True, "edited": True, "error": str(err)}

    def exec_code(self, code):
        try:
            if self.ready is None:
                self.ready = self._line()
                if not self.ready.get("ready"):
                    return {"ok": False, "error": self.ready.get("error") or "browser not ready"}
            return self._request("exec", code=code)
        except (OqaError, ValueError, OSError) as err:
            return {"ok": False, "error": str(err)}

    def run(self, script, start=None):
        try:
            if self.ready is None:
                self.ready = self._line()
                if not self.ready.get("ready"):
                    return {**self.ready, "verdict": self.ready.get("verdict", "BLOCKED")}
            self.execution = paths.run_id()
            self._activity("execution_started", resumed_from=start)
            result = self._request("run", script=str(script), **{"from": start})
        except (OqaError, ValueError, OSError) as e:
            result = {"verdict": "ERROR", "error": f"runner: {e}", "steps": []}
        if self.execution is not None:
            self._activity("execution_finished", verdict=result["verdict"], error=result.get("error", "")[:300])
            self.execution = None
        return result

    def close(self, trace=False):
        try:
            self.proc.stdin.write(json.dumps({"op": "close", "trace": trace}) + "\n")
            self.proc.stdin.flush()
            self.proc.wait(timeout=min(30, self.deadline.remaining()) if self.deadline is not None else 30)
        except Exception:
            paths.kill_tree(self.proc)
        finally:
            if self.timer is not None:
                self.timer.cancel()
            with suppress(OSError):
                self._stderr_file.close()
        with _children_lock:
            _children.discard(self.proc)
