"""What the dashboard shows, read from `~/.odoo-test`: workspaces, analyses, sessions, results and the log of commands. Nothing here writes."""
import re
import time
from pathlib import Path

from .. import home, session, workspace
from ..browser import client
from ..recipe import check, ops, origin, prepare
from ..recipe import data as plan
from ..run import looks, prepared
from ..run.executor import typed_args
from . import inbox, jobs

FINAL = ("PASS", "REVIEW", "FAIL", "BLOCKED", "STOPPED")
STAMP = re.compile(r"(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})")


def id_epoch(identifier) -> float:
    """When a session or analysis was made, from its id (`s-20261221-142715-73e9`)."""
    match = STAMP.search(identifier)
    return time.mktime(tuple(int(x) for x in match.groups()) + (0, 0, -1)) if match else 0.0


def at_epoch(text) -> float:
    try:
        return time.mktime(time.strptime(text, home.STAMP))
    except (ValueError, TypeError):
        return 0.0


def session_dirs(ws) -> list[Path]:
    base = home.workspace_dir(ws) / "sessions"
    return sorted((p for p in base.iterdir() if (p / "session.json").is_file()), reverse=True) if base.is_dir() else []


def run_states(folder: Path) -> dict[str, dict]:
    return {p.stem: home.read_json(p) or {} for p in (folder / "run-state").glob("*.json")}


def phase(folder: Path, analysis: dict, states: dict[str, dict]) -> str:
    statuses = {case_id: state.get("status") for case_id, state in states.items()}
    if jobs.running_for(folder.name):
        return "running"
    paused = "PAUSED" in statuses.values()
    if paused and "RUNNING" not in statuses.values():
        return "paused"
    if session.is_running(folder):                                            # started from a terminal; a browser left open is not a run
        return "running"
    if paused:
        return "paused"
    ready = session.scope(folder, analysis)                                   # complete only when every case in scope has a result
    if ready and all(statuses.get(c) in FINAL for c in ready):
        return "done"
    return "ready"


def session_summary(folder: Path) -> dict:
    meta = home.read_json(folder / "session.json")
    analysis = home.read_json(folder / "analysis.json") or {"cases": [], "source": {}}
    results = [home.read_json(p) or {} for p in (folder / "results").glob("*.json")]
    current = phase(folder, analysis, run_states(folder))
    statuses = [r.get("status") for r in results]
    mode = "live" if current in ("running", "paused") else ("passed" if statuses and all(s == "PASS" for s in statuses) and current == "done" else "done" if current == "done" else "ready")
    return {"id": folder.name, "workspace": meta["workspace"], "source": analysis["source"].get("file", ""), "analysis": meta["analysis"],
            "created": id_epoch(folder.name), "phase": current, "mode": mode,
            "alive": jobs.running_for(folder.name) is not None or session.is_running(folder),
            "counts": {k: statuses.count(k) for k in FINAL}}


def analysis_snapshot(folder):
    data = home.read_json(folder / "analysis.json")
    if data:
        return data, True, len(data["cases"])
    draft = home.read_json(folder / "progress.json", {})
    return draft.get("analysis"), False, draft.get("total")


def analysis_summaries(ws) -> list[dict]:
    base = home.workspace_dir(ws) / "analyses"
    rows = []
    for folder in sorted(base.iterdir(), reverse=True) if base.is_dir() else []:
        data, final, total = analysis_snapshot(folder)
        file = (data or {}).get("source", {}).get("file")
        if not file:                                                          # the workbook is large: open it only when the analysis does not name it
            book = home.read_json(folder / "cells.json") or {}
            file = book.get("source", {}).get("file") or book.get("file", "")
        rows.append({"id": folder.name, "file": file, "created": id_epoch(folder.name),
                     "analysed": final, "total": total, "cases": len(data["cases"]) if data else 0,
                     "ready": sum(c["verdict"] == "ready" for c in data["cases"]) if data else 0,
                     "needsInfo": sum(c["verdict"] == "needs_info" for c in data["cases"]) if data else 0})
    return rows


def workspace_summary(name) -> dict:
    data = workspace.load(name)
    target = data["envs"].get("main") or next(iter(data["envs"].values()))
    login = (data["profiles"].get("admin") or next(iter(data["profiles"].values()))).get("login", "")
    maps = sorted(home.workspace_dir(name).glob("sitemap.*.json"))
    built = home.read_json(maps[0]) if maps else None
    return {"name": name, "url": target["url"], "db": target["db"], "login": login, "lang": data["lang"], "envs": list(data["envs"]),
            "profiles": list(data["profiles"]),
            "logins": {key: value.get("login", "") for key, value in data["profiles"].items()}, "sourceDir": data.get("source_dir", ""), "bdRoots": data["bd_roots"],
            "sitemap": {"builtAt": built["built"], "actions": len(built["actions"])} if built and "built" in built else None,     # screens alone: no full sitemap yet
            "sessions": [session_summary(f) for f in session_dirs(name)], "analyses": analysis_summaries(name)}


