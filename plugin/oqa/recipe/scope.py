"""Whether a case with data sees only its own records, or a screen that counts everything in the database.

Cases of the second kind cannot run beside others: what one of them loads changes what the other one shows. In doubt a case is of that kind.
"""
import json

from . import ops

OWN_CHECKS = {"expect.field", "expect.state", "expect.chatter", "expect.record"}          # a form, or one record that is searched for by name
FINDS = {"search", "where", "row.open", "new", "expect.record"}
LEAVES = {"open", "menu", "clear", "back", "favorite", "filter"}
ONLY_LOOKS = ops.NO_WRITE | ops.SHOWS
MOVES = {"click", "row.click", "label.fill", "label.choose", "press", "switch", "reload"}  # on such a screen these work its filters


def whole(recipe) -> bool:
    data = (recipe or {}).get("data")
    if not data:
        return False
    if data.keys() - {"records", "may_differ", "from"} or any(ops.RUN_KEY not in json.dumps(spec) for spec in data["records"]) or recipe.get("handoff"):
        return True
    found = False
    for command in recipe["commands"]:
        op, args = command["op"], command.get("args", {})
        if ops.is_assertion(op, args) and op not in OWN_CHECKS and not found:
            return True
        if op in LEAVES:
            found = False
        elif op in FINDS:
            found = op == "new" or ops.RUN_KEY in json.dumps(args)
    return False


def writes(recipe) -> bool:
    """The case itself may change records. On a screen that counts everything the clicks work its filters."""
    harmless = ops.SHOWS | (MOVES | {"playwright"} if whole(recipe) else set())
    return bool(recipe.get("handoff")) or any(ops.may_write(c["op"], c.get("args", {})) and c["op"] not in harmless for c in recipe["commands"])


def shares(recipe) -> bool:
    """It changes nothing at all, so cases with the same data can look at it at the same time."""
    return not recipe.get("handoff") and all(c["op"] in ONLY_LOOKS or ops.is_assertion(c["op"], c.get("args", {})) for c in recipe["commands"])


def repeatable(recipe) -> bool:
    """The script can start over: its records carry the key of the attempt, so a second one meets nothing the first one left. On a screen that
    counts everything the clicks work its filters, and the data is loaded again for the second attempt."""
    harmless = ops.SHOWS | (MOVES if whole(recipe) else set())
    writing = any(ops.may_write(c["op"], c.get("args", {})) and c["op"] not in harmless for c in recipe["commands"])
    return not writing or ops.RUN_KEY in json.dumps(recipe["commands"])
