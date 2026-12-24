"""Run one script of an analysis once, on a browser of its own, before the analysis is handed in. Nothing goes into a session or a report."""
import time

from .. import home
from ..browser import client
from ..errors import OqaError
from ..recipe import check, prepare
from .engine import CaseRun, new_state
from .executor import DaemonExecutor


def file(ws, analysis_id, case_id):
    return prepare.drafts(ws, analysis_id).parent / "trials" / f"{case_id}.json"


def run(ws, analysis, case_id, browser, env="main", profile="admin"):
    """The result of the script of `case_id`. The browser stays open: a writer tries many scripts on it."""
    case = next((c for c in analysis["cases"] if c["id"] == case_id), None)
    if not case:
        raise OqaError(f"No case {case_id} in {analysis['id']}")
    recipe, wrong = prepare.written(ws, analysis, case)
    if not recipe or wrong:
        raise OqaError(f"{case_id}: " + ("; ".join(wrong) or f"write {prepare.drafts(ws, analysis['id']) / (case_id + '.json')} first"))
    client.start(browser, ws, env, profile, False)
    target = file(ws, analysis["id"], case_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    executor = DaemonExecutor(browser, client.directory(browser))
    executor.case = case_id
    slot = int(browser[-1]) if browser[-1:].isdigit() else 9            # writers try scripts at the same time: their records need different names
    executor.reset()
    started = time.time()
    outcome = CaseRun(case, recipe, executor, home.Journal(target.parent / "journal.jsonl"), {**new_state(slot), "tag": f"try-{case_id}"}, lambda: None).run()
    paused = outcome["paused"] or {}
    ended = outcome["status"] != "PAUSED" or paused.get("mode") == "look" or bool(recipe.get("handoff")) and paused.get("command") == "drive"
    row = {"case": case_id, "status": outcome["status"] if outcome["status"] != "PAUSED" else "OK" if ended else "STUCK", "reason": outcome["reason"],
           "command": paused.get("command"), "seconds": round(time.time() - started, 1), "digest": check.digest(recipe), "browser": browser}
    home.write_json(target, row)
    return row


def tried(ws, analysis, case, recipe) -> str:
    """The outcome of the last trial of exactly this script, or '' when it was never tried."""
    row = home.read_json(file(ws, analysis["id"], case["id"])) or {}
    return row.get("status", "") if row.get("digest") == check.digest(recipe) else ""
