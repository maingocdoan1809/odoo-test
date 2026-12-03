"""The orchestrator: owns the loop (no agent decides the process). Per case: context.md -> agent writes the script -> run -> on a
script problem the agent fixes it (max 2 per step) -> lint -> verdict -> background replay with new data."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import OqaError, paths, store, workspace
from .agents import host
from .odoo import meta, sitemap
from .odoo.rpc import Odoo as Rpc
from .run import lint

PROMPTS = Path(__file__).parent / "agents" / "prompts"
MAX_FIXES = 6                 # per case; at most 3 on the same step (a fix re-runs from the failing step, so a fix is cheap)
MAX_AGENT_ERRORS = 3
CONTEXT_CHARS = 32000         # ~8k tokens


def session_dir(sid):
    sess = store.session(sid)
    return paths.ws_dir(sess["ws"]) / "sessions" / sid


def case_dir(sid, cid):
    return session_dir(sid) / "cases" / cid.replace("!", "_").replace("/", "_")


def _rpc(ws_data, env_name, profile):
    e = workspace.env(ws_data, env_name)
    login, pw = workspace.credentials(ws_data, env_name, profile)
    return Rpc(e["url"], e["db"]).login(login, pw)


# --------------------------------------------------------------------------- context

def build_context(sid, c, rpc=None):
    """cases/<ID>/context.md: approved steps, the screens it uses (only the fields that matter), approved setup, knowledge, files.
    Written at confirm time and refreshed with this session's new lessons right before the agent gets it (PLAN.md §3)."""
    sess = store.session(sid)
    ws = sess["ws"]
    a = c["analysis"] or {}
    profile = a.get("profile") or sess["data"].get("profile") or "admin"
    lines = [f"# Case {c['id']}: {c['raw'].get('title', '')}", f"Profile: {profile}", ""]
    if c["raw"].get("precondition"):
        lines += ["## Precondition (workbook)", c["raw"]["precondition"], ""]
    if a.get("answers"):
        lines.append("## Approved user clarifications")
        for question in a.get("questions") or []:
            answer = a["answers"].get(question)
            if answer:
                lines.extend([f"- Question: {question}", f"  Answer: {answer}"])
        lines.append("")
    lines.append("## Approved steps")
    decisions = a.get("decisions") or {}
    for s in a.get("steps", []):
        o = s.get("oracle") or {}
        lines.append(f"{s['n']}. {s.get('action', '')}\n   expected: {s.get('expected', '')}\n   basis: {o.get('source', '')} {o.get('ref', '')}: \"{o.get('quote', '')}\"")
        if s.get("database") is not None:
            lines.append(f"   database rows expected (PgAdmin): {json.dumps(s['database'], ensure_ascii=False)}")
    if a.get("conflicts"):
        lines.append("\n## User's choice on BD/testcase conflicts")
        for k, cf in enumerate(a["conflicts"]):
            lines.append(f"- step {cf.get('step')}: follow {decisions.get(str(k), '?')} (testcase: {cf.get('testcase')} | BD: {cf.get('bd')})")
    tested = a.get("under_test", [])
    lines.append("\n## What the testcase checks (do these on the screen)\n" + ("\n".join(f"- {m} {op}" for m, op in tested) or "- (see steps)"))
    rpc_setup = [s for s in a.get("setup", []) if s.get("via") == "rpc"]
    lines.append("\n## Approved setup over RPC (only inside o.setup())\n" + ("\n".join(f"- {s.get('op')} {s.get('model')}: {s.get('what')}" for s in rpc_setup) or "- none: prepare on screen"))
    if a.get("files"):
        lines.append("\n## Case files (data.file)\n" + "\n".join(f"- {f}" for f in a["files"]))
    mention = set()
    for s in a.get("steps", []):
        mention |= set(w.strip("'\".,:;()") for w in (s.get("action", "") + " " + s.get("expected", "")).split())
    if rpc is not None:
        for x in a.get("screens", []):
            try:
                scr = sitemap.screen(rpc, ws, profile, x)
                lines += ["", meta.describe(scr, mention)]
            except Exception as e:
                lines += ["", f"## Screen {x}: cannot read ({e})"]
    models = {m for m, _ in tested} | {s.get("model") for s in a.get("setup", [])}
    know = [k for k in store.knowledge(ws, "approved") if not k["model"] or k["model"] in models or k["screen"] in a.get("screens", [])]
    if know:
        lines.append("\n## Known about this project\n" + "\n".join(f"- {k['text']}" for k in know[:30]))
    notes = [e for e in store.events(sid) if e["kind"] == "lesson"]
    if notes:
        lines.append("\n## Learned earlier in this session\n" + "\n".join(f"- {e['data'].get('text')}" for e in notes[-15:]))
    text = "\n".join(lines)
    if len(text) > CONTEXT_CHARS:
        text = text[:CONTEXT_CHARS] + "\n(cut: context limit)"
    paths.write_text(case_dir(sid, c["id"]) / "context.md", text)
    return text


