"""Repair: the agent may change HOW a control is found, never WHAT is done or expected."""
import json

from ..recipe import ops

LOCATING = {"name", "label", "text", "field", "section", "control", "option", "row", "notebook", "path", "action", "model"}
MAX_REPAIRS = 2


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
