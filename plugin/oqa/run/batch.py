"""Batch run: many approved cases of one session in ONE browser, no agent. Each case keeps its own steps, evidence and verdict.

The scripts already exist (written by the agent, or by hand in `--scripts DIR/<case id>.py`). Cases are grouped by profile,
each group opens Chromium once and logs in once. Before a case the page returns to /web; a case that dies on a browser or
infrastructure error is retried once on a new browser. Every step goes to the dashboard as it finishes (store events), and the
terminal prints one line per step.
"""
import hashlib
import json
import queue
import re
import shutil
import sys
import threading
import time
from collections import Counter
from pathlib import Path

from .. import OqaError, paths, report, store, workspace
from ..lock import RunnerBusy, run_lock
from ..odoo import sitemap
from ..runner import _children, _children_lock, _run_subprocess, plan_of
from ..ui.intent import Intent
from . import calibrate, gates, judge, lint, preflight
from .case import Live
from .context import case_dir, session_dir

FINAL = {"PASS", "FAIL", "BLOCKED"}
DEFAULT_VALUE = re.compile(r"(?:got\s+(?:0(?:\.0+)?|false|null|\"\"|'')|=\s*'?0(?:\.0+)?'?\s*\u2713)$", re.I)
_stops_lock = threading.Lock()
_stops = {}


def _stop_event(sid):
    with _stops_lock:
        return _stops.setdefault(sid, threading.Event())

INFRA = ("Target closed", "Target page", "browser has been closed", "Connection closed", "net::ERR", "Timeout 45000ms", "inside the asyncio loop")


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


HARD = ("Syntax error", "The script must define exactly one")


def precheck(sid, c, source, rpc=None, ws="", profile="admin"):
    """Look at a script before it runs. Returns (blocked, warnings): only a script that cannot run at all (syntax error, no
    `def test`) is blocked; every other finding of lint and preflight is a warning shown with the result."""
    plan = plan_of(c)
    rules = {"setup_allowed": {tuple(x) for x in plan["setup_allowed"]}, "under_test": {tuple(x) for x in plan["under_test"]},
             "expected_fields": plan.get("expected_fields") or {},
             "case_text": json.dumps([c.get("raw"), c.get("analysis")], ensure_ascii=False)}
    problems = lint.check(source, session_id=sid, case_id=c["id"], **rules)
    helpers = session_dir(sid) / "common" / "shared.py"
    if helpers.is_file():
        problems += lint.check_shared(helpers.read_text(encoding="utf-8-sig"))
    hard = [p for p in problems if p.startswith(HARD)]
    if hard:
        return {"verdict": "BLOCKED", "error": "script cannot run: " + "; ".join(hard), "error_class": "SCRIPT", "problems": hard, "steps": []}, []
    warnings = [{"kind": "lint", "text": p} for p in problems]
    if rpc is not None:
        try:
            blocker, dependency, found = preflight.check(source, lambda xmlid: sitemap.screen(rpc, ws, profile, xmlid), rpc, intent=Intent(plan))
        except Exception:                                        # noqa: BLE001 - a warning source must never stop a run
            blocker, found = "", []
        warnings += [{"kind": "preflight", "text": t} for t in ([blocker] if blocker else []) + list(found)]
    return None, warnings


def snapshot(script, folder):
    """Keep the exact script of this attempt beside its evidence. Returns (copy path, sha256)."""
    folder.mkdir(parents=True, exist_ok=True)
    copy = folder / "script.py"
    shutil.copyfile(script, copy)
    return copy, hashlib.sha256(copy.read_bytes()).hexdigest()


SHARED_STUB = '''"""Helpers shared by every case of this session. Write a helper here once, import it in a case with `from shared import name`.
A helper takes `o` (and `data`) as arguments and uses only the o.* and data.* calls. Keep a case script to its data, its steps and its points."""
'''