def plan_of(c):
    a = c["analysis"] or {}
    return {"steps": [s["n"] for s in a.get("steps", [])], "screens": a.get("screens", []),
            "under_test": [list(t) for t in a.get("under_test", []) if len(t) == 2]}


# --------------------------------------------------------------------------- one case

def _run_subprocess(sess, c, script, out, run_id, env_name="main", headless=True):
    import subprocess
    import sys
    a = c["analysis"] or {}
    plan_file = out / "plan.json"
    paths.write_json(plan_file, plan_of(c))
    cmd = [sys.executable, "-m", "oqa.run.case", "--ws", sess["ws"], "--env", env_name, "--profile", a.get("profile") or "admin",
           "--script", str(script), "--out", str(out), "--case", c["id"], "--plan", str(plan_file), "--run-id", run_id]
    files = sess["data"].get("files_dir")
    if files:
        cmd += ["--files", files]
    if not headless:
        cmd.append("--headed")
    proc = subprocess.Popen(cmd, cwd=str(Path(__file__).parent.parent), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", env={**__import__("os").environ, "PYTHONUTF8": "1"})
    _children.add(proc)
    try:
        _, err = proc.communicate(timeout=900)
    except Exception:
        proc.kill()
        err = "timeout"
    finally:
        _children.discard(proc)
    res = paths.read_json(out / "result.json")
    if not res:
        res = {"verdict": "ERROR", "error": "runner crashed: " + paths.clean(err)[-800:], "steps": []}
    return res


_children = set()
_stop = threading.Event()


class LiveProc:
    """A case's browser kept open between the agent's fixes (oqa.run.case --serve). Started at once, so the browser warms up
    while the agent writes the script; a fixed script runs again from the failing step instead of from step 1."""

    def __init__(self, sess, c, out, run_id, env_name="main", headless=True):
        import subprocess
        import sys
        a = c["analysis"] or {}
        out.mkdir(parents=True, exist_ok=True)
        plan_file = out / "plan.json"
        paths.write_json(plan_file, plan_of(c))
        cmd = [sys.executable, "-m", "oqa.run.case", "--serve", "--ws", sess["ws"], "--env", env_name, "--profile", a.get("profile") or "admin",
               "--out", str(out), "--case", c["id"], "--plan", str(plan_file), "--run-id", run_id]
        if sess["data"].get("files_dir"):
            cmd += ["--files", sess["data"]["files_dir"]]
        if not headless:
            cmd.append("--headed")
        self.out = out
        self.proc = subprocess.Popen(cmd, cwd=str(Path(__file__).parent.parent), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                     env={**__import__("os").environ, "PYTHONUTF8": "1"})
        _children.add(self.proc)
        self.ready = None

    def _line(self):
        line = self.proc.stdout.readline()
        if not line:
            raise OqaError("the case browser stopped")
        return json.loads(line)

    def run(self, script, start=None):
        try:
            if self.ready is None:
                self.ready = self._line()
                if not self.ready.get("ready"):
                    return {**self.ready, "verdict": self.ready.get("verdict", "BLOCKED")}
            self.proc.stdin.write(json.dumps({"op": "run", "script": str(script), "from": start}) + "\n")
            self.proc.stdin.flush()
            return self._line()
        except (OqaError, ValueError, OSError) as e:
            return {"verdict": "ERROR", "error": f"runner: {e}", "steps": []}

    def close(self, trace=False):
        try:
            self.proc.stdin.write(json.dumps({"op": "close", "trace": trace}) + "\n")
            self.proc.stdin.flush()
            self.proc.wait(timeout=30)
        except Exception:
            self.proc.kill()
        _children.discard(self.proc)


def failure_text(res):
    lines = [f"Verdict: {res['verdict']}", f"Error: {res.get('error')}"]
    for s in res.get("steps", []):
        lines.append(f"- step {s['n']} {s['status']}: {s.get('error', '')} checks={[c['detail'] for c in s.get('checks', [])]}")
    if res.get("diagnosis"):
        lines.append("Screen when it stopped:\n" + json.dumps(res["diagnosis"], ensure_ascii=False, indent=1)[:6000])
    return "\n".join(lines)


def run_case(sid, cid, *, ask=host.ask, runner=_run_subprocess, rpc=None):
    sess = store.session(sid)
    c = store.case(sid, cid)
    d = case_dir(sid, cid)
    d.mkdir(parents=True, exist_ok=True)
    started = time.time()
    store.update_case(sid, cid, status="RUNNING", started=started, attempts=(c["attempts"] or 0) + 1)
    store.event(sid, "case_started", cid)
    context = build_context(sid, c, rpc)
    api = (PROMPTS / "api.md").read_text(encoding="utf-8")
    write_prompt = (PROMPTS / "write.md").read_text(encoding="utf-8").replace("{api}", api).replace("{context}", context)
    agent_errors, fixes, per_step = 0, 0, {}
    script_path = d / "script.py"
    res = None
    live_mode = runner is _run_subprocess
    lives = []
    resume, last_resumed = None, None

    def new_live():
        lives.append(LiveProc(sess, c, d / f"live{len(lives) + 1}", f"{time.strftime('%H%M%S')}l{len(lives) + 1}"))
        return lives[-1]

    live = new_live() if live_mode else None
    try:
        code = host.extract_code(ask("write", write_prompt, log_dir=d / "agent"))
        store.event(sid, "script_written", cid)
        attempt = 0
        while not _stop.is_set():
            attempt += 1
            problems = lint.check(code, setup_allowed={(s.get("model"), s.get("op")) for s in (c["analysis"] or {}).get("setup", []) if s.get("via") == "rpc"},
                                  under_test={tuple(t) for t in (c["analysis"] or {}).get("under_test", []) if len(t) == 2})
            if not problems:
                paths.write_text(script_path, code)
                out = d / f"run{attempt}"
                if live_mode:
                    if live is None:
                        live = new_live()
                    res = live.run(script_path, resume)
                else:
                    res = runner(sess, c, script_path, out, f"{time.strftime('%H%M%S')}a{attempt}")
                store.event(sid, "run", cid, {"attempt": attempt, "verdict": res["verdict"], "error": res.get("error", "")[:300],
                                              "seconds": res.get("seconds"), "from_step": resume})
                if res["verdict"] in ("PASS", "BLOCKED"):
                    break
                failure = failure_text(res)
                step = next((s["n"] for s in res.get("steps", []) if s["status"] in ("ERROR", "FAIL")), 0)
                # next run: from the failing step on the open page; if that was already a resume of this step, from a fresh browser
                if live_mode and step > 0 and last_resumed != step:
                    resume = step
                else:
                    resume = None
                    if live is not None:
                        live.close()
                        live = None
                last_resumed = resume
            else:
                res = {"verdict": "ERROR", "error": "script rules: " + "; ".join(problems), "steps": []}
                failure = "The script breaks these rules (fix them):\n" + "\n".join(f"- {p}" for p in problems)
                step = -1
                store.event(sid, "lint", cid, {"problems": problems})
            per_step[step] = per_step.get(step, 0) + 1
            if fixes >= MAX_FIXES or (step > 0 and per_step[step] > 3):
                res["error"] = f"stopped after {fixes} fixes: {res.get('error', '')}"
                break
            fix_prompt = ((PROMPTS / "fix.md").read_text(encoding="utf-8").replace("{api}", api).replace("{context}", context)
                          .replace("{script}", code).replace("{failure}", failure))
            answer = ask("fix", fix_prompt, log_dir=d / "agent")
            fixes += 1
            first = answer.strip().splitlines()[0] if answer.strip() else ""
            if first.startswith("VERDICT FAIL") and res["verdict"] == "FAIL":
                res["agent_judgement"] = first
                break
            if first.startswith("VERDICT BLOCKED"):
                res.update(verdict="BLOCKED", agent_judgement=first)
                break
            if first.startswith("VERDICT FAIL"):
                # a FAIL judgement on a script ERROR: the screen contradicts the approved expectation as the agent reads it
                res.update(verdict="FAIL", agent_judgement=first)
                break
            code = host.extract_code(answer)
            store.event(sid, "script_fixed", cid, {"fix": fixes, "step": step})
    except host.HostError as e:
        agent_errors += 1
        res = {"verdict": "ERROR", "error": f"agent: {e}", "steps": res.get("steps", []) if res else []}
        store.event(sid, "agent_error", cid, {"error": str(e)})
        if "refused" in str(e):
            stop(sid, reason=str(e))
    if live is not None:
        live.close(trace=bool(res) and res.get("verdict") != "PASS")
    verdict = res["verdict"] if res else "ERROR"
    if verdict == "ERROR":
        verdict = "BLOCKED"                     # a run that could not finish is not a verdict about the app
        res["error"] = "Automation could not finish: " + str(res.get("error"))
    res["verdict"] = verdict
    res["fixes"] = fixes
    finished = time.time()
    store.update_case(sid, cid, status="DONE", verdict=verdict, result=res, script=str(script_path) if script_path.exists() else None,
                      finished=finished)
    store.event(sid, "case_done", cid, {"verdict": verdict, "seconds": round(finished - started, 1), "fixes": fixes})
    if verdict == "PASS":
        final = lint.check(code, run_keys=res.get("run_keys", []), observed=[v for v in res.get("observed", []) if _looks_generated(v)])
        if final:
            store.event(sid, "script_rules", cid, {"problems": final})
            store.update_case(sid, cid, replay={"status": "REFUSED", "detail": final})
        else:
            _replay_queue.put((sid, cid))
    return res


def _looks_generated(v):
    """Values like sequence numbers the app generates (TMR00008250, SO012): they must not be literals in a kept script."""
    import re
    return bool(re.fullmatch(r"[A-Z]{1,6}[-/]?\d{3,}", str(v)))


# --------------------------------------------------------------------------- background replay (new data, no agent)

import queue  # noqa: E402

_replay_queue = queue.Queue()


def _replayer():
    while True:
        sid, cid = _replay_queue.get()
        try:
            sess, c = store.session(sid), store.case(sid, cid)
            out = case_dir(sid, cid) / "replay"
            res = _run_subprocess(sess, c, Path(c["script"]), out, time.strftime("%H%M%S") + "r")
            status = "PASS" if res["verdict"] == "PASS" else res["verdict"]
            store.update_case(sid, cid, replay={"status": status, "error": res.get("error", ""), "seconds": res.get("seconds")})
            store.event(sid, "replay", cid, {"status": status})
            if status == "PASS":
                keep_script(sess["ws"], sess, c)
        except Exception as e:  # noqa: BLE001
            store.update_case(sid, cid, replay={"status": "ERROR", "error": str(e)})
        finally:
            _replay_queue.task_done()


def keep_script(ws, sess, c):
    """A script that passed twice (live, then replay with new data) goes to the workspace's script library."""
    lib = paths.ws_dir(ws) / "scripts"
    name = Path(sess["workbook"]).stem + "__" + c["id"].replace("!", "_").replace("/", "_") + ".py"
    meta_ = {"case": c["id"], "workbook": sess["workbook"], "session": sess["id"], "plan": plan_of(c), "profile": (c["analysis"] or {}).get("profile", "admin"),
             "title": c["raw"].get("title", "")}
    src = Path(c["script"]).read_text(encoding="utf-8")
    header = "# oqa script\n# " + json.dumps(meta_, ensure_ascii=False) + "\n"
    paths.write_text(lib / name, header + src)


# --------------------------------------------------------------------------- the loop

def run_session(sid, *, ask=host.ask, runner=_run_subprocess, workers=None):
    sess = store.session(sid)
    ws = workspace.load(sess["ws"])
    workers = workers or int(ws.get("workers", 4))
    _stop.clear()
    threading.Thread(target=_replayer, daemon=True).start()
    rpc_cache = {}

    def one(cid):
        if _stop.is_set():
            return
        c = store.case(sid, cid)
        profile = (c["analysis"] or {}).get("profile") or "admin"
        try:
            if profile not in rpc_cache:
                rpc_cache[profile] = _rpc(ws, "main", profile) if runner is _run_subprocess else None
            run_case(sid, cid, ask=ask, runner=runner, rpc=rpc_cache[profile])
        except OqaError as e:
            store.update_case(sid, cid, status="DONE", verdict="BLOCKED", result={"verdict": "BLOCKED", "error": str(e), "steps": []})
            store.event(sid, "case_done", cid, {"verdict": "BLOCKED", "error": str(e)})

    queued = [c["id"] for c in store.cases(sid) if c["selected"] and c["status"] in ("QUEUED", "STOPPED")]
    store.set_phase(sid, "RUN")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(one, queued))
    _replay_queue.join()
    if not _stop.is_set():
        store.set_phase(sid, "REPORT")
        from . import report
        report.write(sid)
        digest(sid, ask=ask)
        store.set_phase(sid, "DONE")


