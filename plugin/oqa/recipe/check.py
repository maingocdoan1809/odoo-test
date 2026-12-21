"""Check one recipe against the analysis of its case, before any browser opens."""
import hashlib
import json
import re

from . import ops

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
        if op == "read":
            reads.add(name)
        if ops.is_assertion(op, args):
            checks[name] = step
    return found, checks


def _expected_problems(listed, checks, case):
    """Every assertion is approved in `expected`, and every expected result of the case has an assertion."""
    if not isinstance(listed, list):
        return ["expected must be a list of {step, check}"]
    found, covered = [], []
    for entry in listed:
        if not isinstance(entry, dict) or set(entry) != {"step", "check"} or checks.get(entry.get("check")) != entry.get("step"):
            found.append(f"expected {entry!r}: check must be an assertion command (expect.* or save with expect_error) of that same step")
        else:
            covered.append(entry["check"])
    found += [f"assertion {c}: not listed in expected, so no approved result backs it" for c in checks if c not in covered]
    steps_with_check = {e["step"] for e in listed if isinstance(e, dict)}
    found += [f"step {s['n']}: expected result {s['expected']!r} has no assertion in expected" for s in case["steps"]
              if s["expected"] and s["n"] not in steps_with_check]
    return found


def problems(recipe, case) -> list[str]:
    """Everything wrong with `recipe` for `case` (an analysis case dict). Empty when it can be approved."""
    if not isinstance(recipe, dict) or recipe.get("format") != FORMAT or recipe.get("case") != case["id"]:
        return [f"format must be {FORMAT!r} and case must be {case['id']!r}"]
    if recipe.keys() - {"format", "case", "commands", "expected"}:
        return [f"unknown keys {sorted(recipe.keys() - {'format', 'case', 'commands', 'expected'})}"]
    if case["verdict"] != "ready":
        return [f"case {case['id']} is {case['verdict']}, only ready cases get a recipe"]
    commands = recipe.get("commands")
    if not isinstance(commands, list) or not commands:
        return ["commands must be a non-empty list"]
    found, checks = _command_problems(commands, case)
    return found + _expected_problems(recipe.get("expected"), checks, case)


def summary(recipe) -> dict:
    commands = recipe["commands"]
    return {"commands": len(commands), "may_write": sum(ops.may_write(c["op"], c.get("args", {})) for c in commands),
            "digest": digest(recipe)}
