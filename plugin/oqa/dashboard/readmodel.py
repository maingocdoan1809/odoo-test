"""What the dashboard shows, read from `~/.odoo-test`: workspaces, analyses, sessions, results and the log of commands. Nothing here writes."""
import re
import time
from pathlib import Path

from .. import home, session, workspace
from ..browser import client
from ..recipe import check, ops
from ..run import session_run
from . import inbox, jobs

FINAL = ("PASS", "FAIL", "BLOCKED", "STOPPED")
STAMP = re.compile(r"(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})")


def id_epoch(identifier) -> float:
    """When a session or analysis was made, from its id (`s-20261221-142715-73e9`)."""
    match = STAMP.search(identifier)
    return time.mktime(tuple(int(x) for x in match.groups()) + (0, 0, -1)) if match else 0.0


def at_epoch(text) -> float:
    try:
        return time.mktime(time.strptime(text, "%Y-%m-%d %H:%M:%S"))
    except (ValueError, TypeError):
        return 0.0


def read_events(path: Path) -> list[dict]:
    from ..home import Journal
    return Journal(path).events() if path.is_file() else []


def session_dirs(ws) -> list[Path]:
    base = home.workspace_dir(ws) / "sessions"
    return sorted((p for p in base.iterdir() if (p / "session.json").is_file()), reverse=True) if base.is_dir() else []


def runnable(folder: Path, analysis: dict) -> list[str]:
    """AI control is available even when a script has never been prepared."""
    return session.scope(folder, analysis)


def phase(folder: Path, analysis: dict) -> str:
    states = {p.stem: (home.read_json(p) or {}).get("status") for p in (folder / "run-state").glob("*.json")}
    if "PAUSED" in states.values():
        return "paused"
    sid = folder.name
    if jobs.running_for(sid) or client.alive(client.meta(session_run.browser_name(sid))):
        return "running"
    ready = session.scope(folder, analysis)                                   # complete only when every case in scope has a result
    if ready and all(states.get(c) in FINAL for c in ready):
        return "done"
    return "ready"


