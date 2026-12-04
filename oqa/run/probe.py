"""Explore an active Odoo page with single operations or a short ordered batch."""
from ..ui.errors import ToolError
from ..ui.js import RECORD_VIEWS
from .inspection import capture

MAX_ACTIONS = 6
_ARGUMENTS = {
    "inspect": (),
    "tabs": (),
    "filter": ("label",),
    "search": ("field", "value"),
    "open_row": ("text",),
    "switch": ("view",),
    "page": ("direction",),
    "page_range": (),
    "read_field": ("field",),
    "options": ("field",),
    "control": ("label", "scope", "role"),
    "toggle": ("label", "scope", "role"),
    "fill": ("field", "value"),
    "choose": ("field", "label"),
    "press": ("field", "key"),
}


def _validate(command):
    action = command.get("action") if isinstance(command, dict) else None
    if action == "tab":
        target = {key: command[key] for key in ("name", "label") if key in command}
        notebook = command.get("notebook")
        if (set(command) <= {"action", "label", "name", "notebook"} and len(target) == 1
                and all(isinstance(v, str) and 0 < len(v.strip()) <= 500 for v in target.values())
                and (notebook is None or type(notebook) is int and notebook > 0
                     or isinstance(notebook, str) and 0 < len(notebook.strip()) <= 500)):
            return action, {**target, "notebook": notebook}
        raise ToolError("A tab probe requires one label or technical name and an optional notebook.")
    names = _ARGUMENTS.get(action) if isinstance(action, str) else None
    if names is None or set(command) != {"action", *names} or any(
        not isinstance(command[name], str) or len(command[name]) > 500 or (name != "value" and not command[name].strip())
        for name in names
    ):
        raise ToolError("Unsupported browser exploration request.")
    return action, [command[name] for name in names]


def _operation(o, action, args):
    if action == "inspect":
        return None, False
    if action in {"control", "toggle"}:
        label, scope, role = args
        details = o.control.inspect(label, scope=scope, role=role)
        if action == "control":
            return lambda: details, False
        if details["expanded"] not in {"true", "false"} or role != "button":
            raise ToolError("Probe toggle requires a button advertising aria-expanded. Replay other clicks in the script.")
        return lambda: o.control.click(label, scope=scope, role=role), True
    if action in {"read_field", "options", "fill", "choose", "press"}:
        if action == "press" and args[1] not in {"Escape", "ArrowUp", "ArrowDown"}:
            raise ToolError("Replay submission or focus-changing keys in the script.")
        # Reading choices may dismiss an open overlay and editing may trigger onchange.
        operations = {"read_field": o.form.value, "options": o.control.options,
                      "fill": o.control.fill, "choose": o.control.choose, "press": o.control.press}
        return lambda: operations[action](*args), action != "read_field"
    if action == "tabs":
        return o.notebook.tabs, False
    if action == "tab":
        return lambda: o.notebook.open(**args), True

    if (o.scope() is not o.page or o.visible(".o_form_dirty", o.page, timeout=0)
            or not o.visible(RECORD_VIEWS, o.page, timeout=0)):
        raise ToolError("Browser exploration navigation requires a main records view outside dialogs and unsaved forms.")
    if action == "switch" and args[0] not in {"list", "kanban"}:
        raise ToolError("Only list and kanban views are supported during browser exploration.")
    if action in {"filter", "search"} and not o.visible(".o_control_panel .o_searchview_input", o.page, timeout=0):
        raise ToolError("The main records search bar is not visible.")
    operations = {"filter": o.list.filter, "search": o.list.search, "open_row": o.list.open_row,
                  "switch": o.list.switch, "page": o.list.page, "page_range": o.list.page_range}
    return lambda: operations[action](*args), action != "page_range"


def apply(live, command, sequence):
    """Execute sequentially on the same page and return observations plus the final snapshot."""
    changed, edited, outcomes, error = False, False, [], ""
    try:
        batch = command if isinstance(command, list) else [command]
        if not 1 <= len(batch) <= MAX_ACTIONS:
            raise ToolError(f"A probe accepts one to {MAX_ACTIONS} operations.")
        operations = [_validate(item) for item in batch]
        for action, args in operations:
            run, mutates = _operation(live.o, action, args)
            changed |= mutates
            edited |= action in {"fill", "choose"}
            value = run() if run else None
            outcomes.append({"action": action, "value": value})
    except Exception as exc:
        error = f"Operation {len(outcomes) + 1}: {exc}"
    return {"changed": changed, "edited": edited, "error": error, "actions": outcomes,
            "inspection": capture(live, suffix=f"-probe{sequence}")}