def use_shared(sid, folder):
    """Make `<session>/common/shared.py` importable as `shared` for the next script, and keep the exact copy beside its evidence.
    Returns the sha256 of the file (None when it is empty)."""
    common = session_dir(sid) / "common"
    common.mkdir(parents=True, exist_ok=True)
    source = common / "shared.py"
    if not source.is_file():
        source.write_text(SHARED_STUB, encoding="utf-8")
    if str(common) not in sys.path:
        sys.path.insert(0, str(common))
    sys.modules.pop("shared", None)                  # the file may have changed since the last case
    if source.read_text(encoding="utf-8-sig").strip() == SHARED_STUB.strip():
        return None
    shutil.copyfile(source, folder / "shared.py")
    return hashlib.sha256(source.read_bytes()).hexdigest()


def environment(rpc):
    """Odoo version and installed modules with their versions, so a PASS says what it ran against."""
    try:
        modules = rpc.call("ir.module.module", "search_read", [[["state", "=", "installed"]]], {"fields": ["name", "latest_version"]})
    except Exception:                                            # noqa: BLE001 - the run goes on without it
        modules = []
    listing = sorted(f"{m['name']}={m.get('latest_version') or ''}" for m in modules)
    try:
        server = ".".join(str(x) for x in (rpc.version or []))
    except Exception:                                            # noqa: BLE001
        server = ""
    return {"odoo": server, "modules": len(listing), "modules_sha256": hashlib.sha256("\n".join(listing).encode()).hexdigest()}, listing


def split_points(expected):
    """The expected points of a step: the numbered lines of its text (sub-bullets stay with their point), or the whole text as one."""
    points, current = [], None
    for line in str(expected or "").splitlines():
        m = re.match(r"\s*(\d+)[.)]\s+(.*)", line)
        if m:
            current = [m.group(2).strip()]
            points.append(current)
        elif current is not None and line.strip():
            current.append(line.strip())
    if not points and str(expected or "").strip():
        points = [[str(expected).strip()]]
    return [" ".join(p) for p in points]


def _digits(text):
    return re.sub(r"[\s,\u3000]", "", str(text))


def unsourced_expected(c, res):
    """Values the script typed in as expected that appear nowhere in the approved testcase text and did not come from o.oracle.
    A PASS built on them proves the script agrees with itself, so it waits for a person."""
    planned = {p["n"]: p for p in (c["analysis"] or {}).get("steps", [])}
    run_keys = sorted((_digits(k) for k in (res.get("run_keys") or []) if _digits(k)), key=len, reverse=True)
    found = {}
    for step in res.get("steps") or []:
        plan = planned.get(step["n"]) or {}
        text = _digits(json.dumps([plan, c.get("raw")], ensure_ascii=False))
        for check in step.get("checks") or []:
            if check.get("source") != "literal":
                continue
            for item in map(_digits, check.get("items") or []):
                remainder = item
                for rk in run_keys:
                    if rk in remainder:
                        remainder = remainder.replace(rk, "")
                if re.search(r"\d", remainder) and remainder not in text:
                    found.setdefault(step["n"], []).append(item[:60])
    return found


