"""Run a case again while its run goes on: the AI corrected its script, and the run takes it in a lane of its own.

The AI may change how the script finds and operates things, never what the case promises: every check as it is and where it is among the
actions, the values it enters and its test data. A PASS that follows still waits for the user (`history`). A request is a file, so
`oqa run --case X --rerun` and the dashboard ask the same way.
"""
import time

from .. import home, session
from ..recipe import scope
from . import history, repair

AGAIN_LIMIT = 1                      # a case that fails again with the corrected script is a failure
FAILED = ("FAIL", "BLOCKED", "STOPPED")


def refusal(state, recipe) -> str:
    """Why the case may not run again while the run goes on, or ""."""
    if not recipe:
        return "it has no approved script"
    if state.get("status") not in FAILED:
        return "only a case that did not pass runs again while the run goes on"
    before = state.get("promised")
    if not before:
        return "what its first script promised was not kept: run it again after this run"
    after = history.promise(recipe)
    if before["steps"] != after["steps"]:
        return "a check or an action that writes was changed, added, removed or moved"
    if before["typed"] != after["typed"]:
        return "the values the script enters were changed"
    if before["data"] != after["data"]:
        return "the test data was changed: run it again after this run"
    if after["handoff"] and not before["handoff"]:
        return "steps were handed to the AI that the script checked before"
    if state.get("reruns", 0) >= AGAIN_LIMIT:
        return "it already ran again"
    if not scope.repeatable(recipe) and (repair.wrote(state) or state.get("writes_locked")):
        return "it wrote records that a second run would meet: check them in Odoo, then run it after this run"
    return ""


def _request(folder, case_id):
    return folder / "rerun" / f"{case_id}.request.json"


def ask(folder, case_id, recipe):
    """Put the case in the side lane of the run that goes on. ValueError says why it may not."""
    state = home.read_json(session.state_file(folder, case_id)) or {}
    if why := refusal(state, recipe):
        raise ValueError(f"{case_id} cannot run again now: {why}")
    home.write_json(_request(folder, case_id), {"at": time.time()})


def asked(folder) -> list[str]:
    return sorted(p.name.removesuffix(".request.json") for p in (folder / "rerun").glob("*.request.json"))


def answered(folder, case_id):
    home.remove(_request(folder, case_id))


def accept(folder, case_id):
    """Keep what the attempt found, then forget the result so that the case runs from its first command."""
    history.remember(folder, case_id, lane=True)
    for path in (session.state_file(folder, case_id), folder / "results" / f"{case_id}.json", session.request_file(folder, case_id)):
        home.remove(path)
    answered(folder, case_id)
