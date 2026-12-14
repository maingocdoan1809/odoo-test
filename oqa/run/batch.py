"""Batch run: many approved cases of one session in ONE browser, no agent. Each case keeps its own steps, evidence and verdict.

The scripts already exist (written by the agent, or by hand in `--scripts DIR/<case id>.py`). Cases are grouped by profile,
each group opens Chromium once and logs in once. Before a case the page returns to /web; a case that dies on a browser or
infrastructure error is retried once on a new browser. Every step goes to the dashboard as it finishes (store events), and the
terminal prints one line per step.
"""
import queue
import sys
import threading
import time
from collections import Counter
from pathlib import Path

from .. import OqaError, paths, report, store
from ..lock import RunnerBusy, run_lock
from ..runner import _children, _children_lock, _run_subprocess, plan_of
from .case import Live
from .context import case_dir, session_dir

FINAL = {"PASS", "FAIL", "BLOCKED"}
_stop = threading.Event()

INFRA = ("Target closed", "Target page", "browser has been closed", "Connection closed", "net::ERR", "Timeout 45000ms")


def rpc_for(ws_data, env_name, profile):
    from .. import workspace
    from ..odoo.rpc import Odoo as Rpc
    e = workspace.env(ws_data, env_name)
    login, pw = workspace.credentials(ws_data, env_name, profile)
    return Rpc(e["url"], e["db"]).login(login, pw)


def digest(sid):
    return [f"{c['id']} {c['verdict']} error={str((c.get('result') or {}).get('error'))[:300]}"
            for c in store.cases(sid) if c["verdict"] in ("FAIL", "BLOCKED")]


def _script_for(sid, c, scripts):
    if scripts and (Path(scripts) / f"{c['id']}.py").is_file():
        return Path(scripts) / f"{c['id']}.py"
    return Path(c["script"]) if c.get("script") and Path(c["script"]).is_file() else None


def _is_infra(res):
    return res.get("verdict") == "ERROR" and any(m in (res.get("error") or "") for m in INFRA)


def _say(out, text):
    if out:
        print(text, file=out, flush=True)


def run_group(sid, group, *, scripts=None, env_name="main", headless=True, out=sys.stdout, wait_between=0.0):
    """Run `group` (cases with the same profile) in one browser. Returns {case id: result}."""
    sess = store.session(sid)
    profile = (group[0]["analysis"] or {}).get("profile") or sess["data"].get("profile") or "admin"
    results, live = {}, None

    def open_live(c):
        d = case_dir(sid, c["id"]) / "batch"
        return Live(sess["ws"], env_name, profile, d, case=c["id"], plan=plan_of(c), headless=headless,
                    run_id=paths.run_id(), files_dir=sess["data"].get("files_dir"), compact_evidence=False)

    try:
        for c in group:
            cid, script = c["id"], _script_for(sid, c, scripts)
            if script is None:
                res = {"verdict": "BLOCKED", "error": "No script for this case (run the analysis/write step first or pass --scripts).", "steps": []}
                store.finish_case(sid, cid, res, None, time.time())
                store.event(sid, "case_done", cid, {"verdict": "BLOCKED", "seconds": 0, "fixes": 0})
                results[cid] = res
                _say(out, f"{cid}  BLOCKED  no script")
                continue
            for attempt in (1, 2):
                if _stop.is_set():
                    return results
                number = (store.case(sid, cid)["attempts"] or 0) + 1
                d = case_dir(sid, cid) / ("batch" if number == 1 else f"batch{number}")
                started = time.time()
                store.update_case(sid, cid, status="RUNNING", started=started, attempts=number, replay=None)
                store.event(sid, "case_started", cid, {"batch": True})
                try:
                    if live is None:
                        live = open_live(c)
                    live.step_progress = None
                    live.bind_case(cid, plan_of(c), d)
                    live.page.goto(live._env["url"] + "/web", wait_until="domcontentloaded", timeout=45000)

                    def progress(record, cid=cid):
                        kind = "step_started" if record["status"] == "RUNNING" else "step_finished"
                        store.event(sid, kind, cid, {"execution": "batch", "step": record["n"], **record})
                        if record["status"] != "RUNNING":
                            _say(out, f"  {cid} step {record['n']:>2} {record['status']:<7} {record.get('seconds', '')}s {(record.get('error') or '')[:90]}")
                    live.o.step_progress = progress
                    res = live.run(str(script))
                except OqaError as err:
                    res = {"verdict": "BLOCKED", "error": str(err), "steps": []}
                except Exception as err:                               # noqa: BLE001 - a dead browser must not stop the group
                    res = {"verdict": "ERROR", "error": f"{type(err).__name__}: {err}", "steps": []}
                if _is_infra(res) or (res.get("verdict") == "ERROR" and not res.get("steps")):
                    if live is not None:
                        live.close()
                        live = None
                    if attempt == 1:
                        store.event(sid, "batch_retry", cid, {"error": (res.get("error") or "")[:200]})
                        continue
                break
            verdict = res["verdict"] if res["verdict"] in FINAL else "BLOCKED"
            res["verdict"] = verdict
            finished = time.time()
            store.finish_case(sid, cid, res, str(script), finished)
            store.event(sid, "case_done", cid, {"verdict": verdict, "seconds": round(finished - started, 1), "fixes": 0, "batch": True})
            results[cid] = res
            _say(out, f"{cid}  {verdict}  {round(finished - started, 1)}s  {len(res.get('steps', []))} step(s)")
            if wait_between:
                time.sleep(wait_between)
    finally:
        if live is not None:
            live.close()
    return results


