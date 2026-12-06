import json
import re
from pathlib import Path

from . import paths, store
from .run import lint, repair
from .run.commands import command_counts
from .run.context import case_dir
from .runner import plan_of


def work(tasks, run):
    """Replay finished cases in the background: run the saved script once more with fresh data, keep it when it passes."""
    while True:
        sid, cid = tasks.get()
        try:
            sess, c = store.session(sid), store.case(sid, cid)
            script, plan, result = Path(c["script"]), plan_of(c), c["result"] or {}
            observed = [v for v in result.get("observed", []) if re.fullmatch(r"[A-Z]{1,6}[-/]?\d{3,}", str(v))]
            problems = lint.check(script.read_text(encoding="utf-8-sig"), run_keys=result.get("run_keys", []), observed=observed,
                                  setup_allowed=set(map(tuple, plan["setup_allowed"])), under_test=set(map(tuple, plan["under_test"])))
            if problems:
                store.event(sid, "script_rules", cid, {"problems": problems})
                store.update_case(sid, cid, replay={"status": "BLOCKED", "detail": problems})
                continue
            run_id = paths.run_id()
            res = run(sess, c, script, case_dir(sid, cid) / "replay" / run_id, run_id)
            attempt = res["verdict"]
            status = attempt if attempt in repair.FINAL else "BLOCKED"
            store.update_case(sid, cid, replay={"status": status, "error": res.get("error", ""), "seconds": res.get("seconds"),
                                               "interrupted": attempt == "ERROR"})
            store.event(sid, "replay", cid, {"status": status, "attempt_status": attempt, "seconds": res.get("seconds"),
                                            "commands": command_counts(res)})
            if status == "PASS":
                keep_script(sess["ws"], sess, c)
        except Exception as e:  # noqa: BLE001
            store.update_case(sid, cid, replay={"status": "BLOCKED", "error": str(e), "interrupted": True})
            store.event(sid, "replay", cid, {"status": "BLOCKED", "attempt_status": "ERROR", "error": str(e)})
        finally:
            tasks.task_done()


def keep_script(ws, sess, c):
    lib = paths.ws_dir(ws) / "scripts"
    name = Path(sess["workbook"]).stem + "__" + c["id"].replace("!", "_").replace("/", "_") + ".py"
    meta_ = {"case": c["id"], "workbook": sess["workbook"], "session": sess["id"], "plan": plan_of(c), "profile": (c["analysis"] or {}).get("profile", "admin"),
             "title": c["raw"].get("title", "")}
    src = Path(c["script"]).read_text(encoding="utf-8")
    header = "# oqa script\n# " + json.dumps(meta_, ensure_ascii=False) + "\n"
    paths.write_text(lib / name, header + src)