def overview() -> dict:
    requests = inbox.all_requests(30)
    return {"home": str(home.root()), "agent": {"connected": inbox.agent_connected(), "busy": inbox.agent_busy(requests), "seen": inbox.agent_seen()},
            "requests": requests, "notes": inbox.notes(), "workspaces": [workspace_summary(n) for n in workspace.names()]}


def matching_session(ws, data):
    return next((s for s in session_dirs(ws) if (home.read_json(s / "session.json") or {}).get("analysis") == data["id"]
                 and home.read_json(s / "analysis.json") == data), None)


def script_states(ws, analysis) -> dict:
    """{case id: steps left to the AI with the reason}. Empty: the script runs to the end. None: no usable script, the AI does the whole case."""
    states = {}
    for case in (c for c in analysis["cases"] if c["verdict"] == "ready"):
        recipe, wrong = prepare.written(ws, analysis, case)
        handoff = (recipe or {}).get("handoff") or {}
        states[case["id"]] = None if not recipe or wrong else {} if not handoff else handoff if isinstance(handoff, dict) else None
    return states


def script_data(ws, analysis) -> dict:
    """{case id: {model: records}} that the scripts load into the database. Pressing Run agrees to it, so the page shows it first."""
    rows = {c["id"]: prepare.written(ws, analysis, c) for c in analysis["cases"] if c["verdict"] == "ready"}
    return {case: plan.summary(recipe["data"]) for case, (recipe, wrong) in rows.items() if recipe and not wrong and recipe.get("data")}


def script_assumptions(ws, analysis) -> dict:
    """{case id: {field: why}}: test data the AI chose itself, for the user to agree to."""
    rows = {c["id"]: prepare.written(ws, analysis, c)[0] for c in analysis["cases"] if c["verdict"] == "ready"}
    return {case: found for case, recipe in rows.items() if isinstance(recipe, dict) and (found := origin.assumed(recipe.get("data")))}


def script_loose(ws, analysis) -> dict:
    """{case id: {step: why}}: checks that ask for less than the testcase says."""
    rows = {c["id"]: prepare.written(ws, analysis, c)[0] for c in analysis["cases"] if c["verdict"] == "ready"}
    return {case: recipe["loose"] for case, recipe in rows.items() if isinstance(recipe, dict) and recipe.get("loose")}


def analysis_detail(ws, analysis_id) -> dict:
    folder = home.workspace_dir(ws) / "analyses" / home.valid_name(analysis_id)
    data, final, total = analysis_snapshot(folder)
    current = matching_session(ws, data) if final else None
    return {"id": analysis_id, "workspace": ws, "analysed": final, "scripts": script_states(ws, data) if data else {}, "data": script_data(ws, data) if data else {}, "assumed": script_assumptions(ws, data) if data else {}, "loose": script_loose(ws, data) if data else {}, "total": total, "analysis": data, "currentSession": current.name if current else None,
            "answers": home.read_json(folder / "answers.json", []) or [], "skipped": home.read_json(folder / "skipped.json", []) or [],
            "sheets": [{"name": s["name"], "hidden": s["hidden"], "cells": len(s["cells"])} for s in (home.read_json(folder / "cells.json") or {}).get("sheets", [])]}


def recipe_row(folder: Path, case: dict, approval: dict) -> dict:
    recipe = home.read_json(folder / "recipes" / f"{case['id']}.json")
    if recipe is None:
        return {"recipe": False, "commands": 0, "writes": 0, "checks": [], "loose": {}, "problems": [], "data": {}, "approved": False, "changed": False}
    problems = check.problems(recipe, case)
    commands = [] if problems else recipe["commands"]
    approved = approval.get("digests", {}).get(case["id"])
    unchanged = approved == check.digest(recipe)
    return {"recipe": True, "loose": {} if problems else recipe.get("loose", {}), "commands": len(commands), "writes": sum(ops.may_write(c["op"], c.get("args", {})) for c in commands),
            "checks": [{"step": c["step"], "op": c["op"], "args": c.get("args", {})} for c in commands if ops.is_assertion(c["op"], c.get("args", {}))],
            "handoff": not problems and bool(recipe.get("handoff")), "data": {} if problems else plan.summary(recipe.get("data")),
            "problems": problems, "approved": bool(approved) and unchanged, "changed": bool(approved) and not unchanged}