def complete_steps(c, res):
    """Every approved step appears in the result: with the approved oracle next to what ran, and NOT_RUN for the steps a stop,
    a failure or a blocked script never reached (they are not 'missing evidence')."""
    planned = (c["analysis"] or {}).get("steps", [])
    ran = {s["n"]: s for s in res.get("steps") or []}
    steps = []
    reason = "" if res.get("verdict") == "PASS" else (res.get("error") or "an earlier step did not pass")[:200]
    for p in planned:
        step = ran.get(p["n"]) or {"n": p["n"], "title": p.get("action", ""), "status": "NOT_RUN", "evidence": [], "checks": [], "reason": reason}
        if p.get("oracle"):
            step["oracle"] = p["oracle"]
        approved = p.get("points") or split_points(p.get("expected"))
        proven = {pt["k"]: pt for pt in step.get("points") or [] if pt.get("checks")}
        step["point_status"] = [{"k": k, "text": text, "covered": k in proven, "checks": (proven.get(k) or {}).get("checks", [])}
                                for k, text in enumerate(approved, 1)]
        steps.append(step)
    extra = [s for n, s in ran.items() if n not in {p["n"] for p in planned}]
    res["steps"] = sorted(steps + extra, key=lambda s: s["n"])
    res["uncovered_points"] = {s["n"]: [pt["k"] for pt in s.get("point_status", []) if not pt["covered"]]
                               for s in res["steps"] if s["status"] == "PASS" and any(not pt["covered"] for pt in s.get("point_status", []))}
    if res.get("verdict") == "PASS":
        res["unsourced_expected"] = unsourced_expected(c, res)
    return res


def review_flags(res):
    """Reasons a PASS is not final until a person looks at it: it used the escape hatch, read raw data, or checked a default
    value right after a cron (a 0 -> 0 pass proves nothing)."""
    flags = []
    if res.get("uncovered_points"):
        flags.append(f"uncovered_points({sum(len(v) for v in res['uncovered_points'].values())})")
    if res.get("unsourced_expected"):
        flags.append(f"unsourced_expected({sum(len(v) for v in res['unsourced_expected'].values())})")
    notes = {n for w in res.get("write_notes") or [] for n in w["notes"]}
    flags += [f"rpc_{n}" for n in ("on_tested_model", "existing_records", "global_unlocked") if n in notes]
    if lint := [w for w in res.get("warnings") or [] if w.get("kind") == "lint"]:
        flags.append(f"lint_warnings({len(lint)})")
    if res.get("free"):
        flags.append(f"uses_free({len(res['free'])})")
    steps = res.get("steps") or []
    if any(ch.get("kind", "").startswith("raw ") for s in steps for ch in s.get("checks") or []):
        flags.append("uses_debug_data")
    ran_cron = any("ir.cron" in str(ev.get("at") or "") or "method_direct_trigger" in str(ev.get("caption") or "")
                   for s in steps for ev in s.get("evidence") or [])
    if ran_cron and steps:
        last = [ch.get("detail", "") for ch in (steps[-1].get("checks") or [])]
        if last and any(DEFAULT_VALUE.search(d.strip()) for d in last):
            flags.append("default_value_after_cron")
    return flags


def pending_reviews(sid):
    return {c["id"]: (c["result"] or {}).get("review_flags") for c in store.cases(sid)
            if c["selected"] and c["verdict"] == "PASS" and (c["result"] or {}).get("review_flags")
            and not (c["result"] or {}).get("review") and not (c["result"] or {}).get("judge")}


def settle_review(sid, cid, action, reason=""):
    """A person looked at a flagged PASS. APPROVE keeps it; REJECT queues the case again."""
    c = store.case(sid, cid)
    _refuse_in_judged(sid, "review", c)
    if not c or cid not in pending_reviews(sid):
        raise OqaError(f"{cid} has no PASS waiting for review.")
    if action not in ("APPROVE", "REJECT"):
        raise OqaError("Review action must be APPROVE or REJECT.")
    if action == "REJECT" and not reason.strip():
        raise OqaError("A rejected PASS needs a reason.")
    result = {**c["result"], "review": {"status": action, "reason": reason.strip(), "at": time.strftime("%Y-%m-%d %H:%M")}}
    if action == "APPROVE":
        store.update_case(sid, cid, result=result)
    else:
        store.update_case(sid, cid, result=result, status="QUEUED", verdict=None)
    store.event(sid, "review_settled", cid, {"action": action, "reason": reason.strip()})
    return not pending_reviews(sid)


TRIAGE_CLASSES = ("product", "script", "env", "bd")


