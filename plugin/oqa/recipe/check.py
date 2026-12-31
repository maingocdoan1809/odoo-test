"""Check one recipe against the analysis of its case, before any browser opens."""
import hashlib
import json
import re

from . import data as plan
from . import ops, strict

KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,79}\Z")
FORMAT = "oqa.recipe/1"


def digest(recipe) -> str:
    return hashlib.sha256(json.dumps(recipe, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()


def refs(value):
    """Every {"ref": id} inside a value."""
    if isinstance(value, dict):
        yield from ([value["ref"]] if set(value) == {"ref"} else (r for v in value.values() for r in refs(v)))
    elif isinstance(value, list):
        yield from (r for v in value for r in refs(v))


def _command_problems(commands, case):
    """(problems, ids of assertion commands by step) for the command list."""
    found, step_numbers, seen, reads, checks, last = [], {s["n"] for s in case["steps"]}, set(), set(), {}, 0
    for position, command in enumerate(commands, 1):
        if not isinstance(command, dict) or command.keys() - {"id", "step", "op", "args"}:
            found.append(f"command {position}: keys must be id, step, op, args")
            continue
        name, op, args, step = command.get("id"), command.get("op"), command.get("args", {}), command.get("step")
        where = f"command {name or position}"
        if not isinstance(name, str) or not KEY.fullmatch(name) or name in seen:
            found.append(f"{where}: id must be unique letters, digits, - or _")
        seen.add(name)
        if step not in step_numbers or step < last:
            found.append(f"{where}: step {step!r} must be a step number of the case, in order ({sorted(step_numbers)})")
        last = step if isinstance(step, int) else last
        try:
            ops.check_args(op, args)
        except ValueError as error:
            found.append(f"{where}: {error}")
            continue
        found += [f"{where}: ref {r!r} must name an earlier read command" for r in refs(args) if r not in reads]
        if op in ops.READS:
            reads.add(name)
        if ops.is_assertion(op, args):
            checks[name] = step
    return found, checks


def _unsearched_rows(commands):
    """A list shows one page. A record of this run is looked for with a search, or a full list hides it: a false FAIL, or a false PASS when it should be absent."""
    found, whole_list = [], False
    for command in commands:
        op, args = command.get("op"), command.get("args", {})
        if op in ("open", "menu", "clear"):
            whole_list = True
        elif op in ("search", "where", "favorite", "expect.record", "row.open", "new", "line.add"):
            whole_list = False
        elif op == "expect.rows" and whole_list and ops.RUN_KEY in json.dumps(args):
            found.append(f"command {command.get('id')}: use expect.record, or search for the record before expect.rows: the list may have more pages")
    return found


def _expected_problems(listed, checks, case, handoff_step=None):
    """Require all scripted expectations. The AI checks the unfinished step and the remaining steps."""
    if not isinstance(listed, list):
        return ["expected must be a list of {step, check}"]
    found, covered = [], []
    for entry in listed:
        if not isinstance(entry, dict) or set(entry) != {"step", "check"} or entry["check"] not in checks or checks[entry["check"]] != entry["step"]:
            found.append(f"expected {entry!r}: check must be an assertion command (expect.* or save with expect_error) of that same step")
        else:
            covered.append(entry["check"])
    found += [f"assertion {c}: not listed in expected, so no approved result backs it" for c in checks if c not in covered]
    steps_with_check = {checks[c] for c in covered}
    found += [f"step {s['n']}: expected result {s['expected']!r} has no assertion in expected" for s in case["steps"]
              if s["expected"] and s["n"] not in steps_with_check and (handoff_step is None or s["n"] < handoff_step)]
    return found


def problems(recipe, case) -> list[str]:
    """Everything wrong with `recipe` for `case` (an analysis case dict). Empty when it can be approved."""
    try:
        return _problems(recipe, case)
    except (TypeError, KeyError, AttributeError) as error:
        return [f"invalid recipe command or expectation: {error}"]


def _problems(recipe, case):
    if not isinstance(recipe, dict) or recipe.get("format") != FORMAT or recipe.get("case") != case["id"]:
        return [f"format must be {FORMAT!r} and case must be {case['id']!r}"]
    unknown = recipe.keys() - {"format", "case", "commands", "expected", "handoff", "alone", "cleanup", "data", "loose", "keep_going"}
    if unknown:
        return [f"unknown keys {sorted(unknown)}"]
    if not isinstance(recipe.get("handoff", False), (bool, dict)):
        return ['handoff must be {"<step>": "<why the tool cannot do it>"} (or true, for a script still being written)']
    if "keep_going" in recipe and (recipe["keep_going"] is not True or recipe.get("handoff")):
        return ["keep_going must be true, and only in a script without handoff"]
    if "alone" in recipe and not (isinstance(recipe["alone"], str) and recipe["alone"].strip()):
        return ["alone must say why no other case may run at the same time"]
    if "loose" in recipe and (wrong := strict.shape(recipe["loose"], case)):
        return wrong
    if case["verdict"] != "ready":
        return [f"case {case['id']} is {case['verdict']}, only ready cases get a recipe"]
    wrong = _cleanup_problems(recipe.get("cleanup", [])) + (plan.problems(recipe["data"]) if "data" in recipe else [])
    if wrong:
        return wrong
    commands = recipe.get("commands")
    if not isinstance(commands, list) or not commands:
        return ["commands must be a non-empty list"]
    found, checks = _command_problems(commands, case)
    found += [] if found else _unsearched_rows(commands)
    held = [c["op"] for c in commands if isinstance(c, dict) and c.get("op") in ("hold", "release")]
    if held != ["hold", "release"] * (len(held) // 2):
        found.append("every hold needs its release later in the same script, one call held at a time")
    last = commands[-1].get("step") if recipe.get("handoff") and not found else None
    if last is not None:
        found += _handoff_problems(commands, checks, case["steps"], last) + _reason_problems(recipe["handoff"], checks, case["steps"], last)
    return found + _expected_problems(recipe.get("expected"), checks, case, last)


def _cleanup_problems(groups):
    """`cleanup` puts shared data back, whatever became of the case: lists of {op, args}, each tried on its own."""
    if not isinstance(groups, list) or not all(isinstance(group, list) and group for group in groups):
        return ["cleanup must be a list of lists of commands {op, args}"]
    found = []
    for position, command in enumerate((c for group in groups for c in group), 1):
        if not isinstance(command, dict) or set(command) != {"op", "args"}:
            found.append(f"cleanup command {position}: keys must be op, args")
            continue
        try:
            ops.check_args(command["op"], command["args"])
        except ValueError as error:
            found.append(f"cleanup command {position}: {error}")
        if ops.is_assertion(command["op"], command["args"]) or list(refs(command["args"])):
            found.append(f"cleanup command {position}: no checks and no refs, the case is over")
    return found


def _handoff_problems(commands, checks, steps, last):
    """The script must cover a continuous prefix and leave work for the agent."""
    scripted = {cmd["step"] for cmd in commands}
    found = [f"step {s['n']}: missing before handoff" for s in steps if s["n"] < last and s["n"] not in scripted]
    if last in checks.values() and last == steps[-1]["n"]:
        found.append("nothing left to hand off after the final assertion")
    return found


def _reason_problems(handoff, checks, steps, last):
    """Every step left to the AI says why: a script that just stops early is unfinished, not handed over."""
    if handoff is True:
        return []
    left = {str(s["n"]) for s in steps if s["n"] > last or (s["n"] == last and s["expected"] and last not in checks.values())}
    found = [f"step {n}: script it, or say in handoff why the tool cannot do it" for n in sorted(left - handoff.keys(), key=int)]
    found += [f"handoff {n}: the script already covers this step, or the case has no such step" for n in sorted(handoff.keys() - left)]
    return found + [f"handoff {n}: the reason is empty" for n in sorted(handoff.keys() & left) if not isinstance(handoff[n], str) or not handoff[n].strip()]


def summary(recipe) -> dict:
    commands = recipe["commands"]
    return {"commands": len(commands), "handoff": recipe.get("handoff", False), "looks": sum(c["op"] == "look" for c in commands), "may_write": sum(ops.may_write(c["op"], c.get("args", {})) for c in commands),
            "data": plan.summary(recipe.get("data")), "digest": digest(recipe)}