def evidence_gaps(sid, cases=None):
    """Approved steps that did not run or lack a before and an after picture: {case id: [step numbers]}.
    A BLOCKED step is not a gap when it says why."""
    gaps = {}
    for c in store.cases(sid):
        if cases and c["id"] not in cases or not c["selected"] or c["verdict"] is None:
            continue
        done = {s["n"]: s for s in ((c.get("result") or {}).get("steps") or [])}
        missing = []
        for n in [s["n"] for s in (c["analysis"] or {}).get("steps", [])]:
            step = done.get(n)
            if step is None or (step["status"] == "BLOCKED" and step.get("error")):
                if step is None and c["verdict"] != "BLOCKED":
                    missing.append(n)
                continue
            phases = {e.get("phase") for e in step.get("evidence", []) if e.get("path") and Path(e["path"]).is_file()}
            if not {"before", "after"} <= phases:
                missing.append(n)
        if missing:
            gaps[c["id"]] = missing
    return gaps

def write_report(sid):
    """Export the workbook. A failure keeps every case result and leaves the session in REPORT: `oqa report` retries it without rerunning the UI."""
    try:
        report.write(sid)
    except Exception as err:                                     # noqa: BLE001 - the results are already stored
        store.event(sid, "report_failed", data={"error": f"{type(err).__name__}: {err}"[:300]})
        return False
    store.advance_if_idle(sid, "REPORT", "DONE")
    return True


def active(sid):
    try:
        with run_lock(session_dir(sid) / "runner.lock"):
            return False
    except RunnerBusy:
        return True


def stop(sid, reason="user"):
    _stop.set()
    with _children_lock:
        procs = list(_children)
    for p in procs:
        paths.kill_tree(p)
    for c in store.cases(sid):
        if c["status"] == "RUNNING":
            store.update_case(sid, c["id"], status="STOPPED")
    store.set_phase(sid, "STOPPED")
    store.event(sid, "stopped", data={"reason": reason})


def summary(sid):
    """Counts, failures and steps without a screenshot, for `oqa session summary` and the dashboard."""
    cases = [c for c in store.cases(sid) if c["selected"]]
    return {"session": sid, "phase": store.session(sid)["phase"],
            "counts": dict(Counter(c["verdict"] or c["status"] for c in cases)),
            "failures": [{"case": c["id"], "verdict": c["verdict"], "error": str((c.get("result") or {}).get("error") or "")[:240]}
                         for c in cases if c["verdict"] in ("FAIL", "BLOCKED")],
            "missing_evidence": evidence_gaps(sid)}


def run_session(sid, *, ids=None, scripts=None, env_name="main", headless=True, parallel=1, out=sys.stdout, only_with_script=False):
    """Group the selected cases by profile and run each group in one browser; `parallel` groups at a time.
    only_with_script: leave a case without a script QUEUED (the dashboard starts a run before the coordinator wrote them all)."""
    from concurrent.futures import ThreadPoolExecutor
    with run_lock(session_dir(sid) / "runner.lock"):
        _stop.clear()
        for c in store.cases(sid):
            if c["selected"] and c["status"] == "RUNNING":
                store.update_case(sid, c["id"], status="STOPPED")
        cases = [c for c in store.cases(sid) if c["selected"] and (not ids or c["id"] in ids)]
        cases = [c for c in cases if c["verdict"] != "PASS"]
        if only_with_script:
            cases = [c for c in cases if _script_for(sid, c, scripts)]
        groups = {}
        for c in cases:
            groups.setdefault((c["analysis"] or {}).get("profile") or "admin", []).append(c)
        batches = []
        for items in groups.values():
            size = max(1, -(-len(items) // max(1, parallel)))
            batches += [items[i:i + size] for i in range(0, len(items), size)]
        _say(out, f"{len(cases)} case(s), {len(batches)} browser(s)")
        store.set_phase(sid, "RUN")
        results = {}
        with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
            for part in pool.map(lambda b: run_group(sid, b, scripts=scripts, env_name=env_name, headless=headless, out=out), batches):
                results.update(part)
        if _stop.is_set():
            return results
        gaps = evidence_gaps(sid, set(results))
        if gaps:
            store.event(sid, "evidence_gaps", data={"cases": gaps})
            _say(out, "Missing evidence: " + "; ".join(f"{k}: steps {v}" for k, v in gaps.items()))
        if store.advance_if_idle(sid, "RUN", "REPORT"):
            write_report(sid)
        return results


_replay_queue = queue.Queue()


def replay_case(sid, cid):
    """Run a PASS script again with fresh data, in a visible browser (the dashboard's replay button)."""
    from .. import replay
    return replay.request(sid, cid, _replay_queue, _run_subprocess)