def _refuse_in_judged(sid, what, case):
    """Keep the ordinary verdict tools from bypassing an active judge workflow."""
    mode = judge.mode(sid)
    if mode == "all" or (mode == "selective" and (judge.judge_of(case or {}) or judge.pending(sid))):
        raise OqaError(f"{what} is closed in this session: a verdict comes only from two judges. "
                       f"See `oqa session judge --session {sid}` (what waits) and `oqa session pack`.")


def pending_triage(sid):
    """FAIL cases nobody has judged yet: {case id: error}. A FAIL is a claim about the product; it counts only once judged."""
    return {c["id"]: str((c["result"] or {}).get("error") or "")[:240] for c in store.cases(sid)
            if c["selected"] and c["verdict"] == "FAIL" and ((c["result"] or {}).get("triage") or {}).get("status") != "done"
            and not (c["result"] or {}).get("judge")}


def settle_triage(sid, cid, cls, note, bd_ref=""):
    """Record the judgement of one FAIL.
    product: the screen contradicts the approved text (needs --bd-ref: where the expectation comes from) and stays FAIL.
    script / env / bd: the FAIL was not a product defect. script goes back to repair as BLOCKED(SCRIPT); env and bd stay BLOCKED
    with the reason, so nobody reads them as a product result."""
    c = store.case(sid, cid)
    _refuse_in_judged(sid, "triage", c)
    if not c or c["verdict"] != "FAIL":
        raise OqaError(f"{cid} is not a FAIL waiting for judgement.")
    if cls not in TRIAGE_CLASSES:
        raise OqaError(f"Class must be one of {', '.join(TRIAGE_CLASSES)}.")
    if not (note or "").strip():
        raise OqaError("A judgement needs a note: what the screen showed, what the approved text says, and why that class.")
    if cls == "product" and not (bd_ref or "").strip():
        raise OqaError("A product FAIL needs --bd-ref: the BD sheet/row or testcase cell the expectation comes from.")
    result = dict(c["result"] or {})
    result["triage"] = {"status": "done", "class": cls, "note": note.strip(), "bd_ref": (bd_ref or "").strip(), "at": time.strftime("%Y-%m-%d %H:%M")}
    if cls == "product":
        store.update_case(sid, cid, result=result)
    else:
        result.update(error_class={"script": "SCRIPT", "env": "ENV", "bd": "BD"}[cls], error=f"Judged {cls}, not a product FAIL: {note.strip()} (was: {result.get('error')})")
        store.update_case(sid, cid, result=result, verdict="BLOCKED")
    store.event(sid, "fail_triaged", cid, {"class": cls, "note": note.strip()[:300]})
    return not pending_triage(sid)


def finish_if_ready(sid):
    """Close the run (report, DONE) once nothing is running, queued, waiting for review or waiting for a FAIL judgement."""
    if pending_reviews(sid) or pending_triage(sid) or judge.pending(sid):
        return False
    from . import repair
    if repair.open_count(sid):                       # a BLOCKED case still has edits left: the coordinator repairs it first
        return False
    if store.advance_if_idle(sid, "RUN", "REPORT"):
        write_report(sid)
        return True
    return False


def _dependency_run(sid, link, env_name):
    if link.unresolved:
        return None, "Precondition requires a previous case with one unambiguous shared data.key label."
    if not link.previous:
        return paths.run_id(), None
    previous = store.case(sid, link.previous) or {}
    context = (previous.get("result") or {}).get("dependency_run") or {}
    if (previous.get("verdict") == "PASS" and context.get("root") == link.root
            and context.get("env") == env_name and context.get("run")
            and link.required_labels.issubset(context.get("labels") or [])):
        return context["run"], None
    return None, f"Previous case {link.previous} has no successful result with the shared marker in this environment."


