"""Whether the checks of a script ask for what the testcase says. A writer who sees another word on the screen is tempted to check for that word:
the case passes, and the fault is never told.

Every label of an expected result, in the words of the testcase, has to be in a check of that step. Where it cannot be, the recipe says why in
`loose`: {"4": "<why>"}, and the user sees it.
"""
import json
import re

LABEL = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uff66-\uff9f々]{2,}|(?<=[\"“「『])[^\"”」』]{2,}(?=[\"”」』])")
SHORTEST = 10


def _squash(text) -> str:
    return re.sub(r"\s+", "", str(text))


def problems(recipe, case) -> list[str]:
    said, found, loose = {}, [], recipe.get("loose", {})
    for command in recipe["commands"]:
        if command["op"].startswith("expect.") or command["op"] == "look":
            args = {key: value for key, value in command.get("args", {}).items() if key != "why"}     # what it does, not what it says it does
            said[command["step"]] = said.get(command["step"], "") + _squash(json.dumps(args, ensure_ascii=False))
    for step in case["steps"]:
        source = _squash((step.get("expected_source") or {}).get("quote", ""))
        if step["n"] not in said or str(step["n"]) in loose:
            continue
        missing = [label for label in dict.fromkeys(LABEL.findall(step["expected"] or "")) if _squash(label) in source and _squash(label) not in said[step["n"]]]
        if missing:
            found.append(f"step {step['n']}: the testcase says {', '.join(missing)}, but no check of this step looks for it. Check for these very words, also when the "
                         f"screen shows others: that is a FAIL to report. If they are no text on the screen, say so in \"loose\": {{\"{step['n']}\": \"<why>\"}}")
    return found


def shape(loose, case) -> list[str]:
    """What is wrong with the key itself."""
    steps = {str(step["n"]) for step in case["steps"]}
    if not isinstance(loose, dict) or any(n not in steps or not isinstance(why, str) or len(why.strip()) < SHORTEST for n, why in loose.items()):
        return ['loose must be {"<step>": "<why the check cannot ask for the words of the testcase>"}']
    return []
