"""Repair: the agent may change HOW a control is found, never WHAT is done or expected."""
import json

from ..recipe import ops

LOCATING = {"name", "label", "text", "field", "section", "control", "option", "row", "notebook", "path", "action", "model"}
MAX_REPAIRS = 2
BUTTONS = {"click", "dialog.click"}


def is_restart(patch) -> bool:
    return patch == {"restart": True}


def wrote(state) -> list[str]:
    """The operations of the case that may have changed data."""
    ran = [c["op"] for step in state["steps"].values() for c in step["commands"] if c["status"] == "ok"]
    return [op for op in ran if op not in ops.SHOWS and ops.may_write(op, {})]


def retries(patch) -> bool:
    """True for {"retry": true}: the agent did on the live screen what the script was missing, so the same command is tried again."""
    if not isinstance(patch, dict) or "retry" not in patch:
        return False
    if patch != {"retry": True}:
        raise ValueError('a retry is exactly {"retry": true}: the command stays as it is')
    return True


def restarts(state, patch):
    """True for {"restart": true}: the screen was right but the data was not there. The agent prepared it, so the same script starts again.
    Refused with ValueError once the case may have written: running those commands twice would make a second record."""
    if not isinstance(patch, dict) or "restart" not in patch:
        return False
    if not is_restart(patch):
        raise ValueError('a restart is exactly {"restart": true}: the script and its values stay as they are')
    if state.get("aside") or (state.get("paused") or {}).get("repeatable"):          # a new attempt has records of its own
        return True
    if wrote(state) or state["writes_locked"]:
        raise ValueError(f"the case already wrote ({', '.join(wrote(state)) or 'effect unknown'}), so it cannot start again")
    return True


def validate(command, patch):
    """The new args for `command`, or ValueError. Only locating arguments of a non-assertion command may change."""
    if ops.is_assertion(command["op"], command["args"]):
        raise ValueError("an assertion cannot be repaired: it is the approved expected result")
    if not isinstance(patch, dict) or set(patch) != {"args"} or not isinstance(patch["args"], dict):
        raise ValueError('a patch is {"args": {...}} with the full new args of the command')
    old, new = command["args"], patch["args"]
    changed = {k for k in old.keys() | new.keys() if json.dumps(old.get(k), sort_keys=True) != json.dumps(new.get(k), sort_keys=True)}
    if not changed:
        raise ValueError('the patch changes nothing. When you prepared the screen, answer {"retry": true}. When you prepared missing data, {"restart": true}')
    if changed - LOCATING:
        raise ValueError(f"only locating arguments may change ({', '.join(sorted(LOCATING))}); not {', '.join(sorted(changed - LOCATING))}")
    ops.check_args(command["op"], new)
    return new


def button_key(args):
    """Only label whitespace and case are insignificant. Technical names, confirmation and section are exact."""
    if isinstance(args.get("label"), str):
        return {**args, "label": " ".join(args["label"].split()).casefold()}
    return args


def button_name(paused) -> str:
    """What two cases that stopped at the same button have in common. '' for any other command."""
    return json.dumps([paused["op"], button_key(paused["args"])], sort_keys=True) if paused.get("op") in BUTTONS and not paused.get("mode") else ""


def same_button(command, fix) -> bool:
    return fix["op"] == command["op"] and button_key(fix["before"]) == button_key(command["args"])


def button_fix(executor, command, after, source):
    """Identify the actual target before clicking. Never share a change of dialog section or confirmation."""
    before, op = command.get("args", {}), command["op"]
    if op not in BUTTONS or before.get("section") != after.get("section") or before.get("confirm") != after.get("confirm"):
        return None
    context = executor.button_context(op, before, after)
    if context:
        return {"source": source, "op": op, "before": before, "after": after, "context": context}


def reusable_button(executor, command, fixes):
    """Resolve a known typo only when the original is absent and exactly one verified correction applies."""
    if command["op"] not in BUTTONS:
        return None
    match = None
    for fix in fixes:
        if not same_button(command, fix):
            continue
        try:
            after = validate(command, {"args": fix["after"]})
        except ValueError:
            continue
        candidate = button_fix(executor, command, after, fix["source"])
        if candidate and candidate["context"] == fix["context"]:
            if match and match["after"] != after:
                return None
            match = candidate
    return match