def stop(sid, reason="user"):
    _stop.set()
    for p in list(_children):
        try:
            p.kill()
        except Exception:
            pass
    for c in store.cases(sid):
        if c["status"] == "RUNNING":
            store.update_case(sid, c["id"], status="STOPPED")
    store.set_phase(sid, "STOPPED")
    store.event(sid, "stopped", data={"reason": reason})


def digest(sid, *, ask=host.ask):
    """Draft lessons from fixes and failures; the user approves them on the dashboard."""
    runs = []
    for c in store.cases(sid):
        r = c["result"] or {}
        if r.get("fixes") or r.get("verdict") in ("FAIL", "BLOCKED"):
            runs.append(f"{c['id']} {r.get('verdict')} fixes={r.get('fixes')} error={str(r.get('error'))[:300]}")
    if not runs:
        return []
    try:
        items = host.extract_json(ask("digest", (PROMPTS / "digest.md").read_text(encoding="utf-8").replace("{runs}", "\n".join(runs))))
    except Exception:
        return []
    ws = store.session(sid)["ws"]
    for it in items if isinstance(items, list) else []:
        store.add_knowledge(ws, it.get("text", ""), model=it.get("model", ""), screen=it.get("screen", ""), kind=it.get("kind", "quirk"),
                            evidence=f"{sid} {it.get('evidence', '')}", status="draft")
    return items