def run_group(sid, group, *, scripts=None, env_name="main", headless=True, out=sys.stdout, wait_between=0.0,
              links=None, shared_scope=""):
    """Run a browser lane in workbook order and reuse its browser while the profile stays the same."""
    sess = store.session(sid)
    default_profile = sess["data"].get("profile") or "admin"
    profile = None
    links = links or {}
    stop_ev = _stop_event(sid)
    results, live, checker, env_info = {}, None, None, None

    def open_live(c):
        d = case_dir(sid, c["id"]) / "batch"
        return Live(sess["ws"], env_name, profile, d, case=c["id"], plan=plan_of(c), headless=headless,
                    run_id=paths.run_id(), files_dir=sess["data"].get("files_dir"), compact_evidence=False,
                    shared_scope=shared_scope)

    try:
        for c in group:
            if stop_ev.is_set():
                return results
            cid, script = c["id"], _script_for(sid, c, scripts)
            link = links.get(cid)
            token, why = _dependency_run(sid, link, env_name) if link else (None, None)
            if why:
                res = {"case": cid, "verdict": "BLOCKED", "error_class": "DEPENDENCY",
                       "dependency": link.previous, "error": why, "steps": []}
                complete_steps(c, res)
                store.finish_case(sid, cid, res, c.get("script"), time.time())
                store.event(sid, "case_done", cid, {"verdict": "BLOCKED", "seconds": 0, "fixes": 0, "batch": True})
                results[cid] = res
                _say(out, f"{cid}  BLOCKED  {why}")
                continue
            if script is None:
                res = {"verdict": "BLOCKED", "error": "No script for this case (run the analysis/write step first or pass --scripts).", "steps": []}
                store.finish_case(sid, cid, res, None, time.time())
                store.event(sid, "case_done", cid, {"verdict": "BLOCKED", "seconds": 0, "fixes": 0})
                results[cid] = res
                _say(out, f"{cid}  BLOCKED  no script")
                continue
            case_profile = (c["analysis"] or {}).get("profile") or default_profile
            if case_profile != profile:
                if live is not None:
                    live.close()
                profile, live, checker, env_info = case_profile, None, None, None
            if checker is None:
                try:
                    checker = rpc_for(workspace.load(sess["ws"]), env_name, profile)
                except Exception:                                # noqa: BLE001 - lint still runs; preflight needs Odoo
                    checker = False
            number = (store.case(sid, cid)["attempts"] or 0) + 1
            blocked, warnings = precheck(sid, c, script.read_text(encoding="utf-8-sig"), checker or None, sess["ws"], profile)
            if not blocked and (why := gates.lang_block(sid, c, checker or None)):      # read now: a language changed since env-check is a false FAIL waiting
                blocked = {"verdict": "BLOCKED", "error": why, "error_class": "ENV", "dependency": "lang", "steps": []}
            if blocked:
                d = case_dir(sid, cid) / ("batch" if number == 1 else f"batch{number}")
                copy, digest = snapshot(script, d)
                blocked.update(case=cid, script=str(copy), script_sha256=digest)
                complete_steps(c, blocked)
                started = time.time()
                store.update_case(sid, cid, status="RUNNING", started=started, attempts=number, replay=None)
                store.finish_case(sid, cid, blocked, str(copy), time.time())
                store.event(sid, "precheck_failed", cid, {"error": blocked["error"][:400], "error_class": blocked["error_class"]})
                store.event(sid, "case_done", cid, {"verdict": "BLOCKED", "seconds": 0, "fixes": 0, "batch": True})
                results[cid] = blocked
                _say(out, f"{cid}  BLOCKED  {blocked['error_class']}  {blocked['error'][:120]}")
                continue
            for attempt in (1, 2):
                if stop_ev.is_set():
                    return results
                number = (store.case(sid, cid)["attempts"] or 0) + 1
                d = case_dir(sid, cid) / ("batch" if number == 1 else f"batch{number}")
                copy, digest = snapshot(script, d)
                shared_digest = use_shared(sid, d)
                started = time.time()
                store.update_case(sid, cid, status="RUNNING", started=started, attempts=number, replay=None)
                store.event(sid, "case_started", cid, {"batch": True})
                ran_script = False
                try:
                    if live is None:
                        live = open_live(c)
                    live.step_progress = None
                    live.bind_case(cid, plan_of(c), d)
                    if link:
                        live.data.shared_keys = dict.fromkeys(link.labels, (link.root, token))
                    live.page.goto(live._env["url"] + "/web", wait_until="domcontentloaded", timeout=45000)

                    def progress(record, cid=cid):
                        kind = "step_started" if record["status"] == "RUNNING" else "step_finished"
                        store.event(sid, kind, cid, {"execution": "batch", "step": record["n"], **record})
                        if record["status"] != "RUNNING":
                            _say(out, f"  {cid} step {record['n']:>2} {record['status']:<7} {record.get('seconds', '')}s {(record.get('error') or '')[:90]}")
                    live.o.step_progress = progress
                    if env_info is None:
                        env_info, listing = environment(live.rpc)
                        paths.write_json(case_dir(sid, cid) / "batch" / "environment.json", {**env_info, "list": listing})
                    ran_script = True
                    res = live.run(str(copy))
                    res.update(script_sha256=digest, shared_sha256=shared_digest, environment=env_info, warnings=warnings)
                except OqaError as err:
                    res = {"verdict": "BLOCKED", "error": str(err), "steps": []}
                except Exception as err:                               # noqa: BLE001 - a dead browser must not stop the group
                    res = {"verdict": "ERROR", "error": f"{type(err).__name__}: {err}", "steps": []}
                res.setdefault("script_sha256", digest)
                res.setdefault("shared_sha256", shared_digest)
                res.setdefault("warnings", warnings)
                if _is_infra(res) or (res.get("verdict") == "ERROR" and not res.get("steps")):
                    if live is not None:
                        live.close()
                        live = None
                    if attempt == 1 and (not link or not ran_script):
                        store.event(sid, "batch_retry", cid, {"error": (res.get("error") or "")[:200]})
                        continue
                break
            verdict = res["verdict"] if res["verdict"] in FINAL else "BLOCKED"
            res["verdict"] = verdict
            if link and verdict == "PASS":
                res["dependency_run"] = {"root": link.root, "run": token, "env": env_name,
                                         "labels": sorted(link.labels)}
            complete_steps(c, res)
            policy = judge.mode(sid)
            flags = review_flags(res) if policy != "off" or verdict == "PASS" else []
            if flags:
                res["review_flags"] = flags
            judged = judge.needs_judge(policy, verdict, flags)
            if judged:
                judge.attach(sid, c, res, getattr(live, "page", None), number)       # the browser still shows the screen the case ended on
                verdict = res["verdict"]
            elif verdict == "PASS" and flags:
                store.event(sid, "review_required", cid, {"flags": flags})
            if verdict == "FAIL" and not judged:
                res["triage"] = {"status": "pending"}
            finished = time.time()
            store.finish_case(sid, cid, res, str(copy), finished)
            store.event(sid, "case_done", cid, {"verdict": verdict, "seconds": round(finished - started, 1), "fixes": 0, "batch": True})
            results[cid] = res
            _say(out, f"{cid}  {verdict}  {round(finished - started, 1)}s  {len(res.get('steps', []))} step(s)")
            if judged and (res.get("judge") or {}).get("state") == "pending":
                store.event(sid, "judge_needed", cid, {"raw": res["judge"]["raw"], "error": str(res.get("error") or "")[:300]})
                _say(out, f"  -> {cid} {verdict} is a raw result, not a verdict yet: two judges answer through "
                          f"`oqa session pack --session {sid} --case {cid} --role author|verifier` and `oqa session judge ...`")
            elif verdict == "FAIL" and not judged:
                store.event(sid, "fail_needs_triage", cid, {"error": str(res.get("error") or "")[:300]})
                _say(out, f"  -> {cid} FAIL is not a result yet: judge it now (evidence, the script, the BD) and run "
                          f"`oqa session triage --session {sid} --case {cid} --class product|script|env|bd --note ...`")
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
            if step is None or step["status"] == "NOT_RUN" or (step["status"] == "BLOCKED" and step.get("error")):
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
    _stop_event(sid).set()
    with _children_lock:
        procs = [proc for proc, session in _children.items() if session == sid]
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
            "missing_evidence": evidence_gaps(sid), "pending_reviews": pending_reviews(sid), "pending_triage": pending_triage(sid), "pending_judge": judge.pending(sid),
            "calibration": calibrate.report(sid)}


