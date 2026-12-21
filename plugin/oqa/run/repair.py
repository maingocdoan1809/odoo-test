"""Repair: the agent may change HOW a control is found, never WHAT is done or expected."""
import json

from ..recipe import ops

LOCATING = {"name", "label", "text", "field", "section", "control", "option", "row", "notebook", "path", "action", "model"}
MAX_REPAIRS = 2
BUTTONS = {"click", "dialog.click"}


def validate(command, patch):
    """The new args for `command`, or ValueError. Only locating arguments of a non-assertion command may change."""
    if ops.is_assertion(command["op"], command["args"]):
        raise ValueError("an assertion cannot be repaired: it is the approved expected result")
    if not isinstance(patch, dict) or set(patch) != {"args"} or not isinstance(patch["args"], dict):
        raise ValueError('a patch is {"args": {...}} with the full new args of the command')
    old, new = command["args"], patch["args"]
    changed = {k for k in old.keys() | new.keys() if json.dumps(old.get(k), sort_keys=True) != json.dumps(new.get(k), sort_keys=True)}
    if not changed:
        raise ValueError("the patch changes nothing")
    if changed - LOCATING:
        raise ValueError(f"only locating arguments may change ({', '.join(sorted(LOCATING))}); not {', '.join(sorted(changed - LOCATING))}")
    ops.check_args(command["op"], new)
    return new


def button_key(args):
    """Only label whitespace and case are insignificant. Technical names, confirmation and section are exact."""
    if isinstance(args.get("label"), str):
        return {**args, "label": " ".join(args["label"].split()).casefold()}
    return args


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
        if fix["op"] != command["op"] or button_key(fix["before"]) != button_key(command["args"]):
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
