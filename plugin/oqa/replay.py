import json
from queue import Queue
import re
from contextlib import contextmanager
from pathlib import Path
from threading import Lock, Thread

from . import OqaError, analyze, paths, store
from .run import lint
from .run.verdict import FINAL
from .run.commands import command_counts
from .run.context import case_dir
from .runner import _run_subprocess, plan_of


_lock = Lock()
_worker_queue = None
_worker = None
_manual = set()
_replay_queue = Queue()


def start(tasks, run):
    global _worker_queue, _worker
    with _lock:
        if _worker_queue is not tasks or not _worker.is_alive():
            _worker = Thread(target=work, args=(tasks, run), daemon=True)
            _worker.start()
            _worker_queue = tasks


def pending(sid):
    with _lock:
        return sorted(cid for session, cid in _manual if session == sid)


@contextmanager
def idle_session(sid):
    with _lock:
        if any(session == sid for session, _ in _manual):
            raise OqaError("Chờ replay hoàn tất trước khi chạy lại phiên hoặc testcase.")
        yield


def request_manual(sid, cid):
    """Queue a visible replay with fresh data for a passing testcase."""
    return request(sid, cid, _replay_queue, _run_subprocess)


def request(sid, cid, tasks, run):
    with _lock:
        sess = analyze.require_confirmed(sid)
        case = store.case(sid, cid)
        if sess["phase"] not in ("DONE", "STOPPED"):
            raise OqaError("Có thể replay sau khi phiên đã hoàn tất hoặc dừng.")
        if not case or not case["selected"] or case["verdict"] != "PASS" or case["status"] != "DONE":
            raise OqaError("Chỉ có thể replay script của testcase đã PASS.")
        if not case["script"] or not Path(case["script"]).is_file():
            raise OqaError("Không tìm thấy file script của testcase.")
        key = sid, cid
        if key in _manual:
            return False
        _manual.add(key)
        try:
            store.event(sid, "replay_requested", cid)
            tasks.put((sid, cid, True))
        except Exception:
            _manual.remove(key)
            raise
    start(tasks, run)
    return True


def work(tasks, run):
    """Run saved scripts with fresh data and keep each script that passes replay."""
    while True:
        sid, cid, manual = tasks.get()
        try:
            result, kind, data = _run(sid, cid, manual, run)
            if manual:
                data["manual"] = True
            with _lock:
                try:
                    store.update_case(sid, cid, replay=result)
                    store.event(sid, kind, cid, data)
                finally:
                    if manual:
                        _manual.discard((sid, cid))
        finally:
            tasks.task_done()


def run_bounded(sid, cid, run):
    result, kind, data = _run(sid, cid, False, run)
    store.update_case(sid, cid, replay=result)
    store.event(sid, kind, cid, data)
    return result


def _run(sid, cid, manual, run):
    try:
        sess, c = store.session(sid), store.case(sid, cid)
        script, plan, result = Path(c["script"]), plan_of(c), c["result"] or {}
        observed = [v for v in result.get("observed", []) if re.fullmatch(r"[A-Z]{1,6}[-/]?\d{3,}", str(v))]
        problems = lint.check(script.read_text(encoding="utf-8-sig"), run_keys=result.get("run_keys", []), observed=observed,
                              setup_allowed=set(map(tuple, plan["setup_allowed"])), under_test=set(map(tuple, plan["under_test"])),
                              expected_fields=plan.get("expected_fields"),
                              case_text=json.dumps([c.get("raw"), c.get("analysis")], ensure_ascii=False))
        if problems:
            return {"status": "BLOCKED", "detail": problems}, "script_rules", {"problems": problems}
        run_id = paths.run_id()
        out = case_dir(sid, cid) / "replay" / run_id
        if manual:
            res = run(sess, c, script, out, run_id, headless=False)
        else:
            res = run(sess, c, script, out, run_id)
        attempt = res["verdict"]
        status = attempt if attempt in FINAL else "BLOCKED"
        result = {"status": status, "error": res.get("error", ""), "seconds": res.get("seconds"),
                  "interrupted": attempt == "ERROR"}
        if manual and (out / "result.json").is_file():
            result["result_file"] = str(out / "result.json")
            result["evidence"] = [item["path"] for step in res.get("steps", [])
                                  if (item := next((e for e in reversed(step.get("evidence", [])) if e.get("path")), None))]
        if status == "PASS" and not manual:
            keep_script(sess["ws"], sess, c)
        return result, "replay", {"status": status, "attempt_status": attempt, "seconds": res.get("seconds"),
                                  "commands": command_counts(res)}
    except Exception as e:  # noqa: BLE001
        return {"status": "BLOCKED", "error": str(e), "interrupted": True}, "replay", {
            "status": "BLOCKED", "attempt_status": "ERROR", "error": str(e)}


def keep_script(ws, sess, c):
    lib = paths.ws_dir(ws) / "scripts"
    name = Path(sess["workbook"]).stem + "__" + c["id"].replace("!", "_").replace("/", "_") + ".py"
    meta_ = {"case": c["id"], "workbook": sess["workbook"], "session": sess["id"], "plan": plan_of(c), "profile": (c["analysis"] or {}).get("profile", "admin"),
             "title": c["raw"].get("title", "")}
    src = Path(c["script"]).read_text(encoding="utf-8")
    header = "# oqa script\n# " + json.dumps(meta_, ensure_ascii=False) + "\n"
    paths.write_text(lib / name, header + src)
