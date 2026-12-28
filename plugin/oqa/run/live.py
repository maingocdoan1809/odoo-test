"""Run a case again while its run goes on: the AI corrected its script, and the run takes it in a lane of its own.

The AI may change how the script finds and operates things, never what the case promises: every check with its expected value, the values it
types and its test data stay. A request is a file, so `oqa run --case X --rerun` and the dashboard ask the same way.
"""
import json
import time
from collections import Counter

from .. import home, session
from ..recipe import ops, scope
from . import repair

AGAIN_LIMIT = 2                      # reruns of one case while runs go on: more is guessing
FAILED = ("FAIL", "BLOCKED", "STOPPED")
LOOKS_AT = {"expect.field": {"name"}, "expect.record": {"field", "filter"}, "expect.playwright": {"highlight"}}   # where a check reads
TYPED = ("values", "value", "option")                                                                             # what an action enters


def _words(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def promise(recipe) -> dict:
    """What a rerun has to keep, and the commands of this script to tell what was changed."""
    checks, typed = [], []
    for command in recipe["commands"]:
        op, args = command["op"], command.get("args", {})
        if ops.is_assertion(op, args):
            checks.append(_words([command["step"], op, {k: v for k, v in args.items() if k not in LOOKS_AT.get(op, ())}]))
            continue
        for key in TYPED:
            if key in args:
                typed += [_words(v) for v in (args[key].values() if isinstance(args[key], dict) else [args[key]])]
    return {"checks": sorted(checks), "typed": sorted(typed), "data": recipe.get("data"), "handoff": bool(recipe.get("handoff")),
            "commands": recipe["commands"]}


def changed(before, after) -> list[str]:
    """The commands of the script that are not the ones of the first run."""
    old, new = ({c["id"]: f"{c['op']} {_words(c.get('args', {}))}" for c in commands} for commands in (before, after))
    found = [f"removed {i}: {old[i]}" for i in old if i not in new] + [f"added {i}: {new[i]}" for i in new if i not in old]
    return found + [f"changed {i}: {old[i]} -> {new[i]}" for i in old if i in new and old[i] != new[i]]


def refusal(state, recipe) -> str:
    """Why the case may not run again while the run goes on, or ""."""
    if not recipe:
        return "it has no approved script"
    if state.get("status") not in FAILED:
        return "only a case that did not pass runs again while the run goes on"
    before = state.get("promised")
    if not before:
        return "what its first script promised was not kept: run it again after this run"
    after = promise(recipe)
    if Counter(before["checks"]) - Counter(after["checks"]):
        return "an expected result of the script was changed or removed"
    if before["typed"] != after["typed"]:
        return "the values the script enters were changed"
    if before["data"] != after["data"]:
        return "the test data was changed: run it again after this run"
    if after["handoff"] and not before["handoff"]:
        return "steps were handed to the AI that the script checked before"
    if state.get("reruns", 0) >= AGAIN_LIMIT:
        return f"it already ran again {AGAIN_LIMIT} times"
    if not scope.repeatable(recipe) and (repair.wrote(state) or state.get("writes_locked")):
        return "it wrote records that a second run would meet: check them in Odoo, then run it after this run"
    return ""


def _file(folder, case_id, kind):
    return folder / "rerun" / f"{case_id}.{kind}.json"


def ask(folder, case_id, recipe):
    """Put the case in the side lane of the run that goes on. ValueError says why it may not."""
    state = home.read_json(session.state_file(folder, case_id)) or {}
    if why := refusal(state, recipe):
        raise ValueError(f"{case_id} cannot run again now: {why}")
    home.write_json(_file(folder, case_id, "request"), {"at": time.time()})


def asked(folder) -> list[str]:
    return sorted(p.name.removesuffix(".request.json") for p in (folder / "rerun").glob("*.request.json"))


def answered(folder, case_id):
    home.remove(_file(folder, case_id, "request"))


def history(folder, case_id) -> dict:
    """What the state of a new attempt takes over from the ones before it."""
    return home.read_json(_file(folder, case_id, "history")) or {}


def forget(folder, case_id):
    """Its results are forgotten: a rerun the user starts is a new beginning."""
    for kind in ("request", "history"):
        home.remove(_file(folder, case_id, kind))


def accept(folder, case_id, state, recipe):
    """Keep what the first run found, then forget the result so that the case runs from its first command."""
    first = state.get("first") or {"status": state["status"], "reason": state.get("reason", "")}
    home.write_json(_file(folder, case_id, "history"), {"promised": state["promised"], "reruns": state.get("reruns", 0) + 1,
                                                        "first": {**first, "changes": changed(state["promised"]["commands"], recipe["commands"])}})
    for path in (session.state_file(folder, case_id), folder / "results" / f"{case_id}.json", session.request_file(folder, case_id)):
        home.remove(path)
    answered(folder, case_id)