def step_log(events: list[dict]) -> tuple[dict, dict[str, dict]]:
    """({case: {step: [last commands with their input and output]}}, {case: its latest command}) from the command log of the browsers."""
    open_commands, log, latest = {}, {}, {}
    for event in events:
        key = (event.get("case"), event.get("command"))
        if event["event"] == "command":
            entry = {"case": event.get("case"), "step": event.get("step"), "command": event.get("command"), "op": event.get("op"),
                     "input": typed_args(event.get("input")), "at": at_epoch(event["at"]), "running": True}
            open_commands[key] = latest[event.get("case")] = entry
            log.setdefault(event.get("case"), {}).setdefault(str(event.get("step")), []).append(entry)
        elif key in open_commands:
            entry = open_commands.pop(key)
            entry.update(running=False, ok=event.get("ok"), message=event.get("message"), data=event.get("data"), actual=event.get("actual"),
                         ms=event.get("ms"), evidence=event.get("evidence") or [])
    return {case: {step: rows[-6:] for step, rows in steps.items()} for case, steps in log.items()}, latest


def run_block(folder: Path, analysis: dict, recipes: dict, states: dict[str, dict], events: list[dict], latest: dict[str, dict], current_phase: str) -> dict:
    cases = analysis["cases"]
    states = {c["id"]: states.get(c["id"], {}) for c in cases}
    covered = session.scope(folder, analysis)
    total = sum(recipes[c["id"]]["commands"] for c in cases if c["id"] in covered)
    done = 0
    for c in cases:
        state, size = states[c["id"]], recipes[c["id"]]["commands"]
        done += size if state.get("status") in FINAL else state.get("cursor", 0)
    stamps = [e["at"] for e in events if e.get("at")]
    paused = looks.first_pause([s["paused"] for s in states.values() if s.get("paused")])
    started = at_epoch(stamps[0]) if stamps else None
    ended = at_epoch(stamps[-1]) if stamps and current_phase in ("done", "paused") else time.time()
    job = jobs.running_for(folder.name)
    active = [{"case": c, **{k: latest.get(c, {}).get(k) for k in ("step", "command", "op", "input")}}
              for c, state in states.items() if state.get("status") == "RUNNING"] if current_phase == "running" else []
    return {"total": total, "done": done, "elapsed": round(ended - started) if started else 0, "startedAt": started,
            "active": active, "paused": paused if current_phase == "paused" else None, "job": {"id": job["id"], "status": job["status"]} if job else None,
            "waitsFor": session.waits_for(folder)}


def session_detail(sid) -> dict:
    folder, meta, analysis = session.load(sid)
    approval = home.read_json(folder / "approval.json", {"digests": {}})
    recipes = {c["id"]: recipe_row(folder, c, approval) for c in analysis["cases"]}
    events = session.command_events(folder)
    log, latest = step_log(events)
    results = {p.stem: home.read_json(p) for p in (folder / "results").glob("*.json")}
    states = run_states(folder)
    current_phase = phase(folder, analysis, states)
    for case_id, state in states.items():
        # A resumed case may still have the old PAUSED result until the runner finishes.
        if state.get("status") == "RUNNING" or (case_id not in results and state.get("status") == "PAUSED"):
            results[case_id] = {"id": case_id, "status": state["status"], "reason": state.get("reason", ""),
                                "steps": [state["steps"][k] for k in sorted(state.get("steps", {}), key=int)], "paused": state.get("paused")}
    ready_ids = session.scope(folder, analysis)
    covered = [c for c in ready_ids if not recipes[c]["changed"] or c in states]
    return {"id": sid, "workspace": meta["workspace"], "env": meta["env"], "profile": meta["profile"], "analysis": meta["analysis"],
            "source": analysis["source"].get("file", ""), "created": id_epoch(sid), "phase": current_phase,
            "approvedAt": approval.get("approved_at"), "approved": any(recipes[c]["approved"] for c in ready_ids), "runnable": sorted(covered), "confirmed": session.confirmed(folder), "scope": ready_ids,
            "unapproved": [c for c in ready_ids if not recipes[c]["approved"] and c not in states],
            "cases": [{**c, "index": i, **recipes[c["id"]]} for i, c in enumerate(analysis["cases"])],
            "results": results, "prepared": {c: made for c in results if (made := prepared.of(folder, c))}, "run": run_block(folder, analysis, recipes, states, events, latest, current_phase), "stepLog": log,
            "report": (folder / "report.xlsx").is_file(), "requests": [r for r in inbox.all_requests(50) if r["params"].get("session") == sid][:20]}