def session_summary(folder: Path) -> dict:
    meta = home.read_json(folder / "session.json")
    analysis = home.read_json(folder / "analysis.json") or {"cases": [], "source": {}}
    results = [home.read_json(p) or {} for p in (folder / "results").glob("*.json")]
    current = phase(folder, analysis)
    statuses = [r.get("status") for r in results]
    mode = "live" if current in ("running", "paused") else ("passed" if statuses and all(s == "PASS" for s in statuses) and current == "done" else "done" if current == "done" else "ready")
    return {"id": folder.name, "workspace": meta["workspace"], "source": analysis["source"].get("file", ""), "analysis": meta["analysis"],
            "created": id_epoch(folder.name), "phase": current, "mode": mode,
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
        book = home.read_json(folder / "cells.json") or {}
        rows.append({"id": folder.name, "file": (data or book).get("source", {}).get("file") or book.get("file", ""), "created": id_epoch(folder.name),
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
            "profiles": list(data["profiles"]), "sourceDir": data.get("source_dir", ""), "bdRoots": data["bd_roots"],
            "sitemap": {"builtAt": built["built"], "actions": len(built["actions"])} if built else None,
            "sessions": [session_summary(f) for f in session_dirs(name)], "analyses": analysis_summaries(name)}


def overview() -> dict:
    return {"home": str(home.root()), "agent": {"connected": inbox.agent_connected(), "busy": inbox.agent_busy(), "seen": inbox.agent_seen()},
            "requests": inbox.all_requests(15), "workspaces": [workspace_summary(n) for n in workspace.names()]}


def matching_session(ws, data):
    return next((s for s in session_dirs(ws) if (home.read_json(s / "session.json") or {}).get("analysis") == data["id"]
                 and home.read_json(s / "analysis.json") == data), None)


def analysis_detail(ws, analysis_id) -> dict:
    folder = home.workspace_dir(ws) / "analyses" / home.valid_name(analysis_id)
    data, final, total = analysis_snapshot(folder)
    current = matching_session(ws, data) if final else None
    return {"id": analysis_id, "workspace": ws, "analysed": final, "total": total, "analysis": data, "currentSession": current.name if current else None,
            "answers": home.read_json(folder / "answers.json", []) or [], "skipped": home.read_json(folder / "skipped.json", []) or [],
            "sheets": [{"name": s["name"], "hidden": s["hidden"], "cells": len(s["cells"])} for s in (home.read_json(folder / "cells.json") or {}).get("sheets", [])]}


def recipe_row(folder: Path, case: dict, approval: dict) -> dict:
    recipe = home.read_json(folder / "recipes" / f"{case['id']}.json")
    if recipe is None:
        return {"recipe": False, "commands": 0, "writes": 0, "problems": [], "approved": False, "changed": False}
    problems = check.problems(recipe, case)
    commands = [] if problems else recipe["commands"]
    digest = approval.get("digests", {}).get(case["id"])
    return {"recipe": True, "commands": len(commands), "writes": sum(ops.may_write(c["op"], c.get("args", {})) for c in commands),
            "handoff": not problems and recipe.get("handoff", False),
            "problems": problems, "approved": bool(digest) and digest == check.digest(recipe), "changed": bool(digest) and digest != check.digest(recipe)}


def shown_input(value):
    """The arguments of a command as the user wrote them: without the `op` key the daemon adds to split `expect.text` into verb and leaf."""
    return {k: v for k, v in value.items() if k != "op"} if isinstance(value, dict) else value


def step_log(events: list[dict]) -> tuple[dict, dict | None]:
    """({case: {step: [last commands with their input and output]}}, the command still running) from the daemon's command log."""
    open_commands, log = {}, {}
    for event in events:
        key = (event.get("case"), event.get("command"))
        if event["event"] == "command":
            entry = {"case": event.get("case"), "step": event.get("step"), "command": event.get("command"), "op": event.get("op"),
                     "input": shown_input(event.get("input")), "at": at_epoch(event["at"]), "running": True}
            open_commands[key] = entry
            log.setdefault(event.get("case"), {}).setdefault(str(event.get("step")), []).append(entry)
        elif key in open_commands:
            entry = open_commands.pop(key)
            entry.update(running=False, ok=event.get("ok"), message=event.get("message"), data=event.get("data"), actual=event.get("actual"),
                         ms=event.get("ms"), evidence=event.get("evidence") or [])
    still = max(open_commands.values(), key=lambda e: e["at"], default=None)
    return {case: {step: rows[-6:] for step, rows in steps.items()} for case, steps in log.items()}, still


def run_block(folder: Path, analysis: dict, recipes: dict, events: list[dict], running: dict | None, current_phase: str) -> dict:
    cases = analysis["cases"]
    states = {c["id"]: home.read_json(folder / "run-state" / f"{c['id']}.json") or {} for c in cases}
    covered = runnable(folder, analysis)
    total = sum(recipes[c["id"]]["commands"] for c in cases if c["id"] in covered)
    done = 0
    for c in cases:
        state, size = states[c["id"]], recipes[c["id"]]["commands"]
        done += size if state.get("status") in FINAL else state.get("cursor", 0)
    stamps = [at_epoch(e["at"]) for e in events if e.get("at")]
    paused = next((s["paused"] for s in states.values() if s.get("paused")), None)
    started = stamps[0] if stamps else None
    ended = stamps[-1] if stamps and current_phase in ("done", "paused") else time.time()
    job = jobs.running_for(folder.name)
    return {"total": total, "done": done, "elapsed": round(ended - started) if started else 0, "startedAt": started,
            "current": {"case": running.get("case"), "step": running.get("step"), "command": running.get("command"), "op": running.get("op"),
                        "input": running.get("input")} if running and current_phase == "running" else None,
            "paused": paused, "job": {"id": job["id"], "status": job["status"]} if job else None}


def session_detail(sid) -> dict:
    folder, meta, analysis = session.load(sid)
    approval = home.read_json(folder / "approval.json", {"digests": {}})
    recipes = {c["id"]: recipe_row(folder, c, approval) for c in analysis["cases"]}
    events = read_events(folder / "browser" / "commands.jsonl")
    log, running = step_log(events)
    results = {p.stem: home.read_json(p) for p in (folder / "results").glob("*.json")}
    current_phase = phase(folder, analysis)
    states = {p.stem: home.read_json(p) or {} for p in (folder / "run-state").glob("*.json")}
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
            "results": results, "run": run_block(folder, analysis, recipes, events, running, current_phase), "stepLog": log,
            "report": (folder / "report.xlsx").is_file(), "requests": [r for r in inbox.all_requests(50) if r["params"].get("session") == sid][:5]}
