"""What a case found before it ran again, and whether its PASS needs the user.

A PASS with another script than the one that failed proves less: another screen, another way to it. It is REVIEW until the user accepts it.
Every failed attempt is kept with its pictures, also when the script stayed as it was.
"""
import json
import shutil
import time
from pathlib import Path

from .. import home, session
from ..recipe import ops

NEEDS_USER = "REVIEW"
UNCHECKED = {"expect.playwright": {"highlight"}}           # what a check only outlines
ENTERS = {"chatter.note": ("text",), "dialog.choose": ("text",), "dialog.choose_many": ("texts",)}
TYPED = ("values", "value", "option")                     # what any action enters


def _words(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def promise(recipe) -> dict:
    """What a corrected script has to keep: its checks and the actions that may change something, in their order, what it enters and its
    data. The commands themselves tell the user what was changed."""
    steps, typed = [], []
    for command in recipe["commands"]:
        op, args = command["op"], command.get("args", {})
        if ops.is_assertion(op, args):
            steps.append(_words(["check", command["step"], op, {k: v for k, v in args.items() if k not in UNCHECKED.get(op, ())}]))
            continue
        if op not in ops.SHOWS and ops.may_write(op, args):
            steps.append(_words(["act", command["step"], op]))
        for key in (*TYPED, *ENTERS.get(op, ())):
            if key in args:
                typed += [_words(v) for v in (args[key].values() if isinstance(args[key], dict) else [args[key]])]
    return {"steps": steps, "typed": sorted(typed), "data": recipe.get("data"), "handoff": bool(recipe.get("handoff")),
            "commands": recipe["commands"]}


def key(recipe) -> str:
    return _words([recipe["commands"], recipe.get("data")]) if recipe else ""


def changed(before, after) -> list[str]:
    """The commands of the script that are not the ones of the first run."""
    old, new = ({c["id"]: f"{c['op']} {_words(c.get('args', {}))}" for c in commands} for commands in (before, after))
    found = [f"removed {i}: {old[i]}" for i in old if i not in new] + [f"added {i}: {new[i]}" for i in new if i not in old]
    return found + [f"changed {i}: {old[i]} -> {new[i]}" for i in old if i in new and old[i] != new[i]]


def _file(folder, case_id) -> Path:
    return folder / "history" / f"{case_id}.json"


def read(folder, case_id) -> dict:
    return home.read_json(_file(folder, case_id)) or {}


def _keep_pictures(folder, case_id, number, state) -> list[str]:
    """A new attempt names its pictures like the old one, so the ones of a failed attempt are copied aside."""
    target, kept = folder / "history" / case_id / f"attempt-{number}", []
    for step in sorted(state.get("steps", {}).values(), key=lambda s: s["n"]):
        for shot in step.get("shots", []):
            source = Path(shot) if shot and Path(shot).is_absolute() else folder / (shot or "")
            if shot and source.is_file():
                target.mkdir(parents=True, exist_ok=True)
                copy = target / f"{len(kept) + 1:02d}-{source.name}"
                shutil.copyfile(source, copy)
                kept.append(str(copy))
    return kept


def remember(folder, case_id, lane=False):
    """Keep what a case that did not pass found, before its result is forgotten. `lane`: it runs again while its run goes on."""
    state = home.read_json(session.state_file(folder, case_id)) or {}
    if state.get("status") not in ("FAIL", "BLOCKED"):
        return
    past = read(folder, case_id)
    attempts = past.get("attempts", [])
    attempts.append({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "status": state["status"], "reason": state.get("reason", ""),
                     "shots": _keep_pictures(folder, case_id, len(attempts) + 1, state)})
    home.write_json(_file(folder, case_id), {**past, "attempts": attempts, "promised": past.get("promised") or state.get("promised"),
                                             "lane": lane or past.get("lane", False), "reruns": past.get("reruns", 0) + 1 if lane else 0})


def start(folder, case_id, recipe) -> dict:
    """What the state of a new attempt takes over from the ones before it."""
    past = read(folder, case_id)
    now = {"script": key(recipe), **({"promised": promise(recipe)} if recipe else {})}
    if not past.get("attempts"):
        return now
    first, then = past["attempts"][0], past.get("promised")
    changes = changed(then["commands"], recipe["commands"]) if then and recipe else []
    differs = bool(changes) or bool(recipe) and (not then or then["data"] != recipe.get("data"))
    needs = bool(past.get("lane") or differs) and past.get("accepted") != now["script"]
    return {**now, "promised": then or now.get("promised"), "reruns": past.get("reruns", 0),
            "first": {"status": first["status"], "reason": first["reason"], "changes": changes, "needs_user": needs, "attempts": past["attempts"]}}


def waits(state) -> bool:
    return state.get("status") == "PASS" and bool((state.get("first") or {}).get("needs_user"))


def decide(folder, case_id, accepted) -> dict:
    """The user looked at a case that passed only with another script. Returns its state; ValueError when nothing waits for them."""
    state = home.read_json(session.state_file(folder, case_id)) or {}
    if not waits(state):
        raise ValueError(f"{case_id} does not wait for your decision")
    state["first"] = {**state["first"], "needs_user": False, "decision": {"accepted": accepted, "at": time.strftime("%Y-%m-%d %H:%M:%S")}}
    if accepted:
        home.write_json(_file(folder, case_id), {**read(folder, case_id), "accepted": state.get("script")})
    else:
        state.update(status="FAIL", reason="Rejected by the user: it passed only with a script changed after it had failed")
    home.write_json(session.state_file(folder, case_id), state)
    return state