def run_session(sid, *, ids=None, scripts=None, env_name="main", headless=True, parallel=1, out=sys.stdout, only_with_script=False, enforce_gates=False):
    """Group the selected cases by profile and run each group in one browser; `parallel` groups at a time.
    only_with_script: leave a case without a script QUEUED (the dashboard starts a run before the coordinator wrote them all)."""
    from concurrent.futures import ThreadPoolExecutor
    from . import dependencies

    if enforce_gates:
        from . import gates
        sess = store.session(sid)
        rpc = None
        if sess:
            try:
                rpc = rpc_for(workspace.load(sess["ws"]), env_name, (sess.get("data") or {}).get("profile") or "admin")
            except Exception:                                    # noqa: BLE001
                rpc = None
        gates.require_ready(sid, rpc=rpc, ids=ids)
    with run_lock(session_dir(sid) / "runner.lock"):
        from ..ui import proof
        stop_ev = _stop_event(sid)
        stop_ev.clear()
        shared_scope = f"{sid}:{paths.run_id()}"
        for c in store.cases(sid):
            if c["selected"] and c["status"] == "RUNNING":
                store.update_case(sid, c["id"], status="STOPPED")
        all_cases = store.cases(sid)
        cases = [c for c in all_cases if c["selected"] and (not ids or c["id"] in ids) and c["verdict"] != "PASS"]
        if only_with_script:
            cases = [c for c in cases if _script_for(sid, c, scripts)]
        links = dependencies.plan(all_cases, lambda c: _script_for(sid, c, scripts))
        workers = max(1, parallel)
        profile = store.session(sid)["data"].get("profile") or "admin"
        batches = dependencies.lanes(cases, links, workers, profile)
        _say(out, f"{len(cases)} case(s), {len(batches)} browser(s)")
        store.set_phase(sid, "RUN")
        results = {}
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                def run_lane(lane):
                    return run_group(sid, lane, scripts=scripts, env_name=env_name, headless=headless, out=out,
                                     links=links, shared_scope=shared_scope)

                for part in pool.map(run_lane, batches):
                    results.update(part)
        finally:
            proof.reset_shared(shared_scope)
        if stop_ev.is_set():
            return results
        gaps = evidence_gaps(sid, set(results))
        if gaps:
            store.event(sid, "evidence_gaps", data={"cases": gaps})
            _say(out, "Missing evidence: " + "; ".join(f"{k}: steps {v}" for k, v in gaps.items()))
        from . import repair
        todo = repair.queue(sid, scripts)
        if todo:
            store.event(sid, "repair_needed", data={"cases": [i["case"] for i in todo]})
            _say(out, f"REPAIR NEEDED: {len(todo)} case(s) BLOCKED/ERROR can still be fixed by editing the script "
                      f"({', '.join(i['case'] for i in todo[:12])}). Run `oqa session repair --session {sid}`, edit, then `... repair --run`.")
        finish_if_ready(sid)
        return results


_replay_queue = queue.Queue()


def replay_case(sid, cid):
    """Run a PASS script again with fresh data, in a visible browser (the dashboard's replay button)."""
    from .. import replay
    return replay.request(sid, cid, _replay_queue, _run_subprocess)
