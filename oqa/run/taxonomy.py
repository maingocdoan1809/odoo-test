"""Which kind of problem a run hit, decided by code before any agent sees it.

ENV      a module, setting, or profile group required by the approved action is unavailable.
SCRIPT   the script asks for what the model or record cannot have (wrong field, value, record): repair without probing.
SETUP    supporting data or an input file is missing: prepare it.
UI       a control or view could not be operated: probe the live page, then repair.
TOOL_GAP an o.* method could not act on this screen: the message carries the o.free('ui') way forward.
PRODUCT  a check on the screen contradicted an approved expectation: a FAIL candidate.
"""

SCRIPT_ERRORS = ("ScriptError", "NameError", "TypeError", "AttributeError", "SyntaxError", "KeyError", "IndexError",
                 "ValueError", "UnboundLocalError")

GUIDANCE = {
    "ENV": ("Error class ENV: check whether the missing module, setting, or profile group is required by the approved "
            "action. If it only affects the proposed preparation, use an available fixture or another allowed UI path."),
    "SCRIPT": ("Error class SCRIPT: the tool proved the script asks for something the model or record on screen cannot have "
               "(a field, a choice, a column, or the wrong record after a button opened another one). Fix the script from the "
               "message and the recorded locations. A browser probe is not needed."),
    "SETUP": "Error class SETUP: prepare the missing supporting data or input file, then rerun.",
    "UI": "Error class UI: a control or view could not be operated. Inspect the live page and change how the step operates it.",
    "TOOL_GAP": ("Error class TOOL_GAP: no dedicated o.* method fits this screen. The error lists the visible controls and ready "
                 "o.free('ui', why=..., op=..., name=|field=, within=, nth=) calls. Use one for the step, then prove the result with "
                 "an o.expect_*. Do not give up and do not read the tool's code."),
    "PRODUCT": ("Error class PRODUCT: a check on screen contradicted an expectation. Before a FAIL verdict, confirm the check "
                "ran on the record the testcase means (see where the step was) and used the right value."),
}


def classify(result):
    verdict = result.get("verdict")
    error = result.get("error") or ""
    if verdict == "PASS":
        return ""
    if verdict == "FAIL":
        return "PRODUCT"
    if verdict == "BLOCKED" and result.get("dependency"):
        return "ENV"
    if verdict == "NEEDS_SETUP":
        return "SETUP"
    if result.get("tool_gap") and verdict in ("ERROR", "BLOCKED"):
        return "TOOL_GAP"      # an o.* method could not act on this screen; the error lists the o.free('ui', ...) way forward
    if error.startswith(SCRIPT_ERRORS) or error.startswith(("script rules:", "preflight:")):
        return "SCRIPT"
    return "UI"
